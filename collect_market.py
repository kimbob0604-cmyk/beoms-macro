"""시세 계열(지수·변동성·금리·환율·원자재·ETF·해외 종목) → macro.db.  python3 collect_market.py [--full]
과거가 300일 미만인 계열(처음 받는 것)과 --full 은 2005년부터, 나머지는 최근 3개월만 다시 받아 덮어쓴다.

야후 값은 배당·분할을 반영한 수정주가다. 배당이 나오면 그 앞의 모든 날 값이 조금씩 바뀌는데, 3개월 창만 덮어쓰면 창 밖의 옛 값은 그대로라
경계에서 수익률이 끊긴다(HYG 2026-09-18→21 이 −0.36% 로 저장, 실제 +0.19%). 그래서 새로 받은 값이 저장된 값과 어긋난 계열은 2005년부터 다시 받는다.
이 규칙이 생기기 전에 쌓인 이음새는 처음 한 번 전 계열을 다시 받아 없앤다(kv 의 market_full 에 끝낸 계열을 적는다)."""
import json
import sys
import time
import warnings

import store
from assets import A, UNIT

warnings.filterwarnings('ignore')
START = '2005-01-01'
SEAM = 1e-5          # 겹치는 날의 저장값과 새 값이 이 비율보다 다르면 수정 계수가 바뀐 것
EDGE = 3             # 마지막 며칠은 장중 값이 섞여 달라질 수 있으니 비교에서 뺀다
REDO_CAP = 40        # 한 번에 다시 받는 계열 수 상한(야후가 값을 흔들 때 매번 전부 다시 받지 않게)
FULL_KEY = 'market_full'


def drifted(c, key, rows):
    """새로 받은 3개월 값이 저장된 값과 어긋나는가(수정 계수가 바뀜). rows: [(날짜, 값)] 날짜순"""
    if len(rows) <= EDGE:
        return False
    old = dict(c.execute('SELECT date, value FROM series WHERE key=? AND date>=? AND date<=?', (key, rows[0][0], rows[-EDGE - 1][0])))
    return any(d in old and abs(v - old[d]) > SEAM * max(abs(old[d]), 1e-9) for d, v in rows[:-EDGE])


def repaired(c, add=None):
    """처음 한 번의 전 구간 다시 받기를 끝낸 계열. add 를 주면 더해 적는다"""
    c.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)')
    row = c.execute('SELECT v FROM kv WHERE k=?', (FULL_KEY,)).fetchone()
    done = set(json.loads(row[0])) if row else set()
    if add:
        done |= set(add)
        c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)', (FULL_KEY, json.dumps(sorted(done))))
    return done


def fetch(yf, tickers, full):
    """{티커: 종가 Series}. 한 번에 받다가 빠진 종목은 잠깐 쉬고 하나씩 다시 받는다 (야후가 가끔 일부만 돌려준다)"""
    if not tickers:
        return {}, 0
    kw = {'start': START} if full else {'period': '3mo'}
    out = {}
    try:
        d = yf.download(tickers, interval='1d', progress=False, auto_adjust=True, threads=True, **kw)['Close']
        if hasattr(d, 'columns'):
            out = {t: d[t].dropna() for t in tickers if t in d and len(d[t].dropna())}
        elif len(d.dropna()):
            out = {tickers[0]: d.dropna()}
    except Exception:
        pass
    lost = [t for t in tickers if t not in out]
    for rnd in range(2 if lost else 0):                      # 두 번까지: 두 번째는 20초 쉬고 남은 것만
        left = [t for t in lost if t not in out]
        if not left:
            break
        time.sleep(20 if rnd else 5)
        for t in left:
            try:
                x = yf.download(t, interval='1d', progress=False, auto_adjust=True, threads=False, **kw)['Close'].squeeze().dropna()
                if len(x):
                    out[t] = x
            except Exception:
                pass
            time.sleep(1)
    return out, len(lost)


def main():
    import yfinance as yf
    c = store.connect()
    have = dict(c.execute("SELECT key, count(*) FROM series WHERE key LIKE 'px:%' GROUP BY key"))
    fixed = repaired(c)
    new = [a[1] for a in A if '--full' in sys.argv or have.get(f'px:{a[0]}', 0) < 300 or a[0] not in fixed]
    old = [a[1] for a in A if a[1] not in new]
    by_tk = {a[1]: a for a in A}
    rows_of = lambda s: [(str(i.date()), float(v)) for i, v in s.items()]
    got, lost = fetch(yf, new, True)
    full = set(got)                                     # 2005년부터 받은 것
    g, l = fetch(yf, old, False)
    lost += l
    redo = [tk for tk, s in g.items() if drifted(c, f'px:{by_tk[tk][0]}', rows_of(s))][:REDO_CAP]
    if redo:
        g2, l2 = fetch(yf, redo, True)
        lost += l2
        g.update(g2)                                    # 다시 못 받은 것은 3개월 값이라도 넣는다(다음 실행이 또 어긋남을 보고 다시 받는다)
        full |= set(g2)
    got.update(g)
    n, miss = 0, []
    for key, tk, name, grp, use, diff, dec in A:
        s = got.get(tk, [])
        if len(s) == 0:
            miss.append(name)
            continue
        n += store.put(c, f'px:{key}', rows_of(s), name=name, grp=grp, unit=UNIT.get(grp, ''), source='Yahoo Finance', freq='매일', use=use, diff=diff, dec=dec)
    repaired(c, [by_tk[tk][0] for tk in full])
    c.commit()
    store.log(c, 'market', len(miss) < 5, f'{n}행 (2005년부터 {len(full)}개' + (f', 그중 수정주가 바뀜 {len(redo)}개' if redo else '') + ')' + (f', 못 받음: {", ".join(miss)}' if miss else ''))
    print(f'market: {n}행 · 2005년부터 {len(full)}개(수정주가 바뀜 {len(redo)}개) · 처음에 빠진 것 {lost}개 · 못 받음:', miss or '없음')
    return 0 if len(miss) < 5 else 1


if __name__ == '__main__':
    sys.exit(main())
