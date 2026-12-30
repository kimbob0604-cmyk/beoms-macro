"""분 단위 시세 (계획의 P7, T0 박자). Render 무료 웹 서비스에서 혼자 돈다 — 이 폴더 밖의 파일과 DB, 비밀값을 쓰지 않는다.

  python3 live/server.py                 # http://localhost:10000/live.json
  PORT=8795 python3 live/server.py

요청이 올 때만 야후에서 받아 TTL(55초) 동안 기억한다. 아무도 화면을 열지 않으면 야후를 부르지 않는다.
무료 서버는 15분 동안 요청이 없으면 잠들고, 다시 깨는 데 1분쯤 걸린다(화면이 그동안 '깨우는 중'이라고 적는다).

야후가 주는 값은 출처마다 늦다(2026-12-30 확인): 환율과 비트코인은 바로, CME 선물은 10분, 한국 지수는 20분.
그래서 줄마다 그 값의 시각(t)을 같이 내보내고, 화면이 '몇 분 전 값'인지 적는다.

코스피와 코스닥은 한국투자증권에서 바로 받을 수 있다 — Render 환경 변수에 KIS_APP_KEY 와 KIS_APP_SECRET 을 넣으면 켜진다.
넣지 않으면 꺼져 있고 야후 값(20분 늦음)이 나간다. 열쇠와 토큰은 답과 기록 어디에도 싣지 않는다.

내보내는 것은 공개 시장 가격뿐이다(보유, 판정, 원장은 없다). 그래서 암호로 잠그지 않는다.
"""
import base64
import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

TTL = 55             # 초. 화면은 60초마다 묻는다 — 그보다 조금 짧게 잡아 매번 새 값이 나가게
DAILY_TTL = 1800     # 초. 전 거래일 종가(일봉)는 30분에 한 번만 다시 받는다
SPARK = 48           # 오늘 흐름 점 수(1분봉을 고르게 솎는다)
WORKERS = 8
# (열쇠, 야후 기호, 이름, 묶음, 소수 자리, diff). diff 면 변화를 %가 아니라 차이(bp)로 낸다. 묶음마다 네 개 — 화면 한 줄에 한 묶음이 들어간다
SYMS = [
    ('es', 'ES=F', 'S&P500 선물', '미국 선물', 2, False),
    ('nq', 'NQ=F', '나스닥100 선물', '미국 선물', 2, False),
    ('rty', 'RTY=F', '러셀2000 선물', '미국 선물', 1, False),
    ('vix', '^VIX', 'VIX', '미국 선물', 2, False),
    ('zt', 'ZT=F', '미 2년 국채선물', '금리', 3, False),
    ('zn', 'ZN=F', '미 10년 국채선물', '금리', 3, False),
    ('zb', 'ZB=F', '미 30년 국채선물', '금리', 2, False),
    ('tnx', '^TNX', '미 10년 금리', '금리', 3, True),
    ('dxy', 'DX-Y.NYB', '달러인덱스', '달러와 환율', 2, False),
    ('krw', 'KRW=X', '원/달러', '달러와 환율', 1, False),
    ('jpy', 'JPY=X', '엔/달러', '달러와 환율', 2, False),
    ('eur', 'EURUSD=X', '달러/유로', '달러와 환율', 4, False),      # 역외 위안(CNH=X)은 야후에 일봉이 없어 변화를 낼 수 없다(2026-12-30)
    ('wti', 'CL=F', 'WTI', '원자재와 크립토', 2, False),
    ('gold', 'GC=F', '금', '원자재와 크립토', 1, False),
    ('copper', 'HG=F', '구리', '원자재와 크립토', 3, False),
    ('btc', 'BTC-USD', '비트코인', '원자재와 크립토', 0, False),
    ('kospi', '^KS11', '코스피', '한국과 아시아', 2, False),
    ('kosdaq', '^KQ11', '코스닥', '한국과 아시아', 2, False),
    ('nikkei', '^N225', '닛케이225', '한국과 아시아', 0, False),
    ('hsi', '^HSI', '항셍', '한국과 아시아', 0, False),
]
KIS_URL = 'https://openapi.koreainvestment.com:9443'
KIS_IDX = {'kospi': '0001', 'kosdaq': '1001'}      # 국내업종 현재지수의 업종 코드
KIS_TIMEOUT = 6      # 초. 접속이 안 되면 오래 붙들지 않는다 — 야후 값이 대신 나간다
KIS_TOKEN_WAIT = 70  # 초. 토큰 발급은 1분에 한 번이다. 실패하면 그동안 다시 청하지 않는다
KIS_TOKEN_REST = 600 # 초. 방금 받은 토큰까지 거절되면 10분 쉰다(1분마다 토큰을 청하지 않는다)
KIS_REST = 300       # 초. 접속이 막히면 5분 쉰다(1분마다 6초씩 기다리게 하지 않는다)
KST = ZoneInfo('Asia/Seoul')
ORIGINS = [x.strip() for x in os.environ.get('LIVE_ORIGINS', 'https://kimbob0604-cmyk.github.io').split(',') if x.strip()]


