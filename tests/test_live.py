"""분 단위 시세 서비스(live/server.py): 전일 종가 고르기, 기억하기, 일부 실패, 브라우저 허용 출처 (인터넷을 쓰지 않는다)"""
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'live'))
import server

T0 = 1798603054          # 2026-12-29 22:57 뉴욕 = 12-30 12:57 서울
DAILY = [('2026-12-24', 7494.25), ('2026-12-28', 7480.25), ('2026-12-29', 7455.5)]


def meta(px=7455.5, t=T0, tz='America/New_York', kind='FUTURE', chart_prev=7455.0):
    return {'regularMarketPrice': px, 'regularMarketTime': t, 'exchangeTimezoneName': tz, 'instrumentType': kind, 'chartPreviousClose': chart_prev}


class Clock:
    def __init__(self):
        self.t = T0 + 600

    def __call__(self):
        return self.t


class PrevClose(unittest.TestCase):
    def test_future_uses_last_daily_bar_before_the_quote_day(self):
        """야후 메타의 chartPreviousClose(7455.0, 0시 무렵 값)가 아니라 전 거래일 일봉(7480.25)"""
        self.assertEqual(server.prev_close(meta(), DAILY), 7480.25)

    def test_quote_day_follows_exchange_timezone(self):
        """같은 시각이 서울에서는 12-30 이다 → 12-29 일봉이 전일"""
        self.assertEqual(server.prev_close(meta(tz='Asia/Seoul', kind='INDEX'), DAILY), 7455.5)

    def test_crypto_uses_chart_previous_close(self):
        self.assertEqual(server.prev_close(meta(kind='CRYPTOCURRENCY', chart_prev=48033.7), [('2026-12-28', 48965.0)]), 48033.7)

    def test_time_may_come_as_a_date_object(self):
        """Render 에 깔린 yfinance 는 regularMarketTime 을 숫자가 아니라 날짜 객체로 줬다"""
        from datetime import datetime, timezone
        m = meta(t=datetime.fromtimestamp(T0, timezone.utc))
        self.assertEqual(server.prev_close(m, DAILY), 7480.25)
        self.assertEqual(server.row(m, [], 7480.25, 'es', 'n', 'g', 2, False)['t'], T0)

    def test_no_older_bar_means_unknown(self):
        self.assertIsNone(server.prev_close(meta(), [('2026-12-29', 7455.5)]))
        self.assertIsNone(server.prev_close(meta(), []))


class Row(unittest.TestCase):
    def test_percent_and_spark(self):
        r = server.row(meta(), list(range(500)), 7480.25, 'es', 'S&P500 선물', '미국 선물', 2, False)
        self.assertEqual((r['px'], r['chg'], r['t']), (7455.5, -0.33, T0))
        self.assertEqual(len(r['s']), server.SPARK)
        self.assertEqual((r['s'][0], r['s'][-1]), (0, 499))

    def test_rate_change_is_in_bp(self):
        r = server.row(meta(px=5.064), [], 5.036, 'tnx', '미 10년 금리', '금리', 3, True)
        self.assertEqual(r['chg'], 2.8)

    def test_unknown_prev_leaves_change_empty(self):
        self.assertIsNone(server.row(meta(), [], None, 'es', 'n', 'g', 2, False)['chg'])

    def test_no_negative_zero(self):
        r = server.row(meta(px=100.0), [], 100.0001, 'zt', 'n', 'g', 3, False)
        self.assertEqual(str(r['chg']), '0.0')

    def test_no_price_is_no_row(self):
        self.assertIsNone(server.row({'regularMarketTime': T0}, [], 1.0, 'es', 'n', 'g', 2, False))


