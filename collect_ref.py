"""참고 차트 재료 → macro.db. 하루 두 번(07·19시 KST)만 받는다(slot.py). 2026-11-30 사용자 요청:
나쁜양파 채널(@Badonions)에 자주 올라오는 차트 중 원자료로 다시 만들 수 있고, 범스매크로에 이미 있는 차트와 뜻이 겹치지 않으며, 시황 판단에 쓸 만한 것.

  python3 collect_ref.py [--force]

① 메모리 현물가 (DRAMeXchange 첫 화면 공개 표): DDR5·DDR4 칩, 서버용 RDIMM 모듈, NAND 웨이퍼, DXI 지수. 표마다 '마지막 갱신' 날짜로 저장.
   과거 이력은 유료라 2026-11-30부터 쌓는다. 그날 표에 나온 등락률(전 세션 대비)도 함께 저장해 첫날부터 변화가 보인다.
② OpenRouter 주간 토큰 사용량 (rankings 화면에 실린 상위 20개 모델의 주간 합계)과 회사별 비중. 이력은 2026-11-30부터.
③ 대만 증권거래소(TWSE) 투자자별 매매: 외국인·투신(국내 펀드) 순매수. 일별은 최근 1년을 한 번에 최대 20일씩 채우고,
   월별은 2016년부터 한 번에 최대 20개월씩 채운다(처음 며칠 동안 이력이 채워지고 그 뒤로는 차례마다 2번만 부른다). 거절되면 그 차례는 멈춘다.
④ 대만달러 환율(TWD=X) — 한국·대만 낙폭을 달러 기준으로 보기 위해.
⑤ KOSPI 대형 반도체 5종목(삼성전자·삼성전자우·SK하이닉스·SK스퀘어·삼성전기) 뺀 시총가중 지수 — kr_px(시총) 로 계산만 한다(밖에 부르지 않음).
"""
import io
import json
import re
import sys
import time
import warnings
from datetime import date, datetime, timedelta

import requests

import slot
import store

warnings.filterwarnings('ignore')
UA = {'User-Agent': 'Mozilla/5.0 (beoms-macro)'}
MON = {m: i for i, m in enumerate(['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'], 1)}
# (키, 이름, 표, 줄 이름 앞부분, 단위)
MEM = [('ddr5_16g', 'DDR5 16Gb 칩', 'DRAM', 'DDR5 16Gb (2Gx8) 4800/5600', '$'),
       ('ddr4_16g', 'DDR4 16Gb 칩', 'DRAM', 'DDR4 16Gb (2Gx8) 3200', '$'),
       ('ddr4_8g', 'DDR4 8Gb 칩', 'DRAM', 'DDR4 8Gb (1Gx8) 3200', '$'),
       ('rdimm32', 'DDR5 RDIMM 32GB (서버 모듈)', 'Module', 'DDR5 RDIMM 32GB', '$'),
       ('udimm16', 'DDR5 UDIMM 16GB (PC 모듈)', 'Module', 'DDR5 UDIMM 16GB', '$'),
       ('w512', 'NAND 웨이퍼 512Gb TLC', 'Wafer', '512Gb TLC', '$'),
       ('w256', 'NAND 웨이퍼 256Gb TLC', 'Wafer', '256Gb TLC', '$'),
       ('mlc64', 'NAND MLC 64Gb', 'Flash', 'MLC 64Gb', '$')]
DAY_CAP, MONTH_CAP, PAUSE = 20, 20, 1.5      # TWSE 는 짧은 시간에 많이 부르면 막는다 — 차례마다 최대 41번, 1.5초 간격
START = '2023-09-12'                          # kr_px 가 KOSPI 시총 대부분을 덮기 시작한 날
SEMI5 = ['005930', '005935', '000660', '402340', '009150']   # 삼성전자·삼성전자우·SK하이닉스·SK스퀘어·삼성전기
LABS = {'anthropic': '앤트로픽', 'google': '구글', 'openai': '오픈AI', 'x-ai': 'xAI'}
CN = {'deepseek', 'moonshotai', 'z-ai', 'minimax', 'qwen', 'tencent', 'baidu', 'bytedance', 'stepfun', 'xiaomi'}