def allowed(origin):
    """배포본과, 맥에서 띄운 로컬 화면만 브라우저에서 읽게 한다(가격은 공개 자료라 막는 것이 아니라 남의 화면이 끌어다 쓰지 않게)"""
    if not origin:
        return False
    if origin in ORIGINS:
        return True
    host = origin.split('://', 1)[-1].split(':', 1)[0]
    return origin.startswith('http://') and host in ('localhost', '127.0.0.1')


def thin(xs, n=SPARK):
    """긴 줄을 n 점으로 고르게 솎는다. 마지막 점은 꼭 넣는다"""
    if len(xs) <= n:
        return list(xs)
    step = (len(xs) - 1) / (n - 1)
    return [xs[round(i * step)] for i in range(n)]


def epoch(t):
    """야후 시각 → 초. yfinance 는 버전에 따라 숫자로도, 날짜 객체(Timestamp)로도 준다(2026-12-30 Render 에서 뒤쪽이 와서 전부 실패했다)"""
    if t is None:
        return None
    if hasattr(t, 'timestamp'):
        return int(t.timestamp())
    return int(t) or None


def prev_close(meta, daily):
    """전 거래일 종가. 값의 날짜(거래소 시간대)보다 앞선 마지막 일봉의 종가다.

    야후가 1분봉과 같이 주는 chartPreviousClose 는 선물과 환율에서 전 거래일 종가가 아니라 그날 0시 무렵 값이다
    (2026-12-30: S&P500 선물이 실제 -0.33% 인데 +0.01% 로 나왔다). 그래서 일봉에서 따로 고른다.
    크립토만 예외다 — 하루가 UTC 0시에 끝나 chartPreviousClose 가 곧 전일 종가이고, 야후 일봉은 하루씩 빠질 때가 있다.
    """
    if meta.get('instrumentType') == 'CRYPTOCURRENCY':
        return meta.get('chartPreviousClose')
    t = epoch(meta.get('regularMarketTime'))
    if not t:
        return None
    day = datetime.fromtimestamp(t, ZoneInfo(meta.get('exchangeTimezoneName') or 'UTC')).date().isoformat()
    older = [c for d, c in daily if d < day]
    return older[-1] if older else None


def row(meta, closes, prev, k, name, grp, dec, diff):
    """야후 응답 하나 → 화면 한 줄. 값이 없으면 None. 전일 종가를 모르면 변화는 비운다(틀린 숫자를 내지 않는다)"""
    px, t = meta.get('regularMarketPrice'), epoch(meta.get('regularMarketTime'))
    if px is None or not t:
        return None
    chg = None
    if prev:
        chg = (round((px - prev) * 100, 1) if diff else round((px / prev - 1) * 100, 2)) + 0.0      # diff 는 금리(%) → bp. + 0.0 은 -0.0 을 0.0 으로
    return {'k': k, 'name': name, 'grp': grp, 'px': round(float(px), dec), 'chg': chg, 'diff': diff, 'dec': dec, 't': int(t),
            's': [round(float(x), dec + 1) for x in thin(closes)]}


def token_exp(tok):
    """토큰(JWT) 안에 적힌 실제 만료 시각. 못 읽으면 None. 한국투자증권은 살아 있는 토큰을 다시 주면서 expires_in 은 24시간으로 답한다
    (collect_deriv.py 가 2026-12-30 에 같은 문제를 고쳤다)"""
    try:
        body = tok.split('.')[1]
        return float(json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)))['exp'])
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return None


