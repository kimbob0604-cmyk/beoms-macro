"""run_daily.py: 배포 점검에 걸리면 알림을 보내지 않고, 실행 보고에 빌드 시각과 결과를 남긴다."""
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import gate
import run_daily


class Alerts(unittest.TestCase):
    def run_once(self, blocked):
        calls = []

        def fake(cmd, **kw):
            calls.append((cmd[1], kw.get('env', {}).get('MACRO_BUILT')))
            return subprocess.CompletedProcess(cmd, 0)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(run_daily, 'ROOT', Path(tmp)), mock.patch.object(run_daily, 'JOBS', [('market', ['collect_market.py'])]), \
                mock.patch.object(run_daily.subprocess, 'run', fake), mock.patch.object(gate, 'check', return_value=(blocked, [])), \
                mock.patch.object(run_daily.sys, 'argv', ['run_daily.py']), contextlib.redirect_stdout(io.StringIO()):
            run_daily.main()
            report = json.loads((Path(tmp) / 'logs' / 'run_report.json').read_text())
        return calls, report

    def test_blocked_run_sends_no_alerts(self):
        calls, report = self.run_once(['파일 없음: bond.json'])
        self.assertNotIn('alert.py', [c for c, _ in calls])
        self.assertNotIn('chartbook.py', [c for c, _ in calls])

    def test_good_run_sends_alerts_and_stamps_build(self):
        calls, report = self.run_once([])
        names = [c for c, _ in calls]
        self.assertIn('alert.py', names)
        self.assertIn('chartbook.py', names)
        stamp = dict(calls)
        self.assertEqual(stamp['build.py'], report['built'])
        self.assertEqual(stamp['build_short.py'], report['built'])
        self.assertEqual(stamp['build_sim.py'], report['built'])
        self.assertEqual(report['jobs'], {'market': 0, 'build': 0, 'build_short': 0, 'build_sim': 0, 'build_regime': 0, 'build_desk': 0, 'ledger': 0})


if __name__ == '__main__':
    unittest.main()