def memory(c):
    import html as H
    t = requests.get('https://www.dramexchange.com/', headers=UA, timeout=60).text
    t = re.sub(r'<script.*?</script>|<style.*?</style>', '', t, flags=re.S)
    t = H.unescape(re.sub(r'<[^>]+>', ' | ', t))
    t = re.sub(r'(\s*\|\s*)+', ' | ', t)
    heads = [(m.start(), m.group(1).strip().split()[0], date(int(m.group(4)), MON[m.group(2)], int(m.group(3))).isoformat())
             for m in re.finditer(r'([A-Za-z ]+Spot Price) \| (?:--> \| )?Last Update: ?([A-Z][a-z]{2})\.(\d+) (\d{4})', t)]
    n = 0
    for k, name, sec, pre, unit in MEM:
        h = [x for x in heads if x[1] == sec]
        if not h:
            continue
        i0 = h[0][0]
        i1 = min([x[0] for x in heads if x[0] > i0] + [len(t)])
        m = re.search(r'\| ' + re.escape(pre) + r'[^|]*\| ([\d.,]+) \| ([\d.,]+) \| ([\d.,]+) \| ([\d.,]+) \| ([\d.,]+) \| (-?[\d.]+) ?%', t[i0:i1])
        if not m:
            continue
        d = h[0][2]
        # 칩(DRAM) 값은 매일, 모듈·웨이퍼·플래시는 원본이 몇 주씩 안 바뀔 때가 있다(2026-11-23 뒤로 12-02 까지 그대로) — 주간으로 보고 늦음 판정
        meta = dict(grp='메모리 현물가', source='DRAMeXchange (TrendForce)', freq='매일' if sec == 'DRAM' else '주간', use='섹터')
        n += store.put(c, f'mem:{k}', [(d, float(m.group(5).replace(',', '')))], name=f'{name} 현물가', unit=unit, diff=0, dec=3, note='세션 평균가', **meta)
        n += store.put(c, f'mem:{k}:chg', [(d, float(m.group(6)))], name=f'{name} 현물가 등락(전 세션 대비)', unit='%', diff=1, dec=2, **meta)
    m = re.search(r'DXI \| ([A-Z][a-z]{2})\.(\d+), [\d:]+ \(GMT\+8\) \| ([\d.,]+) \| (-?[\d.,]+) \((-?[\d.]+) ?%\)', t)
    if m:
        today = date.today()
        d = date(today.year, MON[m.group(1)], int(m.group(2)))
        d = d if d <= today + timedelta(days=1) else d.replace(year=today.year - 1)
        n += store.put(c, 'mem:dxi', [(d.isoformat(), float(m.group(3).replace(',', '')))], name='DXI 메모리 가격 지수', grp='메모리 현물가', unit='', source='DRAMeXchange (TrendForce)',
                       freq='매일', use='섹터', diff=0, dec=0, note='DRAMeXchange 가 주요 메모리 현물가로 만든 지수')
    return n