def in_session(now):
    """한국 정규장 시간인가(평일 09:00~15:45). 공휴일은 모른다 — 그날은 값이 바뀌지 않아 나이가 저절로 늘어난다"""
    d = datetime.fromtimestamp(now, KST)
    return d.weekday() < 5 and (9, 0) <= (d.hour, d.minute) <= (15, 45)


def kis_http(method, path, headers=None, params=None, body=None):
    """한국투자증권 한 번 호출 → 응답(dict). 인터넷을 쓴다 — 시험에서는 바꿔 끼운다"""
    import requests
    return requests.request(method, KIS_URL + path, headers=headers, params=params, json=body, timeout=KIS_TIMEOUT).json()


class KisError(Exception):
    """한국투자증권이 거절한 까닭(서버가 준 글). 열쇠나 토큰은 들어가지 않는다"""


class KisExpired(KisError):
    """토큰이 죽었다는 답"""


class Kis:
    """코스피와 코스닥 지금 값. 열쇠가 없으면 꺼져 있다(아무것도 부르지 않는다).

    토큰은 프로세스가 사는 동안 한 번 받아 만료 10분 전까지 쓴다. 서버가 잠들었다 깨면 새로 청하는데,
    한국투자증권은 살아 있는 토큰이 있으면 그것을 다시 준다(다른 수집이 쓰는 토큰을 죽이지 않는다).
    """

    def __init__(self, key='', secret='', http=kis_http, clock=time.time):
        self.key, self.secret, self.http, self.clock = (key or '').strip(), (secret or '').strip(), http, clock
        self.tok, self.exp, self.hold, self.rest, self.bad = None, 0, 0, 0, 0
        self.seen = {}                         # 열쇠 → (값, 그 값을 처음 본 시각)
        self.state = 'on' if self.on else 'off'

    @classmethod
    def from_env(cls):
        return cls(os.environ.get('KIS_APP_KEY', ''), os.environ.get('KIS_APP_SECRET', ''))

    @property
    def on(self):
        return bool(self.key and self.secret)

    def token(self):
        now = self.clock()
        if self.tok and now < self.exp - 600:
            return self.tok
        if now < self.hold:
            raise KisError('토큰을 방금 청했다(1분에 한 번)')
        self.hold = now + KIS_TOKEN_WAIT
        j = self.http('POST', '/oauth2/tokenP', body={'grant_type': 'client_credentials', 'appkey': self.key, 'appsecret': self.secret})
        tok = j.get('access_token')
        if not tok:
            raise KisError(f"토큰 발급 실패: {str(j.get('error_description') or j.get('msg1') or '')[:80]}")
        self.tok, self.exp = tok, min(x for x in (now + int(j.get('expires_in') or 86400), token_exp(tok)) if x)
        return tok

    def quote(self, code):
        """(지금 값, 전 거래일 종가). 전일 대비의 부호는 따로 오는 부호 코드로 정한다(1 상한, 2 상승, 3 보합, 4 하한, 5 하락)"""
        h = {'authorization': f'Bearer {self.token()}', 'appkey': self.key, 'appsecret': self.secret, 'custtype': 'P', 'tr_id': 'FHPUP02100000'}
        j = self.http('GET', '/uapi/domestic-stock/v1/quotations/inquire-index-price', headers=h,
                      params={'FID_COND_MRKT_DIV_CODE': 'U', 'FID_INPUT_ISCD': code})
        if j.get('rt_cd') != '0':
            if 'token' in str(j.get('msg1', '')).lower() or j.get('msg_cd') in ('EGW00121', 'EGW00123'):
                self.tok, self.bad = None, self.bad + 1        # 죽은 토큰은 버린다
                if self.bad >= 2:              # 새로 받은 것까지 거절됐다
                    self.hold = self.clock() + KIS_TOKEN_REST
                raise KisExpired(str(j.get('msg1') or j.get('msg_cd'))[:80])
            raise KisError(str(j.get('msg1') or j.get('msg_cd') or '거절')[:80])
        o = j.get('output') or {}
        px, d = float(o['bstp_nmix_prpr']), float(o['bstp_nmix_prdy_vrss'])
        sign = str(o.get('prdy_vrss_sign', ''))
        d = abs(d) if sign in ('1', '2') else -abs(d) if sign in ('4', '5') else d
        if px <= 0:
            raise KisError('값 없음')
        self.bad = 0
        return px, px - d

    def fetch(self):
        """{열쇠: (값, 전일 종가)}. 꺼져 있거나 못 받으면 빈 것 — 예외를 내지 않는다. 까닭은 state 와 기록에만"""
        if not self.on:
            return {}
        if self.clock() < self.rest:
            return {}
        out, why = {}, ''
        for k, code in KIS_IDX.items():
            try:
                try:
                    out[k] = self.quote(code)
                except KisExpired:             # 새 토큰으로 한 번만 다시 묻는다
                    out[k] = self.quote(code)
            except KisError as e:
                why = str(e)
            except Exception as e:             # 접속 실패와 시간 초과 — 나머지를 부르지 않고 쉰다. 예외 글은 싣지 않는다(주소와 머리말이 섞일 수 있다)
                why, self.rest = f'접속 실패({type(e).__name__})', self.clock() + KIS_REST
                break
        state = 'ok' if len(out) == len(KIS_IDX) else 'fail'
        if why and (state, why) != getattr(self, 'said', None):
            print(f'live: 한국투자증권 {len(out)}/{len(KIS_IDX)} — {why}', flush=True)
        self.said, self.state = (state, why), state
        return out

    def stamp(self, k, px, yahoo_t):
        """값의 시각. 응답에 시각이 없어, 값이 바뀐 것을 본 때를 적는다. 처음 본 값은 장중이면 지금, 장 밖이면 야후가 적은 시각이다"""
        now, old = int(self.clock()), self.seen.get(k)
        if old and old[0] == px:
            return old[1]
        t = now if (old or in_session(now)) else (yahoo_t or now)
        self.seen[k] = (px, t)
        return t


