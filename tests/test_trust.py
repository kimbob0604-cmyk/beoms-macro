"""숫자와 운영을 믿을 수 있게 고친 것(2026-12-30): 수정주가 이음새, 휴장일 복제, 신호판의 자료 없음, 핵심 수집 실패 코드, 기록의 열쇠 가림, 실패 등급.
인터넷과 실제 DB 를 쓰지 않는다."""
import contextlib
import io
import sys
import tempfile
import types
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build
import collect_deriv
import collect_kr
import collect_market as M
import collect_ref as R
import collect_sent
import collect_vol
import config
import store


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(config, 'DB', Path(tmp.name) / 'macro.db')
        p.start()
        self.addCleanup(p.stop)
        self.c = store.connect()

    def quiet(self, fn, *a):
        with contextlib.redirect_stdout(io.StringIO()):
            return fn(*a)


class FakeYahoo:
    """수정주가를 흉내 낸다. factor 를 바꾸면 그 날짜 앞의 모든 값이 달라진다(배당이 나온 것)"""

    def __init__(self, days=400):
        self.idx = pd.bdate_range(end='2026-12-28', periods=days)
        rng = np.random.default_rng(3)
        self.raw = {t: pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, days))), index=self.idx) for t in ('AAA', 'BBB')}
        self.factor = {'AAA': 1.0, 'BBB': 1.0}
        self.calls = []

    def download(self, tickers, start=None, period=None, **kw):
        one = isinstance(tickers, str)
        ts = [tickers] if one else list(tickers)
        self.calls.append((tuple(ts), 'full' if start else '3mo'))
        cut = self.idx[0] if start else self.idx[-63]
        d = pd.DataFrame({t: (self.raw[t] * self.factor[t])[self.raw[t].index >= cut] for t in ts})
        d.iloc[-1] = d.iloc[-1] * 1.0003                 # 마지막 날은 장중 값이라 부를 때마다 조금 다르다
        return {'Close': d[ts[0]] if one else d}


class Seam(Base):
    A = [('aaa', 'AAA', '가', '주식', '흐름', 0, 2), ('bbb', 'BBB', '나', '주식', '흐름', 0, 2)]

    def setUp(self):
        super().setUp()
        self.yf = FakeYahoo()
        for p in (mock.patch.object(M, 'A', self.A), mock.patch.dict(sys.modules, {'yfinance': self.yf}), mock.patch.object(M.time, 'sleep'),
                  mock.patch.object(sys, 'argv', ['collect_market.py'])):
            p.start()
            self.addCleanup(p.stop)

    def returns(self, key):
        v = [x for _, x in store.get(self.c, f'px:{key}')]
        return np.diff(v) / v[:-1]

    def modes(self):
        return [(t, m) for t, m in self.yf.calls]

    def test_first_run_refetches_everything_once(self):
        store.put(self.c, 'px:aaa', [(str(d.date()), 50.0) for d in self.yf.idx[:350]], name='가')      # 이음새가 쌓인 옛 값
        self.c.commit()
        self.quiet(M.main)
        self.assertEqual(self.modes(), [(('AAA', 'BBB'), 'full')])
        self.yf.calls.clear()
        self.quiet(M.main)
        self.assertEqual(self.modes(), [(('AAA', 'BBB'), '3mo')])       # 한 번 고친 뒤에는 3개월만

    def test_dividend_triggers_full_refetch_of_that_series_only(self):
        self.quiet(M.main)
        self.yf.calls.clear()
        self.yf.factor['AAA'] = 0.995                                  # 배당: 과거 값이 모두 0.5% 내려간다
        self.quiet(M.main)
        self.assertEqual(self.modes(), [(('AAA', 'BBB'), '3mo'), (('AAA',), 'full')])
        true = self.yf.raw['AAA'].pct_change().dropna().to_numpy()
        self.assertLess(np.abs(self.returns('aaa')[:-1] - true[:-1]).max(), 1e-9)      # 창 경계에서 수익률이 끊기지 않는다
        self.yf.calls.clear()
        self.quiet(M.main)
        self.assertEqual(self.modes(), [(('AAA', 'BBB'), '3mo')])       # 다시 맞춘 뒤에는 조용하다

    def test_intraday_last_value_is_not_mistaken_for_adjustment(self):
        self.quiet(M.main)
        self.yf.raw['AAA'].iloc[-1] *= 1.02                             # 마지막 날 값만 바뀜(장중)
        self.yf.calls.clear()
        self.quiet(M.main)
        self.assertEqual(self.modes(), [(('AAA', 'BBB'), '3mo')])


