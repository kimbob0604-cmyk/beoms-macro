"""거래소 공시(KIND)가 막힐 때: 정기 실행은 짧게 한 번만 다시 부르고 넘어가는지 (인터넷·실제 DB 를 쓰지 않는다)

2026-12-29~30 에 한 번 막히면 20·90·240초를 다 쉬어 실행이 3분에서 9분으로 늘었다.
"""
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import alert_calc
import collect_alert as ca
import config
import market_alert_tg as m
import store

ERROR_PAGE = mock.Mock(text='<html>페이지 오류</html>', **{'raise_for_status.return_value': None})


class Wait(unittest.TestCase):
    def setUp(self):
        self.sleep = mock.patch.object(ca.time, 'sleep').start()
        self.post = mock.patch.object(ca.requests, 'post', return_value=ERROR_PAGE).start()
        self.addCleanup(mock.patch.stopall)
        self.addCleanup(setattr, ca, 'WAITS', ca.WAITS)
        self.addCleanup(setattr, ca, 'PAUSE', ca.PAUSE)

    def waited(self):
        return sum(c.args[0] for c in self.sleep.call_args_list)

    def test_regular_run_retries_once_then_gives_up(self):
        with self.assertRaises(ca.Blocked):
            ca._post('u', {})
        self.assertEqual(self.post.call_count, 2)
        self.assertLess(self.waited(), 30)

    def test_connection_failure_is_also_short(self):
        self.post.side_effect = requests.ConnectTimeout('timed out')
        with self.assertRaises(ca.Blocked):
            ca._post('u', {})
        self.assertEqual(self.post.call_count, 2)
        self.assertLess(self.waited(), 30)

    def test_second_try_can_still_succeed(self):
        ok = mock.Mock(text='전체 <em>3</em>건', **{'raise_for_status.return_value': None})
        self.post.side_effect = [ERROR_PAGE, ok]
        self.assertIn('전체', ca._post('u', {}))

    def test_seed_keeps_long_waits(self):
        import sqlite3
        c = sqlite3.connect(':memory:')
        c.execute('CREATE TABLE kv (k TEXT PRIMARY KEY, v TEXT)')
        with mock.patch.object(ca, 'fetch_list', side_effect=ca.Blocked('막힘')):
            ca.gather(c, True, datetime(2026, 12, 30, 12, 0))
        self.assertEqual(ca.WAITS, ca.SEED_WAITS)
        with self.assertRaises(ca.Blocked):
            ca._post('u', {})
        self.assertEqual(self.post.call_count, len(ca.SEED_WAITS) + 1)
        self.assertGreater(self.waited(), 300)


class Bodies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for p in (mock.patch.object(config, 'DB', self.dir / 'macro.db'), mock.patch.object(config, 'DATA', self.dir), mock.patch.object(alert_calc.time, 'sleep')):
            p.start()
            self.addCleanup(p.stop)
        self.c = store.connect()
        self.c.executescript(ca.SCHEMA)
        self.c.executescript(alert_calc.SCHEMA)
        self.now = datetime(2026, 12, 30, 12, 0)
        self.c.executemany("INSERT INTO alert_doc (acpt, at, name, code5, market, kind, title) VALUES (?,?,?,?,?,'halt',?)",
                           [(f'2026123000000{i}', '2026-12-30 09:00', f'종목{i}', '00000', 'ks', '매매거래정지예고') for i in range(5)])
        self.c.commit()

    def test_stops_at_first_connection_failure(self):
        with mock.patch.object(alert_calc, 'body', side_effect=requests.ConnectTimeout('timed out')) as body, mock.patch.object(alert_calc, 'fetch_caution') as caution:
            self.assertEqual(alert_calc._bodies(self.c, self.now), 0)
        self.assertEqual(body.call_count, 1)
        caution.assert_not_called()

    def test_one_bad_document_does_not_stop_the_rest(self):
        with mock.patch.object(alert_calc, 'body', side_effect=RuntimeError('본문 번호 없음')) as body, mock.patch.object(alert_calc, 'fetch_caution', return_value=0):
            alert_calc._bodies(self.c, self.now)
        self.assertEqual(body.call_count, 5)

    def test_both_down_is_written_in_the_log(self):
        session = mock.Mock()
        session.get.side_effect = requests.ConnectTimeout('timed out')
        m._fail['n'] = 0
        self.addCleanup(lambda: m._fail.update(n=0))
        self.c.execute("INSERT OR REPLACE INTO kv VALUES ('alert_calc_last', ?)", ('{"built": "2026-12-30 04:07", "items": []}',))
        self.c.commit()
        with mock.patch.object(m, 'kis_head', return_value=(session, {})), mock.patch.object(m.time, 'sleep'), mock.patch.object(sys, 'argv', ['alert_calc.py']), \
                mock.patch.object(alert_calc, 'fetch_docs', side_effect=ca.Blocked('KIND 오류 페이지(잠시 막힘)')):
            self.assertEqual(alert_calc.main(), 0)
        msg = self.c.execute("SELECT msg FROM runlog WHERE job='alert_calc'").fetchone()[0]
        self.assertIn('공시 받기 실패(Blocked)', msg)
        self.assertIn('한국투자증권 접속 실패', msg)


if __name__ == '__main__':
    unittest.main()
