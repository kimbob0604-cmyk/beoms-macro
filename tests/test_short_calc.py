"""short_calc.py (숏커버·펀딩숏·모의 포트 규율) 계산 확인.  python3 -m unittest discover -s tests -t ."""
import unittest

import numpy as np
import pandas as pd

import short_calc as sc


def days(n, start='2025-01-01'):
    return [d.strftime('%Y-%m-%d') for d in pd.bdate_range(start, periods=n)]


class Cover(unittest.TestCase):
    def setUp(self):
        d = days(300)
        # 잔고: 100 → (200일째) 200 고점 → 끝에 150 / 주가: 고점일 이후 80 까지 빠졌다가 100
        bal = np.r_[np.linspace(100, 200, 200), np.linspace(200, 150, 100)]
        px = np.r_[np.linspace(120, 100, 200), np.linspace(100, 80, 50), np.linspace(80, 100, 50)]
        self.bal, self.px = pd.Series(bal, index=d), pd.Series(px, index=d)

    def test_progress(self):
        o = sc.cover_progress(self.bal, self.px)
        self.assertEqual(o['peak_date'], self.bal.index[199])
        self.assertAlmostEqual(o['from_peak'], -25.0, places=1)       # 200 → 150
        self.assertEqual(o['progress'], 50)                            # 쌓인 100 중 50 상환
        self.assertAlmostEqual(o['rebound'], 25.0, places=1)           # 80 → 100
        self.assertAlmostEqual(o['px_since_peak'], 0.0, places=1)

    def test_no_future(self):
        """앞부분만 줬을 때 결과가 뒤의 값에 영향받지 않는다"""
        a = sc.cover_progress(self.bal.iloc[:250], self.px.iloc[:250])
        b = sc.cover_progress(self.bal.iloc[:250], self.px)
        self.assertEqual(a['progress'], b['progress'])
        self.assertEqual(a['date'], self.bal.index[249])

    def test_still_building(self):
        bal = pd.Series(np.linspace(100, 200, 60), index=days(60))
        o = sc.cover_progress(bal)
        self.assertEqual(o['days_since_peak'], 0)
        self.assertEqual(o['progress'], 0)
        self.assertIn('최근 1년 최고', sc.cover_sentence(o, '대차잔고'))
        self.assertIn('잔고가 아직 늘고 있음', sc.cover_read(o, 2.0))

    def test_sentence_numbers(self):
        o = sc.cover_progress(self.bal, self.px)
        t = sc.cover_sentence(o, '대차잔고', 'KOSPI')
        self.assertIn('고점', t)
        self.assertIn('25.0% 줄었다', t)
        self.assertIn('KOSPI는', t)
        self.assertIn('+25.0%', t)

    def test_read_rules(self):
        o = sc.cover_progress(self.bal, self.px)
        o['progress'] = 80
        self.assertIn('대부분 끝남', sc.cover_read(o, -2.0))
        self.assertIn('고점인 쪽', sc.cover_read(o, -2.0))
        self.assertIn('펀더가 받칠', sc.cover_read(o, 2.0))
        self.assertIn('리비전 자료 없음', sc.cover_read(o, None))
        self.assertIn('새 공매도', sc.cover_read(o, None, flow=True))

    def test_short(self):
        self.assertIsNone(sc.cover_progress(pd.Series([1.0, 2.0], index=days(2))))


class Rev(unittest.TestCase):
    S = [{'c': 'A', 'mk': 'KOSPI', 'k': {'y0': {'op': {'n': 110.0, 'm1': 0.10}}}},      # 1개월 전 100
         {'c': 'B', 'mk': 'KOSPI', 'k': {'y0': {'op': {'n': 90.0, 'm1': -0.10}}}},      # 1개월 전 100
         {'c': 'C', 'mk': 'KOSDAQ', 'k': {'y0': {'op': {'n': -5.0, 'm1': 0.5}}}},       # 적자 → 뺀다
         {'c': 'D', 'mk': 'KOSDAQ', 'k': {'y0': {'op': {'n': 10.0, 'm1': None}}}}]

    def test_agg(self):
        a = sc.rev_agg(self.S)
        self.assertEqual(a['n'], 2)
        self.assertAlmostEqual(a['m1'], (200 / (100 + 90 / 0.9) - 1) * 100, places=2)
        self.assertIsNone(sc.rev_agg(self.S, market='KOSDAQ'))
        self.assertAlmostEqual(sc.rev_agg(self.S, codes={'A'})['m1'], 10.0, places=2)

    def test_one(self):
        self.assertAlmostEqual(sc.rev_of(self.S[0]), 10.0)
        self.assertIsNone(sc.rev_of({'c': 'X'}))


