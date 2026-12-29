"""시장경보 텔레그램 — @beomjun_stock_bot 으로 거래일 08시·16시 한 통씩. 계획: 대시보드 저장소 docs/market-alert-plan.md

  python3 market_alert_tg.py --dry 08      # 08시 양식을 화면에만 (16 도 됨)
  python3 market_alert_tg.py --preview 16  # [미리보기] 로 지금 한 번 보낸다('보냄' 표시는 안 함)
  평소에는 collect_alert.py 가 부른다(클라우드 30분마다 → 그 시각부터 90분 안의 첫 실행이 한 번만 보냄, 맥이 꺼져 있어도 됨)

08시 = 어제 저녁 공시까지: 온도(투자경고 걸린 종목 수·지정예고 20일 합의 최근 3년 분위) · 오늘부터 바뀌는 것(경고 지정·해제, 어제 지정예고·단기과열) · 경보 몰린 업종
16시 = 장 마감: 경보 종목(경고·위험·예고 진행 중·오늘 투자주의) 오늘 등락(한국투자증권 현재가) · 오늘 낮 공시 · 온도
열쇠: 클라우드 STOCK_TG_TOKEN·STOCK_TG_CHAT(저장소 비밀값), 맥은 ~/stock-dashboard/.env 의 TELEGRAM_BOT_TOKEN·TELEGRAM_CHAT_ID
"""
import html
import sys
import time
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config
import ledger
import store

KST = ZoneInfo('Asia/Seoul')
SLOTS = (8, 16)
WINDOW = 90          # 그 시각부터 몇 분 안의 실행이 보낼지 (GitHub 예약이 늦게 돌 때 대비)
DAYS = '월화수목금토일'
MK = {'ks': '코스피', 'kq': '코스닥', 'kn': '코넥스'}
esc = html.escape


def keys():
    return (config.key('STOCK_TG_TOKEN') or config.key('TELEGRAM_BOT_TOKEN'), config.key('STOCK_TG_CHAT') or config.key('TELEGRAM_CHAT_ID'))


def md(d):
    x = datetime.strptime(d[:10], '%Y-%m-%d')
    return f'{x.month}/{x.day}({DAYS[x.weekday()]})'


# ── 거래일 ──
def is_open(c, day):
    """한국투자증권 휴장일 조회(하루 한 번, kv 에 적어 둠). 안 되면 평일이면 연다고 본다"""
    k = f'open:{day}'
    row = c.execute('SELECT v FROM kv WHERE k=?', (k,)).fetchone()
    if row:
        return row[0] == 'Y'
    yn = 'Y' if datetime.strptime(day, '%Y-%m-%d').weekday() < 5 else 'N'
    try:
        j = kis_get('chk-holiday', 'CTCA0903R', {'BASS_DT': day.replace('-', ''), 'CTX_AREA_NK': '', 'CTX_AREA_FK': ''}) or {}
        hit = [x for x in j.get('output', []) if x.get('bass_dt') == day.replace('-', '')]
        if hit:
            yn = hit[0].get('opnd_yn', yn)
    except Exception as e:
        print(f'market_alert_tg: 휴장일 조회 실패 {type(e).__name__} — 평일 기준')
    if kis_down():
        return yn == 'Y'        # 접속이 안 될 때의 평일 추정은 적어 두지 않는다(휴장일이 개장일로 남지 않게)
    c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)', (k, yn))
    return yn == 'Y'


def due(c, now):
    """보낼 차례(slot 열쇠) 또는 None"""
    c.execute('CREATE TABLE IF NOT EXISTS alerted (key TEXT PRIMARY KEY, at TEXT)')
    for h in SLOTS:
        start = now.replace(hour=h, minute=0, second=0, microsecond=0)
        if 0 <= (now - start).total_seconds() / 60 < WINDOW:
            key = f'mkalert:{now:%Y-%m-%d}:{h:02d}'
            if not c.execute('SELECT 1 FROM alerted WHERE key=?', (key,)).fetchone() and is_open(c, now.strftime('%Y-%m-%d')):
                return key
    return None


# ── 한국투자증권 현재가 ──
KIS = 'https://openapi.koreainvestment.com:9443'
_kis = {}
FAIL_STOP = 2        # 접속이 연달아 이만큼 안 되면 이 실행에서는 더 부르지 않는다(부를 때마다 20초씩 기다려 30분 제한을 넘긴 적이 있다)
_fail = {'n': 0}


def kis_down():
    return _fail['n'] >= FAIL_STOP


