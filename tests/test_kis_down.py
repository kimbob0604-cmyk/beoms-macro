"""한국투자증권에 접속이 안 될 때: 빨리 포기하고 앞 계산을 그대로 쓰는지 (인터넷·실제 DB 를 쓰지 않는다)"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import alert_calc
import config
import market_alert_tg as m
import store


class Down(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.session = mock.Mock()
        self.session.get.side_effect = requests.ConnectTimeout('timed out')
        for p in (mock.patch.object(config, 'DB', self.dir / 'macro.db'), mock.patch.object(config, 'DATA', self.dir),
                  mock.patch.object(m, 'kis_head', return_value=(self.session, {})), mock.patch.object(m.time, 'sleep'),
                  mock.patch.object(alert_calc, 'fetch_docs', return_value=(0, 0)), mock.patch.object(sys, 'argv', ['alert_calc.py'])):
            p.start()
            self.addCleanup(p.stop)
        c = store.connect()      # 실제 DB 에는 앞 수집기가 만들어 둔 표
        c.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)')
        c.commit()
        m._fail['n'] = 0
        self.addCleanup(lambda: m._fail.update(n=0))

    def test_stops_after_two_connection_failures(self):
        for _ in range(30):
            self.assertIsNone(m.kis_get('inquire-price', 'X', {}))
        self.assertEqual(self.session.get.call_count, m.FAIL_STOP)

    def test_answer_resets_count(self):
        ok = mock.Mock(**{'json.return_value': {'rt_cd': '0'}})
        self.session.get.side_effect = [requests.ReadTimeout(), ok, requests.ReadTimeout(), ok]
        self.assertTrue(m.kis_get('a', 'X', {}))
        self.assertTrue(m.kis_get('a', 'X', {}))
        self.assertFalse(m.kis_down())

    def test_token_connection_failure_does_not_raise(self):
        with mock.patch.object(m, 'kis_head', side_effect=requests.ConnectTimeout()) as head:
            self.assertIsNone(m.kis_get('a', 'X', {}))
        self.assertEqual(head.call_count, m.FAIL_STOP)

    def test_holiday_guess_is_not_saved(self):
        c = store.connect()
        m.is_open(c, '2026-12-31')
        self.assertIsNone(c.execute("SELECT v FROM kv WHERE k='open:2026-12-31'").fetchone())

    def test_main_keeps_last_result(self):
        c = store.connect()
        last = json.dumps({'built': '2026-12-28 07:07', 'items': []})
        c.execute("INSERT INTO kv VALUES ('alert_calc_last', ?)", (last,))
        c.commit()
        self.assertEqual(alert_calc.main(), 0)
        self.assertEqual((self.dir / 'alert_calc.json').read_text(encoding='utf-8'), last)
        self.assertEqual(c.execute("SELECT ok FROM runlog WHERE job='alert_calc'").fetchall(), [(0,)])
        self.assertLessEqual(self.session.get.call_count, m.FAIL_STOP)

    def test_main_without_last_result_fails(self):
        self.assertEqual(alert_calc.main(), 1)
        self.assertFalse((self.dir / 'alert_calc.json').exists())


if __name__ == '__main__':
    unittest.main()