class Holiday(Base):
    def put(self, day, vals):
        for k, v in zip(collect_deriv.FUT_WHO, vals):
            store.put(self.c, f'drv:fut_{k}', [(day, v)], name=k)

    def test_same_three_values_as_previous_day_is_a_copy(self):
        self.put('2026-12-24', (1200, -800, -400))
        self.assertTrue(collect_deriv.holiday_copy(self.c, '2026-12-25', {'frgn': 1200, 'orgn': -800, 'prsn': -400}))
        self.assertFalse(collect_deriv.holiday_copy(self.c, '2026-12-25', {'frgn': 1200, 'orgn': -800, 'prsn': -401}))
        self.assertFalse(collect_deriv.holiday_copy(self.c, '2026-12-23', {'frgn': 1200, 'orgn': -800, 'prsn': -400}))      # 앞 기록이 없으면 복제가 아니다

    def test_stored_copies_are_removed(self):
        self.put('2026-12-23', (10, 20, -30))
        self.put('2026-12-24', (1200, -800, -400))
        self.put('2026-12-25', (1200, -800, -400))
        self.put('2026-12-28', (300, -100, -200))
        self.assertEqual(self.quiet(collect_deriv.drop_holiday_copies, self.c), ['2026-12-25'])
        self.assertEqual([d for d, _ in store.get(self.c, 'drv:fut_frgn')], ['2026-12-23', '2026-12-24', '2026-12-28'])
        self.assertEqual(self.quiet(collect_deriv.drop_holiday_copies, self.c), [])


class Boards(unittest.TestCase):
    def series(self, n=1200):
        rng = np.random.default_rng(11)
        d = [x.strftime('%Y-%m-%d') for x in pd.bdate_range('2022-01-03', periods=n)]
        walk = lambda: pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.012, n))), index=d)
        pct = lambda: pd.Series(rng.uniform(0, 30, n), index=d)
        S = {'kr:kospi': walk(), 'px:ndx': walk(), 'px:vix': pct(), 'vol:vix3m': pct(), 'kr:adr20': pd.Series(rng.uniform(60, 130, n), index=d),
             'kr:forced_pct': pct(), 'kr:credit': walk()}
        S.update({k: pct() for k in ('kr:bblow', 'kr:rsi30', 'kr:nl', 'kr:bbup', 'kr:rsi70', 'kr:nh')})
        return S

    def test_all_inputs_present(self):
        B = build.boards(self.series())
        self.assertEqual((B['bottom']['known'], B['hot']['known']), (8, 5))
        self.assertFalse(any(c['na'] for c in B['bottom']['conds']))

    def test_stopped_series_is_no_data_not_off(self):
        S = self.series()
        S['vol:vix3m'] = S['vol:vix3m'].iloc[:-40]          # 40일 전에 끊긴 계열
        S['px:vix'] = S['px:vix'] * 0 + 99                  # 값이 이어 붙었다면 켜질 조건
        b = build.boards(S)['bottom']
        cond = next(c for c in b['conds'] if c['name'].startswith('VIX > VIX 3개월'))
        self.assertTrue(cond['na'])
        self.assertFalse(cond['on'])
        self.assertIsNone(cond['value'])
        self.assertEqual(b['known'], 7)
        self.assertEqual(len(b['conds']), 8)                # 배포 점검이 세는 조건 수는 그대로

    def test_short_gap_is_carried(self):
        S = self.series()
        S['vol:vix3m'] = S['vol:vix3m'].iloc[:-3]           # 사흘 빈 것은 이어 붙인다
        self.assertEqual(build.boards(S)['bottom']['known'], 8)


class ExitCodes(Base):
    def run_main(self, mod, argv):
        with mock.patch.object(sys, 'argv', argv):
            return self.quiet(mod.main)

    def test_vol_fails_only_when_both_sources_fail(self):
        boom = mock.Mock(side_effect=RuntimeError('막힘'))
        with mock.patch.object(collect_vol, 'cboe', boom), mock.patch.object(collect_vol, 'vkospi', boom):
            self.assertEqual(self.run_main(collect_vol, ['collect_vol.py']), 1)
        with mock.patch.object(collect_vol, 'cboe', return_value=5), mock.patch.object(collect_vol, 'vkospi', boom):
            self.assertEqual(self.run_main(collect_vol, ['collect_vol.py']), 0)

    def test_sent_fails_only_when_every_source_fails(self):
        names = ('cnn', 'crypto', 'dix', 'cboe_pc', 'multpl', 'cftc')
        boom = mock.Mock(side_effect=RuntimeError('막힘'))
        with contextlib.ExitStack() as st:
            for n in names:
                st.enter_context(mock.patch.object(collect_sent, n, boom))
            self.assertEqual(self.run_main(collect_sent, ['collect_sent.py']), 1)
        with contextlib.ExitStack() as st:
            for n in names[1:]:
                st.enter_context(mock.patch.object(collect_sent, n, boom))
            st.enter_context(mock.patch.object(collect_sent, 'cnn', return_value=3))
            self.assertEqual(self.run_main(collect_sent, ['collect_sent.py']), 0)

    def test_kr_fails_only_when_all_three_fail(self):
        boom = mock.Mock(side_effect=RuntimeError('막힘'))
        with mock.patch.object(collect_kr, 'ecos', boom), mock.patch.object(collect_kr, 'kofia_job', boom), mock.patch.object(collect_kr, 'china', boom):
            self.assertEqual(self.run_main(collect_kr, ['collect_kr.py']), 1)
        with mock.patch.object(collect_kr, 'ecos', boom), mock.patch.object(collect_kr, 'kofia_job', boom), mock.patch.object(collect_kr, 'china', return_value=4):
            self.assertEqual(self.run_main(collect_kr, ['collect_kr.py']), 0)


