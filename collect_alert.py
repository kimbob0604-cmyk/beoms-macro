"""시장경보(투자주의·경고·위험·단기과열) → macro.db.  계획: 대시보드 저장소 docs/market-alert-plan.md

  python3 collect_alert.py          # 매일(클라우드): 최근 지정내역·공시를 받아 표를 갱신하고 최근 건수를 다시 센다
  python3 collect_alert.py --seed   # 맥에서 한 번: 2007년~ 전부 받아 건수를 세고 seed_alert.json.gz 로 (저장소에 넣으면 클라우드가 빈 날짜만 채운다)

출처 (둘 다 KIND, 로그인 없음)
  지정내역  kind.krx.co.kr/investwarn/investattentwarnrisky.do  — 투자주의·경고·위험 종목, 공시일·지정일·해제일 (2007년~)
  공시 검색 kind.krx.co.kr/disclosure/details.do              — 제목 '[투자주의]…'(사유)·'단기과열…'·'(예고)단기과열…' (제목 앞부분 일치, 2008년~, 한 쪽 100건)

표
  alert_ev  (kind, name, code5, market, disclosed, start, end)  지정내역. kind = caution·warn·risk, end = 해제일(그날부터 풀림)
  alert_dis (acpt, at, name, code5, market, kind, title)         공시. kind 는 아래 분류
건수 (series, 시장 m = all(코스피+코스닥) · ks · kq, 코넥스는 뺀다)
  al:<m>:caution    그날 투자주의 지정 종목 수 (하루짜리, 지정일 기준)
  al:<m>:warn       그날 투자경고가 걸려 있는 종목 수 (지정일 ≤ 그날 < 해제일)
  al:<m>:risk       그날 투자위험이 걸려 있는 종목 수
  al:<m>:warn_new   그날 새로 투자경고 지정
  al:<m>:notice     그날 공시된 투자경고 지정예고 (장 마감 뒤 공시 → 공시일 기준)
  al:<m>:overheat   그날 공시된 단기과열 신규 지정 (연장·예고·해제·우선주 가격괴리율 제외)
규정이 바뀐 해(2008·2012·2016 등)마다 건수 기준이 달라 긴 기간 절대 수준 비교는 하지 않는다(화면은 최근 3년 이동창 분위로).
"""
import gzip
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta

import requests

import config
import store

