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