def openrouter(c):
    t = requests.get('https://openrouter.ai/rankings', headers=UA, timeout=60).text
    s = ''.join(json.loads('"' + x + '"') for x in re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', t, re.S))
    i = s.find('"queryKey":["rankings","models",{"view":"week"}]')
    blk = s[s.rfind('"dehydratedAt"', 0, i):i] if i > 0 else ''
    rows = re.findall(r'\{"date":"(\d{4}-\d\d-\d\d)[^"]*","model_permaslug":"([^"/]+)/[^"]*".*?"total_completion_tokens":(\d+),"total_prompt_tokens":(\d+)', blk)
    if not rows:
        return 0
    d = max(r[0] for r in rows)
    tot, by = 0.0, {}
    for dt, lab, cmp_, pr in rows:
        if dt != d:
            continue
        v = (int(cmp_) + int(pr)) / 1e12
        tot += v
        g = lab if lab in LABS else 'cn' if lab in CN else 'etc'
        by[g] = by.get(g, 0) + v
    meta = dict(grp='AI 사용량', source='OpenRouter rankings', freq='주간', use='섹터')
    n = store.put(c, 'ai:or_tokens', [(d, tot)], name='OpenRouter 주간 토큰 (상위 20개 모델 합계)', unit='조 토큰', diff=0, dec=1, **meta)
    for g, name in [*LABS.items(), ('cn', '중국 모델'), ('etc', '그 밖')]:
        n += store.put(c, f'ai:or_share:{g}', [(d, by.get(g, 0) / tot * 100)], name=f'OpenRouter 토큰 비중 — {name}', unit='%', diff=1, dec=1, **meta)
    return n


def _twse(kind, d):
    p = {'type': kind, 'response': 'json', ('dayDate' if kind == 'day' else 'monthDate'): d.strftime('%Y%m%d')}
    r = requests.get('https://www.twse.com.tw/rwd/en/fund/BFI82U', params=p, headers=UA, timeout=30)
    if not r.text.lstrip().startswith('{'):          # 많이 부르면 TWSE 가 HTML(거절)로 답한다 → 이번 차례는 여기서 멈춘다
        raise RuntimeError('TWSE 거절(호출 제한)')
    j = r.json()
    if j.get('stat') != 'OK':
        return None
    num = lambda x: float(str(x).replace(',', '')) / 1e8          # NT$ 억
    row = {r[0]: num(r[3]) for r in j.get('data', [])}
    fg = next((v for k, v in row.items() if k.startswith('Foreign Investors')), None)
    it = row.get('Securities Investment Trust Companies')
    return fg, it


def twse(c):
    c.execute('CREATE TABLE IF NOT EXISTS ref_done (src TEXT, date TEXT, PRIMARY KEY (src, date))')
    c.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)')
    if not c.execute("SELECT 1 FROM kv WHERE k='twse_recheck'").fetchone():      # 처음 한 번: 최근 20일은 고쳐진 값으로 다시 받는다
        c.execute("DELETE FROM ref_done WHERE src='day' AND date>=?", ((date.today() - timedelta(days=20)).isoformat(),))
        c.execute("INSERT INTO kv VALUES ('twse_recheck', '1')")
    done = {(s, d) for s, d in c.execute('SELECT src, date FROM ref_done')}
    meta = dict(grp='대만 수급', source='대만증권거래소(TWSE)', use='흐름', diff=0, dec=0, unit='억 대만달러')
    n, calls, stop = 0, 0, None
    today = date.today()
    # 일별: 최근 1년 중 안 받은 평일(오늘 것은 장 마감 뒤인 15시 뒤에만), 최근 날짜부터 한 번에 최대 25일
    days = [today - timedelta(days=i) for i in range(0 if datetime.now().hour >= 15 else 1, 370)]
    for d in [d for d in days if d.weekday() < 5 and ('day', d.isoformat()) not in done][:DAY_CAP]:
        try:
            r = _twse('day', d)
        except Exception as e:
            print(f'  twse: 일별 멈춤 — {e}')
            stop = e
            break
        calls += 1
        if r and r[0] is not None:
            n += store.put(c, 'tw:frgn', [(d.isoformat(), r[0])], name='대만 외국인 순매수 (일별)', freq='매일', **meta)
            if r[1] is not None:
                n += store.put(c, 'tw:trust', [(d.isoformat(), r[1])], name='대만 투신(국내 펀드) 순매수 (일별)', freq='매일', **meta)
        # 휴장일(stat≠OK)도 기록 — 다시 부르지 않게. 최근 3일 안의 빈 답은 다음에 다시.
        # 그날 저녁에 받은 값은 거래소가 뒤에 고친다(12-28 외국인 14.66억 → 17.06억). 당일분은 끝냈다고 적지 않아 다음 날 한 번 더 받는다
        if (r is not None and d < today) or d < today - timedelta(days=3):
            c.execute('INSERT OR IGNORE INTO ref_done VALUES (?, ?)', ('day', d.isoformat()))
        time.sleep(PAUSE)
    # 월별: 2016-01 부터 지난달까지 안 받은 달, 오래된 것부터 한 번에 최대 MONTH_CAP 개월 + 이번 달은 매번
    months, m = [], date(2016, 1, 1)
    while m < today.replace(day=1):
        months.append(m)
        m = (m + timedelta(days=32)).replace(day=1)
    todo = [m for m in months if ('month', m.isoformat()) not in done][:MONTH_CAP] + [today.replace(day=1)]
    for m in todo:
        try:
            r = _twse('month', m)
        except Exception as e:
            print(f'  twse: 월별 멈춤 — {e}')
            stop = e
            break
        calls += 1
        if r and r[0] is not None:
            n += store.put(c, 'tw:frgn_m', [(m.isoformat(), r[0])], name='대만 외국인 순매수 (월별)', freq='월간', **meta)
        if m < today.replace(day=1):
            c.execute('INSERT OR IGNORE INTO ref_done VALUES (?, ?)', ('month', m.isoformat()))
        time.sleep(PAUSE)
    c.commit()
    print(f'  twse: 부른 횟수 {calls}')
    if stop and not n:       # 하나도 못 받고 멈췄을 때만 실패. 새 값이 없는 날(월초, 휴장)의 0행은 정상이다
        raise stop
    return n


