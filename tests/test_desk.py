"""금리 데스크와 스냅샷(collect_rates.py, collect_snap.py, build_desk.py): 받은 글을 푸는 것과 계산. 인터넷과 DB 파일을 쓰지 않는다."""
import math
import sqlite3
import unittest
from datetime import date

import pandas as pd

import build_desk
import collect_rates
import collect_snap
import store


class Parse(unittest.TestCase):
    def test_curve_csv(self):
        text = 'Date,"1 Mo","1.5 Month","2 Mo","3 Mo","10 Yr","30 Yr"\n12/28/2026,4.36,4.45,4.49,4.50,5.04,5.44\n12/24/2026,4.35,,4.48,N/A,5.04,\n'
        got = collect_rates.parse_curve(text)
        self.assertEqual(got['1 Mo'], [('2026-12-28', 4.36), ('2026-12-24', 4.35)])
        self.assertEqual(got['3 Mo'], [('2026-12-28', 4.5)])                 # 빈칸과 N/A 는 값으로 치지 않는다
        self.assertEqual(got['30 Yr'], [('2026-12-28', 5.44)])
        self.assertEqual(got['2 Yr'], [])                                    # 없는 열은 빈 채로
        self.assertEqual(len(collect_rates.TENORS), 11)

    def test_contracts_roll_over_the_year(self):
        C = collect_rates.contracts(date(2026, 12, 30), 3)
        self.assertEqual(C, [(0, '2026-12', 'ZQZ26.CBT'), (1, '2027-01', 'ZQF27.CBT'), (2, '2027-02', 'ZQG27.CBT')])

    def test_auction_row_uses_competitive_awards(self):
        x = {'cusip': 'A', 'competitiveAuctionCloseDate': '2026-12-28T00:00:00', 'type': 'Note', 'securityTerm': '2-Year', 'bidToCoverRatio': '2.47', 'highYield': '4.864', 'medianYield': '4.800',
             'subtotalCompetitiveParAwardedInsideOfOfferingAmount': '68149201000', 'indirectBiddersCompetitiveParAwarded': '38168501000', 'directBiddersCompetitiveParAwarded': '23264100000',
             'primaryDealersCompetitiveParAwarded': '6716600000', 'offeringAmount': '69000000000', 'allottedAtHighYieldPercentage': '82.00'}
        r = collect_rates.auction_row(x)
        self.assertEqual(r[:7], ('A', '2026-12-28', 'Note', '2-Year', 2.47, 4.864, 4.8))
        self.assertAlmostEqual(r[7] + r[8] + r[9], 100, delta=0.2)           # 간접 + 직접 + 딜러 = 경쟁 낙찰 전부
        self.assertEqual(r[10], 69.0)
        self.assertIsNone(collect_rates.auction_row({**x, 'bidToCoverRatio': ''}))      # 결과가 아직 없는 것

    def test_release_rows_pick_by_name_and_date(self):
        dates = [{'release_name': 'Employment Situation', 'date': '2027-01-08'}, {'release_name': 'Consumer Price Index', 'date': '2026-12-01'}, {'release_name': 'H.8 Assets and Liabilities', 'date': '2027-01-08'}]
        self.assertEqual(collect_rates.release_rows(dates, '2026-12-30'), [('2027-01-08', '발표', '고용보고서', 'Employment Situation', 'FRED 발표 일정')])

    def test_nowcast_keeps_only_days_inside_the_period(self):
        chart = lambda sub, labels, vals: {'chart': {'subcaption': sub}, 'categories': [{'category': [{'label': x} for x in labels]}],
                                           'dataset': [{'seriesname': 'CPI Inflation', 'data': [{'value': v} for v in vals]}, {'seriesname': 'Actual CPI Inflation', 'data': [{'value': '9'}]}]}
        got = collect_rates.parse_nowcast([chart('2026-12', ['11/30', '12/01', '12/02'], ['0.5', '0.41', ''])], 'month')
        self.assertEqual(got, {'CPI Inflation': [('2026-12-01', 0.41)]})      # 앞 달 날짜, 빈 값, 실제치 계열은 뺀다
        got = collect_rates.parse_nowcast([chart('2026:Q4', ['09/30', '10/01', '12/21'], ['1', '4.2', '3.5'])], 'quarter')
        self.assertEqual(got, {'CPI Inflation': [('2026-10-01', 4.2), ('2026-12-21', 3.5)]})

    def test_curve_falls_back_to_fred_only_with_env_key(self):
        import os
        from unittest import mock
        c = sqlite3.connect(':memory:')
        c.executescript(store.SCHEMA)
        rows = {col: [('2026-12-28', 4.0 + i / 10)] for i, col in enumerate(collect_rates.FRED_DGS)}
        with mock.patch.object(collect_rates, 'curve_treasury', side_effect=ConnectionError('막힘')), mock.patch.object(collect_rates, 'curve_fred', return_value=rows) as fred:
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop('FRED_KEY', None)
                with self.assertRaises(ConnectionError):                       # 열쇠가 없으면 그대로 실패(.env 는 읽지 않는다)
                    collect_rates.curve(c, False)
            with mock.patch.dict(os.environ, {'FRED_KEY': 'k'}):
                self.assertEqual(collect_rates.curve(c, False), 11)
            fred.assert_called_once()
        self.assertEqual(c.execute("SELECT value FROM series WHERE key='curve:10y'").fetchone()[0], 4.8)
        self.assertIn('FRED', c.execute("SELECT source FROM meta WHERE key='curve:10y'").fetchone()[0])

    def test_expiry_pick_and_chain_rows(self):
        day = date(2026, 12, 29)
        ex = ['2026-12-29', '2026-12-31', '2027-01-05', '2027-01-29', '2027-03-31', '2027-12-17']
        got = collect_snap.pick(ex, day)
        self.assertNotIn('2026-12-29', got)                                  # 오늘 끝나는 만기는 뺀다
        self.assertEqual(len(got), len(set(got)))
        self.assertIn('2027-01-29', got)
        row = lambda k, iv, bid, ask: {'strike': k, 'impliedVolatility': iv, 'bid': bid, 'ask': ask, 'openInterest': 10, 'volume': float('nan')}
        calls = pd.DataFrame([row(90, .3, 11, 12), row(100, .2, 2, 2.2), row(103, .2, 1, 1.2), row(120, .2, 0, 0), row(200, .2, .1, .2)])
        puts = pd.DataFrame([row(100, .22, 2, 2.4), row(110, .2, 10, 11), row(60, .5, .1, .2)])
        got = collect_snap.chain_rows('2026-12-29', 'X', '2027-01-29', calls, puts, 100.0)
        self.assertEqual([(r[3], r[4]) for r in got], [(100.0, 'C'), (103.0, 'C'), (100.0, 'P')])     # 내가격, 호가 없는 것, 범위 밖, 먼 곳의 5 단위가 아닌 것은 뺀다
        self.assertEqual(got[0][5], 20.0)
        self.assertIsNone(got[0][7])                                         # 거래량 nan 은 None


