"""오늘부터 쌓아야 생기는 자료 → macro.db.  계획: 대시보드 저장소 docs/macro-hf-plan.md 4.2 (P3 데이터 추가)

  python3 collect_snap.py          # 하루 한 번(미국 장 마감 뒤 차례). 같은 날 다시 돌리면 그날 것을 덮어쓴다

  옵션 체인 스냅샷   표 optsnap(day, sym, expiry, strike, cp, iv, oi, vol, mid)   SPY·QQQ, 만기 10개 안팎, 행사가는 현재가 ±25%(±10% 밖은 5 단위만)
                     변동성 면(만기 × 행사가)은 과거를 받을 곳이 없다. 매일 한 장씩 떠 두어야 나중에 면이 된다.
  ETF 발행주식수     etf:<기호>:shares(백만 주) · etf:<기호>:nav(달러)   자금 흐름 = 발행주식수 변화 × 기준가(build 가 계산)
출처  Yahoo Finance (옵션 체인, 종목 정보). 과거분은 없다.
"""
import sys
import time
from datetime import date, datetime, timedelta

import config
import store

SYMS = ('SPY', 'QQQ')
TARGET_DAYS = (2, 7, 14, 30, 45, 60, 90, 120, 180, 270, 365)      # 이 잔존일수에 가장 가까운 만기를 하나씩
WING = 0.25
TRIES = 3                     # 한 거래일에 해 보는 횟수
NEAR = 0.10                   # 이 안쪽은 행사가를 전부, 바깥은 5 단위만
ETFS = {'SPY': 'S&P500', 'QQQ': '나스닥100', 'IWM': '러셀2000', 'EEM': '신흥국', 'EWY': '한국', 'EFA': '선진국(미국 제외)', 'FXI': '중국 대형주', 'SMH': '반도체', 'XLK': '기술', 'XLF': '금융',
        'HYG': '하이일드', 'LQD': '우량 회사채', 'TLT': '미 국채 20년+', 'IEF': '미 국채 7~10년', 'BKLN': '레버리지론', 'GLD': '금', 'DBC': '원자재', 'RSP': 'S&P500 동일가중'}
SCHEMA = """
CREATE TABLE IF NOT EXISTS optsnap (day TEXT NOT NULL, sym TEXT NOT NULL, expiry TEXT NOT NULL, strike REAL NOT NULL, cp TEXT NOT NULL, iv REAL, oi REAL, vol REAL, mid REAL,
    PRIMARY KEY (day, sym, expiry, strike, cp)) WITHOUT ROWID;
"""


def pick(expiries, day, targets=TARGET_DAYS):
    """잔존일수 목표마다 가장 가까운 만기 하나. 이미 지난 만기는 뺀다"""
    left = [(e, (date.fromisoformat(e) - day).days) for e in expiries]
    left = [(e, n) for e, n in left if n >= 1]
    out = []
    for t in targets:
        if left:
            e = min(left, key=lambda x: abs(x[1] - t))[0]
            if e not in out:
                out.append(e)
    return out


def chain_rows(day, sym, expiry, calls, puts, spot, wing=WING):
    """체인 한 장 → optsnap 줄. 내가격은 버리고(콜은 현재가 위, 풋은 아래) 현재가 ±wing 안만"""
    rows = []
    for cp, df in (('C', calls), ('P', puts)):
        for r in df.itertuples():
            k = float(r.strike)
            if abs(k / spot - 1) > wing or (cp == 'C' and k < spot * 0.98) or (cp == 'P' and k > spot * 1.02):
                continue
            if abs(k / spot - 1) > NEAR and k % 5:                             # 먼 행사가는 5 단위만 (하루 3,600줄 → 2,000줄 안팎)
                continue
            iv = float(r.impliedVolatility) if r.impliedVolatility == r.impliedVolatility else None
            bid, ask = (float(x) if x == x else 0.0 for x in (r.bid, r.ask))
            if not iv or iv < 0.01 or iv > 5 or (bid <= 0 and ask <= 0):      # 호가가 없으면 내재변동성도 믿을 수 없다
                continue
            n = lambda v: None if v != v else float(v)
            rows.append((day, sym, expiry, k, cp, round(iv * 100, 2), n(r.openInterest), n(r.volume), round((bid + ask) / 2, 3)))
    return rows


