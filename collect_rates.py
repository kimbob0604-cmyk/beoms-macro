"""금리 데스크 재료 → macro.db.  계획: 대시보드 저장소 docs/macro-hf-plan.md 4.2 (P3 데이터 추가)

  python3 collect_rates.py          # 매일: 올해 곡선, 최근 입찰 30일 (처음이면 2005년부터, 입찰 400일)
  python3 collect_rates.py --full   # 과거 전부 다시

출처 (열쇠가 필요한 것은 달력 하나)
  미 재무부 일별 국채 수익률 곡선(par yield, CSV)        curve:1m … curve:30y  11만기, 2005~
  야후 연방기금 선물 월물(ZQ)                           ffp:m00 … ffp:m13   k개월 뒤 달의 내재 평균 정책금리(100 − 가격)
  재무부 TreasuryDirect 입찰 결과·예정                  표 auction, 표 event(kind='입찰')
  클리블랜드 연은 물가 나우캐스트                         now:cpi_m … now:core_pce_q   그날 본 '이번 달·이번 분기' 추정
  애틀랜타 연은 GDPNow (FRED 계열에서 그날 값만 떠 둠)     now:gdpnow
  FRED 발표 일정 (환경변수 FRED_KEY 가 있을 때만 = 클라우드)   표 event(kind='발표')
막힌 것  재무부 통계 주소(fiscaldata auctions_query)는 2026-10 에서 멈춰 있어 쓰지 않는다. 뉴욕 연은 나우캐스트는 받을 주소를 찾지 못했다.
"""
import csv
import io
import os
import sys
import time
from datetime import date, datetime, timedelta

import requests

import config
import store

UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'}
TSY = 'https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{y}/all'
TD = 'https://www.treasurydirect.gov/TA_WS/securities'
CLEV = 'https://www.clevelandfed.org/-/media/files/webcharts/inflationnowcasting/nowcast_{p}.json'
FRED = 'https://api.stlouisfed.org/fred/releases/dates'
TENORS = [('1 Mo', '1m', '1개월'), ('3 Mo', '3m', '3개월'), ('6 Mo', '6m', '6개월'), ('1 Yr', '1y', '1년'), ('2 Yr', '2y', '2년'), ('3 Yr', '3y', '3년'),
          ('5 Yr', '5y', '5년'), ('7 Yr', '7y', '7년'), ('10 Yr', '10y', '10년'), ('20 Yr', '20y', '20년'), ('30 Yr', '30y', '30년')]
MONTH_CODE = 'FGHJKMNQUVXZ'
AHEAD = 14                    # 연방기금 선물 월물 수 (이번 달 포함)
NOW = {'CPI Inflation': ('cpi', '소비자물가'), 'Core CPI Inflation': ('core_cpi', '근원 소비자물가'), 'PCE Inflation': ('pce', 'PCE 물가'), 'Core PCE Inflation': ('core_pce', '근원 PCE 물가')}
# FRED 발표 이름에 이 말이 들어 있으면 달력에 싣는다 (이름, 화면에 적는 말)
RELEASES = [('Employment Situation', '고용보고서'), ('Consumer Price Index', '소비자물가(CPI)'), ('Producer Price Index', '생산자물가(PPI)'), ('Personal Income and Outlays', '개인소득·PCE 물가'),
            ('Gross Domestic Product', 'GDP'), ('Advance Monthly Sales for Retail', '소매판매'), ('G.17 Industrial Production', '산업생산'), ('Unemployment Insurance Weekly Claims', '신규 실업수당 청구'),
            ('Job Openings and Labor Turnover', '구인·이직(JOLTS)'), ('Surveys of Consumers', '미시간 소비자심리'), ('New Residential Construction', '주택착공'), ('Employment Cost Index', '고용비용지수')]
SCHEMA = """
CREATE TABLE IF NOT EXISTS auction (cusip TEXT NOT NULL, date TEXT NOT NULL, type TEXT, term TEXT, btc REAL, high REAL, median REAL, indirect REAL, direct REAL, dealer REAL, offer REAL, at_high REAL,
    PRIMARY KEY (cusip, date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS event (date TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, note TEXT, src TEXT, PRIMARY KEY (date, kind, title)) WITHOUT ROWID;
"""


def get(url, params=None, kind='json', timeout=(15, 120)):
    for i in range(3):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            r.raise_for_status()
            return r.json() if kind == 'json' else r.text
        except Exception:
            if i == 2:
                raise
            time.sleep(3 * (i + 1))