def kis_row(base, px, prev, t, k, name, grp, dec):
    """한국투자증권 값 → 화면 한 줄. 오늘 흐름은 야후 줄(20분 늦다) 끝에 지금 값을 붙인다. rt 는 '바로 받은 값' 표시다"""
    s = list((base or {}).get('s') or [])[-(SPARK - 1):] + [round(px, dec + 1)]
    chg = round((px / prev - 1) * 100, 2) + 0.0 if prev else None
    return {'k': k, 'name': name, 'grp': grp, 'px': round(px, dec), 'chg': chg, 'diff': False, 'dec': dec, 't': int(t), 's': s, 'rt': True}


def fetch_one(sym):
    """(meta, 오늘 1분 종가들). 인터넷을 쓴다 — 시험에서는 바꿔 끼운다"""
    import yfinance as yf
    t = yf.Ticker(sym)
    h = t.history(period='1d', interval='1m', timeout=10)
    closes = [float(x) for x in h['Close'].dropna().tolist()] if len(h) else []
    return dict(t.history_metadata or {}), closes


def fetch_daily(sym):
    """[(날짜, 종가)] 최근 일봉, 오래된 순. 날짜는 거래소 시간대 기준. 인터넷을 쓴다"""
    import yfinance as yf
    h = yf.Ticker(sym).history(period='7d', interval='1d', timeout=10)
    return [(x.date().isoformat(), float(v)) for x, v in h['Close'].dropna().items()]


