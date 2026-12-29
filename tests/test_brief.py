"""세 층 알림(brief.py): 긴급 조건과 상한, 과거 분포, 채점, 차례. 텔레그램과 인터넷을 쓰지 않는다."""
import json
import sqlite3
import unittest
from datetime import datetime, timedelta
from unittest import mock

import alert
import brief
import ledger
import store


def today(cell='순항', macro='골디락스', bottom=(), hot=()):
    return {'regime': {'cell': cell, 'risk': 60, 'liq': 58, 'macro': {'cell': macro, 'growth': 55, 'infl': 40}},
            'bottom': {'on': list(bottom), 'count': len(bottom), 'max': 8}, 'hot': {'on': list(hot), 'count': len(hot), 'max': 5}}


class Urgent(unittest.TestCase):
    def run_urgent(self, T, prev, z=None):
        with mock.patch.object(alert, 'zmove', return_value=z), mock.patch.object(alert, 'series', return_value=[('2026-12-28', 1.0), ('2026-12-29', 2.0)]), \
                mock.patch.object(alert, 'BIG', [('px:vix', 'VIX')]), mock.patch.object(brief, 'after_big', return_value=[1.0] * 3):
            return brief.urgent(T, prev)

    def test_first_run_sends_nothing_about_state(self):
        self.assertEqual(self.run_urgent(today(hot=['ADR > 120']), None), [])          # 처음에는 '새로'를 알 수 없다

    def test_cell_change_and_new_signal(self):
        prev = brief.state_of(today())
        got = dict(self.run_urgent(today(cell='위기', hot=['ADR > 120']), prev))
        self.assertEqual(set(got), {'cell:cell', 'sig:hot'})
        self.assertIn('순항 → <b>위기</b>', got['cell:cell'])
        self.assertIn('ADR &gt; 120', got['sig:hot'])                                  # 글자는 HTML 로 안전하게
        self.assertEqual(self.run_urgent(today(), prev), [])                           # 그대로면 없음

    def test_big_move_needs_three_sigma_and_says_thin_sample(self):
        prev = brief.state_of(today())
        self.assertEqual(self.run_urgent(today(), prev, z=2.9), [])
        (topic, text), = self.run_urgent(today(), prev, z=-3.4)
        self.assertEqual(topic, 'move:px:vix')
        self.assertIn('급락', text)
        self.assertIn('표본 부족 (n=3)', text)                                         # 3건으로는 분포를 적지 않는다

    def test_cap_and_rest(self):
        c = sqlite3.connect(':memory:')
        c.execute('CREATE TABLE alerted (key TEXT PRIMARY KEY, at TEXT)')
        now = datetime(2026, 12, 30, 10, 0)
        self.assertTrue(brief.allowed(c, 'move:px:vix', now))
        c.execute("INSERT INTO alerted VALUES ('l1:2026-12-28:move:px:vix', '')")
        self.assertFalse(brief.allowed(c, 'move:px:vix', now))                          # 이틀 전에 보낸 주제는 쉰다
        self.assertTrue(brief.allowed(c, 'move:px:vix', now + timedelta(days=2)))       # 3일이 지나면 다시
        self.assertTrue(brief.allowed(c, 'cell:cell', now))
        for i in range(3):
            c.execute('INSERT INTO alerted VALUES (?, ?)', (f'l1:2026-12-30:t{i}', ''))
        self.assertFalse(brief.allowed(c, 'cell:cell', now))                            # 하루 3건 상한


class History(unittest.TestCase):
    def test_after_big_enters_next_day_and_skips_today(self):
        days = [f'd{i:04d}' for i in range(400)]
        vals = [(d, 0.0) for d in days]
        step, v, out = {300: 5.0, 310: 5.0, 350: -5.0, 398: 5.0}, 0.0, []
        for i, d in enumerate(days):
            v += step.get(i, 0.0) + (0.01 if i % 2 else -0.01)
            out.append((d, v))
        target = [(d, 100.0 + i) for i, d in enumerate(days)]
        got = brief.after_big(out, target, z_now=1.0, horizon=20, window=250)
        self.assertEqual(len(got), 1)                                # 300 만 센다: 310 은 같은 사건(20일 안), 350 은 반대쪽, 398 은 20일 뒤가 없다
        self.assertAlmostEqual(got[0], (421 / 401 - 1) * 100, places=6)    # 301 번째 날 종가에 들어가 20일 뒤

    def test_dist_line(self):
        self.assertIn('표본 부족 (n=9)', brief.dist_line([1.0] * 9, 'KOSPI'))
        line = brief.dist_line([float(x) for x in range(-5, 6)], 'KOSPI')
        self.assertIn('중앙 +0.0%', line)
        self.assertIn('(n=11)', line)


