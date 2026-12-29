"""과거 근거를 세는 규칙(evstat.py)과 국면의 묶음, 완충, 엇갈림(build2, build.regime). 인터넷과 DB 를 쓰지 않는다."""
import unittest

import numpy as np
import pandas as pd

import build
import build2
import evstat
from tests.test_ui import series


def days(n, start='2020-01-01'):
    return [x.strftime('%Y-%m-%d') for x in pd.bdate_range(start, periods=n)]


class Events(unittest.TestCase):
    def test_only_fresh_onsets_count(self):
        idx = days(100)
        m = pd.Series(False, index=idx)
        m.iloc[10:60] = True                                   # 50일 내내 켜져 있어도 사건은 켜진 날 하나
        m.iloc[90] = True
        self.assertEqual(evstat.onsets(idx, m, idx[0]), [idx[10], idx[90]])

    def test_flicker_within_gap_is_one_event(self):
        idx = days(100)
        m = pd.Series(False, index=idx)
        for i in (10, 12, 15, 29, 31):
            m.iloc[i] = True
        self.assertEqual(evstat.onsets(idx, m, idx[0]), [idx[10], idx[31]])       # 29 는 10 에서 19일 뒤라 같은 사건, 31 은 21일 뒤

    def test_weekly_signal_stays_on_between_releases(self):
        idx = days(60)
        weekly = pd.Series([True, True, False, True], index=[idx[4], idx[9], idx[14], idx[40]])
        m = evstat.align(weekly, pd.Index(idx))
        self.assertTrue(m.iloc[4:14].all())                    # 다음 값이 나올 때까지 이어진다
        self.assertFalse(m.iloc[14:40].any())
        self.assertEqual(evstat.onsets(idx, m, idx[0]), [idx[4], idx[40]])

    def test_overlapping_windows_are_dropped(self):
        self.assertEqual(evstat.spaced([0, 30, 59, 60, 130], 60), [0, 60, 130])


class Entry(unittest.TestCase):
    def test_entry_is_next_days_close(self):
        idx = days(40)
        px = pd.Series(np.arange(100.0, 140.0), index=idx)
        f = evstat.forward(px, 20)
        self.assertAlmostEqual(f.iloc[5], (px.iloc[26] / px.iloc[6] - 1) * 100)      # 6일째 종가에 사서 26일째 종가
        d = evstat.forward(px / 100, 20, how='diff')
        self.assertAlmostEqual(d.iloc[5], 20.0)                                      # 금리는 차이 × 100 = bp

    def test_thin_sample_shows_no_numbers(self):
        idx = days(1500)
        rng = np.random.default_rng(1)
        px = pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, 1500))), index=idx)
        m = pd.Series(False, index=idx)
        m.iloc[[100, 400, 700]] = True
        row = evstat.evidence(px, m, idx[0])
        self.assertEqual(row['n'], 3)
        c = row['3개월']
        self.assertTrue(c['thin'])
        self.assertEqual((c['mean'], c['lo'], c['hi'], c['sig']), (None, None, None, False))
        self.assertIsNotNone(c['base'])

    def test_interval_brackets_the_mean_and_is_repeatable(self):
        idx = days(3000)
        rng = np.random.default_rng(2)
        px = pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, 3000))), index=idx)
        m = pd.Series(False, index=idx)
        m.iloc[np.arange(50, 2900, 45)] = True
        a, b = evstat.evidence(px, m, idx[0]), evstat.evidence(px, m, idx[0])
        self.assertEqual(a, b)                                                       # 같은 자료면 같은 구간(난수 씨앗 고정)
        c = a['1개월']
        self.assertGreaterEqual(c['n'], evstat.MIN_N)
        self.assertLessEqual(c['lo'], c['mean'])
        self.assertLessEqual(c['mean'], c['hi'])
        self.assertLess(a['12개월']['n'], a['1개월']['n'])                              # 긴 기간은 겹치지 않게 덜 쓴다


class Lag(unittest.TestCase):
    def test_late_series_moves_to_the_day_it_was_known(self):
        s = pd.Series([1.0, 2.0, 3.0], index=['2026-01-01', '2026-04-01', '2026-07-01'])
        k = evstat.known(s, 'fred:margin_q', today='2026-12-30')
        self.assertEqual(list(k.index), ['2026-06-15', '2026-09-13', '2026-12-13'])
        self.assertEqual(list(k), [1.0, 2.0, 3.0])

    def test_value_already_in_hand_is_known_today_at_the_latest(self):
        s = pd.Series([1.0, 2.0], index=['2026-12-11', '2026-12-18'])
        k = evstat.known(s, 'fred:nfci', today='2026-12-21')          # 표로는 23일이지만 이미 받았다
        self.assertEqual(k.to_dict(), {'2026-12-16': 1.0, '2026-12-21': 2.0})

    def test_series_without_lag_is_untouched(self):
        s = pd.Series([1.0, 2.0], index=['2026-12-11', '2026-12-18'])
        self.assertTrue(evstat.known_all({'px:spx': s})['px:spx'] is s)
        self.assertEqual(evstat.lag_days('cftc:sp:lev'), 4)
        self.assertEqual(evstat.lag_days('si:spy'), 11)


class Regime(unittest.TestCase):
    def test_bundle_counts_correlated_parts_once(self):
        spec = [('a', 'a', None, 0, False, '신용'), ('b', 'b', None, 0, False, '신용'), ('c', 'c', None, 0, False, '유동성')]
        B = build2.bundles({'a': 10.0, 'b': 30.0, 'c': 80.0}, spec)
        self.assertEqual(B, {'신용': 20.0, '유동성': 80.0})             # 평균은 (20 + 80) / 2 = 50, 구성 셋의 단순 평균 40 이 아니다
        self.assertEqual(build2.spread({'a': 10.0, 'b': 30.0, 'c': 80.0}, spec), 30.0)

    def test_band_keeps_the_side_until_it_is_crossed(self):
        path = pd.Series([60, 52, 48, 46, 44, 47, 53, 56, np.nan, 50], index=list('abcdefghij'), dtype=float)
        self.assertEqual(build2.sides(path).tolist(), [1, 1, 1, 1, 0, 0, 0, 1, 1, 1])

    def test_regime_reports_band_split_and_macro_plane(self):
        R = build.regime(series())
        self.assertEqual(R['band'], [45, 55])
        self.assertIn(R['cell'], build.CELLS.values())
        self.assertIn(R['cell_raw'], build.CELLS.values())
        self.assertIn(R['risk_split'], (True, False))
        self.assertEqual(R['bundles']['liq']['CCC 스프레드 60일 변화(역)'], '신용')
        self.assertLessEqual(R['since'], R['d1_date'] if R['cell'] == R['cell_d1'] else series()['px:spx'].index[-1])
        self.assertIn('growth', R['macro'])                     # 시험 자료에는 성장·물가 재료가 없다 → 점수 없음
        self.assertIsNone(R['macro']['cell'])

    def test_path_matches_point_score_with_lags(self):
        S = series()
        cal = pd.Index(S['px:spx'].index)
        K = evstat.known_all(S, cal[-1])
        path, _, _ = build2.axis_path(K, build2.LIQ_SPEC, cal)
        for at in (cal[-1], cal[-7], cal[-300]):
            self.assertAlmostEqual(path[at], build2.liq_score(K, at)[0], delta=1e-9)


if __name__ == '__main__':
    unittest.main()
