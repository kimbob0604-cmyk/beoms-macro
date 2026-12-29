"""원장(ledger.py, store.observe): 그때 알던 값과 그때 내린 판정이 남고 다시 꺼내지는지. 인터넷과 실제 DB 를 쓰지 않는다."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config
import ledger
import store


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for p in (mock.patch.object(config, 'DB', self.dir / 'macro.db'), mock.patch.object(config, 'DATA', self.dir / 'data'), mock.patch.object(ledger, 'version', lambda: 'abc1234')):
            p.start()
            self.addCleanup(p.stop)
        self.c = ledger.connect()

    def put(self, key, rows, at, freq='매일'):
        """그 시각에 수집기가 값을 넣은 것처럼"""
        store.observe(self.c, key, [(key, d, float(v)) for d, v in rows], freq, now=datetime.fromisoformat(at))
        self.c.executemany('INSERT OR REPLACE INTO series VALUES (?,?,?)', [(key, d, float(v)) for d, v in rows])
        self.c.commit()

    def obs(self, key):
        return self.c.execute('SELECT date, day, value FROM obs WHERE key=? ORDER BY date, day', (key,)).fetchall()


class Observe(Base):
    def test_new_date_is_recorded_and_unchanged_is_not(self):
        self.put('px:x', [('2026-12-28', 100)], '2026-12-28 16:00')
        self.put('px:x', [('2026-12-28', 100)], '2026-12-28 16:30')
        self.put('px:x', [('2026-12-28', 100)], '2026-12-29 08:00')
        self.assertEqual(self.obs('px:x'), [('2026-12-28', '2026-12-28', 100.0)])

    def test_same_day_changes_keep_the_last_value_of_that_day(self):
        for at, v in (('2026-12-28 10:00', 100), ('2026-12-28 13:00', 101), ('2026-12-28 16:00', 102)):
            self.put('px:x', [('2026-12-28', v)], at)
        self.assertEqual(self.obs('px:x'), [('2026-12-28', '2026-12-28', 102.0)])

    def test_value_from_before_the_ledger_keeps_its_old_value_when_revised(self):
        self.c.execute("INSERT INTO series VALUES ('fred:y', '2026-12-20', 3.55)")      # 원장이 생기기 전에 들어온 값
        self.put('fred:y', [('2026-12-20', 3.52)], '2026-12-29 08:00')
        self.assertEqual(self.obs('fred:y'), [('2026-12-20', '', 3.55), ('2026-12-20', '2026-12-29', 3.52)])

    def test_old_dates_are_outside_the_window_for_daily_series_only(self):
        self.put('px:x', [('2026-11-01', 5)], '2026-12-29 08:00')                     # 매일 자료: 10일 넘은 날짜는 남기지 않는다
        self.put('m:x', [('2026-11-01', 5)], '2026-12-29 08:00', freq='월간')          # 월간 자료: 400일 안이면 남긴다
        self.assertEqual(self.obs('px:x'), [])
        self.assertEqual(len(self.obs('m:x')), 1)

    def test_store_put_writes_the_ledger(self):
        store.put(self.c, 'px:z', [(datetime.now().strftime('%Y-%m-%d'), 7.0)], name='시험', freq='매일')
        self.assertEqual(len(self.obs('px:z')), 1)
        self.assertEqual(store.get(self.c, 'px:z')[0][1], 7.0)


class AsOf(Base):
    def test_returns_what_was_known_then(self):
        self.c.execute("INSERT INTO series VALUES ('k', '2026-12-24', 10.0)")           # 원장 전
        self.put('k', [('2026-12-28', 20)], '2026-12-28 16:00')
        self.put('k', [('2026-12-28', 21), ('2026-12-29', 30)], '2026-12-29 16:00')    # 28일 값이 고쳐지고 29일 값이 새로 들어옴
        self.put('k', [('2026-12-24', 11)], '2026-12-30 09:00')                        # 원장 전 값이 고쳐짐
        self.assertEqual(ledger.asof(self.c, 'k', '2026-12-28 17:00'), [('2026-12-24', 10.0), ('2026-12-28', 20.0)])
        self.assertEqual(ledger.asof(self.c, 'k', '2026-12-29 17:00'), [('2026-12-24', 10.0), ('2026-12-28', 21.0), ('2026-12-29', 30.0)])
        self.assertEqual(ledger.asof(self.c, 'k', '2026-12-30 10:00'), [('2026-12-24', 11.0), ('2026-12-28', 21.0), ('2026-12-29', 30.0)])
        self.assertEqual(ledger.asof(self.c, 'k', '2026-12-30 10:00'), store.get(self.c, 'k'))      # 지금 시각으로 물으면 series 와 같다

    def test_revisions_skip_next_day_finalisation(self):
        self.put('px:us', [('2026-12-28', 100)], '2026-12-28 23:40')                   # 미국 장중
        self.put('px:us', [('2026-12-28', 101)], '2026-12-29 06:10')                   # 다음 날 새벽 종가: 개정이 아니다
        self.put('fred:y', [('2026-12-22', 3.55)], '2026-12-23 08:00', freq='주간')
        self.put('fred:y', [('2026-12-22', 3.52)], '2026-12-30 08:00', freq='주간')     # 일주일 뒤에 고쳐짐
        R = ledger.revisions(self.c)
        self.assertEqual([(r['k'], r['date'], r['old'], r['new']) for r in R], [('fred:y', '2026-12-22', 3.55, 3.52)])


class Verdict(Base):
    TODAY = {'regime': {'cell': '위기', 'risk': 47.0, 'liq': 42.0, 'risk_parts': {'VIX(역)': 78.0, '고베타÷저변동': None}, 'liq_parts': {'달러 60일 변화(역)': 6.0}}}
    TIMING = {'boards': {'bottom': {'count': 1, 'known': 7, 'conds': [{'name': 'ADR < 75', 'on': True, 'value': '70.1'}, {'name': 'VIX > VIX 3개월 (역전)', 'on': False, 'na': True, 'value': None}]},
                         'hot': {'count': 0, 'known': 5, 'conds': [{'name': 'ADR > 120', 'on': False, 'value': '70.1'}]}},
              'alert': {'temp': 90.0, 'word': '뜨거움'}}

    def test_reads_regime_boards_and_thermometer(self):
        V = ledger.verdicts(self.TODAY, self.TIMING)
        self.assertEqual(V['regime.cell'], (None, '위기'))
        self.assertEqual(V['regime.risk'], (47.0, None))
        self.assertEqual(V['regime.risk.고베타÷저변동'], (None, None))
        self.assertEqual(V['bottom.count'], (1.0, None))
        self.assertEqual(V['bottom.ADR < 75'], (1.0, None))                              # 값(70.1)은 싣지 않는다: 실행마다 바뀌어 줄만 는다
        self.assertEqual(V['bottom.VIX > VIX 3개월 (역전)'], (None, '자료 없음'))
        self.assertEqual(V['alert.temp'], (90.0, '뜨거움'))

    def test_only_changes_are_written_and_state_is_rebuilt(self):
        V = ledger.verdicts(self.TODAY, self.TIMING)
        self.assertEqual(ledger.record(self.c, V, at='2026-12-30 08:00'), len(V))
        self.assertEqual(ledger.record(self.c, V, at='2026-12-30 08:30'), 0)             # 같으면 쌓지 않는다
        later = {**V, 'regime.cell': (None, '과열, 균열'), 'regime.risk': (52.0, None)}
        self.assertEqual(ledger.record(self.c, later, at='2026-12-30 09:00', ver='def5678'), 2)
        before, after = ledger.state(self.c, '2026-12-30 08:45'), ledger.state(self.c, '2026-12-30 09:10')
        self.assertEqual((before['regime.cell']['text'], before['regime.risk']['value']), ('위기', 47.0))
        self.assertEqual((after['regime.cell']['text'], after['regime.risk']['value'], after['regime.cell']['ver']), ('과열, 균열', 52.0, 'def5678'))
        self.assertEqual(after['regime.liq']['at'], '2026-12-30 08:00')                  # 안 바뀐 것은 처음 적힌 시각 그대로
        self.assertEqual(ledger.state(self.c, '2026-12-29 00:00'), {})

    def test_missing_files_record_nothing(self):
        self.assertEqual(ledger.verdicts({}, {}), {})


class Sent(Base):
    def test_body_and_levels_are_kept(self):
        self.c.execute("INSERT INTO series VALUES ('kr:kospi', '2026-12-29', 4100.5)")
        self.assertTrue(ledger.sent(self.c, 'report', 'me', '<b>본문</b>', at='2026-12-30 08:01'))
        at, kind, dest, body, basis, ver = self.c.execute('SELECT * FROM sent').fetchone()
        self.assertEqual((at, kind, dest, body, ver), ('2026-12-30 08:01', 'report', 'me', '<b>본문</b>', 'abc1234'))
        self.assertEqual(json.loads(basis)['kr:kospi'], {'date': '2026-12-29', 'value': 4100.5})

    def test_failure_never_raises(self):
        self.c.close()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(ledger.sent(self.c, 'report', 'me', '본문'))


class Page(Base):
    def test_page_file_is_strict_json_with_window_base(self):
        V = ledger.verdicts(Verdict.TODAY, Verdict.TIMING)
        ledger.record(self.c, V, at='2026-10-01 08:00')                                  # 창(45일) 밖
        ledger.record(self.c, {**V, 'regime.cell': (None, '확장')}, at='2026-12-29 08:00')
        ledger.sent(self.c, 'signal', 'me', '글', at='2026-12-29 09:00')
        P = ledger.page(self.c, now=datetime(2026, 12, 30, 9, 0))
        text = json.dumps(P, ensure_ascii=False)
        json.loads(text, parse_constant=lambda x: self.fail(f'브라우저가 읽지 못하는 값 {x}'))
        self.assertEqual(P['base']['regime.cell']['t'], '위기')                           # 창이 시작할 때의 판정
        self.assertEqual([(r['m'], r['t']) for r in P['rows']], [('regime.cell', '확장')])
        self.assertEqual(P['sent'][0]['kind'], 'signal')
        self.assertEqual(P['n']['verdict'], len(V) + 1)

    def test_main_writes_ledger_json(self):
        config.DATA.mkdir(parents=True)
        (config.DATA / 'today.json').write_text(json.dumps(Verdict.TODAY), encoding='utf-8')
        (config.DATA / 'timing.json').write_text(json.dumps(Verdict.TIMING), encoding='utf-8')
        with mock.patch.object(sys, 'argv', ['ledger.py']), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ledger.main(), 0)
        P = json.loads((config.DATA / 'ledger.json').read_text(encoding='utf-8'))
        self.assertTrue(P['start'])
        self.assertEqual(len(P['rows']), len(ledger.verdicts(Verdict.TODAY, Verdict.TIMING)))


if __name__ == '__main__':
    unittest.main()