class Secrets(Base):
    KEY = 'ABCD1234SECRETKEY'

    def setUp(self):
        super().setUp()
        p = mock.patch.object(store, '_secrets', [self.KEY])
        p.start()
        self.addCleanup(p.stop)

    def test_log_masks_key_in_exception_text(self):
        store.log(self.c, 'kr.ecos', False, f"ConnectionError: HTTPSConnectionPool url: /api/StatisticSearch/{self.KEY}/json/kr/1/10000/")
        msg = self.c.execute('SELECT msg FROM runlog').fetchone()[0]
        self.assertNotIn(self.KEY, msg)
        self.assertIn('/api/StatisticSearch/***/json', msg)

    def test_scrub_cleans_rows_written_before(self):
        self.c.execute("INSERT INTO runlog VALUES ('2026-12-01 00:00:00', 'kr.ecos', 0, ?)", (f'url /{self.KEY}/json',))
        self.c.execute("INSERT INTO runlog VALUES ('2026-12-01 00:30:00', 'kr.ecos', 1, '10행')")
        self.c.commit()
        self.assertEqual(store.scrub(self.c), 1)
        self.assertFalse(self.c.execute('SELECT 1 FROM runlog WHERE instr(msg, ?)', (self.KEY,)).fetchone())
        self.assertEqual(store.scrub(self.c), 0)


class JobStatus(Base):
    def test_consecutive_failures_and_last_success(self):
        rows = [('2026-12-29 10:00:00', 'deriv.kis', 1), ('2026-12-29 10:30:00', 'deriv.kis', 0), ('2026-12-29 11:00:00', 'deriv.kis', 0),
                ('2026-12-29 10:00:00', 'market', 0), ('2026-12-29 10:30:00', 'market', 1), ('2026-12-29 10:00:00', 'gpu.vast', 0)]
        self.c.executemany('INSERT INTO runlog VALUES (?,?,?,?)', [(at, job, ok, '') for at, job, ok in rows])
        J = build.job_status(self.c)
        self.assertEqual((J['deriv.kis']['ok'], J['deriv.kis']['fails'], J['deriv.kis']['ok_at']), (False, 2, '2026-12-29 10:00:00'))
        self.assertEqual((J['market']['ok'], J['market']['fails'], J['market']['ok_at']), (True, 0, '2026-12-29 10:30:00'))
        self.assertEqual((J['gpu.vast']['fails'], J['gpu.vast']['ok_at']), (1, None))


class TwseRevision(Base):
    def test_todays_value_is_fetched_again_next_day(self):
        self.c.execute('CREATE TABLE kr_px (date TEXT, code TEXT, close REAL, mcap REAL)')
        today = date(2026, 12, 29)                                     # 화요일
        fake = types.SimpleNamespace(today=lambda: today)
        now = types.SimpleNamespace(now=lambda: types.SimpleNamespace(hour=19))
        with mock.patch.object(R, 'date', mock.Mock(wraps=date, today=fake.today)), mock.patch.object(R, 'datetime', now), mock.patch.object(R.time, 'sleep'), \
                mock.patch.object(R, '_twse', return_value=(14.66, 1.0)), mock.patch.object(R, 'DAY_CAP', 3), mock.patch.object(R, 'MONTH_CAP', 0):
            self.quiet(R.twse, self.c)
            done = {d for (d,) in self.c.execute("SELECT date FROM ref_done WHERE src='day'")}
            self.assertNotIn('2026-12-29', done)                       # 당일분은 끝냈다고 적지 않는다
            self.assertIn('2026-12-28', done)
        tomorrow = today + timedelta(days=1)
        with mock.patch.object(R, 'date', mock.Mock(wraps=date, today=lambda: tomorrow)), mock.patch.object(R, 'datetime', types.SimpleNamespace(now=lambda: types.SimpleNamespace(hour=7))), \
                mock.patch.object(R.time, 'sleep'), mock.patch.object(R, '_twse', return_value=(17.06, 1.0)) as call, mock.patch.object(R, 'DAY_CAP', 3), mock.patch.object(R, 'MONTH_CAP', 0):
            self.quiet(R.twse, self.c)
            asked = [a.args[1].isoformat() for a in call.call_args_list if a.args[0] == 'day']
            self.assertIn('2026-12-29', asked)
        self.assertEqual(dict(store.get(self.c, 'tw:frgn'))['2026-12-29'], 17.06)
        self.assertIn('2026-12-29', {d for (d,) in self.c.execute("SELECT date FROM ref_done WHERE src='day'")})


if __name__ == '__main__':
    unittest.main()