class Ledger(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(':memory:')
        self.c.executescript(store.SCHEMA + ledger.SCHEMA)
        days = [(datetime(2026, 1, 1) + timedelta(days=i)).strftime('%Y-%m-%d') for i in range(80)]
        for k, base in (('kr:kospi', 1000.0), ('px:spx', 2000.0)):
            self.c.executemany('INSERT INTO series VALUES (?,?,?)', [(k, d, base * (1 + i / 100)) for i, d in enumerate(days)])
        self.days = days

    def sent(self, kind, i, dest='me'):
        b = {k: {'date': self.days[i], 'value': v * (1 + i / 100)} for k, v in (('kr:kospi', 1000.0), ('px:spx', 2000.0))}
        self.c.execute('INSERT INTO sent VALUES (?,?,?,?,?,?)', (self.days[i] + ' 08:00', kind, dest, 'x', json.dumps(b), ''))

    def test_score_waits_until_enough_days(self):
        self.sent('signal', 0)
        self.sent('signal', 70)                 # 뒤가 9일뿐
        self.sent('signal', 0, dest='group')    # 그룹방 것은 세지 않는다
        self.sent('report', 0)                  # 정기 보고는 채점하지 않는다
        S = brief.score(self.c)
        self.assertEqual(S['20']['by']['signal']['n'], 1)
        self.assertAlmostEqual(S['20']['by']['signal']['kospi'], 20.0)
        self.assertEqual(S['20']['waiting'], 1)
        self.assertAlmostEqual(S['60']['by']['signal']['spx'], 60.0)

    def test_due_once_per_slot(self):
        self.c.execute('CREATE TABLE alerted (key TEXT PRIMARY KEY, at TEXT)')
        now = datetime(2026, 12, 30, 8, 10)
        key = brief.due(self.c, now, brief.L2_SLOTS, 'l2')
        self.assertEqual(key, 'l2:2026-12-30:07')
        self.c.execute('INSERT INTO alerted VALUES (?, ?)', (key, ''))
        self.assertIsNone(brief.due(self.c, now, brief.L2_SLOTS, 'l2'))
        self.assertIsNone(brief.due(self.c, datetime(2026, 12, 30, 9, 5), brief.L2_SLOTS, 'l2'))       # 90분 창 밖
        self.assertIsNone(brief.due(self.c, datetime(2026, 12, 30, 7, 20), brief.L2_SLOTS, 'l2'))      # 시각 전

    def test_plain_strips_markup(self):
        self.assertEqual(brief.plain('<b>가</b> &lt;1&gt; <a href="x">나</a> &amp;'), '가 <1> 나 &')


class Off(unittest.TestCase):
    def test_default_never_sends(self):
        """MACRO_TG_TIERS 가 없으면 텔레그램 열쇠가 있어도 보내지 않는다"""
        import os
        import tempfile
        from pathlib import Path
        import config
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(config, 'DATA', Path(tmp)), mock.patch.dict(os.environ, {'MACRO_TG_ENABLED': '1', 'MACRO_TG_TOKEN': 't', 'MACRO_TG_CHAT': '1'}), \
                mock.patch.object(store, 'connect', return_value=sqlite3.connect(':memory:')) as conn, mock.patch.object(alert, 'J', return_value=today()), \
                mock.patch.object(alert, 'send') as send, mock.patch.object(alert, 'BIG', []), mock.patch.object(brief, 'J', return_value=None), mock.patch('sys.argv', ['brief.py']):
            os.environ.pop('MACRO_TG_TIERS', None)
            conn.return_value.executescript(store.SCHEMA)
            self.assertEqual(brief.main(), 0)
            send.assert_not_called()
            B = json.loads((Path(tmp) / 'brief.json').read_text())
            self.assertEqual(B['tiers'], 'off')
            self.assertIn('브리핑', B['preview']['l2'])


if __name__ == '__main__':
    unittest.main()