class Live:
    """마지막으로 받은 것을 TTL 동안 그대로 준다. 한 종목이 실패하면 그 줄만 앞의 값을 남기고, 전부 실패하면 앞의 것을 통째로 준다"""

    def __init__(self, fetch=fetch_one, daily=fetch_daily, clock=time.time, kis=None):
        self.fetch, self.fetch_daily, self.clock = fetch, daily, clock
        self.kis = kis or Kis(clock=clock)     # 따로 주지 않으면 꺼진 것 — 환경의 열쇠는 main 에서만 읽는다(시험이 실제 서버를 부르지 않게)
        self.lock = threading.Lock()
        self.rows, self.tried, self.got, self.fail, self.why = {}, 0, 0, [], {}
        self.base = {}                         # 야후가 준 줄. 한국투자증권 줄은 이 위에 덮는다
        self.daily = {}                        # 기호 → (받은 시각, 일봉)

    def daily_for(self, sym):
        at, rows = self.daily.get(sym, (0, []))
        if self.clock() - at >= DAILY_TTL:
            try:
                rows = self.fetch_daily(sym)
            except Exception:
                pass                           # 못 받으면 앞의 일봉을 그대로 쓴다(없으면 변화가 빈다)
            self.daily[sym] = (self.clock(), rows)
        return rows

    def refresh(self):
        def one(s):
            try:
                meta, closes = self.fetch(s[1])
                return s[0], row(meta, closes, prev_close(meta, self.daily_for(s[1])), s[0], *s[2:])
            except Exception as e:
                return s[0], f'{type(e).__name__}: {str(e)[:160]}'
        with ThreadPoolExecutor(WORKERS) as ex:
            now_kr = ex.submit(self.kis.fetch)                                         # 야후와 같이 받는다(기다리는 시간이 더해지지 않게)
            res = list(ex.map(one, SYMS))
            now_kr = now_kr.result()
        good = {k: r for k, r in res if isinstance(r, dict)}
        self.why = {k: r or '값 없음' for k, r in res if not isinstance(r, dict)}      # 까닭은 기록과 503 답에만 싣는다
        self.base.update(good)
        for k, name, grp, dec in ((s[0], s[2], s[3], s[4]) for s in SYMS if s[0] in KIS_IDX):
            b, old = self.base.get(k), self.rows.get(k)
            if k in now_kr:
                px, prev = now_kr[k]
                good[k] = kis_row(b, px, prev, self.kis.stamp(k, round(px, dec), b and b['t']), k, name, grp, dec)
                self.why.pop(k, None)          # 야후가 빠져도 한국투자증권이 주면 받은 것이다
            elif old and old.get('rt') and (not b or old['t'] >= b['t']):
                good.pop(k, None)              # 이번에 못 받았으면 앞의 바로 받은 값을 남긴다(20분 전 야후 값으로 되돌리지 않는다)
        self.fail = list(self.why)
        self.rows.update(good)
        if good:
            self.got = int(self.clock())
        if self.why:
            k, w = next(iter(self.why.items()))
            print(f'live: {len(self.why)}/{len(SYMS)}개 못 받음 — {k}: {w}', flush=True)
        return len(good)

    def snapshot(self):
        with self.lock:                        # 동시에 온 요청은 한 번만 받는다
            now = self.clock()
            if now - self.tried >= TTL:
                self.tried = now               # 실패해도 TTL 동안은 다시 두드리지 않는다
                self.refresh()
            if not self.rows:
                return None
            return {'at': self.got, 'now': int(now), 'ttl': TTL, 'src': '야후, 한국투자증권' if self.kis.state == 'ok' else '야후',
                    'kis': self.kis.state, 'fail': self.fail,
                    'rows': [self.rows[s[0]] for s in SYMS if s[0] in self.rows]}


LIVE = Live()


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, kind='application/json; charset=utf-8'):
        b = body if isinstance(body, bytes) else body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Vary', 'Origin')
        o = self.headers.get('Origin')
        if allowed(o):
            self.send_header('Access-Control-Allow-Origin', o)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(b)

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path == '/live.json':
            snap = LIVE.snapshot()
            if snap is None:
                return self.send(503, json.dumps({'error': '시세를 아직 받지 못했다', 'fail': LIVE.fail, 'why': LIVE.why}, ensure_ascii=False))
            return self.send(200, json.dumps(snap, ensure_ascii=False, separators=(',', ':')))
        if path in ('/', '/healthz'):          # 깨우기와 상태 확인 — 야후를 부르지 않는다
            return self.send(200, 'ok\n', 'text/plain; charset=utf-8')
        return self.send(404, 'not found\n', 'text/plain; charset=utf-8')

    do_HEAD = do_GET

    def log_message(self, fmt, *args):         # 요청 기록은 Render 가 따로 남긴다
        pass


def main():
    logging.getLogger('yfinance').setLevel(logging.CRITICAL)
    LIVE.kis = Kis.from_env()
    port = int(os.environ.get('PORT', '10000'))
    kr = '한국투자증권' if LIVE.kis.on else '야후(열쇠 없음)'
    print(f'live: {port} 포트에서 듣는다 · 종목 {len(SYMS)}개 · 기억 {TTL}초 · 한국 지수 {kr}', flush=True)
    ThreadingHTTPServer(('0.0.0.0', port), Handler).serve_forever()


if __name__ == '__main__':
    main()