class Cache(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.fetch = mock.Mock(side_effect=lambda sym: (meta(), [1.0, 2.0]))
        self.daily = mock.Mock(side_effect=lambda sym: DAILY)
        self.live = server.Live(self.fetch, self.daily, self.clock)

    def test_second_request_within_ttl_does_not_fetch(self):
        a = self.live.snapshot()
        self.clock.t += 30
        b = self.live.snapshot()
        self.assertEqual(self.fetch.call_count, len(server.SYMS))
        self.assertEqual(len(a['rows']), len(server.SYMS))
        self.assertEqual(a['at'], b['at'])
        self.assertEqual(b['now'] - a['now'], 30)

    def test_fetches_again_after_ttl_but_daily_only_every_30_minutes(self):
        self.live.snapshot()
        self.clock.t += server.TTL + 1
        self.live.snapshot()
        self.assertEqual(self.fetch.call_count, 2 * len(server.SYMS))
        self.assertEqual(self.daily.call_count, len(server.SYMS))
        self.clock.t += server.DAILY_TTL
        self.live.snapshot()
        self.assertEqual(self.daily.call_count, 2 * len(server.SYMS))

    def test_one_symbol_failing_keeps_its_last_row(self):
        first = self.live.snapshot()
        self.fetch.side_effect = lambda sym: (_ for _ in ()).throw(TimeoutError()) if sym == 'ES=F' else (meta(px=1.0), [])
        self.clock.t += server.TTL + 1
        snap = self.live.snapshot()
        self.assertEqual(snap['fail'], ['es'])
        rows = {r['k']: r for r in snap['rows']}
        self.assertEqual(rows['es'], first['rows'][0])
        self.assertEqual(rows['nq']['px'], 1.0)

    def test_all_failing_serves_last_and_waits_ttl(self):
        first = self.live.snapshot()
        self.fetch.side_effect = ConnectionError('막힘')
        self.clock.t += server.TTL + 1
        snap = self.live.snapshot()
        self.assertEqual(snap['at'], first['at'])
        self.assertEqual(len(snap['fail']), len(server.SYMS))
        n = self.fetch.call_count
        self.clock.t += 10
        self.live.snapshot()
        self.assertEqual(self.fetch.call_count, n)       # 실패해도 TTL 안에는 다시 두드리지 않는다

    def test_nothing_yet_is_none(self):
        self.fetch.side_effect = ConnectionError('막힘')
        self.assertIsNone(self.live.snapshot())

    def test_daily_failure_leaves_change_empty_not_wrong(self):
        self.daily.side_effect = ConnectionError('막힘')
        self.assertTrue(all(r['chg'] is None for r in self.live.snapshot()['rows']))


class Http(unittest.TestCase):
    def setUp(self):
        live = server.Live(lambda sym: (meta(), [1.0]), lambda sym: DAILY, Clock())
        p = mock.patch.object(server, 'LIVE', live)
        p.start()
        self.addCleanup(p.stop)
        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.base = f'http://127.0.0.1:{self.srv.server_address[1]}'

    def get(self, path, origin=None):
        req = urllib.request.Request(self.base + path, headers={'Origin': origin} if origin else {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def test_live_json(self):
        code, h, body = self.get('/live.json', 'https://kimbob0604-cmyk.github.io')
        j = json.loads(body)
        self.assertEqual(code, 200)
        self.assertEqual(h['Access-Control-Allow-Origin'], 'https://kimbob0604-cmyk.github.io')
        self.assertEqual(h['Cache-Control'], 'no-store')
        self.assertEqual([r['k'] for r in j['rows']], [s[0] for s in server.SYMS])
        self.assertEqual(set(j['rows'][0]), {'k', 'name', 'grp', 'px', 'chg', 'diff', 'dec', 't', 's'})

    def test_only_known_origins_get_the_browser_header(self):
        self.assertEqual(self.get('/live.json', 'http://localhost:8794')[1]['Access-Control-Allow-Origin'], 'http://localhost:8794')
        for o in ('https://evil.example', 'https://kimbob0604-cmyk.github.io.evil.example', 'https://localhost:8794', None):
            self.assertIsNone(self.get('/live.json', o)[1]['Access-Control-Allow-Origin'], o)

    def test_health_does_not_fetch_and_unknown_is_404(self):
        with mock.patch.object(server.LIVE, 'snapshot') as snap:
            self.assertEqual(self.get('/healthz')[0], 200)
            self.assertEqual(self.get('/nope')[0], 404)
        snap.assert_not_called()

    def test_503_before_first_data(self):
        with mock.patch.object(server, 'LIVE', server.Live(mock.Mock(side_effect=ConnectionError()), lambda s: [], Clock())):
            code, _, body = self.get('/live.json')
        self.assertEqual(code, 503)
        self.assertIn('error', json.loads(body))

    def test_groups_are_four_each(self):
        from collections import Counter
        self.assertEqual(set(Counter(s[3] for s in server.SYMS).values()), {4})
        self.assertEqual(len({s[0] for s in server.SYMS}), len(server.SYMS))


KEY, SECRET = 'app-key-for-test', 'app-secret-for-test'


def jwt(exp):
    import base64
    body = base64.urlsafe_b64encode(json.dumps({'exp': exp}).encode()).decode().rstrip('=')
    return f'h.{body}.sig'


class FakeKis:
    """한국투자증권 흉내. 부른 것을 적어 둔다"""

    def __init__(self, clock):
        self.clock, self.calls = clock, []
        self.px = {'0001': ('5143.08', '-95.33', '5'), '1001': ('771.70', '9.90', '2')}
        self.tok, self.token_ok, self.down, self.dead = jwt(T0 + 80000), True, False, set()

    def __call__(self, method, path, headers=None, params=None, body=None):
        self.calls.append((method, path, headers, params, body))
        if self.down:
            raise ConnectionError(f'max retries exceeded appkey={KEY}')
        if path == '/oauth2/tokenP':
            return {'access_token': self.tok, 'expires_in': 86400} if self.token_ok else {'error_description': '유효하지 않은 AppKey입니다.'}
        if headers['authorization'].split(' ', 1)[1] in self.dead:
            return {'rt_cd': '1', 'msg_cd': 'EGW00123', 'msg1': '기간이 만료된 token 입니다.'}
        px, d, sign = self.px[params['FID_INPUT_ISCD']]
        return {'rt_cd': '0', 'output': {'bstp_nmix_prpr': px, 'bstp_nmix_prdy_vrss': d, 'prdy_vrss_sign': sign}}

    def count(self, path):
        return sum(1 for c in self.calls if path in c[1])


class KisQuote(unittest.TestCase):
    """코스피와 코스닥을 한국투자증권에서 바로 받는 길"""

    def setUp(self):
        self.clock = Clock()
        self.http = FakeKis(self.clock)
        self.kis = server.Kis(KEY, SECRET, self.http, self.clock)

    def test_off_without_keys_and_calls_nothing(self):
        kis = server.Kis('', '', self.http, self.clock)
        self.assertEqual(kis.fetch(), {})
        self.assertEqual((kis.state, self.http.calls), ('off', []))
        self.assertEqual(server.Kis(KEY, '  ', self.http, self.clock).state, 'off')

    def test_live_default_is_off_even_when_env_has_keys(self):
        with mock.patch.dict('os.environ', {'KIS_APP_KEY': KEY, 'KIS_APP_SECRET': SECRET}):
            self.assertFalse(server.Live(lambda s: (meta(), []), lambda s: DAILY, self.clock).kis.on)
            self.assertTrue(server.Kis.from_env().on)

    def test_price_and_previous_close(self):
        out = self.kis.fetch()
        self.assertEqual(self.kis.state, 'ok')
        self.assertAlmostEqual(out['kospi'][0], 5143.08)
        self.assertAlmostEqual(out['kospi'][1], 5238.41)       # 하락(5): 전일 종가는 지금 값보다 높다
        self.assertAlmostEqual(out['kosdaq'][1], 761.80)       # 상승(2)
        get = [c for c in self.http.calls if c[0] == 'GET'][0]
        self.assertEqual(get[1], '/uapi/domestic-stock/v1/quotations/inquire-index-price')
        self.assertEqual(get[2]['tr_id'], 'FHPUP02100000')
        self.assertEqual(get[3], {'FID_COND_MRKT_DIV_CODE': 'U', 'FID_INPUT_ISCD': '0001'})

    def test_sign_code_wins_over_the_sign_of_the_number(self):
        self.http.px['0001'] = ('5143.08', '95.33', '5')       # 하락인데 숫자는 부호 없이 왔다
        self.http.px['1001'] = ('771.70', '-9.90', '2')        # 상승인데 숫자에 - 가 붙었다
        out = self.kis.fetch()
        self.assertAlmostEqual(out['kospi'][1], 5238.41)
        self.assertAlmostEqual(out['kosdaq'][1], 761.80)

    def test_token_is_asked_once_and_reused(self):
        for _ in range(5):
            self.kis.fetch()
            self.clock.t += 60
        self.assertEqual(self.http.count('tokenP'), 1)
        self.assertEqual(self.http.count('inquire-index-price'), 10)

    def test_real_expiry_inside_the_token_is_used(self):
        self.http.tok = jwt(self.clock.t + 3600)               # 답은 24시간이라는데 토큰은 한 시간 뒤 죽는다
        self.kis.fetch()
        self.clock.t += 3600 - 500
        self.kis.fetch()
        self.assertEqual(self.http.count('tokenP'), 2)

    def test_failed_token_is_not_asked_again_within_a_minute(self):
        self.http.token_ok = False
        self.assertEqual(self.kis.fetch(), {})
        self.assertEqual(self.kis.state, 'fail')
        self.clock.t += 60
        self.kis.fetch()
        self.assertEqual(self.http.count('tokenP'), 1)
        self.clock.t += 20
        self.http.token_ok = True
        self.assertEqual(len(self.kis.fetch()), 2)
        self.assertEqual(self.http.count('tokenP'), 2)

    def test_dead_token_is_replaced_within_the_same_fetch(self):
        self.kis.fetch()
        self.http.dead.add(self.http.tok)                      # 적힌 만료보다 먼저 죽었다
        self.http.tok = jwt(T0 + 90000)
        self.clock.t += 120
        self.assertEqual(len(self.kis.fetch()), 2)
        self.assertEqual(self.http.count('tokenP'), 2)

    def test_fresh_token_rejected_too_rests_ten_minutes(self):
        self.kis.fetch()
        self.http.dead.add(self.http.tok)
        self.clock.t += 120
        self.assertEqual(self.kis.fetch(), {})                 # 다시 받은 것도 죽은 토큰이다
        self.assertEqual(self.http.count('tokenP'), 2)
        for _ in range(8):
            self.clock.t += 60
            self.kis.fetch()
        self.assertEqual(self.http.count('tokenP'), 2)         # 8분 동안 다시 청하지 않는다
        self.http.dead.clear()
        self.clock.t += 180
        self.assertEqual(len(self.kis.fetch()), 2)
        self.assertEqual(self.http.count('tokenP'), 3)

    def test_connection_failure_rests_five_minutes(self):
        self.http.down = True
        self.assertEqual(self.kis.fetch(), {})
        n = len(self.http.calls)                               # 토큰 한 번에서 멈췄다 — 두 번째 지수는 부르지 않는다
        self.assertEqual(n, 1)
        self.clock.t += 120
        self.kis.fetch()
        self.assertEqual(len(self.http.calls), n)
        self.http.down = False
        self.clock.t += 200
        self.assertEqual(len(self.kis.fetch()), 2)

    def test_stamp_is_when_the_value_was_seen_to_change(self):
        t0 = self.clock.t
        self.assertEqual(self.kis.stamp('kospi', 5143.08, t0 - 1200), t0)        # 장중 첫 값은 지금
        self.clock.t += 60
        self.assertEqual(self.kis.stamp('kospi', 5143.08, t0 - 1140), t0)        # 안 바뀌면 그대로(공휴일이면 나이가 늘어난다)
        self.clock.t += 60
        self.assertEqual(self.kis.stamp('kospi', 5144.0, t0 - 1080), t0 + 120)

    def test_first_value_outside_session_takes_yahoo_time(self):
        self.clock.t = T0 + 8 * 3600                                             # 서울 20:57
        self.assertFalse(server.in_session(self.clock.t))
        self.assertEqual(self.kis.stamp('kospi', 5143.08, T0 + 9500), T0 + 9500)
        self.assertTrue(server.in_session(T0 + 600))
        self.assertFalse(server.in_session(T0 + 600 + 3 * 86400))                # 토요일


class KisInLive(unittest.TestCase):
    """야후 줄 위에 한국투자증권 줄을 덮는다"""

    def setUp(self):
        self.clock = Clock()
        self.http = FakeKis(self.clock)
        self.yahoo = mock.Mock(side_effect=lambda sym: (meta(px=5100.0, t=T0 - 600, tz='Asia/Seoul'), [5090.0, 5100.0]))
        self.live = server.Live(self.yahoo, lambda sym: DAILY, self.clock, server.Kis(KEY, SECRET, self.http, self.clock))

    def rows(self):
        self.clock.t += 60
        snap = self.live.snapshot()
        return snap, {r['k']: r for r in snap['rows']}

    def test_korean_rows_come_from_kis(self):
        snap, r = self.rows()
        self.assertEqual((snap['kis'], snap['src']), ('ok', '야후, 한국투자증권'))
        self.assertEqual((r['kospi']['px'], r['kospi']['chg'], r['kospi']['rt']), (5143.08, -1.82, True))
        self.assertEqual((r['kosdaq']['px'], r['kosdaq']['chg']), (771.7, 1.3))
        self.assertEqual(r['kospi']['t'], self.clock.t)                          # 바로 받은 값이라 나이가 0
        self.assertEqual(r['kospi']['s'], [5090.0, 5100.0, 5143.08])             # 오늘 흐름 끝에 지금 값
        self.assertNotIn('rt', r['nikkei'])
        self.assertEqual(len(snap['rows']), len(server.SYMS))

    def test_without_keys_yahoo_rows_are_unchanged(self):
        live = server.Live(self.yahoo, lambda sym: DAILY, self.clock)
        snap = live.snapshot()
        r = {x['k']: x for x in snap['rows']}
        self.assertEqual((snap['kis'], snap['src']), ('off', '야후'))
        self.assertEqual(r['kospi']['px'], 5100.0)
        self.assertNotIn('rt', r['kospi'])

    def test_kis_failure_keeps_the_last_live_value_not_older_yahoo(self):
        _, a = self.rows()
        self.http.down = True
        snap, b = self.rows()
        self.assertEqual(snap['kis'], 'fail')
        self.assertEqual((b['kospi']['px'], b['kospi']['t']), (a['kospi']['px'], a['kospi']['t']))
        self.assertEqual(snap['fail'], [])                                        # 줄은 있으니 빠진 것으로 세지 않는다

    def test_yahoo_takes_over_once_it_is_newer(self):
        _, a = self.rows()
        self.http.down = True
        self.yahoo.side_effect = lambda sym: (meta(px=5150.0, t=a['kospi']['t'] + 30, tz='Asia/Seoul'), [5150.0])
        _, b = self.rows()
        self.assertEqual(b['kospi']['px'], 5150.0)
        self.assertNotIn('rt', b['kospi'])

    def test_kis_fills_in_when_yahoo_fails(self):
        self.yahoo.side_effect = ConnectionError('yahoo down')
        snap, r = self.rows()
        self.assertEqual(set(r), {'kospi', 'kosdaq'})
        self.assertEqual(r['kospi']['s'], [5143.08])
        self.assertNotIn('kospi', snap['fail'])
        self.assertIn('es', snap['fail'])

    def test_keys_and_token_never_leave(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            snap, _ = self.rows()
            self.http.down = True
            snap2, _ = self.rows()
            self.http.down, self.http.token_ok = False, False
            self.live.kis.tok = None
            self.clock.t += 400
            snap3, _ = self.rows()
        text = json.dumps([snap, snap2, snap3], ensure_ascii=False) + out.getvalue()
        self.assertIn('한국투자증권', out.getvalue())                             # 까닭은 기록에 남는다
        for secret in (KEY, SECRET, self.http.tok):
            self.assertNotIn(secret, text)


class Screen(unittest.TestCase):
    """화면이 부르는 주소와 칸이 맞물려 있는지"""
    ROOT = Path(__file__).resolve().parents[1]

    def test_today_page_calls_the_service(self):
        mu = (self.ROOT / 'public/js/mu.js').read_text(encoding='utf-8')
        self.assertRegex(mu, r"LIVE_URL = 'https://[a-z0-9-]+\.onrender\.com/live\.json'")
        self.assertIn('id="live"', (self.ROOT / 'public/index.html').read_text(encoding='utf-8'))
        self.assertIn("MU.live('live')", (self.ROOT / 'public/js/today.js').read_text(encoding='utf-8'))

    def test_deployed_origin_is_allowed(self):
        self.assertTrue(server.allowed('https://kimbob0604-cmyk.github.io'))


if __name__ == '__main__':
    unittest.main()
