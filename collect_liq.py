"""미국 단기자금·재무부 현금·채권 변동성 → macro.db.  계획: 대시보드 저장소 docs/yieldnspread-ref.md
(YIELD & SPREAD 채널의 'Fed Monitor' 표를 원자료로 다시 만든다. 숫자는 그 채널에서 옮기지 않는다.)

  python3 collect_liq.py          # 매일: 최근 60일 (처음이면 과거 전부)
  python3 collect_liq.py --full   # 과거 전부 다시

출처 (모두 무료·로그인 없음)
  뉴욕 연은 markets API   EFFR·SOFR·TGCR 값·99% 분위·거래량(2018-04~), 공개시장 운용 결과(SRF 이용액·역레포 금액·참가 기관 수, 2021~), SOMA 보유 구성(주간, 2003~)
  재무부 Daily Treasury Statement   TGA 마감 잔고·세수·국채 순발행·지출(2022~, 하루 늦게)
  FRED   준비금(WRESBAL, 주간)
  야후    MOVE(^MOVE, 채권 변동성) · 연방기금선물 근월(ZQ=F → 100 − 가격 = 시장이 보는 이번 달 평균 정책금리)
쌓는 것 (단위 — 금리 %, 금액 십억달러)
  liq:effr · liq:effr_p99 · liq:effr_vol / liq:sofr_ny · liq:sofr_p99 · liq:sofr_vol / liq:tgcr · liq:tgcr_p99 · liq:tgcr_vol
  liq:srf · liq:rrp_d · liq:rrp_cp / liq:tga_d · liq:dts_recv · liq:dts_out · liq:dts_netiss · liq:dts_tax_ind · liq:dts_tax_corp
  liq:resv / liq:soma_bills · liq:soma_coupons · liq:soma_mbs · liq:soma_total / vol:move / liq:zq1
"""
import os
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta

import requests

import config
import store

NY = 'https://markets.newyorkfed.org/api'
DTS = 'https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts'
UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'}
SRC_NY, SRC_DTS = '뉴욕 연은 markets API', '미 재무부 Daily Treasury Statement'
G = dict(grp='단기자금', freq='매일', use='흐름')


def get(url, params=None):
    for i in range(3):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=(15, 90))
            r.raise_for_status()
            return r.json()
        except Exception:
            if i == 2:
                raise
            time.sleep(3 * (i + 1))


def have(c, key):
    return c.execute('SELECT count(*) FROM series WHERE key=?', (key,)).fetchone()[0]


def start(c, key, first, full):
    return first if full or have(c, key) < 30 else (date.today() - timedelta(days=60)).isoformat()


# ── 뉴욕 연은 ──
def rates(c, full):
    s = start(c, 'liq:effr', '2018-04-01', full)
    rows = get(f'{NY}/rates/all/search.json', {'startDate': s, 'endDate': date.today().isoformat()})['refRates']
    out = defaultdict(list)
    for x in rows:
        t, d = x['type'], x['effectiveDate']
        if t not in ('EFFR', 'SOFR', 'TGCR'):
            continue
        k = {'EFFR': 'effr', 'SOFR': 'sofr_ny', 'TGCR': 'tgcr'}[t]
        num = lambda v: None if v in (None, '', 'NA') else float(v)       # 오래된 날은 분위·거래량이 'NA'
        out[k].append((d, num(x.get('percentRate'))))
        b = k.replace('_ny', '')
        out[f'{b}_p99'].append((d, num(x.get('percentPercentile99'))))
        out[f'{b}_vol'].append((d, num(x.get('volumeInBillions'))))
    nm = {'effr': '연방기금 실효금리 (EFFR)', 'sofr_ny': 'SOFR (뉴욕 연은, 당일)', 'tgcr': 'TGCR (3자 레포)',
          'effr_p99': 'EFFR 99% 분위 거래 금리', 'sofr_p99': 'SOFR 99% 분위 거래 금리', 'tgcr_p99': 'TGCR 99% 분위 거래 금리',
          'effr_vol': 'EFFR 거래량', 'sofr_vol': 'SOFR 거래량', 'tgcr_vol': 'TGCR 거래량'}
    n = 0
    for k, v in out.items():
        vol = k.endswith('_vol')
        n += store.put(c, f'liq:{k}', [(d, x) for d, x in v if x is not None], name=nm[k], unit='십억달러' if vol else '%', source=SRC_NY,
                       diff=0 if vol else 1, dec=0 if vol else 2, **G)
    return n