def kis_head(fresh=False):
    """collect_deriv.kis_token(다른 프로젝트가 받아 둔 토큰 → DB → 새로 발급)을 쓴다. fresh 면 남이 받아 둔 토큰을 믿지 않고 새로 받아 이 폴더 .cache·DB 에 적는다"""
    if fresh or not _kis:
        import json
        from collect_deriv import kis_token
        s = requests.Session()
        if fresh:
            r = s.post(f'{KIS}/oauth2/tokenP', json={'grant_type': 'client_credentials', 'appkey': config.key('KIS_APP_KEY'), 'appsecret': config.key('KIS_APP_SECRET')}, timeout=15).json()
            if not r.get('access_token'):
                raise RuntimeError(f"토큰 발급 실패: {r.get('error_description') or r.get('msg1')}")
            tok = r['access_token']
            v = json.dumps({'token': tok, 'expires': time.time() + int(r.get('expires_in', 86400))})
            (config.ROOT / '.cache').mkdir(exist_ok=True)
            (config.ROOT / '.cache' / 'kis_token.json').write_text(v, encoding='utf-8')
            with store.connect() as c:
                c.execute("INSERT OR REPLACE INTO kv VALUES ('kis_token', ?)", (v,))
        else:
            tok = kis_token(s)
        _kis['s'] = s
        _kis['h'] = {'authorization': f'Bearer {tok}', 'appkey': config.key('KIS_APP_KEY'), 'appsecret': config.key('KIS_APP_SECRET'), 'custtype': 'P'}
    return _kis['s'], _kis['h']


def kis_get(path, tr, params):
    """토큰이 만료라고 하면 한 번 새로 받아 다시. 초당 제한이면 쉬었다 다시. 접속이 안 되면(kis_down) 바로 None"""
    for i in range(4):
        if kis_down():
            return None
        try:
            s, h = kis_head()
            try:
                r = s.get(f'{KIS}/uapi/domestic-stock/v1/quotations/{path}', headers={**h, 'tr_id': tr}, params=params, timeout=20)
                _fail['n'] = 0
                j = r.json()
            except (requests.ConnectionError, requests.Timeout):
                raise
            except Exception:
                j = {}
            time.sleep(0.08)
            if j.get('rt_cd') == '0':
                return j
            if '만료' in (j.get('msg1') or '') or 'token' in (j.get('msg1') or '').lower():
                kis_head(fresh=True)
            else:
                time.sleep(0.6)
        except (requests.ConnectionError, requests.Timeout) as e:
            _fail['n'] += 1
            if kis_down():
                print(f'market_alert_tg: 한국투자증권 접속이 {FAIL_STOP}번 연달아 안 됨({type(e).__name__}) — 이번 실행에서는 더 부르지 않음')
            else:
                time.sleep(0.6)
    return None


def quotes(codes):
    """{code: (등락률%, 현재가)} 와 지수 {'코스피': %, '코스닥': %}"""
    out, idx = {}, {}
    for cd in codes:
        j = kis_get('inquire-price', 'FHKST01010100', {'FID_COND_MRKT_DIV_CODE': 'J', 'FID_INPUT_ISCD': cd})
        if j:
            o = j['output']
            out[cd] = (float(o.get('prdy_ctrt') or 0), int(o.get('stck_prpr') or 0))
    for nm, cd in (('코스피', '0001'), ('코스닥', '1001')):
        j = kis_get('inquire-index-price', 'FHPUP02100000', {'FID_COND_MRKT_DIV_CODE': 'U', 'FID_INPUT_ISCD': cd})
        if j:
            idx[nm] = float(j['output']['bstp_nmix_prdy_ctrt'])
    return out, idx


# ── 재료 ──
def series(c, key, n):
    return [v for _, v in c.execute('SELECT date, value FROM series WHERE key=? ORDER BY date DESC LIMIT ?', (key, n))][::-1]


def rank_pct(hist, v):
    """최근 3년 중 v 이상인 날의 비율(%) — 작을수록 드물게 높은 값"""
    if not hist:
        return None
    return round(sum(1 for x in hist if x >= v) / len(hist) * 100)


def tdays(c, n):
    return [d for (d,) in c.execute("SELECT date FROM series WHERE key='kr:kospi' ORDER BY date DESC LIMIT ?", (n,))][::-1]


def code_of(c, name):
    row = c.execute('SELECT code FROM kr_name WHERE name=?', (name,)).fetchone()
    return row[0] if row else None


def state(c, today):
    """오늘 기준 경보 종목 묶음"""
    warn = c.execute("SELECT name, market, start FROM alert_ev WHERE kind='warn' AND start<=? AND (end IS NULL OR end>?) ORDER BY start DESC", (today, today)).fetchall()
    risk = c.execute("SELECT name, market, start FROM alert_ev WHERE kind='risk' AND start<=? AND (end IS NULL OR end>?)", (today, today)).fetchall()
    caution = c.execute("SELECT DISTINCT name, market FROM alert_ev WHERE kind='caution' AND start=? AND market IN ('ks','kq')", (today,)).fetchall()
    d10 = (tdays(c, 10) or [today])[0]
    held = {r[0] for r in warn + risk}
    notice = c.execute("SELECT name, market, max(at) FROM alert_dis WHERE kind='notice' AND substr(at,1,10)>=? GROUP BY name ORDER BY max(at) DESC", (d10,)).fetchall()
    notice = [r for r in notice if r[0] not in held]
    return warn, risk, caution, notice


