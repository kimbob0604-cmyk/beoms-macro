"""collect_breadth.index_rows: 장중에 먼저 들어온 지수 값이 종가로 바뀌는지.  python3 -m unittest discover -s tests -t ."""
import sqlite3
import unittest
from datetime import date, timedelta

import collect_breadth as cb
import store


def ago(n):
    return (date.today() - timedelta(days=n)).isoformat()


class IndexRows(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(':memory:')
        self.c.executescript(store.SCHEMA)

    def sync(self):
        store.put(self.c, 'kr:kospi', cb.index_rows(self.c, 'kr:kospi', 'px:kospi'))
        return dict(store.get(self.c, 'kr:kospi'))

    def test_intraday_becomes_close(self):
        store.put(self.c, 'px:kospi', [(ago(1), 5000.0), (ago(0), 5134.54)])
        self.assertEqual(self.sync()[ago(0)], 5134.54)
        store.put(self.c, 'px:kospi', [(ago(0), 5064.31982421875)])          # 같은 날 종가로 바뀜
        self.assertEqual(self.sync()[ago(0)], 5064.32)

    def test_old_days_kept(self):
        store.put(self.c, 'kr:kospi', [(ago(400), 2500.0), (ago(30), 4950.95), (ago(1), 5000.0)])
        store.put(self.c, 'px:kospi', [(ago(400), 2600.0), (ago(30), 4869.96)])
        got = self.sync()
        self.assertEqual(got[ago(400)], 2500.0)      # 90일 밖은 그대로
        self.assertEqual(got[ago(30)], 4869.96)      # 안은 고친다
        self.assertEqual(got[ago(1)], 5000.0)        # 야후에 아직 없는 날은 지우지 않는다

    def test_long_gap_and_empty(self):
        store.put(self.c, 'px:kospi', [(ago(n), 100.0 + n) for n in (300, 200, 150, 10)])
        self.assertEqual(len(self.sync()), 4)        # 비어 있으면 전부
        self.c.execute('DELETE FROM series WHERE key=? AND date>?', ('kr:kospi', ago(200)))
        self.assertEqual(len(self.sync()), 4)        # 90일 넘게 멈췄어도 멈춘 날부터


if __name__ == '__main__':
    unittest.main()