def options(c, day):
    import yfinance as yf
    n, bad = 0, []
    for sym in SYMS:
        try:
            T = yf.Ticker(sym)
            spot = float(T.fast_info['last_price'])
            rows = []
            for e in pick(list(T.options), date.fromisoformat(day)):
                ch = T.option_chain(e)
                rows += chain_rows(day, sym, e, ch.calls, ch.puts, spot)
                time.sleep(0.3)
            if len(rows) < 50:
                raise ValueError(f'{len(rows)}줄뿐')
            c.execute('DELETE FROM optsnap WHERE day=? AND sym=?', (day, sym))
            c.executemany('INSERT OR REPLACE INTO optsnap VALUES (?,?,?,?,?,?,?,?,?)', rows)
            n += len(rows)
        except Exception as e:
            bad.append(f'{sym}({type(e).__name__}: {str(e)[:40]})')
    if not n:
        raise ValueError('옵션 체인을 하나도 받지 못했다: ' + ', '.join(bad))
    return n, ', '.join(bad)


def etfs(c, day):
    import yfinance as yf
    n, bad = 0, []
    for sym, kor in ETFS.items():
        try:
            i = yf.Ticker(sym).info
            sh, nav = i.get('sharesOutstanding'), i.get('navPrice')
            if not sh or sh <= 0:
                raise ValueError('발행주식수 없음')
            k = sym.lower()
            n += store.put(c, f'etf:{k}:shares', [(day, round(sh / 1e6, 3))], name=f'{kor} ETF({sym}) 발행주식수', grp='ETF 흐름', unit='백만 주', source='Yahoo Finance 종목 정보', freq='매일', use='흐름', diff=0, dec=1,
                           note='늘면 돈이 들어온 것(설정), 줄면 나간 것(환매). 2026-12-30 부터 쌓는다')
            if nav and nav > 0:
                n += store.put(c, f'etf:{k}:nav', [(day, round(float(nav), 3))], name=f'{kor} ETF({sym}) 기준가', grp='ETF 흐름', unit='달러', source='Yahoo Finance 종목 정보', freq='매일', use='흐름', diff=0, dec=2)
            time.sleep(0.2)
        except Exception:
            bad.append(sym)
    if not n:
        raise ValueError('ETF 정보를 하나도 받지 못했다')
    return n, ('실패 ' + ','.join(bad)) if bad else ''


def market_day(c):
    """스냅샷을 붙일 날 = 미국 시세의 마지막 거래일"""
    return (c.execute("SELECT max(date) FROM series WHERE key='px:spy'").fetchone() or [None])[0]


def due(c, day):
    """그 거래일 것을 이미 떴으면 쉰다(하루 한 장). 미국 장이 열려 있는 동안은 뜨지 않는다 = 마감 뒤 값만"""
    if '--force' in sys.argv:
        return True
    if (c.execute("SELECT v FROM kv WHERE k='snap_day'").fetchone() or [None])[0] == day:
        return False
    tries = (c.execute("SELECT v FROM kv WHERE k='snap_try'").fetchone() or [''])[0]
    if tries.startswith(f'{day}|') and int(tries.split('|')[1]) >= TRIES:          # 그날 것을 세 번 해 보고 안 되면 그만둔다(30분마다 두드리지 않게)
        return False
    h = (datetime.utcnow() - timedelta(hours=5)).hour          # 뉴욕 시각(겨울 기준, 한 시간 오차는 상관없다)
    return not (9 <= h < 17) or date.fromisoformat(day) < (datetime.utcnow() - timedelta(hours=5)).date()


def main():
    c = store.connect()
    c.executescript(SCHEMA)
    c.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)')
    day = market_day(c)
    if not day:
        print('snap: 기준일 없음')
        return 1
    if not due(c, day):
        print(f'snap: 건너뜀 — {day} 것은 이미 떴거나 장중이다')
        return 0
    tries = (c.execute("SELECT v FROM kv WHERE k='snap_try'").fetchone() or [''])[0]
    c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)', ('snap_try', f"{day}|{int(tries.split('|')[1]) + 1 if tries.startswith(f'{day}|') else 1}"))
    c.commit()
    msg, ok = [], True
    for name, fn in (('options', options), ('etf', etfs)):
        try:
            n, note = fn(c, day)
            c.commit()
            store.log(c, f'snap.{name}', True, f'{n}행' + (f' · {note}' if note else ''))
            msg.append(f'{name} {n}' + (f' ({note})' if note else ''))
        except Exception as e:
            ok = False
            c.rollback()
            store.log(c, f'snap.{name}', False, f'{type(e).__name__}: {str(e)[:160]}')
            msg.append(f'{name} 실패({type(e).__name__}: {str(e)[:60]})')
    if ok:
        c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)', ('snap_day', day))
    c.commit()
    print(f'snap: {day} · ' + ' · '.join(msg))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