def temp_lines(c, today, n_warn):
    hw = series(c, 'al:all:warn', 750)
    nt = series(c, 'al:all:notice', 770)
    s20 = [sum(nt[i - 19:i + 1]) for i in range(19, len(nt))]
    avg20 = sum(hw[-20:]) / max(len(hw[-20:]), 1)
    p_w, p_n = rank_pct(hw, n_warn), rank_pct(s20, s20[-1] if s20 else 0)
    out = [f'투자경고 걸린 종목 <b>{n_warn}</b> (20일 평균 {avg20:.1f}' + (f' · 최근 3년 상위 {p_w}%' if p_w is not None else '') + ')']
    if s20:
        out.append(f'지정예고 20일 합 <b>{int(s20[-1])}</b>건' + (f' (최근 3년 상위 {p_n}%)' if p_n is not None else ''))
    return out


def names(rows, n=8):
    xs = [f'{esc(r[0])}' for r in rows[:n]]
    return ', '.join(xs) + (f' 외 {len(rows) - n}' if len(rows) > n else '')


def hot_sectors(c, today):
    d20 = (tdays(c, 20) or [today])[0]
    nm = [r[0] for r in c.execute("SELECT name FROM alert_ev WHERE kind IN ('warn','risk') AND start>=?", (d20,))]
    nm += [r[0] for r in c.execute("SELECT DISTINCT name FROM alert_dis WHERE kind='notice' AND substr(at,1,10)>=?", (d20,))]
    cnt = Counter()
    for n in set(nm):
        cd = code_of(c, n)
        sec = c.execute('SELECT sector FROM kr_sector WHERE code=?', (cd,)).fetchone() if cd else None
        if sec and sec[0]:
            cnt[sec[0]] += 1
    return cnt.most_common(4)


# ── 글 ──
def text_08(c, now, tag=''):
    today = now.strftime('%Y-%m-%d')
    prev = [d for d in tdays(c, 3) if d < today][-1]
    warn, risk, caution, notice = state(c, today)
    L = [f'<b>{tag}시장경보 아침 · {md(today)}</b>', '<i>어제 저녁 공시까지</i>', '', '<b>온도</b>']
    L += temp_lines(c, today, len(warn))
    L.append(f'투자위험 {len(risk)} · 오늘 투자주의 {len(caution)} · 지정예고 진행 중 {len(notice)}')
    new_w = [r for r in warn if r[2] == today]
    rel = c.execute("SELECT name FROM alert_ev WHERE kind='warn' AND end=?", (today,)).fetchall()
    dis = lambda k: c.execute('SELECT DISTINCT name FROM alert_dis WHERE kind=? AND at>? ORDER BY at', (k, f'{prev} 15:30')).fetchall()
    nt, oh, rw = dis('notice'), dis('overheat'), dis('rewarn_notice')
    L += ['', '<b>오늘부터 바뀌는 것</b>']
    items = [('투자경고 지정', new_w), ('투자경고 해제', rel), ('투자경고 지정예고', nt), ('단기과열 지정', oh), ('해제 뒤 재지정 예고', rw)]
    got = [f'· {k} <b>{len(v)}</b>: {names(v)}' for k, v in items if v]
    L += got or ['· 새로 바뀌는 것 없음']
    if warn:
        L += ['', f'<b>투자경고 중 {len(warn)}</b>', names([(f'{r[0]} {int(r[2][5:7])}/{int(r[2][8:])}~',) for r in warn], 12)]
    sec = hot_sectors(c, today)
    if sec:
        L += ['', '<b>경보 몰린 업종 (20일)</b>', ' · '.join(f'{esc(s)} {n}' for s, n in sec)]
    return '\n'.join(L)


def text_16(c, now, tag=''):
    today = now.strftime('%Y-%m-%d')
    warn, risk, caution, notice = state(c, today)
    groups = [('경고·위험', warn + risk), ('예고 진행 중', notice), ('오늘 투자주의', caution)]
    codes = {}
    for _, rows in groups:
        for r in rows:
            cd = code_of(c, r[0])
            if cd:
                codes[r[0]] = cd
    q, idx = quotes(sorted(set(codes.values())))
    pct = {n: q[cd][0] for n, cd in codes.items() if cd in q}
    day = c.execute("SELECT kind, name FROM alert_dis WHERE substr(at,1,10)=? AND kind IN ('notice','overheat','rewarn_notice') ORDER BY at", (today,)).fetchall()
    return body_16(today, idx, groups, pct, day, temp_lines(c, today, len(warn)), tag)