def num(v):
    try:
        return float(str(v).replace(',', ''))
    except (TypeError, ValueError):
        return None


def have(c, key):
    return c.execute('SELECT count(*) FROM series WHERE key=?', (key,)).fetchone()[0]


# ── 국채 수익률 곡선 ──
def parse_curve(text):
    """재무부 CSV → {열 이름: [(날짜, 값)]}. 날짜는 MM/DD/YYYY 로 온다"""
    out = {col: [] for col, _, _ in TENORS}
    for row in csv.DictReader(io.StringIO(text)):
        d = datetime.strptime(row['Date'].strip(), '%m/%d/%Y').strftime('%Y-%m-%d')
        for col in out:
            v = num(row.get(col))
            if v is not None:
                out[col].append((d, v))
    return out


FRED_DGS = {'1 Mo': 'DGS1MO', '3 Mo': 'DGS3MO', '6 Mo': 'DGS6MO', '1 Yr': 'DGS1', '2 Yr': 'DGS2', '3 Yr': 'DGS3', '5 Yr': 'DGS5', '7 Yr': 'DGS7', '10 Yr': 'DGS10', '20 Yr': 'DGS20', '30 Yr': 'DGS30'}


def curve_treasury(years):
    got = {col: [] for col, _, _ in TENORS}
    for y in years:
        text = get(TSY.format(y=y), {'type': 'daily_treasury_yield_curve', 'field_tdr_date_value': y, 'page': '', '_format': 'csv'}, kind='text')
        for col, rows in parse_curve(text).items():
            got[col] += rows
        if len(years) > 2:
            time.sleep(0.4)
    return got


def curve_fred(key, start):
    """재무부 사이트가 막힐 때의 예비: 같은 숫자를 FRED(DGS 계열)에서 받는다. 환경변수 열쇠가 있을 때만"""
    import collect_fred
    return {col: collect_fred.fetch(key, sid, start) for col, sid in FRED_DGS.items()}


def curve(c, full):
    this = date.today().year
    years = range(2005, this + 1) if full or have(c, 'curve:10y') < 250 else ([this - 1, this] if date.today().month == 1 else [this])
    src = '미 재무부 Daily Treasury Par Yield Curve'
    try:
        got = curve_treasury(years)
        if not got['10 Yr']:
            raise ValueError('곡선 자료가 비어 있다')
    except Exception as e:
        key = os.environ.get('FRED_KEY')
        if not key:
            raise
        print(f'rates: 재무부 곡선을 받지 못해 FRED 로 받는다 ({type(e).__name__}: {str(e)[:80]})')
        got, src = curve_fred(key, f'{min(years)}-01-01'), 'FRED (DGS, 재무부 곡선과 같은 숫자)'
        if not got['10 Yr']:
            raise ValueError('곡선 자료가 비어 있다 (FRED)')
    n = 0
    for col, key, nm in TENORS:
        n += store.put(c, f'curve:{key}', sorted(got[col]), name=f'미 국채 {nm} (재무부 곡선)', grp='금리', unit='%', source=src, freq='매일', use='비중', diff=1, dec=2)
    return n


# ── 내재 정책금리 경로 ──
def contracts(today, n=AHEAD):
    """[(k, 'YYYY-MM', 야후 기호)] 이번 달(k=0)부터"""
    out = []
    for k in range(n):
        y, m = today.year + (today.month - 1 + k) // 12, (today.month - 1 + k) % 12 + 1
        out.append((k, f'{y}-{m:02d}', f'ZQ{MONTH_CODE[m - 1]}{y % 100:02d}.CBT'))
    return out


def path(c, full):
    import yfinance as yf
    C = contracts(date.today())
    px = yf.download([t for _, _, t in C], period='3mo' if full or have(c, 'ffp:m01') < 20 else '10d', auto_adjust=False, progress=False, threads=True)['Close']
    n = 0
    for k, _, t in C:
        if t not in px:
            continue
        s = px[t].dropna()
        # 날짜마다 그 달에서 k 개월 뒤인 월물이어야 한다. 받은 월물은 오늘 기준이므로 같은 달의 날만 쓴다
        rows = [(d.strftime('%Y-%m-%d'), round(100 - float(v), 4)) for d, v in s.items() if (d.year, d.month) == (date.today().year, date.today().month) and 90 < float(v) < 100.5]
        if rows:
            n += store.put(c, f'ffp:m{k:02d}', rows, name=f'내재 정책금리 {k}개월 뒤 달' if k else '내재 정책금리 이번 달', grp='금리', unit='%', source='Yahoo Finance 연방기금 선물(ZQ) 월물', freq='매일', use='비중', diff=1, dec=3,
                           note='100 − 선물 가격 = 그 달의 평균 연방기금금리에 대한 시장 가격. 달이 바뀌면 한 칸씩 당겨진다')
    if not n:
        raise ValueError('연방기금 선물 월물을 하나도 받지 못했다')
    return n


