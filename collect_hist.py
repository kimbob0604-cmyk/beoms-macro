"""시뮬레이션 탭(build_sim.py)이 쓰는 옛 자료 → macro.db 의 hist 표.  python3 collect_hist.py [--full] [--csv]

다른 탭이 읽는 series 표는 건드리지 않는다(값과 계열 목록이 그대로다).
FRED 에서 여섯 계열을 받는다. 열쇠가 있으면 API(collect_fred.py 와 같은 주소), 없거나 실패하면 열쇠 없이 받는 공개 CSV (--csv 면 공개 CSV 만).
  NFCI, DFII10, WALCL, WTREGEN, RRPONTSYD : collect_fred.py 가 2015년부터만 쌓는다 → 그 앞(2002년~)을 이어 2005년부터 유동성 점수를 낸다
  BAA10Y (Baa 회사채 − 국채 10년)        : 2005년부터 끊기지 않는 신용 스프레드. 비슷한 날을 찾는 상태 변수라 새 값이 계속 필요하다
처음(또는 --full)은 2002년부터, 그 뒤는 최근 120일만 다시 받는다. 30분마다 불려도 12시간 안에 받았으면 건너뛴다(하루 한 번 나오는 값이다).
"""
import io
import re
import sys
from datetime import date, datetime, timedelta

import pandas as pd
import requests

import config
import store

CSV = 'https://fred.stlouisfed.org/graph/fredgraph.csv'
IDS = ('NFCI', 'DFII10', 'WALCL', 'WTREGEN', 'RRPONTSYD', 'BAA10Y')
SCHEMA = 'CREATE TABLE IF NOT EXISTS hist (key TEXT NOT NULL, date TEXT NOT NULL, value REAL, PRIMARY KEY (key, date)) WITHOUT ROWID'
START, EVERY_HOURS, BACK_DAYS = '2002-01-01', 12, 120
DAY = re.compile(r'\d{4}-\d\d-\d\d')


def parse_csv(text):
    """fredgraph.csv 한 계열 → [(날짜, 값)]. 빈 값('.')은 뺀다. CSV 가 아니면(막힘 안내 쪽 등) ValueError"""
    d = pd.read_csv(io.StringIO(text))
    if d.shape[1] < 2 or not len(d) or not DAY.fullmatch(str(d.iloc[0, 0])):
        raise ValueError('CSV 가 아니다')
    v = pd.to_numeric(d.iloc[:, 1], errors='coerce')
    return [(str(t), float(x)) for t, x in zip(d.iloc[:, 0], v) if x == x and DAY.fullmatch(str(t))]


def from_csv(sid, start):
    r = requests.get(CSV, params={'id': sid, 'cosd': start}, timeout=40)      # 브라우저인 척하는 User-Agent 는 응답하지 않는다(2026-12-29 확인)
    r.raise_for_status()
    return parse_csv(r.text)


def connect():
    c = store.connect()
    c.execute(SCHEMA)
    return c


def load(c):
    """{계열 id: 날짜순 Series}. build_sim.py 가 읽는다"""
    c.execute(SCHEMA)
    df = pd.read_sql('SELECT key, date, value FROM hist', c)
    return {k: g.set_index('date').value.sort_index() for k, g in df.groupby('key')}


def main():
    import alert                      # kv(작은 상태 저장)만 쓴다
    import collect_fred
    c = connect()
    have = {k: n for k, n in c.execute('SELECT key, count(*) FROM hist GROUP BY key')}
    full = '--full' in sys.argv
    last = (alert.kv(c, 'hist') or {}).get('at')
    if not full and last and all(have.get(s, 0) > 100 for s in IDS) and datetime.now() - datetime.fromisoformat(last) < timedelta(hours=EVERY_HOURS):
        print(f'hist: {last} 에 받았다 — 건너뜀')
        return 0
    key = '' if '--csv' in sys.argv else config.key('FRED_KEY')
    n, miss, via = 0, [], set()
    for sid in IDS:
        start = START if full or have.get(sid, 0) < 100 else (date.today() - timedelta(days=BACK_DAYS)).isoformat()
        rows, why = None, []
        for name, get in ([('API', lambda: collect_fred.fetch(key, sid, start))] if key else []) + [('공개 CSV', lambda: from_csv(sid, start))]:
            try:
                rows = get()
                via.add(name)
                break
            except Exception as e:
                why.append(f'{name} {type(e).__name__}')
        if rows is None:
            miss.append(f'{sid}({", ".join(why)})')
        if rows:
            c.executemany('INSERT OR REPLACE INTO hist VALUES (?,?,?)', [(sid, d, v) for d, v in rows])
            n += len(rows)
    if not miss:
        alert.kv(c, 'hist', {'at': datetime.now().isoformat(timespec='seconds')})
    c.commit()
    store.log(c, 'hist', not miss, f'{n}행 ({", ".join(sorted(via)) or "받은 것 없음"})' + (f', 못 받음: {", ".join(miss)}' if miss else ''))
    print(f'hist: {n}행', '못 받음:', miss or '없음')
    return 1 if miss else 0


if __name__ == '__main__':
    sys.exit(main())
