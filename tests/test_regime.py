"""국면 탭 자료(build_regime.py): 칸 나누기, 겹치지 않는 구간, 판정 숫자. 인터넷과 DB 를 쓰지 않는다."""
import json
import unittest

import numpy as np
import pandas as pd

import build
import build2
import build_regime
import evstat
from tests.test_ui import series


class Plane(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        S = series(n=3600)
        rng = np.random.default_rng(3)
        for k in ('px:kospi', 'px:tlt', 'px:gold'):
            S[k] = pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0002, 0.01, 3600))), index=S['px:spx'].index)
        cls.S, cls.cal = S, pd.Index(S['px:spx'].index)
        K = evstat.known_all(S, cls.cal[-1])
        D, rspec = build.risk_parts(K)
        M = {k: {'name': k, 'grp': '시험'} for k in S}
        cls.P = build_regime.one_plane('risk_liq', '시험 평면', cls.cal, ('위험선호', D, rspec), ('유동성·크레딧', K, build2.LIQ_SPEC), build.CELLS, S, M)

    def test_cells_cover_every_day_once(self):
        P = self.P
        self.assertEqual(P['cells'], ['순항', '과열·균열', '눌림', '위기'])
        self.assertAlmostEqual(sum(P['share'].values()), 100, delta=2)
        self.assertIn(P['now'], P['cells'])
        self.assertLessEqual(P['from'], P['since'])
        self.assertEqual(len(P['path']['d']), build_regime.TRAIL)

    def test_blocks_do_not_overlap(self):
        row = next(r for r in self.P['table'] if r['k'] == 'px:spx')
        for h, n in build_regime.HZ.items():
            used = sum(row[h][c]['n'] for c in self.P['cells'])
            self.assertLessEqual(used, len(self.cal) // n)               # 달력을 n 일마다 끊은 구간 수를 넘지 못한다
            self.assertGreater(used, len(self.cal) // n * 0.6)

    def test_verdict_counts_only_cells_with_numbers(self):
        boxes = [r[h][c] for r in self.P['table'] for h in build_regime.HZ for c in self.P['cells']]
        V = self.P['verdict']
        self.assertEqual(V['cells'] + V['thin'], len(boxes))
        self.assertEqual(V['sig'], sum(b['sig'] for b in boxes if not b['thin']))
        self.assertEqual(V['chance'], 10)
        for b in boxes:
            if b['thin']:
                self.assertIsNone(b['mean'])

    def test_output_is_strict_json(self):
        json.dumps(self.P, allow_nan=False)

    def test_short_history_is_refused(self):
        S = series(n=900)
        cal = pd.Index(S['px:spx'].index)
        D, rspec = build.risk_parts(S)
        with self.assertRaises(ValueError):
            build_regime.one_plane('x', '짧은 자료', cal, ('위험선호', D, rspec), ('유동성·크레딧', S, build2.LIQ_SPEC), build.CELLS, S, {})


if __name__ == '__main__':
    unittest.main()