# ── 입찰 ──
def auction_row(x):
    """TreasuryDirect 한 건 → auction 표 한 줄. 결과가 아직 없으면 None"""
    d = (x.get('competitiveAuctionCloseDate') or x.get('auctionDate') or '')[:10]
    btc = num(x.get('bidToCoverRatio'))
    if not d or not x.get('cusip') or btc is None:
        return None
    comp = num(x.get('subtotalCompetitiveParAwardedInsideOfOfferingAmount')) or 0
    share = lambda k: round(num(x.get(k)) / comp * 100, 1) if comp and num(x.get(k)) is not None else None
    kind = x.get('type') or x.get('securityType')
    return (x['cusip'], d, kind, x.get('securityTerm'), btc, num(x.get('highYield')) or num(x.get('highRate')) or num(x.get('highDiscountMargin')), num(x.get('medianYield')) or num(x.get('medianRate')),
            share('indirectBiddersCompetitiveParAwarded'), share('directBiddersCompetitiveParAwarded'), share('primaryDealersCompetitiveParAwarded'),
            round((num(x.get('offeringAmount')) or 0) / 1e9, 1), num(x.get('allottedAtHighYieldPercentage')) or num(x.get('allottedAtHighRatePercentage')))


def auctions(c, full):
    days = 400 if full or c.execute('SELECT count(*) FROM auction').fetchone()[0] < 50 else 30
    rows = [r for r in (auction_row(x) for x in get(f'{TD}/auctioned', {'format': 'json', 'days': days})) if r]
    c.executemany('INSERT OR REPLACE INTO auction VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', rows)
    today = date.today().isoformat()
    up = []
    for x in get(f'{TD}/upcoming', {'format': 'json'}):
        d = (x.get('competitiveAuctionCloseDate') or x.get('auctionDate') or '')[:10]
        if d >= today:
            amt = num(x.get('offeringAmount'))
            up.append((d, '입찰', f"{x.get('type') or x.get('securityType')} {x.get('securityTerm')}", f'{amt / 1e9:.0f}십억달러' if amt else '규모 미정', 'TreasuryDirect'))
    c.execute("DELETE FROM event WHERE kind='입찰' AND date>=?", (today,))
    c.executemany('INSERT OR REPLACE INTO event VALUES (?,?,?,?,?)', up)
    if not rows:
        raise ValueError('입찰 결과가 비어 있다')
    return len(rows) + len(up)


# ── 발표 달력 ──
def release_rows(dates, today):
    """FRED releases/dates 응답 → event 줄. 이름으로 고른다"""
    out = set()
    for x in dates:
        nm = x.get('release_name') or ''
        for key, kor in RELEASES:
            if key in nm and x.get('date', '') >= today:
                out.add((x['date'], '발표', kor, nm, 'FRED 발표 일정'))
    return sorted(out)


def calendar(c, full):
    key = os.environ.get('FRED_KEY')                # 환경변수만 본다(.env 는 읽지 않는다). 없는 곳에서는 건너뛴다
    if not key:
        return None
    today = date.today().isoformat()
    j = get(FRED, {'api_key': key, 'file_type': 'json', 'realtime_start': today, 'realtime_end': (date.today() + timedelta(days=45)).isoformat(),
                   'include_release_dates_with_no_data': 'true', 'limit': 1000, 'sort_order': 'asc'})
    rows = release_rows(j.get('release_dates') or [], today)
    c.execute("DELETE FROM event WHERE kind='발표' AND date>=?", (today,))
    c.executemany('INSERT OR REPLACE INTO event VALUES (?,?,?,?,?)', rows)
    if not rows:
        raise ValueError('발표 일정에서 고른 것이 하나도 없다')
    return len(rows)


