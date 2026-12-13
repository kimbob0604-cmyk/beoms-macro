"""배포 게이트(gate.py)와 상태 표시의 오래됨 기준(ui.js)."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import gate

BUILT = '2026-12-01 09:07'


def fixture(root):
    """통과하는 최소 데이터 한 벌"""
    data = root / 'data'
    (data / 's').mkdir(parents=True)
    conds = lambda n: [{'name': f'c{i}'} for i in range(n)]
    parts = lambda n: {f'p{i}': 50 for i in range(n)}
    bodies = {name: {} for name in gate.STAMPED}
    bodies.update({
        'today': {'regime': {'risk': 50, 'liq': 50, 'risk_parts': parts(6), 'liq_parts': parts(6)}},
        'monitor': {'rows': [0] * 57},
        'timing': {'boards': {'bottom': {'conds': conds(8)}, 'hot': {'conds': conds(5)}}, 'alert': {'sectors': [], 'date': '2026-12-01'}},
        'sector': {'ratios': [0] * 14, 'regions': [0] * 12},
        'trend': {'idx': [0]},
        'short': {'pairs': [0]},
        'status': {'n_series': 477},
    })
    for name, body in bodies.items():
        (data / f'{name}.json').write_text(json.dumps({**body, 'built': BUILT}), encoding='utf-8')
    for name in gate.OTHERS:
        (data / f'{name}.json').write_text(json.dumps([0] * 770 if name == 'catalog' else {}), encoding='utf-8')
    for i in range(gate.MIN_COUNT['files']):
        (data / 's' / f'{i}.json').write_text('{}')
    report = root / 'run_report.json'
    report.write_text(json.dumps({'built': BUILT, 'jobs': {j: 0 for j in ('market', 'gpu', 'build', 'build_short')}}))
    return data, report


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data, self.report = fixture(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)

    def run_gate(self):
        return gate.check(self.data, self.report)

    def edit(self, path, fn):
        obj = json.loads(path.read_text(encoding='utf-8'))
        fn(obj)
        path.write_text(json.dumps(obj), encoding='utf-8')

    def assertBlocked(self, word):
        errors, _ = self.run_gate()
        self.assertTrue(any(word in e for e in errors), errors)

    def test_good_data_passes(self):
        self.assertEqual(self.run_gate(), ([], []))

    def test_build_failure_blocks(self):
        self.edit(self.report, lambda r: r['jobs'].update(build=1))
        self.assertBlocked('빌드 실패')

    def test_missing_build_result_blocks(self):
        self.edit(self.report, lambda r: r['jobs'].pop('build_short'))
        self.assertBlocked('build_short')

    def test_no_report_blocks(self):
        self.report.unlink()
        self.assertBlocked('실행 보고')

    def test_core_collector_failure_blocks_others_warn(self):
        self.edit(self.report, lambda r: r['jobs'].update(gpu=1))
        errors, warns = self.run_gate()
        self.assertEqual(errors, [])
        self.assertTrue(any('gpu' in w for w in warns))
        self.edit(self.report, lambda r: r['jobs'].update(market=1))
        self.assertBlocked('핵심 수집 실패: market')

    def test_alert_calc_failure_and_missing_speculation_block(self):
        self.edit(self.report, lambda r: r['jobs'].update(alert_calc=1))
        self.assertBlocked('핵심 수집 실패: alert_calc')
        self.edit(self.data / 'timing.json', lambda d: d.update(alert=None))
        self.assertBlocked('투기 온도계')

    def test_missing_and_broken_files_block(self):
        (self.data / 'bond.json').unlink()
        (self.data / 'ref.json').write_text('{"built": "' + BUILT + '", "x": NaN}', encoding='utf-8')
        self.assertBlocked('파일 없음: bond.json')
        self.assertBlocked('파일 깨짐: ref.json')

    def test_stale_file_blocks(self):
        self.edit(self.data / 'short.json', lambda d: d.update(built='2026-12-01 08:37'))
        self.assertBlocked('빌드 시각이 다르다: short.json')

    def test_thin_core_content_blocks(self):
        self.edit(self.data / 'today.json', lambda d: d['regime'].update(liq_parts={'a': 1, 'b': None, 'c': None}))
        self.edit(self.data / 'timing.json', lambda d: d['boards']['bottom'].update(conds=[]))
        self.edit(self.data / 'monitor.json', lambda d: d.update(rows=[]))
        errors, _ = self.run_gate()
        for word in ('유동성과 크레딧 구성이 1개', 'bottom 신호판', '크로스에셋 표'):
            self.assertTrue(any(word in e for e in errors), (word, errors))

    def test_main_exit_code(self):
        with mock.patch.object(gate.config, 'DATA', self.data), mock.patch.object(gate, 'REPORT', self.report), mock.patch('builtins.print'):
            self.assertEqual(gate.main(), 0)
            self.report.unlink()
            self.assertEqual(gate.main(), 1)


class Staleness(unittest.TestCase):
    def test_warn_after_90_minutes_error_after_3_hours(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node 없음')
        src = (Path(__file__).resolve().parents[1] / 'public' / 'js' / 'ui.js').read_text(encoding='utf-8')
        start = src.index('const WARN_MIN')
        body = src[start:src.index('// ---------- 자리표시', start)]
        script = body + '''
const at = m => new Date(Date.now() - m * 6e4 + 9 * 36e5).toISOString().slice(0, 16).replace('T', ' ');
console.log(JSON.stringify([60, 89, 92, 178, 183, 900].map(m => level(at(m))).concat(level(''))));'''
        out = subprocess.run([node, '-e', script], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), ['', '', 'stale', 'stale', 'error', 'error', ''])


if __name__ == '__main__':
    unittest.main()