def repo(c, full):
    s = start(c, 'liq:rrp_d', '2021-01-01', full)
    ops = get(f'{NY}/rp/results/search.json', {'startDate': s, 'endDate': date.today().isoformat()})['repo']['operations']
    srf, rrp, cp = defaultdict(float), {}, {}
    for o in ops:
        if o.get('auctionStatus') != 'Results':
            continue
        d, amt = o['operationDate'], (o.get('totalAmtAccepted') or 0) / 1e9
        if o['operationType'] == 'Repo':
            srf[d] += amt
        elif o['operationType'] == 'Reverse Repo' and o.get('term') == 'Overnight':
            rrp[d] = rrp.get(d, 0) + amt
            cp[d] = cp.get(d, 0) + (o.get('participatingCpty') or 0)
    # 레포 운용이 없던 날(2021~2025 상설 레포는 매일 열렸다)은 0 으로 둔다: 역레포가 열린 날 = 운용일
    days = sorted(set(rrp) | set(srf))
    n = store.put(c, 'liq:srf', [(d, srf.get(d, 0.0)) for d in days], name='상설 레포(SRF) 이용액', unit='십억달러', source=SRC_NY, diff=1, dec=1,
                  note='뉴욕 연은 레포 운용(아침·오후) 낙찰액 합. 0 이 아니면 은행이 시장보다 연준에서 돈을 빌리는 편이 나았다는 뜻 — 단기자금 경색 신호', **G)
    n += store.put(c, 'liq:rrp_d', sorted(rrp.items()), name='역레포(ON RRP) 잔액 (당일)', unit='십억달러', source=SRC_NY, diff=0, dec=1, **G)
    n += store.put(c, 'liq:rrp_cp', sorted(cp.items()), name='역레포 참가 기관 수', unit='곳', source=SRC_NY, diff=1, dec=0, **G)
    return n


def soma(c, full):
    rows = get(f'{NY}/soma/summary.json')['soma']['summary']
    s = start(c, 'liq:soma_total', '2003-01-01', full)
    f = lambda v: float(v) / 1e9 if v not in (None, '') else 0.0
    out = defaultdict(list)
    for x in rows:
        d = x['asOfDate']
        if d < s:
            continue
        out['bills'].append((d, f(x.get('bills'))))
        out['coupons'].append((d, f(x.get('notesbonds')) + f(x.get('tips')) + f(x.get('frn'))))
        out['mbs'].append((d, f(x.get('mbs')) + f(x.get('cmbs'))))
        out['total'].append((d, f(x.get('total'))))
    nm = {'bills': '연준 보유 단기채(T-bill)', 'coupons': '연준 보유 이표채(중장기·TIPS·FRN)', 'mbs': '연준 보유 MBS', 'total': '연준 보유증권(SOMA) 합계'}
    return sum(store.put(c, f'liq:soma_{k}', v, name=nm[k], unit='십억달러', source=SRC_NY + ' (SOMA)', grp='단기자금', freq='주간', use='흐름', diff=0, dec=0)
               for k, v in out.items())


# ── 재무부 ──
CATG = {'Public Debt Cash Issues (Table IIIB)': 'iss', 'Public Debt Cash Redemp. (Table IIIB)': 'red', 'Taxes - Withheld Individual/FICA': 'ind',
        'Taxes - Non Withheld Ind/SECA Electronic': 'ind', 'Taxes - Non Withheld Ind/SECA Other': 'ind', 'Taxes - Corporate Income': 'corp'}


def dts_pages(table, params):
    out, page = [], 1
    while True:
        j = get(f'{DTS}/{table}', {**params, 'page[size]': 10000, 'page[number]': page})
        out += j['data']
        if page >= j['meta'].get('total-pages', 1):
            return out
        page += 1


def treasury(c, full):
    s = start(c, 'liq:tga_d', '2022-01-01', full)
    v = lambda x: None if x in (None, '', 'null') else float(x) / 1000           # 백만달러 → 십억달러
    bal = dts_pages('operating_cash_balance', {'filter': f'record_date:gte:{s}', 'fields': 'record_date,account_type,open_today_bal,close_today_bal'})
    tga, dep, wd = {}, {}, {}
    for x in bal:
        a, d = x['account_type'], x['record_date']
        if a.startswith('Treasury General Account (TGA) Closing Balance'):
            tga[d] = v(x['close_today_bal']) if v(x['close_today_bal']) is not None else v(x['open_today_bal'])   # 2022~ 표는 마감 잔고를 open 칸에 싣는다
        elif a.startswith('Total TGA Deposits'):
            dep[d] = v(x['open_today_bal'])
        elif a.startswith('Total TGA Withdrawals'):
            wd[d] = v(x['open_today_bal'])
    rows = dts_pages('deposits_withdrawals_operating_cash', {'filter': f'record_date:gte:{s}', 'fields': 'record_date,transaction_type,transaction_catg,transaction_today_amt'})
    agg = defaultdict(lambda: defaultdict(float))
    for x in rows:
        k = CATG.get(x['transaction_catg'])
        if k and x['transaction_today_amt'] not in (None, '', 'null'):
            agg[x['record_date']][k] += float(x['transaction_today_amt']) / 1000
    days = sorted(set(tga) & set(agg))
    sd = dict(grp='단기자금', freq='매일', use='흐름', source=SRC_DTS, unit='십억달러', diff=1, dec=1)
    n = store.put(c, 'liq:tga_d', [(d, tga[d]) for d in sorted(tga) if tga[d] is not None], name='재무부 일반계정(TGA) 잔고 (일간)', **{**sd, 'diff': 0})
    n += store.put(c, 'liq:dts_recv', [(d, dep[d] - agg[d]['iss']) for d in days if dep.get(d) is not None], name='재무부 수입 (국채 발행 제외)', **sd)
    n += store.put(c, 'liq:dts_out', [(d, wd[d] - agg[d]['red']) for d in days if wd.get(d) is not None], name='재무부 지출 (국채 상환 제외)', **sd)
    n += store.put(c, 'liq:dts_netiss', [(d, agg[d]['iss'] - agg[d]['red']) for d in days], name='국채 순발행 (발행 − 상환)', **sd)
    n += store.put(c, 'liq:dts_tax_ind', [(d, agg[d]['ind']) for d in days], name='개인소득세 (원천·비원천)', **sd)
    n += store.put(c, 'liq:dts_tax_corp', [(d, agg[d]['corp']) for d in days], name='법인세', **sd)
    return n