def twd(c):
    import yfinance as yf
    have = c.execute("SELECT count(*) FROM series WHERE key='px:usdtwd'").fetchone()[0]
    kw = {'start': '2012-01-01'} if have < 300 else {'period': '1mo'}
    s = yf.download('TWD=X', interval='1d', progress=False, auto_adjust=True, **kw)['Close'].squeeze().dropna()
    return store.put(c, 'px:usdtwd', [(str(i.date()), float(v)) for i, v in s.items()], name='대만달러/달러', grp='환율', unit='', source='Yahoo Finance', freq='매일', use='흐름', diff=0, dec=2)


def ex_semi(c):
    """KOSPI 시총가중 지수를 kr_px 로 다시 계산하고, 대형 반도체 5종목을 뺀 지수와 그 5종목 비중을 만든다.
    날마다 전날 시총을 가중치로 쓴 수익률을 이어 붙여(상장·폐지에 흔들리지 않게) 2023-09-12 = 100.
    kr_px 는 2023-09-11 까지 KOSPI 대형주 40여 개만 있고, 2023-09-12 부터 약 250개(시총의 대부분), 2025-07 부터 전 종목이라 2023-09-12 부터 쓴다."""
    import pandas as pd
    q = """SELECT p.date, p.code, p.close, p.mcap FROM kr_px p JOIN kr_name n ON n.code = p.code
           WHERE n.market = 'KOSPI' AND p.date >= '2023-09-01' AND p.close > 0 AND p.mcap > 0"""
    df = pd.read_sql(q, c)
    px = df.pivot(index='date', columns='code', values='close').sort_index()
    mc = df.pivot(index='date', columns='code', values='mcap').sort_index()
    ret = px / px.shift(1) - 1
    w = mc.shift(1)
    ok = ret.notna() & w.notna() & (ret.abs() < 0.35)
    semi = [x for x in SEMI5 if x in px.columns]
    rest = [x for x in px.columns if x not in semi]
    def idx(cols):
        num = (ret[cols].where(ok[cols]) * w[cols].where(ok[cols])).sum(axis=1)
        den = w[cols].where(ok[cols]).sum(axis=1)
        r = (num / den).fillna(0)
        r = r[r.index > START]
        return pd.concat([pd.Series([100.0], index=[START]), (1 + r).cumprod() * 100])
    a, x, s5 = idx(list(px.columns)), idx(rest), idx(semi)
    share = (mc[semi].sum(axis=1) / mc.sum(axis=1) * 100)
    share = share[share.index >= START]
    meta = dict(grp='한국 쏠림', source='KRX 시총으로 자체 계산', freq='매일', use='비중,섹터', diff=0, dec=2)
    n = store.put(c, 'kr:cw_all', [(d, v) for d, v in a.items()], name='KOSPI 시총가중 (다시 계산, 2023-09-12=100)', unit='', **meta)
    n += store.put(c, 'kr:cw_ex5', [(d, v) for d, v in x.items()], name='KOSPI − 반도체 5종목 (2023-09-12=100)', unit='', **meta)
    n += store.put(c, 'kr:cw_semi5', [(d, v) for d, v in s5.items()], name='반도체 5종목 (2023-09-12=100)', unit='', **meta)
    n += store.put(c, 'kr:semi5_share', [(d, v) for d, v in share.items()], name='반도체 5종목 시총 비중 (KOSPI 안)', unit='%', **{**meta, 'diff': 1, 'dec': 1})
    return n


