"""판단 로그(journal.py)의 확신도와 무효화 조건. 실제 판단 로그(private/)와 DB 를 쓰지 않는다."""
import argparse
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import journal


class Journal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(journal, 'FILE', Path(tmp.name) / 'journal.json'), mock.patch.object(journal, 'today', lambda: '2026-12-30')):
            p.start()
            self.addCleanup(p.stop)

    def add(self, **kw):
        a = argparse.Namespace(**{'made': '2026-12-01', 'due': '2026-12-29', 'kind': '매크로', 'text': '시험', 'action': None, 'cond': None, 'mode': 'any', 'src': None, 'conf': None, 'void': None, **kw})
        j = journal.load()
        with contextlib.redirect_stdout(io.StringIO()):
            journal.cmd_add(a, j)
        return journal.load()['entries'][-1]

    def test_confidence_and_void_are_stored(self):
        e = self.add(conf=70, void='px:vix > 30')
        self.assertEqual((e['conf'], e['void']), (70, 'px:vix > 30'))
        self.assertEqual(self.add()['conf'], None)                       # 안 적어도 된다

    def test_bad_confidence_or_void_is_refused(self):
        with self.assertRaises(SystemExit):
            self.add(conf=120)
        with self.assertRaises(ValueError):
            self.add(void='vix 가 30 넘으면')

    def test_auto_reports_void_hit(self):
        self.add(void='px:vix > 30')
        self.add(void='px:vix > 99')
        vix = {'2026-12-10': 22.0, '2026-12-15': 31.5, '2026-12-20': 25.0}
        with mock.patch.object(journal, 'series', lambda src, start, end: {d: v for d, v in vix.items() if start < d <= end}), contextlib.redirect_stdout(io.StringIO()) as out:
            journal.cmd_auto(None, journal.load())
        a, b = journal.load()['entries']
        self.assertEqual(a['void_hit']['at'], '2026-12-15')
        self.assertIsNone(b['void_hit'])
        self.assertIn('무효화 조건 도달', out.getvalue())

    def test_calibration_groups_by_confidence(self):
        done = [{'conf': 70, 'verdict': '적중'}, {'conf': 75, 'verdict': '오답'}, {'conf': 90, 'verdict': '적중'}, {'conf': None, 'verdict': '적중'}, {'conf': 72, 'verdict': '미발생'}]
        self.assertEqual(journal.calibration(done), [(70, 79, 2, 50), (90, 99, 1, 100)])


if __name__ == '__main__':
    unittest.main()