LIST_URL = 'https://kind.krx.co.kr/investwarn/investattentwarnrisky.do'
DIS_URL = 'https://kind.krx.co.kr/disclosure/details.do'
UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'}
MENU = {'caution': 1, 'warn': 2, 'risk': 3}
MKT = {'유가증권': 'ks', '코스닥': 'kq', '코넥스': 'kn'}
SEED = config.ROOT / 'seed_alert.json.gz'
RECENT_LIST, RECENT_DIS, RECOUNT = 70, 12, 60     # 매일: 지정내역 최근 70일, 공시 최근 12일, 건수는 최근 60거래일 다시 셈
SCHEMA = """
CREATE TABLE IF NOT EXISTS alert_ev (kind TEXT, name TEXT, code5 TEXT, market TEXT, disclosed TEXT, start TEXT, end TEXT, PRIMARY KEY (kind, name, start)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS alert_dis (acpt TEXT PRIMARY KEY, at TEXT, name TEXT, code5 TEXT, market TEXT, kind TEXT, title TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""
NAMES = {
    'caution': ('투자주의 지정 종목 수', '그날 투자주의로 지정된 종목 수(하루짜리). 소수계좌 거래집중·종가급변·특정계좌 매매관여·투자경고 지정예고 등 사유를 모두 합친 값'),
    'warn': ('투자경고 종목 수', '그날 투자경고가 걸려 있는 종목 수(지정일부터 해제일 전날까지)'),
    'risk': ('투자위험 종목 수', '그날 투자위험이 걸려 있는 종목 수'),
    'warn_new': ('투자경고 신규 지정', '그날 새로 투자경고로 지정된 종목 수'),
    'notice': ('투자경고 지정예고', '그날 장 마감 뒤 공시된 투자경고 지정예고 건수 — 10거래일 안에 요건을 채우면 투자경고로 넘어간다'),
    'overheat': ('단기과열 신규 지정', '그날 공시된 단기과열종목 신규 지정(연장·예고·우선주 가격괴리율 제외)'),
}
MNAME = {'all': '코스피+코스닥', 'ks': '코스피', 'kq': '코스닥'}
# 자료가 있는 첫날(이전 날짜는 0 이 아니라 '없음'): 지정내역은 2007-09(지금 제도 시작), 지정예고 공시는 2008-08, 단기과열은 2012-11 부터 나온다
FIRST = {'caution': '2007-09-04', 'warn': '2007-09-04', 'risk': '2007-09-04', 'warn_new': '2007-09-04', 'notice': '2008-08-26', 'overheat': '2012-11-12'}


def _clean(s):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', s)).strip()


class Blocked(RuntimeError):
    pass


PAUSE = 0.3          # 요청 사이 쉼(초). --seed 는 1.2 — 2026-11-30 연달아 부르다 몇 분간 '페이지 오류'로 막힌 적이 있다
WAITS = (20,)        # 막혔을 때 쉬었다 다시 부르는 간격(초). 정기 실행은 한 번만 다시 부른다 — 못 받으면 다음 실행(30분 뒤)이 받는다. 예전에는 20·90·240초를 다 쉬어 한 번 막히면 실행이 6분 늘었다
SEED_WAITS = (20, 90, 240)      # --seed(과거 채우기)는 끊기면 손이 가므로 길게 기다린다


def _post(url, data, waits=None):
    """KIND 는 막히면 200 으로 '페이지 오류'(1.6KB) 를 준다 → 결과 표시('전체 n건')가 없으면 막힌 것으로 보고 쉬었다 다시"""
    waits = WAITS if waits is None else waits
    time.sleep(PAUSE)
    for i, w in enumerate((*waits, None)):
        try:
            r = requests.post(url, data=data, headers=UA, timeout=(15, 90))
            r.raise_for_status()
            r.encoding = 'utf-8'
            if '전체 <em>' in r.text:
                return r.text
            if '3년 이내' in r.text:
                raise ValueError('KIND 공시 검색은 한 번에 3년 이내만')
            why = 'KIND 오류 페이지(잠시 막힘)'
        except ValueError:
            raise
        except Exception as e:
            why = f'{type(e).__name__}'
        if w is None:
            raise Blocked(why)
        print(f'  {why} — {w}초 쉬고 다시', flush=True)
        time.sleep(w)


def _total(html):
    m = re.search(r'전체 <em>([\d,]+)</em>', html)
    return int(m.group(1).replace(',', '')) if m else 0


def _who(td):
    """종목 칸: 시장 그림 alt · 5자리 코드 · 이름"""
    mk = re.search(r"alt='(유가증권|코스닥|코넥스)'", td)
    cd = re.search(r"companysummary_open\('(\w+)'\)", td)
    nm = re.search(r"title='([^']*)'", td)
    return (MKT.get(mk.group(1)) if mk else None), (cd.group(1) if cd else None), (nm.group(1).strip() if nm else _clean(td))


# ── 지정내역 ──
def fetch_list(kind, start, end):
    """[start, end] 기간에 걸친 지정 건(그 기간에 지정돼 있던 것 포함). 한 번에 5000건까지라 넘으면 반으로 나눠 다시 부른다."""
    html = _post(LIST_URL, {'method': 'investattentwarnriskySub', 'currentPageSize': 5000, 'pageIndex': 1, 'menuIndex': MENU[kind], 'orderMode': 1, 'orderStat': 'D',
                            'searchMode': '', 'searchCodeType': '', 'searchCorpName': '', 'forward': 'invstwarnisu_sub', 'paxreq': '', 'outsideYn': '',
                            'startDate': start, 'endDate': end})
    rows = []
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', html, re.S):
        td = re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)
        if len(td) < 4:
            continue
        mk, cd, nm = _who(td[1])
        dates = [_clean(x) for x in td[2:5]] + ['']
        ok = lambda s: s if re.fullmatch(r'\d{4}-\d{2}-\d{2}', s or '') else None
        rows.append((kind, nm, cd, mk, ok(dates[0]), ok(dates[1]), ok(dates[2]) if kind != 'caution' else None))
    tot = _total(html)
    if tot > len(rows):
        a, b = datetime.strptime(start, '%Y-%m-%d'), datetime.strptime(end, '%Y-%m-%d')
        if a >= b:
            raise RuntimeError(f'{kind} {start}: {tot}건 중 {len(rows)}건만 받음')
        mid = a + (b - a) / 2
        return fetch_list(kind, start, mid.strftime('%Y-%m-%d')) + fetch_list(kind, (mid + timedelta(days=1)).strftime('%Y-%m-%d'), end)
    return rows


# ── 공시 검색 ──
def dis_kind(title):
    t = title
    if t.startswith('[투자주의]'):
        r = t[6:]
        if '투자경고종목 지정예고' in r or '투자경고종목지정예고' in r:
            return 'notice'
        if '투자위험종목 지정예고' in r or '투자위험종목지정예고' in r:
            return 'risk_notice'
        if '재지정 예고' in r:
            return 'rewarn_notice'
        return 'caution'
    if '단기과열' in t:
        if '예고' in t:
            return 'overheat_notice'
        if '연장' in t:
            return 'overheat_ext'
        if '해제' in t:
            return 'overheat_rel'
        if '완화장치' in t:
            return 'overheat_old'           # 2012~2014 단기과열완화장치(지금 제도의 전신)
        if '가격괴리율' in t:
            return 'overheat_gap'
        if re.search(r'지정\s*(\(|$)', t):
            return 'overheat'
        return 'overheat_etc'
    return 'etc'


def fetch_dis(term, start, end):
    """제목이 term 으로 시작하는 공시 전부 (한 쪽 100건 → 쪽을 넘기며)"""
    out, page = [], 1
    while True:
        html = _post(DIS_URL, {'method': 'searchDetailsSub', 'currentPageSize': 100, 'pageIndex': page, 'orderMode': 1, 'orderStat': 'D', 'forward': 'details_sub',
                               'searchCodeType': '', 'repIsuSrtCd': '', 'allRepIsuSrtCd': '', 'oldSearchCorpName': '', 'disclosureType': '', 'disTypevalue': '',
                               'reportNm': term, 'reportNmTemp': '', 'reportNmPop': '', 'bfrDsclsType': 'on', 'searchCorpName': '', 'marketType': '',
                               'fromDate': start, 'toDate': end})
        got = 0
        for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', html, re.S):
            td = re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)
            ac = re.search(r"openDisclsViewer\('(\d+)'", tr)
            if len(td) < 4 or not ac:
                continue
            mk, cd, nm = _who(td[2])
            tm = re.search(r"title='([^']*)'", td[3])
            title = tm.group(1).strip() if tm else _clean(td[3])
            out.append((ac.group(1), _clean(td[1]), nm, cd, mk, dis_kind(title), title))
            got += 1
        tot = _total(html)
        if not got or len(out) >= tot:
            return out
        page += 1


def months(start, end):
    a = datetime.strptime(start, '%Y-%m-%d').replace(day=1)
    e = datetime.strptime(end, '%Y-%m-%d')
    while a <= e:
        b = (a + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        yield max(a.strftime('%Y-%m-%d'), start), min(b, e).strftime('%Y-%m-%d')
        a = b + timedelta(days=1)


def years(start, end):
    for y in range(int(start[:4]), int(end[:4]) + 1):
        yield max(f'{y}-01-01', start), min(f'{y}-12-31', end)


def gather(c, seed, now):
    """KIND 에서 받아 alert_ev·alert_dis 에 넣는다. --seed 는 조각(달·해)마다 저장하고 끝난 조각을 kv 에 적어, 끊겨도 다시 돌리면 이어 받는다."""
    global PAUSE, WAITS
    today = now.strftime('%Y-%m-%d')
    if seed:
        PAUSE, WAITS = 1.2, SEED_WAITS
        done = set(json.loads((c.execute("SELECT v FROM kv WHERE k='alert_seed_done'").fetchone() or ['[]'])[0]))
        # 과거 공시는 건수에 쓰는 제목만 좁혀 받는다(검색은 제목 앞부분 일치, 한 번에 3년까지): 지정예고·재지정 예고, 단기과열
        plan = [('ev', 'caution', a, b) for a, b in months('2007-01-01', today)] + [('ev', k, a, b) for k in ('warn', 'risk') for a, b in years('2007-01-01', today)]   # 20년을 한 번에 부르면 KIND 가 오류 페이지를 준다
        plan += [('dis', t, a, b) for t in ('[투자주의]투자경고종목', '[투자주의]투자위험종목', '단기과열', '(예고)단기과열') for a, b in years('2008-01-01', today)]
        plan = [x for x in plan if f'{x[0]}|{x[1]}|{x[2]}' not in done or x[3] >= (now - timedelta(days=RECENT_LIST)).strftime('%Y-%m-%d')]
    else:
        l0, d0 = (now - timedelta(days=RECENT_LIST)).strftime('%Y-%m-%d'), (now - timedelta(days=RECENT_DIS)).strftime('%Y-%m-%d')
        plan = [('ev', k, l0, today) for k in MENU] + [('dis', t, d0, today) for t in ('[투자주의]', '단기과열', '(예고)단기과열')]
    n, msg = {}, []
    for i, (what, k, a, b) in enumerate(plan):
        try:
            if what == 'ev':
                rows = [r for r in fetch_list(k, a, b) if r[5]]
                c.executemany('INSERT OR REPLACE INTO alert_ev VALUES (?,?,?,?,?,?,?)', rows)
            else:
                rows = fetch_dis(k, a, b)
                c.executemany('INSERT OR REPLACE INTO alert_dis VALUES (?,?,?,?,?,?,?)', rows)
        except Blocked as e:
            msg.append(f'{k} {a} 실패(막힘: {e}) — 여기서 멈춤' + (', 다시 돌리면 이어 받음' if seed else ''))
            break
        except Exception as e:
            msg.append(f'{k} {a} 실패 {type(e).__name__}: {str(e)[:60]}')
            continue
        n[k] = n.get(k, 0) + len(rows)
        if seed:
            done.add(f'{what}|{k}|{a}')
            c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)', ('alert_seed_done', json.dumps(sorted(done))))
            print(f'  {i + 1}/{len(plan)} {k} {a}~{b} {len(rows)}건', flush=True)
        c.commit()
    return [f'{k} {v}건' for k, v in n.items()] + msg


# ── 건수 ──
def trading_days(c):
    return [r[0] for r in c.execute("SELECT date FROM series WHERE key='kr:kospi' ORDER BY date")]


def count(c, days):
    """days 각각의 건수 {key: [(date, n)]}"""
    from bisect import bisect_left
    if not days:
        return {}
    lo, hi = days[0], days[-1]
    pos = {d: i for i, d in enumerate(days)}
    n = {f'al:{m}:{k}': [0] * len(days) for m in ('all', 'ks', 'kq') for k in NAMES}

    def add(k, mk, i):
        if mk in ('ks', 'kq'):
            n[f'al:{mk}:{k}'][i] += 1
            n[f'al:all:{k}'][i] += 1

    def day_of(d):
        """d 가 휴장일이면 다음 거래일로"""
        i = bisect_left(days, d)
        return i if i < len(days) else None

    for kind, mk, st, en in c.execute('SELECT kind, market, start, end FROM alert_ev WHERE start<=? AND (end IS NULL OR end>?)', (hi, lo)):
        if not st:
            continue
        if kind == 'caution':
            if st in pos:
                add('caution', mk, pos[st])
            continue
        i0, i1 = bisect_left(days, st), (bisect_left(days, en) if en else len(days))
        for i in range(i0, i1):
            add(kind, mk, i)
        if kind == 'warn' and st in pos:
            add('warn_new', mk, pos[st])
    for kind, mk, at in c.execute("SELECT kind, market, at FROM alert_dis WHERE kind IN ('notice','overheat') AND substr(at,1,10) BETWEEN ? AND ?", (lo, hi)):
        i = day_of(at[:10])
        if i is not None:
            add(kind, mk, i)
    return {k: [(d, x) for d, x in zip(days, v) if d >= FIRST[k.split(':')[2]]] for k, v in n.items()}


def put_counts(c, counts):
    rows = 0
    for key, vals in counts.items():
        _, m, k = key.split(':')
        nm, note = NAMES[k]
        rows += store.put(c, key, vals, name=f'{nm} ({MNAME[m]})', grp='시장경보', unit='종목', source='KIND 투자주의·경고·위험 지정내역·시장조치 공시',
                          freq='매일', use='타이밍', diff=1, dec=0, note=note)
    return rows


def merge_seed(c):
    """seed_alert.json.gz(맥에서 계산한 과거 건수)로 DB 에 없는 날짜만 채운다"""
    if not SEED.exists():
        return 0
    S = json.loads(gzip.decompress(SEED.read_bytes()))
    n = 0
    for key, rows in S['series'].items():
        have = {r[0] for r in c.execute('SELECT date FROM series WHERE key=?', (key,))}
        new = [(d, v) for d, v in rows if d not in have]
        if new:
            _, m, k = key.split(':')
            n += store.put(c, key, new, name=f'{NAMES[k][0]} ({MNAME[m]})', grp='시장경보', unit='종목', source='KIND 투자주의·경고·위험 지정내역·시장조치 공시',
                           freq='매일', use='타이밍', diff=1, dec=0, note=NAMES[k][1])
    for r in S.get('ev', []):
        c.execute('INSERT OR IGNORE INTO alert_ev VALUES (?,?,?,?,?,?,?)', r)
    for r in S.get('dis', []):
        c.execute('INSERT OR IGNORE INTO alert_dis VALUES (?,?,?,?,?,?,?)', r)
    c.commit()
    return n


def due(c, now):
    """클라우드는 30분마다 돈다 → 3시간에 한 번, 그리고 18:10·20:40 뒤 한 번씩(저녁 공시는 20시쯤까지 나온다). 08·16시 텔레그램 차례면 이와 상관없이 받는다"""
    if os.environ.get('MACRO_FORCE') or not config.STANDALONE:
        return True, ''
    last = c.execute("SELECT v FROM kv WHERE k='alert_at'").fetchone()
    if not last:
        return True, ''
    last = datetime.strptime(last[0], '%Y-%m-%d %H:%M')
    eves = [now.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in ((18, 10), (20, 40))]
    if any(now >= e > last for e in eves) or now - last >= timedelta(hours=3):
        return True, ''
    return False, f'건너뜀 — 3시간에 한 번·18:10·20:40 뒤 한 번씩(마지막 {last:%m-%d %H:%M})'


def main():
    seed = '--seed' in sys.argv
    c = store.connect()
    c.executescript(SCHEMA)
    now = datetime.now()
    msg, ok = [], True
    slot = None
    if not seed and os.environ.get('GITHUB_ACTIONS') == 'true':     # 텔레그램(08·16시)은 클라우드만 보낸다 — 맥에서 돌려도 두 번 가지 않게
        try:
            import market_alert_tg
            slot = market_alert_tg.due(c, now)
        except Exception as e:
            msg.append(f'텔레그램 차례 확인 실패 {type(e).__name__}: {str(e)[:60]}')
    if not seed:
        m = merge_seed(c)
        if m:
            msg.append(f'과거 건수 {m}행 채움')
        go, why = due(c, now)
        if not go and not slot:
            print('alert:', why)
            return 0
    today = now.strftime('%Y-%m-%d')
    msg += gather(c, seed, now)
    ok = not any('실패' in m for m in msg)
    days = trading_days(c)
    if not seed:
        days = days[-RECOUNT:]
    counts = count(c, days)
    rows = put_counts(c, counts)
    last = {k: v[-1] for k, v in counts.items() if k.startswith('al:all:')}
    if last:
        d = next(iter(last.values()))[0]
        msg.append(f'{d} 주의 {last["al:all:caution"][1]}·경고 {last["al:all:warn"][1]}·위험 {last["al:all:risk"][1]}·예고 {last["al:all:notice"][1]}·단기과열 {last["al:all:overheat"][1]}')
    msg.append(f'{rows}행')
    if seed:
        cut = days[-300] if len(days) > 300 else '0000'
        S = {'made': today, 'series': {k: [[d, n] for d, n in v] for k, v in counts.items()},
             'ev': [list(r) for r in c.execute('SELECT * FROM alert_ev WHERE end IS NULL OR end>=? OR start>=?', (cut, cut))],
             'dis': [list(r) for r in c.execute('SELECT * FROM alert_dis WHERE at>=?', (cut,))]}
        SEED.write_bytes(gzip.compress(json.dumps(S, ensure_ascii=False, separators=(',', ':')).encode()))
        msg.append(f'seed {SEED.name} {SEED.stat().st_size // 1024}KB')
    if ok:
        c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)', ('alert_at', now.strftime('%Y-%m-%d %H:%M')))
    c.commit()
    if slot:
        import market_alert_tg
        msg.append(f'텔레그램 {slot[-2:]}시 ' + ('보냄' if market_alert_tg.run(c, slot, now) else '실패'))
    store.log(c, 'alert', ok, ' · '.join(msg))
    print('alert:', ' · '.join(msg))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