class Build(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(':memory:')
        self.c.executescript(store.SCHEMA + collect_rates.SCHEMA + collect_snap.SCHEMA)
        self.c.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)')

    def put(self, key, rows):
        self.c.executemany('INSERT OR REPLACE INTO series VALUES (?,?,?)', [(key, d, v) for d, v in rows])

    def test_path_is_read_by_calendar_month(self):
        """달이 바뀌면 ffp:mK 의 뜻이 한 칸 당겨진다 → 견줄 때는 달력의 달로 맞춘다"""
        self.put('ffp:m00', [('2026-11-27', 4.00), ('2026-12-01', 4.10)])
        self.put('ffp:m01', [('2026-11-27', 4.12), ('2026-12-01', 4.30)])
        self.put('ffp:m02', [('2026-11-27', 4.33)])
        self.put('liq:effr', [('2026-11-30', 4.05)])
        P = build_desk.path(self.c)
        self.assertEqual([m['ym'] for m in P['months']], ['2026-12', '2027-01'])
        dec = P['months'][0]
        self.assertEqual((dec['now'], dec['d1']), (4.10, 4.12))                 # 11/27 의 '1개월 뒤' = 12월
        self.assertEqual(P['months'][1]['d1'], 4.33)
        self.assertEqual(P['steps_far'], 1.0)                                  # (4.30 − 4.05) / 0.25

    def test_curve_spread_and_stale_mark(self):
        days = pd.bdate_range('2025-01-01', '2026-12-28').strftime('%Y-%m-%d')
        self.put('curve:10y', [(d, 4.0 + i * 0.001) for i, d in enumerate(days)])
        self.put('curve:2y', [(d, 4.2) for d in days])
        self.put('curve:3m', [(days[0], 4.0)])                                 # 오래전에 끊긴 만기
        C = build_desk.curve(self.c)
        t = {x['k']: x for x in C['tenors']}
        self.assertIsNone(t['3m']['now'])                                      # 열흘 넘게 묵은 값은 지금 값으로 쓰지 않는다
        self.assertAlmostEqual(t['10y']['now'], 4.0 + (len(days) - 1) * 0.001)
        s = next(x for x in C['spreads'] if x['k'] == '2s10s')
        self.assertAlmostEqual(s['now'], (t['10y']['now'] - 4.2) * 100, places=1)
        self.assertEqual(s['inverted_days'], 0)

    def test_implied_vol_round_trip(self):
        for cp, k in (('C', 105), ('P', 95), ('C', 100)):
            px = build_desk.black(100, k, 0.25, 0.2, 0.99, cp)
            self.assertAlmostEqual(build_desk.implied(px, 100, k, 0.25, 0.99, cp), 20, places=3)
        self.assertIsNone(build_desk.implied(0.0, 100, 105, 0.25, 0.99, 'C'))  # 값이 없으면 풀지 않는다

    def test_term_row_finds_forward_and_skew(self):
        t, df, fwd = 30 / 365, math.exp(-0.045 * 30 / 365), 101.0
        vol = lambda k: 0.2 + (100 - k) * 0.004                                # 낮은 행사가일수록 비싸다
        opts = [(float(k), cp, 0, 100 if cp == 'C' else 150, round(build_desk.black(fwd, k, t, vol(k), df, cp), 4)) for k in range(85, 116) for cp in 'CP']
        r = build_desk.term_row('2026-12-29', '2027-01-28', opts)
        self.assertAlmostEqual(r['fwd'], fwd, delta=0.05)
        self.assertAlmostEqual(r['atm'], vol(101) * 100, delta=0.3)
        self.assertGreater(r['skew'], 3)                                       # 풋 95% − 콜 105% = 약 4%p
        self.assertEqual(r['pc_oi'], 1.5)

    def test_etf_flow_needs_two_days(self):
        self.put('etf:spy:shares', [('2026-12-29', 900.0)])
        self.put('etf:spy:nav', [('2026-12-29', 700.0)])
        E = build_desk.etf(self.c)
        self.assertIsNone(E['rows'][0]['d1'])
        self.assertEqual(E['rows'][0]['aum'], 630.0)
        self.put('etf:spy:shares', [('2026-12-30', 902.0)])
        self.put('etf:spy:nav', [('2026-12-30', 710.0)])
        self.assertEqual(build_desk.etf(self.c)['rows'][0]['d1'], 1420.0)     # 2백만 주 × 710달러 = 14.2억달러

    def test_auction_average_uses_only_earlier_ones(self):
        rows = [(f'C{i}', f'2026-{i + 1:02d}-15', 'Note', '10-Year', 2.0 + i * 0.1, 4.0, 3.9, 60.0, 20.0, 20.0, 40.0, 50.0) for i in range(5)]
        self.c.executemany('INSERT INTO auction VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', rows)
        A = build_desk.auctions(self.c)
        last = A['coupon'][0]
        self.assertEqual((last['date'], last['tenor'], last['n_prev']), ('2026-05-15', 'Note 10년', 4))
        self.assertAlmostEqual(last['btc_avg'], 2.15)                          # 자기 자신은 평균에 넣지 않는다
        self.assertIsNone(A['coupon'][-1]['btc_avg'])                          # 앞선 것이 3건이 안 되면 평균 없음

    def test_surface_fills_holes_and_keeps_last_day(self):
        days = pd.bdate_range('2026-01-01', '2026-12-28').strftime('%Y-%m-%d')
        self.put('a', [(d, 1.0) for d in days])
        self.put('b', [(d, 2.0) for d in days[:-1]])                           # 마지막 날 값이 없다
        self.put('c', [(d, 3.0) for d in days])
        S = build_desk.surface(self.c, ['a', 'b', 'c'], ['가', '나', '다'], lambda r: None if r[1] is None else r[0] - r[2], '2026-01-01', every=5)
        self.assertEqual(S['d'][-1], days[-1])                                 # 뒤에서부터 세어 마지막 날이 꼭 들어간다
        self.assertEqual(S['v'][-1], [1.0, 1.0, 3.0])                          # 빈 칸은 가까운 항목 값으로 메운다(같은 거리면 앞쪽)
        self.assertEqual(S['filled'], 1)
        self.assertIsNone(S['tint'][-1])                                       # 메운 값으로 색을 정하지 않는다
        self.assertEqual(S['tint'][0], -2.0)
        self.assertTrue(all(len(r) == 3 for r in S['v']))
        self.assertIsNone(build_desk.surface(self.c, ['a'], ['가'], lambda r: 0, '2026-12-01'))      # 30줄이 안 되면 면을 만들지 않는다

    def test_empty_db_gives_none_not_zero(self):
        self.assertIsNone(build_desk.curve(self.c))
        self.assertIsNone(build_desk.path(self.c))
        self.assertIsNone(build_desk.auctions(self.c))
        self.assertIsNone(build_desk.vol(self.c))
        self.assertIsNone(build_desk.etf(self.c))
        self.assertEqual(build_desk.calendar(self.c, '2026-12-30'), [])


if __name__ == '__main__':
    unittest.main()