# ── FRED·야후 ──
def reserves(c, full):
    k = config.key('FRED_KEY')
    if not k:
        raise RuntimeError('FRED_KEY 없음')
    s = start(c, 'liq:resv', '2015-01-01', full)
    j = get('https://api.stlouisfed.org/fred/series/observations', {'series_id': 'WRESBAL', 'api_key': k, 'file_type': 'json', 'observation_start': s})
    rows = [(o['date'], float(o['value']) / 1000) for o in j['observations'] if o['value'] not in ('.', '')]
    return store.put(c, 'liq:resv', rows, name='은행 준비금 (주간)', unit='십억달러', source='FRED (H.4.1 WRESBAL)', grp='단기자금', freq='주간', use='흐름', diff=0, dec=0)


def yahoo(c, full):
    import yfinance as yf
    n = 0
    for key, tk, kw in (('vol:move', '^MOVE', dict(name='MOVE (미 국채 변동성)', unit='', source='Yahoo Finance (ICE BofA MOVE)', grp='변동성', freq='매일', use='타이밍', diff=1, dec=1)),
                        ('liq:zq1', 'ZQ=F', dict(name='연방기금선물 근월 내재 금리', unit='%', source='Yahoo Finance (CBOT ZQ 근월, 100 − 가격)', diff=1, dec=3, **G))):
        h = yf.Ticker(tk).history(start='2010-01-01' if full or have(c, key) < 30 else (date.today() - timedelta(days=60)).isoformat(), auto_adjust=False)
        if h.empty:
            continue
        s = h['Close'].dropna()
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo('America/New_York'))
        if s.index[-1].date() == now.date() and (now.hour, now.minute) < (16, 30):      # 미국 장중이면 오늘 줄은 뺀다
            s = s.iloc[:-1]
        n += store.put(c, key, [(str(i.date()), (100 - float(x)) if key == 'liq:zq1' else float(x)) for i, x in s.items()], **kw)
    return n


def due(c):
    """클라우드는 30분마다 돈다 → 2시간에 한 번이면 충분(뉴욕 연은·재무부는 하루 한 번 갱신)"""
    if os.environ.get('MACRO_FORCE') or not config.STANDALONE or '--full' in sys.argv:
        return True
    row = c.execute("SELECT v FROM kv WHERE k='liq_at'").fetchone()
    return not row or datetime.now() - datetime.strptime(row[0], '%Y-%m-%d %H:%M') >= timedelta(hours=2)


def main():
    full = '--full' in sys.argv
    c = store.connect()
    c.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)')
    if not due(c):
        print('liq: 건너뜀 — 2시간에 한 번')
        return 0
    msg, ok = [], True
    for name, fn in (('rates', rates), ('repo', repo), ('soma', soma), ('treasury', treasury), ('reserves', reserves), ('yahoo', yahoo)):
        try:
            n = fn(c, full)
            c.commit()
            store.log(c, f'liq.{name}', True, f'{n}행')
            msg.append(f'{name} {n}')
        except Exception as e:
            ok = False
            c.rollback()          # 반쯤 쓴 것을 다음 commit 이 올리지 않게 (2026-12-02: 한 계열만 반쯤 들어가 다음부터 60일만 받던 일)
            store.log(c, f'liq.{name}', False, f'{type(e).__name__}: {str(e)[:160]}')
            msg.append(f'{name} 실패({type(e).__name__}: {str(e)[:60]})')
    if ok:
        c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)', ('liq_at', datetime.now().strftime('%Y-%m-%d %H:%M')))
    c.commit()
    print('liq:', ' · '.join(msg))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