MOVERS = 3   # 많이 오름·내림 각 몇 종목 (2026-12-02 4 → 3, 메시지 줄이기)


def body_16(today, idx, groups, pct, day, temp, tag=''):
    """16시 본문 (순수함수). 2026-12-02 사용자 요청으로 줄임: 지수는 제목 줄에, 경보 묶음
    셋은 평균 등락 한 줄로, 오름·내림은 3개씩, 낮 공시는 종류별 한 줄로. 온도는 그대로."""
    head = f'<b>{tag}시장경보 마감 · {md(today)}</b>'
    if idx:
        head += ' · ' + ' · '.join(f'{k} {v:+.2f}%' for k, v in idx.items())
    L = [head, '']
    short = {'예고 진행 중': '예고', '오늘 투자주의': '주의'}
    bits = []
    for g, rows in groups:
        xs = [pct[r[0]] for r in rows if r[0] in pct]
        if xs:
            bits.append(f'{short.get(g, g)} {len(rows)} <b>{sum(xs) / len(xs):+.1f}%</b>')
    if bits:
        L.append(' · '.join(bits) + ' <i>(평균 등락)</i>')
    allp = sorted(pct.items(), key=lambda x: -x[1])
    lim = [esc(n) for n, p in allp if p >= 29.5]
    if lim:
        L.append(f'상한가 <b>{len(lim)}</b>: {", ".join(lim)}')
    up = [f'{esc(n)} {p:+.1f}%' for n, p in allp[:MOVERS] if p > 0]
    dn = [f'{esc(n)} {p:+.1f}%' for n, p in allp[::-1][:MOVERS] if p < 0]
    if up:
        L.append('오름: ' + ', '.join(up))
    if dn:
        L.append('내림: ' + ', '.join(dn))
    if day:
        lab = {'notice': '지정예고', 'overheat': '단기과열', 'rewarn_notice': '재지정 예고'}
        by = {}
        for k, n in day:
            if n not in by.setdefault(k, []):
                by[k].append(n)
        L.append('낮 공시: ' + ' · '.join(f'{lab[k]} {", ".join(esc(n) for n in ns[:6])}' + (f' 외 {len(ns) - 6}' if len(ns) > 6 else '')
                                         for k, ns in by.items()))
    L += ['', '<b>온도</b>'] + list(temp)
    L.append('<i>경고·예고 공시는 저녁 → 내일 08시</i>')
    return '\n'.join(L)


def send(text):
    tok, chat = keys()
    if not (tok and chat):
        return None
    return requests.post(f'https://api.telegram.org/bot{tok}/sendMessage', timeout=60,
                         json={'chat_id': chat, 'text': text, 'parse_mode': 'HTML', 'disable_web_page_preview': True})


def run(c, slot, now, preview=False, dry=False):
    h = int(slot[-2:])
    tag = '[미리보기] ' if preview else ''
    try:
        text = text_08(c, now, tag) if h == 8 else text_16(c, now, tag)
    except Exception as e:
        store.log(c, 'alert_tg', False, f'{slot} 글 만들기 실패 {type(e).__name__}: {str(e)[:120]}')
        print(f'market_alert_tg: 글 만들기 실패 {type(e).__name__}: {e}')
        return False
    if dry:
        print(text)
        return True
    r = send(text)
    if r is None:
        print('market_alert_tg: 봇 열쇠(STOCK_TG_TOKEN·STOCK_TG_CHAT)가 없어 보내지 않음')
        store.log(c, 'alert_tg', False, '봇 열쇠 없음 — 저장소 비밀값 STOCK_TG_TOKEN·STOCK_TG_CHAT')
        return False
    if r.status_code != 200:
        store.log(c, 'alert_tg', False, f'{slot} {r.status_code} {r.text[:120]}')
        print('market_alert_tg: 보내기 실패', r.status_code, r.text[:200])
        return False
    if not preview:
        c.execute('INSERT OR REPLACE INTO alerted VALUES (?,?)', (slot, now.strftime('%Y-%m-%d %H:%M')))
    store.log(c, 'alert_tg', True, f'{slot} 보냄')
    c.commit()
    ledger.sent(c, f'mkalert{h:02d}', 'stock', text)
    print(f'market_alert_tg: {slot} 보냄')
    return True


if __name__ == '__main__':
    h = next((a for a in sys.argv[1:] if a in ('08', '16')), '08')
    now = datetime.now(KST).replace(tzinfo=None)
    c = store.connect()
    c.execute('CREATE TABLE IF NOT EXISTS alerted (key TEXT PRIMARY KEY, at TEXT)')
    ok = run(c, f'mkalert:{now:%Y-%m-%d}:{h}', now, preview='--preview' in sys.argv, dry='--dry' in sys.argv)
    sys.exit(0 if ok else 1)