class Pair(unittest.TestCase):
    def test_basket_equal_weight(self):
        d = days(3)
        b = sc.basket({'a': pd.Series([100, 110, 110], index=d), 'b': pd.Series([50, 50, 55], index=d)}, ['a', 'b', 'zz'])
        self.assertAlmostEqual(b.iloc[1], 105.0)                      # (10% + 0%) / 2
        self.assertAlmostEqual(b.iloc[2], 105 * 1.05)
        self.assertIsNone(sc.basket({}, ['a']))

    def test_z(self):
        d = days(200)
        rng = np.random.default_rng(0)
        a = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 200))), index=d)
        b = pd.Series(100.0, index=d)
        p = sc.pair_stats(a, b, win=60)
        lr = np.log(a)
        z = (lr.iloc[-1] - lr.iloc[-60:].mean()) / lr.iloc[-60:].std()
        self.assertAlmostEqual(p['z'], round(z, 2), places=2)
        self.assertAlmostEqual(p['ratio'], round(a.iloc[-1] / 100, 4), places=4)
        self.assertIn('z', sc.pair_read(p, '메모리', '광통신'))
        self.assertIsNone(sc.pair_stats(a.iloc[:30], b.iloc[:30], win=60))


class Rules(unittest.TestCase):
    def test_loss(self):
        self.assertTrue(sc.loss_flag(-10.0))
        self.assertTrue(sc.loss_flag(-12.3))
        self.assertFalse(sc.loss_flag(-9.9))
        self.assertFalse(sc.loss_flag(None))

    def test_new_high(self):
        s = pd.Series(list(range(100, 360)), index=days(260))
        o = sc.new_high(s)
        self.assertTrue(o['holding'])
        self.assertEqual(o['ago'], 0)
        s2 = pd.concat([s, pd.Series([300.0] * 30, index=days(30, '2026-01-01'))])
        o2 = sc.new_high(s2)
        self.assertFalse(o2['holding'])                              # 최고가 30거래일 전
        self.assertAlmostEqual(o2['from_hi'], (300 / 359 - 1) * 100, places=1)

    def test_tags(self):
        self.assertEqual(sc.norm_tag('틀림'), '틀렸다')
        self.assertEqual(sc.norm_tag('더 좋은 게 나왔다'), '더 좋은 게 나왔다')
        self.assertEqual(sc.norm_tag('더좋은'), '더 좋은 게 나왔다')
        self.assertIsNone(sc.norm_tag('그냥'))

    def test_josa(self):
        self.assertEqual(sc.josa('KOSPI', '은는'), 'KOSPI는')
        self.assertEqual(sc.josa('KOSDAQ', '은는'), 'KOSDAQ은')
        self.assertEqual(sc.josa('전닉', '이가'), '전닉이')
        self.assertEqual(sc.josa('공매도 거래 비중(20일)', '이가'), '공매도 거래 비중(20일)이')


class PaperSells(unittest.TestCase):
    def test_sells_and_tag(self):
        import paper
        b = {'trades': [{'id': 'T0001', 'code': '000660', 'target': 20, 'note': ''}, {'id': 'T0002', 'code': '000660', 'target': 10, 'note': '', 'why': '틀렸다'},
                        {'id': 'T0003', 'code': '005930', 'target': 5, 'note': ''}, {'id': 'T0004', 'code': '005930', 'target': 0, 'note': ''}]}
        s = paper.sells(b)
        self.assertEqual([x['id'] for x in s], ['T0002', 'T0004'])
        self.assertEqual(s[0]['from'], 20)


if __name__ == '__main__':
    unittest.main()
