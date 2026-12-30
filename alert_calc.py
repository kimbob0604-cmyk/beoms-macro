"""시장경보 종목 판정 계산기 — 종목마다 '종가 X원 이하면 해제', 'X원 이상이면 다음 날 투자경고'.

조건은 KIND 공시 본문에서 읽는다. 종목마다 묶음([1] 단기급등·[2] 중장기급등·불건전 …)·비율·판단 기간이 달라서 규칙을 짐작해 넣지 않는다.
  · 투자경고·투자위험 지정 공시 → 해제요건(보통 T-5 대비 60%·T-15 대비 100%·15일 최고가 중 하나라도 해당하면 유지)
  · 투자경고 지정예고 → 지정요건(묶음 안은 모두, 묶음끼리는 하나만), 판단 기간(최초 판단일 ~ 10일째)
  · 투자위험 지정예고 · 지정해제 및 재지정 예고 · 매매거래정지 예고 → 같은 방식
종가는 한국투자증권 일봉(최근 30거래일). 장중이면 오늘 줄이 현재가라 '지금 값이면' 미리보기, 15:40 뒤면 확정 종가 → 다음 날 적용.
지수 조건(종목 상승률 ≥ 지수 상승률 × N배)은 코스피·코스닥 종합지수로 계산한다(지수가 내리면 늘 충족). 시총 100위는 kr_px 시총 순위(T-1).
계좌 조건(특정 계좌 매수관여율)은 거래소만 가진 자료라 계산하지 않고 '계산 불가'로 둔다.

  python3 alert_calc.py            # 공시 목록·본문 받기(때가 됐을 때만) + 계산 → public/data/alert_calc.json
  python3 alert_calc.py --check    # 과거 투자경고 해제일을 규칙으로 다시 계산해 실제와 대조 (kr_px 종가, 2025-08~)
계획: 대시보드 저장소 docs/market-alert-plan.md §8
"""
import html
import json
import math
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config
import store

KST = ZoneInfo('Asia/Seoul')
UA = {'User-Agent': 'Mozilla/5.0'}
VIEW = 'https://kind.krx.co.kr/common/disclsviewer.do'
LINK = VIEW + '?method=search&acptno={}'
TERMS = {      # KIND 제목 앞부분 → 종류
    '투자경고종목지정': 'warn', '투자경고종목 지정': 'warn', '투자위험종목 지정': 'risk',
    '[투자주의]투자경고종목 지정예고': 'notice', '[투자주의]투자경고종목 지정해제 및 재지정 예고': 'rewarn', '매매거래정지 예고': 'halt',
}
SCHEMA = """CREATE TABLE IF NOT EXISTS alert_doc (acpt TEXT PRIMARY KEY, at TEXT, name TEXT, code5 TEXT, market TEXT, kind TEXT, title TEXT, body TEXT, rule TEXT, fetched TEXT) WITHOUT ROWID;"""
LIST_DAYS = 40         # 지정예고·재지정·정지예고는 10거래일이면 끝난다 — 넉넉히
WARN_DAYS = 200        # 투자경고·위험은 몇 달씩 이어지기도 한다
CLOSE_FINAL = (15, 40)  # 이 시각 뒤의 오늘 값은 확정 종가로 본다
MAX_BODY = 40        # 한 번 실행에 받는 본문 수
KIND_LABEL = {'release_warn': '투자경고 해제 심사', 'release_risk': '투자위험 해제 심사', 'notice': '투자경고 지정 심사', 'risk_notice': '투자위험 지정 심사',
              'rewarn': '해제 뒤 재지정 심사', 'halt': '매매거래정지 심사'}


# ── 공시 받기 ──
def _classify(title):
    t = title.replace(' ', '')
    if t.startswith('[투자주의]투자경고종목지정해제및재지정예고'):
        return 'rewarn'
    if t.startswith('[투자주의]투자경고종목지정예고'):
        return 'notice'
    if t.startswith('투자위험종목지정예고') or t.startswith('[투자주의]투자위험종목지정예고'):
        return 'risk_notice'
    if t.startswith('투자위험종목지정') and '해제' not in t:
        return 'risk'
    if t.startswith('투자경고종목지정') and '해제' not in t and '예고' not in t:
        return 'warn'
    if t.startswith('매매거래정지예고'):
        return 'halt'
    return None


