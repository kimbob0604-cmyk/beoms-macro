"""macro.db: 지표 값(series)과 지표 설명·신선도(meta), 그리고 관측 원장(obs).

series 는 날짜마다 값 하나를 덮어쓴다(지금 기준 최신 값). 그것만으로는 "그날 실제로 알던 값"이 남지 않아서,
put() 이 새 날짜가 들어오거나 값이 바뀔 때마다 obs 에 한 줄을 더한다(같은 날 여러 번 바뀌면 그날 마지막 값). 읽는 쪽은 ledger.py.
"""
import sqlite3
from datetime import date, datetime, timedelta

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS series (key TEXT NOT NULL, date TEXT NOT NULL, value REAL, PRIMARY KEY (key, date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY, name TEXT, grp TEXT, unit TEXT, source TEXT, freq TEXT,
    use TEXT,            -- 용도: 흐름·타이밍·비중·섹터 (쉼표로 여러 개)
    diff INTEGER,        -- 1 이면 변화를 %가 아니라 차이(포인트)로 보여 준다 (금리·변동성 등)
    dec INTEGER, note TEXT, asof TEXT, fetched_at TEXT);
CREATE TABLE IF NOT EXISTS runlog (at TEXT, job TEXT, ok INTEGER, msg TEXT);
CREATE TABLE IF NOT EXISTS obs (
    key TEXT NOT NULL, date TEXT NOT NULL,
    day TEXT NOT NULL,   -- 이 값을 본 날. '' 는 원장이 생기기 전부터 있던 값(고쳐지기 직전의 값을 남긴 것)
    value REAL, seen TEXT,
    PRIMARY KEY (key, date, day)) WITHOUT ROWID;
"""
OBS_DAYS = {'매일': 10}      # 원장에 남기는 범위: 그 계열의 최근 며칠 치 날짜까지만 본다(전 구간을 다시 쓰는 계열이 원장을 불리지 않게)
OBS_DAYS_ELSE = 400          # 주간·월간·분기 자료는 몇 달 뒤에 고쳐지므로 넓게
OBS_TOL = 1e-9
FIELDS = ['name', 'grp', 'unit', 'source', 'freq', 'use', 'diff', 'dec', 'note']


def connect():
    config.DB.parent.mkdir(exist_ok=True)
    c = sqlite3.connect(config.DB, timeout=60)
    c.executescript(SCHEMA)
    return c


def put(c, key, rows, **meta):
    """rows: [(date 'YYYY-MM-DD', value)] — 같은 날짜는 덮어쓴다. meta: name, grp, unit, source, freq, use, diff, dec, note"""
    rows = [(key, d, float(v)) for d, v in rows if v is not None and v == v]
    old = c.execute('SELECT name,grp,unit,source,freq,use,diff,dec,note,fetched_at FROM meta WHERE key=?', (key,)).fetchone() or (None,) * 10
    vals = [meta.get(k, o) for k, o in zip(FIELDS, old)]
    if rows:
        observe(c, key, rows, vals[FIELDS.index('freq')])
        c.executemany('INSERT OR REPLACE INTO series VALUES (?,?,?)', rows)
    asof = c.execute('SELECT max(date) FROM series WHERE key=?', (key,)).fetchone()[0]
    fetched = datetime.now().strftime('%Y-%m-%d %H:%M') if rows else old[9]
    c.execute('INSERT OR REPLACE INTO meta VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', (key, *vals, asof, fetched))
    return len(rows)


def observe(c, key, rows, freq=None, now=None):
    """series 에 쓰기 직전에 부른다. 새 날짜와 바뀐 값을 obs 에 남긴다. 남긴 줄 수"""
    now = now or datetime.now()
    since = (now.date() - timedelta(days=OBS_DAYS.get(freq or '매일', OBS_DAYS_ELSE))).isoformat()
    new = [(d, v) for _, d, v in rows if d >= since]
    if not new:
        return 0
    have = dict(c.execute('SELECT date, value FROM series WHERE key=? AND date>=?', (key, since)))
    day, seen, out = now.strftime('%Y-%m-%d'), now.strftime('%Y-%m-%d %H:%M'), []
    for d, v in new:
        if d in have and abs(v - have[d]) <= OBS_TOL * max(1.0, abs(have[d])):
            continue
        if d in have and not c.execute('SELECT 1 FROM obs WHERE key=? AND date=? LIMIT 1', (key, d)).fetchone():
            out.append((key, d, '', have[d], None))          # 원장 전부터 있던 값이 처음 고쳐진다: 고쳐지기 전 값을 남긴다
        out.append((key, d, day, v, seen))
    if out:
        c.executemany('INSERT OR REPLACE INTO obs VALUES (?,?,?,?,?)', out)
    return len(out)


def get(c, key, start='1900-01-01'):
    return c.execute('SELECT date, value FROM series WHERE key=? AND date>=? ORDER BY date', (key, start)).fetchall()


SECRETS = ('ECOS_KEY', 'FRED_KEY', 'KIS_APP_KEY', 'KIS_APP_SECRET', 'KRX_API_KEY', 'MACRO_DB_PASS', 'MACRO_PASS', 'MACRO_TG_TOKEN', 'STOCK_TG_TOKEN', 'TELEGRAM_BOT_TOKEN')
_secrets = None


def secrets():
    global _secrets
    if _secrets is None:
        _secrets = [v for v in (config.key(k) for k in SECRETS) if len(v) >= 6]
    return _secrets


def mask(text):
    """기록에 열쇠가 남지 않게 가린다. 주소에 열쇠가 들어가는 곳(ECOS)의 예외 문장이 그대로 runlog 에 적히던 것"""
    text = str(text)
    for v in secrets():
        text = text.replace(v, '***')
    return text


def scrub(c):
    """이미 적힌 기록에서 열쇠를 가린다. 고친 행 수"""
    n = 0
    for v in secrets():
        n += c.execute("UPDATE runlog SET msg=replace(msg, ?, '***') WHERE instr(msg, ?)", (v, v)).rowcount
    if n:
        c.commit()
    return n


def log(c, job, ok, msg=''):
    c.execute('INSERT INTO runlog VALUES (?,?,?,?)', (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), job, int(ok), mask(msg)[:300]))
    c.commit()