QUIET = {'ref.twse'}      # 0행이어도 정상인 것(새 값이 없는 날이 있다). 막히면 twse() 가 예외를 낸다


def retry_twse(c):
    """마지막 TWSE 수집이 막혔으면 차례(07·19시)를 기다리지 않고 다시 받는다 — 한 번 막히면 실패 표시가 12시간 남던 것(2026-12-29)"""
    last = c.execute("SELECT ok FROM runlog WHERE job='ref.twse' ORDER BY at DESC, rowid DESC LIMIT 1").fetchone()
    if not last or last[0]:
        return
    try:
        n = twse(c)
        c.commit()
        store.log(c, 'ref.twse', True, f'{n}행 (막힌 뒤 다시 받음)')
        print(f'ref: 차례 밖 — 막혔던 TWSE 를 다시 받음 {n}행')
    except Exception as e:
        store.log(c, 'ref.twse', False, f'{type(e).__name__}: {e}')
        print(f'ref: TWSE 다시 받기 실패 {type(e).__name__}: {str(e)[:80]}')


def main():
    c = store.connect()
    if '--force' not in sys.argv and not slot.due(c, 'ref'):
        retry_twse(c)
        # ⑤ 반도체 5종목 뺀 지수는 밖에 부르지 않고 kr_px 로 계산만 한다 → 차례와 상관없이 kr_px 에 새 날짜가 들어오면 바로 다시 센다
        # (07시 차례는 KRX 전일 일봉(08시쯤)보다 먼저 돌아 하루가 늦게 나오던 것, 2026-12-01)
        px = c.execute('SELECT max(date) FROM kr_px').fetchone()[0]
        have = c.execute("SELECT max(date) FROM series WHERE key='kr:cw_ex5'").fetchone()[0]
        if px and (not have or px > have):
            try:
                n = ex_semi(c)
                c.commit()
                store.log(c, 'ref.exsemi', n > 0, f'{n}행 (kr_px {px} 들어와서)')
                print(f'ref: 차례 밖 — kr_px {px} 로 반도체 5종목 뺀 지수만 다시 셈 {n}행')
            except Exception as e:
                store.log(c, 'ref.exsemi', False, f'{type(e).__name__}: {e}')
                print(f'ref: 반도체 5종목 뺀 지수 실패 {type(e).__name__}: {str(e)[:80]}')
            return 0
        print(f'ref: 건너뜀 — 하루 두 번(07·19시), 이번 차례는 {slot.when(c, "ref")}에 받았다')
        return 0
    slot.mark(c, 'ref')
    out = []
    for name, fn in (('ref.memory', memory), ('ref.openrouter', openrouter), ('ref.twse', twse), ('ref.twd', twd), ('ref.exsemi', ex_semi)):
        try:
            n = fn(c)
            c.commit()
            store.log(c, name, n > 0 or name in QUIET, f'{n}행')
            out.append(f'{name} {n}')
        except Exception as e:
            store.log(c, name, False, f'{type(e).__name__}: {e}')
            out.append(f'{name} 실패({type(e).__name__}: {str(e)[:80]})')
    print('ref:', ' · '.join(out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
