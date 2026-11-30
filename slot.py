"""하루 두 번(07시·19시 KST)만 받는 수집의 차례 확인 (2026-11-30 사용자: 매시간 받을 필요 없는 차트는 하루 2번, 호출 수가 늘지 않게).

daily.yml 은 30분마다 돈다. 여기 이름을 건 수집은 '마지막으로 지난 07시·19시' 뒤에 아직 안 돌았을 때만 돈다.
예약이 늦거나 몰려도 한 차례에 한 번만 부른다. 실패해도 차례를 쓴 것으로 친다(막힌 곳을 30분마다 다시 두드리지 않게) — 다음 차례에 다시 받는다.
기록은 macro.db 의 slot_runs 표(클라우드 DB 와 함께 오간다).
"""
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
HOURS = (7, 19)


def last_mark(now=None, hours=HOURS):
    now = now or datetime.now(KST)
    marks = [now.replace(hour=h, minute=0, second=0, microsecond=0) for h in hours]
    past = [m for m in marks if m <= now]
    return max(past) if past else marks[-1] - timedelta(days=1)


def due(c, name, hours=HOURS):
    """이번 차례(마지막으로 지난 07·19시)에 아직 안 돌았으면 True"""
    c.execute('CREATE TABLE IF NOT EXISTS slot_runs (name TEXT PRIMARY KEY, at TEXT)')
    row = c.execute('SELECT at FROM slot_runs WHERE name=?', (name,)).fetchone()
    return row is None or row[0] < last_mark(hours=hours).strftime('%Y-%m-%d %H:%M')


def mark(c, name):
    c.execute('CREATE TABLE IF NOT EXISTS slot_runs (name TEXT PRIMARY KEY, at TEXT)')
    c.execute('INSERT OR REPLACE INTO slot_runs VALUES (?, ?)', (name, datetime.now(KST).strftime('%Y-%m-%d %H:%M')))
    c.commit()


def when(c, name):
    row = c.execute("SELECT at FROM slot_runs WHERE name=?", (name,)).fetchone() if c.execute(
        "SELECT name FROM sqlite_master WHERE name='slot_runs'").fetchone() else None
    return row[0] if row else None