# ── 나우캐스트 ──
def parse_nowcast(charts, period):
    """클리블랜드 연은 차트 묶음 → {계열 이름: [(날짜, 값)]}. 차트 하나가 한 달(분기)이고, 그 기간 안의 날만 쓴다 = 그날 본 '이번 기간' 추정"""
    out = {}
    for ch in charts:
        sub = (ch.get('chart') or {}).get('subcaption') or ''
        try:
            if period == 'month':
                y, m = int(sub[:4]), int(sub[5:7])
                months = {m}
            else:
                y, q = int(sub[:4]), int(sub.split('Q')[1])
                months = {q * 3 - 2, q * 3 - 1, q * 3}
        except (ValueError, IndexError):
            continue
        labels = [x.get('label', '') for x in ch['categories'][0]['category']]
        for ds in ch.get('dataset') or []:
            if ds.get('seriesname') not in NOW:
                continue
            for lab, x in zip(labels, ds.get('data') or []):
                v = num(x.get('value'))
                try:
                    mm, dd = int(lab[:2]), int(lab[3:5])
                except ValueError:
                    continue
                if v is not None and mm in months:
                    out.setdefault(ds['seriesname'], []).append((f'{y}-{mm:02d}-{dd:02d}', round(v, 3)))
    return out


def nowcast(c, full):
    n = 0
    for period, tag, unit, word in (('month', 'm', '% (전월비)', '이번 달'), ('quarter', 'q', '% (전기비 연율)', '이번 분기')):
        charts = get(CLEV.format(p=period))
        if not (full or have(c, f'now:cpi_{tag}') < 30):
            charts = charts[-3:]
        for nm, rows in parse_nowcast(charts, period).items():
            key, kor = NOW[nm]
            n += store.put(c, f'now:{key}_{tag}', sorted(set(rows)), name=f'{kor} 나우캐스트 ({word})', grp='경기', unit=unit, source='클리블랜드 연은 Inflation Nowcasting', freq='매일', use='비중', diff=1, dec=2,
                           note='그날 본 추정치. 발표 전까지 매일 바뀐다')
    g = c.execute("SELECT date, value FROM series WHERE key='fred:gdpnow' ORDER BY date DESC LIMIT 1").fetchone()
    if g and g[1] is not None:
        n += store.put(c, 'now:gdpnow', [(date.today().isoformat(), g[1])], name='GDPNow (그날 값)', grp='경기', unit='% (전기비 연율)', source='애틀랜타 연은 GDPNow (FRED)', freq='매일', use='비중', diff=1, dec=2,
                       note=f'{g[0][:7]} 시작 분기의 추정. fred:gdpnow 는 분기마다 마지막 값만 남으므로 그날 값을 따로 쌓는다')
    if not n:
        raise ValueError('나우캐스트를 하나도 받지 못했다')
    return n


def due(c, hours=3):
    """클라우드는 30분마다 돈다 → 3시간에 한 번이면 충분(곡선·입찰은 하루 한 번, 선물은 장중에 바뀐다)"""
    if os.environ.get('MACRO_FORCE') or not config.STANDALONE or '--full' in sys.argv:
        return True
    row = c.execute("SELECT v FROM kv WHERE k='rates_at'").fetchone()
    return not row or datetime.now() - datetime.strptime(row[0], '%Y-%m-%d %H:%M') >= timedelta(hours=hours)


def main():
    full = '--full' in sys.argv
    c = store.connect()
    c.executescript(SCHEMA)
    c.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)')
    if not due(c):
        print('rates: 건너뜀 — 3시간에 한 번')
        return 0
    msg, ok = [], True
    for name, fn in (('curve', curve), ('path', path), ('auction', auctions), ('calendar', calendar), ('nowcast', nowcast)):
        try:
            n = fn(c, full)
            c.commit()
            if n is None:
                msg.append(f'{name} 건너뜀(열쇠 없음)')
                continue
            store.log(c, f'rates.{name}', True, f'{n}행')
            msg.append(f'{name} {n}')
        except Exception as e:
            ok = False
            c.rollback()
            store.log(c, f'rates.{name}', False, f'{type(e).__name__}: {str(e)[:160]}')
            msg.append(f'{name} 실패({type(e).__name__}: {str(e)[:60]})')
    c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)', ('rates_at', datetime.now().strftime('%Y-%m-%d %H:%M')))      # 실패해도 차례를 쓴 것으로 친다(막힌 곳을 30분마다 두드리지 않게). 3시간 뒤에 다시 받는다
    c.commit()
    print('rates:', ' · '.join(msg))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
