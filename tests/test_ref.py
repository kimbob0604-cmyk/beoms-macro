"""대만 거래소(TWSE) 수집: 막힌 것만 실패로 적고, 막힌 뒤에는 차례를 기다리지 않고 다시 받는지 (인터넷·실제 DB 를 쓰지 않는다)"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect_ref as R
import config
import store


class Twse(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(config, 'DB', Path(tmp.name) / 'macro.db'), mock.patch.object(R.time, 'sleep'),
                  mock.patch.object(R.slot, 'due', return_value=False), mock.patch.object(sys, 'argv', ['collect_ref.py'])):
            p.start()
            self.addCleanup(p.stop)
        self.c = store.connect()
        self.c.execute('CREATE TABLE kr_px (date TEXT, code TEXT, close REAL, mcap REAL)')      # 실제 DB 에는 앞 수집기가 만들어 둔 표
        self.c.commit()

    def last(self):
        return self.c.execute("SELECT ok, msg FROM runlog WHERE job='ref.twse' ORDER BY rowid DESC LIMIT 1").fetchone()

    def test_blocked_with_nothing_received_is_a_failure(self):
        with mock.patch.object(R, '_twse', side_effect=RuntimeError('TWSE 거절(호출 제한)')) as call:
            with self.assertRaises(RuntimeError):
                R.twse(self.c)
        self.assertEqual(call.call_count, 2)        # 일별 한 번, 월별 한 번에서 멈춘다

    def test_no_new_data_is_not_a_failure(self):
        with mock.patch.object(R, '_twse', return_value=None):      # 휴장일, 아직 안 나온 달
            self.assertEqual(R.twse(self.c), 0)

    def test_retries_between_slots_only_after_a_failure(self):
        with mock.patch.object(R, '_twse', return_value=(1.5, 2.5)) as call:
            R.main()
            self.assertEqual(call.call_count, 0)    # 실패 기록이 없으면 차례 밖에서는 부르지 않는다
            store.log(self.c, 'ref.twse', False, '0행')
            R.main()
            self.assertGreater(call.call_count, 0)
            self.assertEqual(self.last()[0], 1)
            n = call.call_count
            R.main()
            self.assertEqual(call.call_count, n)    # 풀린 뒤에는 다시 차례를 기다린다

    def test_retry_that_is_still_blocked_stays_failed(self):
        store.log(self.c, 'ref.twse', False, '0행')
        with mock.patch.object(R, '_twse', side_effect=RuntimeError('TWSE 거절(호출 제한)')):
            R.main()
        self.assertEqual(self.last()[0], 0)
        self.assertIn('TWSE 거절', self.last()[1])


if __name__ == '__main__':
    unittest.main()
