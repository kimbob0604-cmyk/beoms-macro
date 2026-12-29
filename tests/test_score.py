"""매크로 점수(build.regime): 최소 구성 수, 구성별 기준일, 자료 부족 표시."""
import unittest

import numpy as np
import pandas as pd

import alert
import build
import build2
from tests.test_ui import series


class MinParts(unittest.TestCase):
    def test_full_data_has_scores_and_dates(self):
        S = series()
        R = build.regime(S)
        last = S['px:spx'].index[-1]
        for axis in ('risk', 'liq'):
            self.assertIsNotNone(R[axis])
            self.assertEqual(len(R[f'{axis}_parts']), {'risk': 6, 'liq': 7}[axis])       # 유동성 축에는 Baa 스프레드가 더 있다(시험 자료에는 없어서 값은 None)
            self.assertEqual(set(R[f'{axis}_parts']), set(R[f'{axis}_asof']))
            self.assertEqual(set(R[f'{axis}_asof'].values()) - {None}, {last})
        self.assertIn(R['cell'], ('순항', '과열·균열', '눌림', '위기'))

    def test_each_part_keeps_its_own_date(self):
        S = series()
        S['fred:nfci'] = S['fred:nfci'].iloc[:-5]
        R = build.regime(S)
        self.assertEqual(R['liq_asof']['금융여건 NFCI(역)'], S['fred:nfci'].index[-1])
        self.assertEqual(R['liq_asof']['달러 60일 변화(역)'], S['px:dxy'].index[-1])

    def test_exactly_minimum_scores_below_minimum_does_not(self):
        S = series()
        del S['fred:hy_oas'], S['fred:ccc_oas']                     # 유동성 축 4개 남음
        R = build.regime(S)
        self.assertEqual(sum(v is not None for v in R['liq_parts'].values()), build2.MIN_PARTS)
        self.assertIsNotNone(R['liq'])
        del S['fred:nfci']                                          # 3개 남음
        R = build.regime(S)
        self.assertIsNone(R['liq'])
        self.assertIsNone(R['cell'])
        self.assertIsNotNone(R['risk'])
        self.assertIsNone(R['liq_asof']['금융여건 NFCI(역)'])

    def test_short_history_is_not_scored(self):
        R = build.regime(series(n=100))                             # 60일 변화의 값이 40개뿐 → 백분위를 내지 않는다
        self.assertIsNone(R['liq_parts']['달러 60일 변화(역)'])
        self.assertIsNone(R['liq_asof']['달러 60일 변화(역)'])
        self.assertIsNone(R['liq'])
        self.assertIsNone(R['cell'])

    def test_alert_text_with_missing_axis(self):
        S = series()
        for k in ('fred:hy_oas', 'fred:ccc_oas', 'fred:nfci'):
            del S[k]
        T = {'regime': build.regime(S), 'bottom': {'count': 0, 'max': 8}, 'hot': {'count': 0, 'max': 5}}
        self.assertIn('자료 부족', alert.regime_line(T))
        self.assertIn('국면 자료 부족', alert.summary_line(T))


if __name__ == '__main__':
    unittest.main()