def body(acpt, raw=False):
    """KIND 공시 본문(표 글자 그대로). raw 면 줄바꿈·칸 맞춤 공백을 살린다(투자주의 공시는 고정폭 글자 표)"""
    t = requests.get(VIEW, params={'method': 'searchInitInfo', 'acptNo': acpt}, headers=UA, timeout=30).text
    m = re.search(r"option value='(\d+)\|Y'", t)
    if not m:
        raise RuntimeError('본문 번호 없음')
    c = requests.get(VIEW, params={'method': 'searchContents', 'docNo': m.group(1)}, headers=UA, timeout=30).text
    u = re.search(r"(https?://[^'\"]*\.htm)", c)
    if not u:
        raise RuntimeError('본문 주소 없음')
    b = requests.get(u.group(1), headers=UA, timeout=30)
    b.encoding = b.apparent_encoding
    s = re.sub(r'<style.*?</style>', '', b.text, flags=re.S)
    if raw:
        s = re.sub(r'(?i)<br\s*/?>|</p>|</tr>|</div>', '\n', s)
        s = html.unescape(re.sub(r'<[^>]+>', '', s)).replace('\xa0', ' ').replace('\r', '')
        return '\n'.join(x.rstrip() for x in s.split('\n'))
    return re.sub(r'[ \t　]+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s)))


def due(c, now):
    """공시 목록은 1시간에 한 번, 그리고 17:30·19:10·20:40 뒤 한 번씩(시장조치 공시는 저녁에 몰린다)"""
    if os.environ.get('MACRO_FORCE') or '--fetch' in sys.argv:
        return True
    row = c.execute("SELECT v FROM kv WHERE k='calc_dis_at'").fetchone()
    if not row:
        return True
    last = datetime.strptime(row[0], '%Y-%m-%d %H:%M')
    eves = [now.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in ((17, 30), (19, 10), (20, 40))]
    return any(now >= e > last for e in eves) or now - last >= timedelta(minutes=60)


def fetch_docs(c, now, listing=True):
    """시장조치 공시 목록 → alert_doc (listing 일 때만, 1시간에 한 번). 본문은 지금 살아 있을 수 있는 것만, 매 실행 MAX_BODY 건까지(한 번 받으면 다시 안 받음)"""
    import collect_alert as ca
    today = now.date()
    got = {}
    if not listing:
        return 0, _bodies(c, now)
    for term in TERMS:
        days = WARN_DAYS if TERMS[term] in ('warn', 'risk') else LIST_DAYS
        for ac, at, nm, c5, mk, _, title in ca.fetch_dis(term, (today - timedelta(days=days)).isoformat(), today.isoformat()):
            k = _classify(title)
            if k:
                got[ac] = (ac, at, nm, c5, mk, k, title)
        time.sleep(1.2)
    have = {r[0] for r in c.execute('SELECT acpt FROM alert_doc')}
    c.executemany('INSERT OR IGNORE INTO alert_doc (acpt, at, name, code5, market, kind, title) VALUES (?,?,?,?,?,?,?)', [v for k, v in got.items() if k not in have])
    c.execute("INSERT OR REPLACE INTO kv VALUES ('calc_dis_at', ?)", (now.strftime('%Y-%m-%d %H:%M'),))
    c.commit()
    return len(got), _bodies(c, now)


def _bodies(c, now):
    today = now.date()
    # 본문: 지정예고·재지정·정지예고는 최근 LIST_DAYS, 경고·위험 지정은 아직 해제 안 된 종목의 마지막 지정 공시만
    need = [r for r in c.execute("SELECT acpt, kind, name, at FROM alert_doc WHERE body IS NULL")]
    held = {r[0] for r in c.execute("SELECT name FROM alert_ev WHERE kind IN ('warn','risk') AND (end IS NULL OR end>?)", (today.isoformat(),))}
    cut = (today - timedelta(days=LIST_DAYS)).isoformat()
    want = [(at, a) for a, k, n, at in need if (k in ('warn', 'risk') and n in held) or (k not in ('warn', 'risk') and at[:10] >= cut)]
    want = [a for _, a in sorted(want, reverse=True)][:MAX_BODY]       # 새 공시부터, 한 번에 MAX_BODY 건(본문 하나에 3~5초 — 처음 실행은 여러 차례에 나눠 받는다)
    n_ok = 0
    for a in want:
        try:
            b = body(a)
            c.execute('UPDATE alert_doc SET body=?, rule=?, fetched=? WHERE acpt=?', (b, json.dumps(parse(b, c.execute('SELECT kind, at FROM alert_doc WHERE acpt=?', (a,)).fetchone()), ensure_ascii=False), now.strftime('%Y-%m-%d %H:%M'), a))
            n_ok += 1
            c.commit()
        except (requests.ConnectionError, requests.Timeout) as e:      # 접속이 안 되면 남은 본문도 안 된다 — 하나에 30초씩 기다리지 않고 다음 실행에 맡긴다
            print(f'alert_calc: 본문 받기 멈춤 {a} {type(e).__name__} — 남은 것은 다음 실행에')
            return n_ok
        except Exception as e:
            print(f'alert_calc: 본문 실패 {a} {type(e).__name__}: {str(e)[:80]}')
        time.sleep(0.8)
    return n_ok + fetch_caution(c, now)


def fetch_caution(c, now):
    """투자주의(1일 지정) — 목록은 collect_alert 가 alert_dis 에 쌓는다. 최근 이틀 공시의 본문을 고정폭 그대로 받는다"""
    days = [r[0] for r in c.execute("SELECT DISTINCT substr(at,1,10) d FROM alert_dis WHERE kind='caution' ORDER BY d DESC LIMIT 2")]
    if not days:
        return 0
    rows = c.execute(f"SELECT acpt, at, name, code5, market, title FROM alert_dis WHERE kind='caution' AND substr(at,1,10) IN ({','.join('?' * len(days))})", days).fetchall()
    c.executemany("INSERT OR IGNORE INTO alert_doc (acpt, at, name, code5, market, kind, title) VALUES (?,?,?,?,?,'caution',?)", rows)
    c.commit()
    want = [a for a, in c.execute(f"SELECT acpt FROM alert_doc WHERE kind='caution' AND body IS NULL AND substr(at,1,10) IN ({','.join('?' * len(days))}) ORDER BY at DESC", days)][:MAX_BODY]
    n = 0
    for a in want:
        try:
            b = body(a, raw=True)
            c.execute('UPDATE alert_doc SET body=?, rule=?, fetched=? WHERE acpt=?', (b, json.dumps(parse_caution(b), ensure_ascii=False), now.strftime('%Y-%m-%d %H:%M'), a))
            c.commit()
            n += 1
        except (requests.ConnectionError, requests.Timeout) as e:
            print(f'alert_calc: 투자주의 본문 받기 멈춤 {a} {type(e).__name__} — 남은 것은 다음 실행에')
            break
        except Exception as e:
            print(f'alert_calc: 투자주의 본문 실패 {a} {type(e).__name__}: {str(e)[:80]}')
        time.sleep(0.8)
    return n


def parse_caution(b):
    """투자주의 공시: 지정일·기간, 수치 표(고정폭 그대로), 지정 요건 항목, 5일·15일 지정 횟수 — 줄바꿈이 공시마다 달라 글 전체에서 자른다"""
    out = {'day': None, 'days': None, 'table': None, 'conds': [], 'notes': [], 'n5': None, 'n15': None, 'logic': ''}
    m = re.search(r'(\d{4})\.(\d{1,2})\.(\d{1,2})\s*일?\s*\((\d+)일간\)', b)
    if m:
        out['day'], out['days'] = f'{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}', int(m.group(4))
    i0 = re.search(r'번\s*호', b)
    i1 = re.search(r'※\s*지\s*정\s*요\s*건', b)
    i2 = re.search(r'※\s*시장경보제도', b)
    if i0 and i1 and i1.start() > i0.start():
        ind = i0.start() - (b.rfind('\n', 0, i0.start()) + 1)          # '번호' 앞 들여쓰기 — 다른 줄도 그만큼 당긴다
        tb = re.sub(r'[ \t]*(-{10,})[ \t]*\n?', lambda m: '\n' + m.group(1) + '\n', b[i0.start():i1.start()])
        lines = []
        for k, x in enumerate(y for y in tb.split('\n') if y.strip()):
            x = x.rstrip()
            lines.append(x.lstrip() if x.lstrip().startswith('-') else x[ind:] if k and x[:ind].strip() == '' else x.lstrip() if k else x)
        out['table'] = '\n'.join(lines)
        rows = [x for x in lines if re.match(r'\s*\d+\s+\S', x)]
        if rows:
            t = rows[0].split()
            if len(t) >= 2 and t[-1].isdigit() and t[-2].isdigit():
                out['n5'], out['n15'] = int(t[-2]), int(t[-1])
    if i1:
        req = re.sub(r'\s+', ' ', b[i1.end():i2.start() if i2 else len(b)]).strip()
        m = re.match(r'\(([^)]*)\)\s*', req)
        if m:
            out['logic'], req = m.group(1), req[m.end():]
        main, *notes = re.split(r'\s\*\s|^\*\s', req)
        out['conds'] = [x.strip() for x in re.split(r'(?:^|\s)(?=\d{1,2}\.\s)', main) if x.strip()]
        out['notes'] = [x.strip() for x in notes if x.strip()]
    return out


# ── 공시 본문 읽기 ──
CIRC = '①②③④⑤⑥⑦'


def _sections(b):
    """표의 칸: [(왼쪽 제목, 오른쪽 글)] — 줄이 이어지는 칸은 합친다"""
    out = []
    for line in b.splitlines():
        s = line.strip()
        if not s.startswith('|'):
            continue
        p = [x.strip() for x in s.strip('|').split('|')]
        if len(p) < 2:
            continue
        left, right = p[0], ' '.join(p[1:])
        if re.match(r'^\d+\.', left) or not out:
            out.append([left, right])
        else:
            out[-1][0] += (' ' + left) if left else ''
            out[-1][1] += ' ' + right
    return [(re.sub(r'\s+', ' ', a).strip(), re.sub(r'\s+', ' ', b_).strip()) for a, b_ in out]


def _ymd(m, d, base):
    """'12월 18일' → 날짜. 공시일보다 한참 앞이면 다음 해"""
    y = base.year
    x = date(y, m, d)
    return (date(y + 1, m, d) if (base - x).days > 180 else x).isoformat()


def _cond(t):
    t = t.strip()
    m = re.search(r'\(T-(\d+)\)\s*(?:의\s*)?종가(?:보다|\s*대비)\s*(\d+)\s*%\s*이상', t) or re.search(r'(\d+)일\s*전(?:날|일)?의?\s*종가보다\s*(\d+)\s*%\s*이상', t)
    if m and '기준으로 한' not in t:
        return {'t': 'rise', 'n': int(m.group(1)), 'pct': int(m.group(2)), 'text': t}
    if '15일' in t and ('가장 높은' in t or '최고가' in t):
        return {'t': 'max15', 'text': t}
    m = re.search(r'\(T-(\d+)\)을 기준으로 한.*?(\d+)\s*배', t)
    if m:
        return {'t': 'index', 'n': int(m.group(1)), 'mult': int(m.group(2)), 'text': t}
    if '시가총액 순위' in t and '100위' in t:
        return {'t': 'top100', 'text': t}
    m = re.search(r'1년간 초과 주가상승률이\s*(\d+)\s*%', t)
    if m:
        return {'t': 'excess1y', 'pct': int(m.group(1)), 'text': t}
    m = re.search(r'(지정|해제)\s*전일\s*\((\d+)월\s*(\d+)일\)\s*종가보다 높은', t)
    if m:
        return {'t': 'above', 'ref': m.group(1) + ' 전일', 'md': (int(m.group(2)), int(m.group(3))), 'text': t}
    if '관여율' in t or '계좌' in t or '어느 하나에 해당' in t:
        return {'t': 'account', 'text': t}
    return {'t': 'other', 'text': t}


def _blocks(s):
    """'[1] 단기급등(…) ① … ② … [2] …' → [{'name', 'conds'}]. [n] 이 없으면 묶음 하나"""
    s = s.split('*')[0]                       # '* 최초 판단일…' 앞까지
    parts = re.split(r'\[(\d)\]', s)
    raw = [('', parts[0])] if len(parts) == 1 else [(parts[i + 1], parts[i + 2]) for i in range(0, len(parts) - 2, 2)]
    out = []
    for _, txt in raw:
        name = re.match(r'\s*([^(①]*)', txt).group(1).strip() if len(parts) > 1 else ''
        cs = [x for x in re.split('[' + CIRC + ']', txt)[1:] if x.strip()]
        conds = [_cond(x) for x in cs]
        # '…주가상승률이 같은 기간 종합주가지수 상승률의 5배 이상' 은 ③ 하나 — 기준 일수가 앞 칸에 있어서 _cond 가 index 로 읽는다
        if conds:
            out.append({'name': name, 'conds': conds})
    return out


def parse(b, kind_at):
    kind, at = kind_at
    base = datetime.strptime(at[:10], '%Y-%m-%d').date()
    S = _sections(b)
    get = lambda *keys: next((r for l, r in S if any(k in l.replace(' ', '') for k in keys)), '')
    tgt = re.search(r'대상종목\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|', b)
    rule = {'target': tgt.group(1).strip() if tgt else None, 'class': tgt.group(2).strip() if tgt else None}
    d = re.search(r'(\d{4})년\s*(\d+)월\s*(\d+)일', get('지정일', '지정예고일', '정지예고일', '해제일') or '')
    rule['day'] = date(int(d.group(1)), int(d.group(2)), int(d.group(3))).isoformat() if d else None
    if kind in ('warn', 'risk'):
        sec = get('해제요건')
        rule['reason'] = get('지정사유')
        rule['halt'] = get('매매거래정지요건')
    elif kind == 'halt':
        sec = get('매매거래정지여부')
    elif kind == 'rewarn':
        sec = get('재지정여부')
    else:
        sec = get('지정여부', '매매거래정지')
        rule['reason'] = get('지정예고사유')
    rule['text'] = sec
    f = re.search(r'최초\s*판단일은\s*(\d+)월\s*(\d+)일', sec)
    rule['first'] = _ymd(int(f.group(1)), int(f.group(2)), base) if f else None
    e = re.search(r'\((\d{4})년\s*(\d+)월\s*(\d+)일까지\)', sec) or re.search(r'순연\s*\((\d{4})년\s*(\d+)월\s*(\d+)일까지\)', sec)
    rule['end'] = date(int(e.group(1)), int(e.group(2)), int(e.group(3))).isoformat() if e else None
    if kind == 'halt':
        m = re.search(r'\(D-(\d+)\)\s*종가\s*대비\s*(\d+)\s*%', sec)
        rule['blocks'] = [{'name': '정지 요건', 'conds': [{'t': 'rise', 'n': int(m.group(1)) if m else 2, 'pct': int(m.group(2)) if m else 40, 'text': sec[:120]},
                                                       {'t': 'above_pre_warn', 'text': '투자경고종목 지정전일 종가보다 높음'}]}]
        a = re.search(r'(\d+)월\s*(\d+)일\s*\(1일간\)', sec)
        rule['halt_day'] = _ymd(int(a.group(1)), int(a.group(2)), base) if a else None
    else:
        rule['blocks'] = _blocks(sec)
        for bl in rule['blocks']:
            for cd in bl['conds']:
                if cd['t'] == 'above':
                    cd['date'] = _ymd(*cd.pop('md'), base)
    # 해제요건은 '모두 해당하지 않을 경우 해제' — 묶음 하나, 조건 하나라도 해당하면 유지
    rule['logic'] = 'release' if kind in ('warn', 'risk') else 'designate'
    return rule


# ── 가격 ──
def tick(p):
    return 1 if p < 2000 else 5 if p < 5000 else 10 if p < 20000 else 50 if p < 50000 else 100 if p < 200000 else 500 if p < 500000 else 1000


def up_tick(x, strict=False):
    """x 이상(strict 면 x 초과)인 가장 낮은 호가"""
    t = tick(x)
    p = math.ceil(x / t - 1e-9) * t
    if strict and p <= x + 1e-9:
        p += tick(p)
    return int(p)


def down_tick(x, strict=False):
    """x 이하(strict 면 x 미만)인 가장 높은 호가"""
    t = tick(x)
    p = math.floor(x / t + 1e-9) * t
    if strict and p >= x - 1e-9:
        p -= tick(max(p - 1, 1))
    return int(p)


class Px:
    """종목 일봉(한국투자증권 30거래일 + 오래된 날은 kr_px) · 지수 · 시총 순위"""

    def __init__(self, c, now):
        self.c, self.now, self.cache = c, now, {}
        import market_alert_tg as m
        self.m = m
        self.today = now.date().isoformat()
        self.open_today = m.is_open(c, self.today)
        hm = (now.hour, now.minute)
        self.mode = 'closed' if not self.open_today else 'pre' if hm < (9, 0) else 'live' if hm < CLOSE_FINAL else 'final'
        self.idx = {}
        for nm, k, cd in (('ks', 'kr:kospi', '0001'), ('kq', 'kr:kosdaq', '1001')):
            s = dict(c.execute('SELECT date, value FROM series WHERE key=? AND date>=?', (k, (now.date() - timedelta(days=500)).isoformat())))
            if self.mode in ('live', 'final'):
                j = m.kis_get('inquire-index-price', 'FHPUP02100000', {'FID_COND_MRKT_DIV_CODE': 'U', 'FID_INPUT_ISCD': cd})
                if j:
                    s[self.today] = float(j['output']['bstp_nmix_prpr'])
            self.idx[nm] = s
        self._fut = None

    def future(self, n=25):
        """오늘(또는 다음 거래일)부터의 거래일 n개"""
        if self._fut is None:
            out, d = [], self.now.date()
            while len(out) < n:
                if d.weekday() < 5 and self.m.is_open(self.c, d.isoformat()):
                    out.append(d.isoformat())
                d += timedelta(days=1)
            self._fut = out
        return self._fut

    def closes(self, code):
        """[(날짜, 종가)] 거래가 있던 날만, 오래된 순. 오늘 줄은 장중이면 현재가"""
        if code in self.cache:
            return self.cache[code]
        rows = {d: v for d, v in self.c.execute('SELECT date, close FROM kr_px WHERE code=? AND volume>0 AND date>=? ORDER BY date', (code, (self.now.date() - timedelta(days=420)).isoformat()))}
        j = self.m.kis_get('inquire-daily-price', 'FHKST01010400', {'FID_COND_MRKT_DIV_CODE': 'J', 'FID_INPUT_ISCD': code, 'FID_PERIOD_DIV_CODE': 'D', 'FID_ORG_ADJ_PRC': '0'})
        for x in (j or {}).get('output', []):
            d = x.get('stck_bsop_date') or ''
            if len(d) == 8 and int(x.get('acml_vol') or 0) > 0 and float(x.get('stck_clpr') or 0) > 0:
                rows[f'{d[:4]}-{d[4:6]}-{d[6:]}'] = float(x['stck_clpr'])
        if self.mode in ('pre', 'closed'):
            rows.pop(self.today, None)
        out = sorted(rows.items())
        self.cache[code] = out
        return out

    def rank(self, code, d):
        """d 이전(포함) 가장 가까운 날의 시총 순위(코스피+코스닥)"""
        row = self.c.execute("SELECT max(date) FROM kr_px WHERE date<=? AND mcap>0", (d,)).fetchone()
        if not row or not row[0]:
            return None, None
        dd = row[0]
        r = self.c.execute("SELECT 1 + (SELECT count(*) FROM kr_px p2 JOIN kr_name n2 USING(code) WHERE p2.date=? AND n2.market IN ('KOSPI','KOSDAQ') AND p2.mcap > p.mcap) FROM kr_px p WHERE p.date=? AND p.code=?", (dd, dd, code)).fetchone()
        return (r[0] if r else None), dd

    def index_at(self, mk, d):
        s = self.idx.get(mk if mk in self.idx else 'kq', {})
        ks = [x for x in s if x <= d]
        return s[max(ks)] if ks else None


# ── 판정 ──
def evaluate(rule, kind, px, code, mk, extra):
    """rule 을 판단일 T 에 대입. 돌려주는 것: T, 조건별 필요 가격·현재 값·충족 여부, 결론(해제·유지·지정·미정)"""
    H = px.closes(code)
    if len(H) < 16:
        return {'error': '일봉이 부족하다(상장 직후이거나 한국투자증권 조회 실패)'}
    dates, cl = [d for d, _ in H], [v for _, v in H]
    fut = px.future()
    cur_day = px.today if px.mode in ('live', 'final') else fut[0]      # 지금 판단 대상이 되는 날
    T = max(cur_day, rule.get('first') or cur_day)
    if (datetime.strptime(cur_day, '%Y-%m-%d') - datetime.strptime(dates[-1], '%Y-%m-%d')).days > 10:
        return {'halted': True, 'last': cl[-1], 'last_day': dates[-1], 'T': T}       # 오래 거래가 없음 = 매매거래정지 중 (재개 뒤 거래일부터 다시 센다)
    if rule.get('end') and T > rule['end']:
        return {'expired': True}
    if kind == 'halt':
        T = rule.get('day') or T
        if T < cur_day:
            return {'expired': True}
    # T 의 위치: 일봉 안이면 그 자리, 앞날이면 마지막 줄 뒤로 거래일만큼(정지가 없다고 보고)
    if T in dates:
        t = dates.index(T)
    else:
        ahead = [d for d in fut if d > dates[-1]]
        t = len(dates) + (ahead.index(T) if T in ahead else len(ahead))
    p_T = cl[t] if t < len(cl) else None              # 판단일 값(장중이면 현재가, 확정 뒤면 종가, 앞날이면 없음)
    last = cl[-1]
    at = lambda i: cl[i] if 0 <= i < len(cl) else None
    prev_close = at(t - 1)
    limit_up = prev_close * 1.3 if prev_close else None
    blocks = []
    for bl in rule['blocks']:
        out, need_hi, need_lo, known, unknown_acc = [], [], [], True, False
        for cd in bl['conds']:
            ty, row = cd['t'], {'t': cd['t'], 'text': cd['text'][:90]}
            if ty == 'rise':
                b = at(t - cd['n'])
                row['label'] = f"T-{cd['n']} 종가 대비 {cd['pct']}% 이상"
                if b is None:
                    known = False
                    row['need'] = None
                else:
                    row['base'], row['base_day'] = b, dates[t - cd['n']]
                    row['need'] = b * (1 + cd['pct'] / 100)
                    (need_hi if rule['logic'] == 'designate' else need_lo).append(('ge', row['need']))
            elif ty == 'max15':
                w = cl[max(0, t - 14):min(t, len(cl))]
                row['label'] = '최근 15일 종가 중 최고가'
                if t - 14 < 0 or t > len(cl):
                    known = False
                    row['need'] = None
                else:
                    row['need'] = max(w)
                    row['base_day'] = dates[max(0, t - 14) + w.index(max(w))]
                    (need_hi if rule['logic'] == 'designate' else need_lo).append(('gt', row['need']))
            elif ty == 'index':
                b = at(t - cd['n'])
                bd = dates[t - cd['n']] if 0 <= t - cd['n'] < len(dates) else None
                i0, i1 = (px.index_at(mk, bd), px.index_at(mk, T if T <= px.today else px.today)) if bd else (None, None)
                row['label'] = f"T-{cd['n']} 뒤 상승률 ≥ 지수 상승률 × {cd['mult']}"
                if b is None or not i0 or not i1:
                    known = False
                    row['need'] = None
                else:
                    ri = i1 / i0 - 1
                    row['index_ret'] = round(ri * 100, 2)
                    row['need'] = b * (1 + max(ri * cd['mult'], -0.99)) if ri > 0 else None
                    row['note'] = '지수가 내려 늘 충족' if ri <= 0 else f"지수 {ri * 100:+.1f}% × {cd['mult']} = {ri * cd['mult'] * 100:+.1f}% 필요" + ('' if T <= px.today else ' (지수는 지금 값으로 추정)')
                    if row['need']:
                        need_hi.append(('ge', row['need']))
            elif ty == 'top100':
                rk, rd = px.rank(code, at(t - 1) and dates[t - 1] or dates[-1])
                row['label'] = '시총 100위 밖 (T-1)'
                row['rank'], row['rank_day'] = rk, rd
                row['ok'] = None if rk is None else rk > 100
                if row['ok'] is False:
                    need_hi.append(('never', None))
            elif ty == 'excess1y':
                d1 = (datetime.strptime(T, '%Y-%m-%d') - timedelta(days=365)).date().isoformat()
                old = [v for d, v in H if d <= d1]
                i0, i1 = px.index_at(mk, d1), px.index_at(mk, min(T, px.today))
                row['label'] = f"1년 초과 상승률(지수 대비) {cd['pct']}% 이상"
                if not old or not i0 or not i1:
                    known = False
                    row['need'] = None
                else:
                    row['need'] = old[-1] * (1 + cd['pct'] / 100 + (i1 / i0 - 1))
                    row['base'], row['base_day'] = old[-1], [d for d, v in H if d <= d1][-1]
                    need_hi.append(('ge', row['need']))
            elif ty == 'above':
                ref = dict(H).get(cd['date']) or (px.c.execute('SELECT close FROM kr_px WHERE code=? AND date=?', (code, cd['date'])).fetchone() or [None])[0]
                row['label'] = f"{cd['ref']}({cd['date'][5:].replace('-', '/')}) 종가 초과"
                row['need'] = ref
                if ref is None:
                    known = False
                else:
                    need_hi.append(('gt', ref))
            elif ty == 'above_pre_warn':
                ref = extra.get('pre_warn')
                row['label'] = '투자경고 지정 전일 종가 초과'
                row['need'] = ref
                if ref is None:
                    known = False
                else:
                    need_hi.append(('gt', ref))
            elif ty == 'account':
                row['label'] = '특정 계좌 관여율 (거래소 자료)'
                row['ok'] = None
                unknown_acc = True
            else:
                row['label'] = cd['text'][:40]
                row['ok'] = None
                unknown_acc = True
            if p_T is not None and row.get('need') is not None and 'ok' not in row:
                row['ok'] = p_T > row['need'] if ty in ('max15', 'above', 'above_pre_warn') else p_T >= row['need'] - 1e-9
            if ty == 'index' and row.get('need') is None and 'index_ret' in row:
                row['ok'] = True
            out.append(row)
        blk = {'name': bl['name'] or ('해제 요건' if rule['logic'] == 'release' else '지정 요건'), 'conds': out, 'account': unknown_acc}
        if rule['logic'] == 'designate':
            if any(k == 'never' for k, _ in need_hi):
                blk['price'] = None
                blk['why'] = '시총 100위 안이라 이 묶음으로는 지정되지 않는다'
            elif known and need_hi:
                blk['price'] = max(up_tick(v, strict=(k == 'gt')) for k, v in need_hi)
            else:
                blk['price'] = None
                blk['why'] = '판단일 기준 값이 아직 없다' if not known else None
            if blk.get('price') and limit_up and blk['price'] > limit_up:
                blk['why'] = f'상한가({up_tick(limit_up):,.0f}원 근처)로도 못 닿는다'
            if p_T is not None:
                oks = [r.get('ok') for r in out]
                blk['hit'] = False if any(o is False for o in oks) else (None if any(o is None for o in oks) else True)
        else:
            if known and need_lo:
                blk['price'] = min(down_tick(v, strict=(k == 'ge')) for k, v in need_lo)       # 이 값 이하면 해제
            else:
                blk['price'] = None
                blk['why'] = f'판단일({T[5:].replace("-", "/")})이 아직 멀어 기준 종가가 다 정해지지 않았다'
            if p_T is not None:
                oks = [r.get('ok') for r in out]
                blk['hit'] = True if any(o for o in oks) else (None if any(o is None for o in oks) else False)    # hit = 유지 조건 해당
        blocks.append(blk)
    # 결론
    res = {'T': T, 'T_known': p_T is not None, 'p_T': p_T, 'last': last, 'last_day': dates[-1], 'prev_close': prev_close, 'blocks': blocks,
           'apply': next((d for d in fut if d > T), None), 'first': rule.get('first'), 'end': rule.get('end')}
    if rule['logic'] == 'release':
        b = blocks[0]
        res['price'] = b.get('price')
        if p_T is not None and b.get('hit') is not None:
            res['result'] = 'keep' if b['hit'] else 'release'
    else:
        ps = [b['price'] for b in blocks if b.get('price') and not (b.get('why') or '').startswith('상한가')]
        res['price'] = min(ps) if ps else None
        res['account'] = any(b['account'] for b in blocks)
        if p_T is not None:
            hits = [b.get('hit') for b in blocks]
            res['result'] = 'designate' if any(h is True for h in hits) else ('unknown' if any(h is None for h in hits) else 'none')
            if res['result'] == 'designate' and all(b['account'] for b in blocks if b.get('hit')):
                res['result'] = 'unknown'
    ref = p_T if p_T is not None else last
    if res.get('price') and ref:
        res['dist'] = round((res['price'] / ref - 1) * 100, 1)
    return res


def items(c, px):
    """지금 살아 있는 조치 → 판정할 목록"""
    today = px.today
    rows = c.execute("SELECT acpt, at, name, code5, market, kind, title, rule FROM alert_doc WHERE rule IS NOT NULL AND kind!='caution' ORDER BY at").fetchall()
    import build_alert
    code_of = build_alert._codes(c)
    latest = {}
    for ac, at, nm, c5, mk, kind, title, rule in rows:
        r = json.loads(rule)
        tgt = re.search(r'\(([^)]+)\)\s*$', title)
        name = tgt.group(1) if tgt else nm
        latest.setdefault((name, kind), []).append((ac, at, mk, c5, r))
    held = {n: (k, s) for k, n, s in c.execute("SELECT kind, name, start FROM alert_ev WHERE kind IN ('warn','risk') AND start<=? AND (end IS NULL OR end>?) ORDER BY start", (today, today))}
    warn_start = {n: s for k, n, s in c.execute("SELECT kind, name, max(start) FROM alert_ev WHERE kind='warn' GROUP BY name")}
    out = []
    for (name, kind), docs in latest.items():
        ac, at, mk, c5, r = docs[-1]
        code = code_of(name, c5)
        if kind in ('warn', 'risk'):
            h = held.get(name)
            if not h or h[0] != kind:
                continue
            if r.get('day') and h[1] and r['day'] < h[1]:
                continue                                       # 지난 지정의 공시 — 지금 지정의 공시가 아직 없다
            k2 = 'release_' + kind
        elif kind == 'notice':
            if name in held or (r.get('end') and r['end'] < today):
                continue
            k2 = 'notice'
        elif kind == 'risk_notice':
            if held.get(name, ('',))[0] == 'risk' or (r.get('end') and r['end'] < today):
                continue
            k2 = 'risk_notice'
        elif kind == 'rewarn':
            if name in held or (r.get('end') and r['end'] < today):
                continue
            k2 = 'rewarn'
        else:
            if held.get(name, ('',))[0] != 'warn':
                continue
            k2 = 'halt'
        out.append({'kind': k2, 'name': name, 'code': code, 'market': mk, 'acpt': ac, 'at': at, 'rule': r, 'warn_start': warn_start.get(name)})
    # 지정 공시 본문이 없는 경고·위험 종목은 기본 해제 규칙(60%·100%·15일 최고가)으로
    have = {(x['name'], x['kind']) for x in out}
    for n, (k, s) in held.items():
        if ('release_' + k) not in [kk for nn, kk in have if nn == n]:
            mk = (c.execute('SELECT market, code5 FROM alert_ev WHERE name=? AND kind=? AND start=?', (n, k, s)).fetchone() or ('', None))
            first = None
            out.append({'kind': 'release_' + k, 'name': n, 'code': code_of(n, mk[1]), 'market': mk[0], 'acpt': None, 'at': s, 'default': True, 'warn_start': warn_start.get(n),
                        'rule': {'logic': 'release', 'day': s, 'first': first, 'blocks': [{'name': '해제 요건', 'conds': [
                            {'t': 'rise', 'n': 5, 'pct': 60, 'text': 'T-5 대비 60% 이상'}, {'t': 'rise', 'n': 15, 'pct': 100, 'text': 'T-15 대비 100% 이상'}, {'t': 'max15', 'text': '최근 15일 최고가'}]}]}})
    return out


def first_release(px, code, start, kind):
    """공시가 없을 때 최초 판단일: 지정일(위험은 다음 날)부터 그 종목 거래일로 10일째"""
    H = px.closes(code)
    ds = [d for d, _ in H] + [d for d in px.future() if not H or d > H[-1][0]]
    i = next((k for k, d in enumerate(ds) if d >= start), None)
    if i is None:
        return None
    i += 1 if kind == 'release_risk' else 0
    return ds[i + 9] if i + 9 < len(ds) else None


def compute(c, now):
    px = Px(c, now)
    out = []
    for it in items(c, px):
        if not it['code'] or it['market'] == 'kn':
            continue
        extra = {}
        if it['kind'] == 'halt' and it.get('warn_start'):
            H = px.closes(it['code'])
            pre = [v for d, v in H if d < it['warn_start']] or [r[0] for r in c.execute('SELECT close FROM kr_px WHERE code=? AND date<? ORDER BY date DESC LIMIT 1', (it['code'], it['warn_start']))]
            extra['pre_warn'] = pre[-1] if pre else None
        if it.get('default') and not it['rule'].get('first'):
            it['rule']['first'] = first_release(px, it['code'], it['at'][:10], it['kind'])
        try:
            r = evaluate(it['rule'], it['kind'], px, it['code'], it['market'], extra)
        except Exception as e:
            r = {'error': f'{type(e).__name__}: {e}'}
        if r.get('expired'):
            continue
        out.append({'kind': it['kind'], 'label': KIND_LABEL[it['kind']], 'name': it['name'], 'code': it['code'], 'market': {'ks': '코스피', 'kq': '코스닥'}.get(it['market'], it['market']),
                    'since': it['rule'].get('day') or it['at'][:10], 'link': LINK.format(it['acpt']) if it['acpt'] else None, 'default': it.get('default', False),
                    'reason': re.sub(r'\s+', ' ', (it['rule'].get('reason') or ''))[:160], **r})
    order = ['release_risk', 'release_warn', 'halt', 'risk_notice', 'notice', 'rewarn']
    out.sort(key=lambda x: (order.index(x['kind']), x.get('dist') if x.get('dist') is not None else 999))
    return px, out


def cautions(c, px, items):
    """판단일이 오늘 이후인 투자주의(1일 지정) — 없으면 가장 최근 지정일 것"""
    import build_alert
    code_of = build_alert._codes(c)
    rows = []
    for ac, at, nm, c5, mk, title, b in c.execute("SELECT acpt, at, name, code5, market, title, body FROM alert_doc WHERE kind='caution' AND body IS NOT NULL ORDER BY at DESC"):
        r = parse_caution(b)          # 본문에서 매번 다시 읽는다(해석을 고치면 바로 반영)
        tgt = re.search(r'\(([^)]+)\)\s*$', title)
        name = tgt.group(1) if tgt else nm
        reason = re.sub(r'^\s*[\[(]투자주의[\])]\s*', '', re.sub(r'\([^)]*\)\s*$', '', title)).strip()
        rows.append({'name': name, 'code': code_of(name, c5), 'market': {'ks': '코스피', 'kq': '코스닥'}.get(mk, mk), 'reason': reason,
                     'day': r.get('day') or at[:10], 'disclosed': at, 'link': LINK.format(ac), **{k: r.get(k) for k in ('days', 'conds', 'notes', 'logic', 'table', 'n5', 'n15')}})
    if not rows:
        return []
    cur = [x for x in rows if x['day'] >= px.today]
    if not cur:
        last = max(x['day'] for x in rows)
        cur = [x for x in rows if x['day'] == last]
    other = {}
    for x in items:
        other.setdefault(x['name'], []).append(x['label'])
    for x in cur:
        x['also'] = other.get(x['name'], [])
    cur.sort(key=lambda x: (x['day'], x['reason'], x['name']))
    return cur


def _release_day(ds, cl, i0, a, b):
    """i0 부터 날마다: T-5 대비 a·T-15 대비 b 이상 또는 15일 최고가면 유지, 셋 다 아니면 다음 거래일 해제"""
    for t in range(max(i0, 15), len(cl)):
        keep = cl[t] >= cl[t - 5] * (1 + a) - 1e-9 or cl[t] >= cl[t - 15] * (1 + b) - 1e-9 or cl[t] > max(cl[t - 14:t])
        if not keep:
            return ds[t + 1] if t + 1 < len(ds) else None
    return None


def check(c):
    """과거 투자경고 해제일을 규칙으로 다시 계산해 실제와 대조 (kr_px 종가, 전 종목이 들어 있는 2025-08 뒤만).
    문턱은 지정 공시마다 다르다(단기급등 지정 60%·100%, 불건전·중장기 지정 45%·75% 등) — 과거 공시 본문은 다 받지 않았으므로
    60·100 으로 맞으면 '일치', 안 맞고 45·75 로 맞으면 '문턱 차이로 설명됨'으로 센다. 위험으로 올라가며 끝난 경고는 뺀다."""
    full = [d for d, n in c.execute('SELECT date, count(*) FROM kr_px GROUP BY date') if n >= 2000]
    if not full:
        return None
    lo = full[0]
    import build_alert
    code_of = build_alert._codes(c)
    risk = {(n, s) for n, s in c.execute("SELECT name, start FROM alert_ev WHERE kind='risk'")}
    ev = c.execute("SELECT name, code5, start, end FROM alert_ev WHERE kind='warn' AND end IS NOT NULL AND start>=? ORDER BY start", (lo,)).fetchall()
    n = ok = alt = split = skip = 0
    bad = []
    for name, c5, s, e in ev:
        if (name, e) in risk:
            skip += 1
            continue
        cd = code_of(name, c5)
        H = c.execute('SELECT date, close FROM kr_px WHERE code=? AND volume>0 AND date>=? AND date<=? ORDER BY date',
                      (cd, (datetime.strptime(s, '%Y-%m-%d') - timedelta(days=40)).date().isoformat(), (datetime.strptime(e, '%Y-%m-%d') + timedelta(days=60)).date().isoformat())).fetchall() if cd else []
        ds, cl = [d for d, _ in H], [v for _, v in H]
        if s not in ds:
            skip += 1
            continue
        i0 = ds.index(s) + 9
        pred = _release_day(ds, cl, i0, 0.6, 1.0)
        if pred is None:
            skip += 1
            continue
        n += 1
        if pred == e:
            ok += 1
        elif _release_day(ds, cl, i0, 0.45, 0.75) == e:
            alt += 1
        elif any(b / a - 1 < -0.4 for a, b in zip(cl, cl[1:])):
            split += 1                     # 하루 −40% 넘는 날 = 액면분할·무상증자 권리락(kr_px 는 수정 전 종가)
        else:
            bad.append({'name': name, 'start': s, 'end': e, 'pred': pred})
    return {'since': lo, 'n': n, 'ok': ok, 'alt': alt, 'split': split, 'bad_n': len(bad), 'skip': skip, 'bad': bad[:20]}


def keep_last(c, msg=''):
    """한국투자증권 접속이 안 될 때: 값이 빈 판정을 새로 만들지 않고 마지막으로 성공한 계산을 다시 쓴다(화면의 기준 시각도 그때 것). msg 는 공시 받기 결과 — 같이 막혔으면 기록에 남긴다"""
    row = c.execute("SELECT v FROM kv WHERE k='alert_calc_last'").fetchone()
    if not row:
        print('alert_calc: 한국투자증권 접속 실패 — 남겨 둔 앞 계산이 없음')
        return 1
    built = json.loads(row[0])['built']
    (config.DATA / 'alert_calc.json').write_text(row[0], encoding='utf-8')
    store.log(c, 'alert_calc', False, f'{msg}한국투자증권 접속 실패 — {built} 계산을 그대로 씀')
    c.commit()
    print(f'alert_calc: 한국투자증권 접속 실패 — {built} 계산을 그대로 씀')
    return 0


def main():
    now = datetime.now(KST).replace(tzinfo=None)
    c = store.connect()
    c.executescript(SCHEMA)
    if '--check' in sys.argv:
        r = check(c)
        c.execute("INSERT OR REPLACE INTO kv VALUES ('calc_check', ?)", (json.dumps(r, ensure_ascii=False),))
        c.commit()
        print(json.dumps({k: v for k, v in r.items() if k != 'bad'}, ensure_ascii=False), *[f"  {b['name']} {b['start']}~{b['end']} 예상 {b['pred']}" for b in r['bad'][:10]], sep='\n')
        return 0
    msg = ''
    try:
        n_list, n_body = fetch_docs(c, now, listing=due(c, now))
        msg = f'공시 {n_list}건·본문 {n_body}건 새로 · ' if n_list or n_body else ''
    except Exception as e:
        msg = f'공시 받기 실패({type(e).__name__}) · '
        print(f'alert_calc: 공시 받기 실패 — {type(e).__name__}: {e}')
    import market_alert_tg as m
    try:
        px, out = compute(c, now)
        chk = c.execute("SELECT v FROM kv WHERE k='calc_check'").fetchone()
        data = {'built': now.strftime('%Y-%m-%d %H:%M'), 'mode': px.mode, 'today': px.today, 'next': px.future()[0] if px.future()[0] > px.today else px.future()[1],
                'items': out, 'caution': cautions(c, px, out), 'check': json.loads(chk[0]) if chk else None}
    except Exception:
        if not m.kis_down():
            raise
    if m.kis_down():
        return keep_last(c, msg if '실패' in msg else '')
    text = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    (config.DATA / 'alert_calc.json').write_text(text, encoding='utf-8')
    c.execute("INSERT OR REPLACE INTO kv VALUES ('alert_calc_last', ?)", (text,))
    n_dec = sum(1 for x in out if x.get('result') in ('release', 'designate'))
    store.log(c, 'alert_calc', True, f'{msg}종목 {len(out)} · {px.mode} · 판정 {n_dec}')
    c.commit()
    print(f'alert_calc: {msg}종목 {len(out)} ({px.mode})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
