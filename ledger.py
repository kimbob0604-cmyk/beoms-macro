"""원장: 그때 알던 값, 그때 내린 판정, 그때 보낸 알림을 남기고 다시 꺼낸다. (계획 ~/Beom's Dashboard/docs/macro-hf-plan.md 4.1)

series 는 최신 값으로 덮어쓰고 화면 판정(국면, 신호)은 빌드마다 다시 계산한다. 그대로 두면 1년 뒤에 "12월 3일 아침에 무엇을 보고 있었나"를 알 수 없다.
세 장부를 macro.db 에 쌓는다. 셋 다 바뀔 때만 한 줄이 늘어난다.

  obs      관측 원장. store.put 이 쓴다(store.py). 계열의 새 날짜와 고쳐진 값
  verdict  판정 원장. 빌드가 끝난 뒤 화면 자료(today.json, timing.json)의 국면·신호판·투기 온도를 읽어, 앞 기록과 다를 때만 적는다
  sent     발송 원장. 텔레그램으로 보낸 글과 그때의 지수 수준(나중에 그 뒤 결과를 채점하는 근거)

  python3 ledger.py                       # 판정을 적고 화면용 ledger.json 을 쓴다 (run_daily.py 가 빌드 뒤에 부른다)
  python3 ledger.py state '2026-12-30 08:00'      # 그때 화면 판정
  python3 ledger.py asof px:hyg '2026-12-30 08:00' # 그때 알던 값(마지막 5개)

과거분은 없다. 원장은 시작한 날부터만 진짜 값이 쌓인다(kv 의 ledger_start). 그 앞 시각을 물으면 지금 값에 '원장 전'이라고 표시해 돌려준다.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta

import config
import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS verdict (at TEXT NOT NULL, metric TEXT NOT NULL, value REAL, text TEXT, ver TEXT, PRIMARY KEY (metric, at)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sent (at TEXT NOT NULL, kind TEXT, dest TEXT, body TEXT, basis TEXT, ver TEXT);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""
PAGE_DAYS, PAGE_SENT, PAGE_REV = 45, 120, 200       # 화면용 파일에 싣는 범위
BASIS = ('kr:kospi', 'kr:kosdaq', 'px:spx', 'px:ndx', 'px:vix', 'px:usdkrw', 'px:us10y')      # 알림을 보낼 때 같이 적어 두는 수준


def connect():
    c = store.connect()
    c.executescript(SCHEMA)
    if not c.execute("SELECT 1 FROM kv WHERE k='ledger_start'").fetchone():
        c.execute("INSERT INTO kv VALUES ('ledger_start', ?)", (json.dumps(datetime.now().strftime('%Y-%m-%d %H:%M')),))
        c.commit()
    return c


def started(c):
    row = c.execute("SELECT v FROM kv WHERE k='ledger_start'").fetchone()
    return json.loads(row[0]) if row else None


def version():
    """지금 코드가 어느 커밋인가(식이 바뀐 뒤의 판정을 가려 보려고)"""
    sha = os.environ.get('GITHUB_SHA')
    if not sha:
        try:
            sha = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=config.ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            sha = ''
    return sha[:7]


# ── 판정 ──
def _load(name):
    try:
        return json.loads((config.DATA / name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def verdicts(today=None, timing=None):
    """화면 자료에서 판정을 뽑는다. {지표: (숫자, 글)}"""
    T, M = today if today is not None else _load('today.json'), timing if timing is not None else _load('timing.json')
    out = {}
    R = T.get('regime') or {}
    if R.get('cell'):
        out['regime.cell'] = (None, R['cell'])
    for axis in ('risk', 'liq'):
        if R.get(axis) is not None:
            out[f'regime.{axis}'] = (float(R[axis]), None)
        for name, v in (R.get(f'{axis}_parts') or {}).items():
            out[f'regime.{axis}.{name}'] = (None if v is None else float(v), None)
    Q = R.get('macro') or {}                                   # 성장 × 물가 평면
    if Q.get('cell'):
        out['macro.cell'] = (None, Q['cell'])
    for axis in ('growth', 'infl'):
        if Q.get(axis) is not None:
            out[f'macro.{axis}'] = (float(Q[axis]), None)
    for side in ('bottom', 'hot'):
        B = (M.get('boards') or {}).get(side) or {}
        if 'count' in B:
            out[f'{side}.count'] = (float(B['count']), None)
            if B.get('known') is not None:
                out[f'{side}.known'] = (float(B['known']), None)
        for cnd in B.get('conds') or []:
            out[f'{side}.{cnd["name"]}'] = (None if cnd.get('na') else float(bool(cnd.get('on'))), '자료 없음' if cnd.get('na') else None)      # 켜짐, 꺼짐, 자료 없음만(값은 계열에 있다)
    A = M.get('alert') or {}
    if A.get('temp') is not None:
        out['alert.temp'] = (float(A['temp']), A.get('word'))
    return out


def record(c, found, at=None, ver=None):
    """앞 기록과 다른 것만 적는다. 적은 줄 수"""
    at, ver = at or datetime.now().strftime('%Y-%m-%d %H:%M'), version() if ver is None else ver
    last = {m: (v, t) for m, v, t in c.execute('SELECT metric, value, text FROM verdict v WHERE at=(SELECT max(at) FROM verdict WHERE metric=v.metric)')}
    rows = [(at, m, v, t, ver) for m, (v, t) in found.items() if last.get(m, ('없음',)) != (v, t)]
    c.executemany('INSERT OR REPLACE INTO verdict VALUES (?,?,?,?,?)', rows)
    c.commit()
    return len(rows)


def state(c, when):
    """그때 화면 판정 {지표: {value, text, at, ver}}. when: 'YYYY-MM-DD HH:MM'"""
    q = 'SELECT metric, value, text, at, ver FROM verdict v WHERE at=(SELECT max(at) FROM verdict WHERE metric=v.metric AND at<=?)'
    return {m: {'value': v, 'text': t, 'at': at, 'ver': ver} for m, v, t, at, ver in c.execute(q, (when,))}


# ── 관측 ──
def asof(c, key, when):
    """그때 알던 값 [(날짜, 값)]. 원장에 기록이 있는 날짜는 그때까지 본 마지막 값, 그때 아직 못 본 날짜는 뺀다. 기록이 없는 날짜는 원장 전부터 있던 값이다"""
    cur = dict(store.get(c, key))
    seen = {}
    for d, day, v, at in c.execute('SELECT date, day, value, seen FROM obs WHERE key=? ORDER BY date, day', (key,)):
        seen.setdefault(d, []).append((at or '', v))
    for d, hist in seen.items():
        known = [v for at, v in hist if at <= when]         # at 이 '' 인 줄은 원장 전부터 있던 값
        if known:
            cur[d] = known[-1]
        else:
            cur.pop(d, None)
    return sorted(cur.items())


def revisions(c, limit=PAGE_REV):
    """고쳐진 값: 그 날짜보다 이틀 넘게 지나 다시 봤더니 달라진 것. 최근 것부터.
    다음 날까지의 변화는 뺀다(미국 장은 한국 날짜로 다음 날 새벽에 끝나서, 장중 값이 종가로 바뀌는 것이 매일 잡힌다)"""
    q = """SELECT o.key, m.name, o.date, p.value, o.value, o.seen FROM obs o
           JOIN obs p ON p.key=o.key AND p.date=o.date AND p.day=(SELECT max(day) FROM obs WHERE key=o.key AND date=o.date AND day<o.day)
           LEFT JOIN meta m ON m.key=o.key
           WHERE o.day<>'' AND julianday(o.day) - julianday(o.date) >= 2 ORDER BY o.seen DESC LIMIT ?"""
    return [{'k': k, 'name': n or k, 'date': d, 'old': a, 'new': b, 'seen': s} for k, n, d, a, b, s in c.execute(q, (limit,))]


# ── 발송 ──
def basis(c):
    """보낼 때의 수준. 20일, 60일 뒤 결과를 여기에 견준다"""
    out = {}
    for k in BASIS:
        row = c.execute('SELECT date, value FROM series WHERE key=? ORDER BY date DESC LIMIT 1', (k,)).fetchone()
        if row:
            out[k] = {'date': row[0], 'value': row[1]}
    return out


def sent(c, kind, dest, body, at=None):
    """보낸 글을 남긴다. 알림을 막지 않게 실패해도 예외를 내지 않는다"""
    try:
        c.executescript(SCHEMA)
        c.execute('INSERT INTO sent VALUES (?,?,?,?,?,?)', (at or datetime.now().strftime('%Y-%m-%d %H:%M'), kind, dest, body, json.dumps(basis(c), ensure_ascii=False), version()))
        c.commit()
        return True
    except Exception as e:
        print(f'ledger: 발송 기록 실패 {type(e).__name__}: {str(e)[:120]}')
        return False


# ── 화면용 ──
def page(c, now=None):
    now = now or datetime.now()
    since = (now - timedelta(days=PAGE_DAYS)).strftime('%Y-%m-%d %H:%M')
    rows = [{'at': at, 'm': m, 'v': v, 't': t, 'ver': ver} for at, m, v, t, ver in c.execute('SELECT at, metric, value, text, ver FROM verdict WHERE at>? ORDER BY at, metric', (since,))]
    n = lambda t: c.execute(f'SELECT count(*) FROM {t}').fetchone()[0]
    return {'built': os.environ.get('MACRO_BUILT') or now.strftime('%Y-%m-%d %H:%M'), 'start': started(c), 'since': since,
            'base': {m: {'v': x['value'], 't': x['text'], 'at': x['at']} for m, x in state(c, since).items()},      # 창이 시작할 때의 판정
            'rows': rows,
            'sent': [{'at': at, 'kind': k, 'dest': d, 'body': b, 'basis': json.loads(bs or '{}'), 'ver': v}
                     for at, k, d, b, bs, v in c.execute('SELECT at, kind, dest, body, basis, ver FROM sent ORDER BY at DESC, rowid DESC LIMIT ?', (PAGE_SENT,))],
            'rev': revisions(c),
            'n': {'obs': n('obs'), 'verdict': n('verdict'), 'sent': n('sent')}}


def main():
    c = connect()
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'state':
        S = state(c, sys.argv[2])
        if not S:
            print(f'{sys.argv[2]} 에는 판정 기록이 없다 (원장 시작 {started(c)})')
            return 1
        for m in sorted(S):
            x = S[m]
            print(f'{m:44s} {"" if x["value"] is None else x["value"]:>8} {x["text"] or "":20s} {x["at"]} {x["ver"] or ""}')
        return 0
    if cmd == 'asof':
        rows = asof(c, sys.argv[2], sys.argv[3])
        print(f'{sys.argv[2]} — {sys.argv[3]} 에 알던 값 {len(rows)}개' + (' (원장 전: 지금 값과 같다)' if sys.argv[3] < (started(c) or '') else ''))
        for d, v in rows[-5:]:
            print(f'  {d}  {v}')
        return 0
    found = verdicts()
    n = record(c, found)
    config.DATA.mkdir(parents=True, exist_ok=True)
    P = page(c)
    (config.DATA / 'ledger.json').write_text(json.dumps(P, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    store.log(c, 'ledger', True, f'판정 {len(found)}개 중 바뀐 것 {n}')
    print(f'ledger: 판정 {len(found)}개 중 바뀐 것 {n} · 쌓인 것 — 관측 {P["n"]["obs"]}, 판정 {P["n"]["verdict"]}, 발송 {P["n"]["sent"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
