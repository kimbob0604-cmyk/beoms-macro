"""비중 탭 신용 스프레드 ECharts 시범: 값이 원자료와 같고, 칸마다 축이 하나이며, 결측을 채우지 않는다 (node 필요)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COLORS = {k: '#000' for k in ('c1', 'c2', 'c6', 'muted', 'line', 'text', 'sub', 'card')}


def run(C, width=700, zoom=0):
    js = (f"const E=require({json.dumps(str(ROOT / 'public/js/echart-credit.js'))});"
          f"const D=E.data({json.dumps(C)},{zoom});const o=E.option(D,{width},{json.dumps(COLORS)});"
          "const lab=[...E.labelAt(D.dates,%d)];console.log(JSON.stringify({D,o,note:E.note(D),lab,tip:o.tooltip.formatter([{dataIndex:D.dates.length-1}])}))" % width)
    return json.loads(subprocess.run(['node', '-e', js], capture_output=True, text=True, check=True).stdout)


def sample():
    days = ['2026-01-30', '2026-02-02', '2026-02-03', '2026-03-02']
    return {'series': {'hy_oas': {'d': days, 'v': [3.01, 3.02, None, 3.04]},
                       'bbb_oas': {'d': days[:3], 'v': [1.01, 1.02, 1.03]},
                       'ccc_oas': {'d': days, 'v': [9.1, 9.2, 9.3, 9.45]}}}


@unittest.skipUnless(shutil.which('node'), 'node 없음')
class CreditEChart(unittest.TestCase):
    def test_values_are_untouched_and_gaps_stay_gaps(self):
        out = run(sample())
        v = {s['name']: s['data'] for s in out['o']['series']}
        self.assertEqual(v['하이일드'], [3.01, 3.02, None, 3.04])
        self.assertEqual(v['BBB'], [1.01, 1.02, 1.03, None])
        self.assertEqual(v['CCC'], [9.1, 9.2, 9.3, 9.45])
        self.assertFalse(any(s['connectNulls'] for s in out['o']['series']))
        self.assertIn('결측 2건', out['note'])

    def test_one_axis_per_grid_and_units_source_date(self):
        out = run(sample())
        o = out['o']
        self.assertEqual([a['gridIndex'] for a in o['yAxis']], [0, 1])
        self.assertEqual([s['yAxisIndex'] for s in o['series']], [0, 0, 1])
        for word in ('%p', 'FRED', 'ICE BofA', '기준일', 'BBB 2026-02-03'):
            self.assertIn(word, out['note'])
        self.assertIn('9.45%p', out['tip'])

    def test_zoom_keeps_recent_days_and_phone_has_fewer_labels(self):
        self.assertEqual(run(sample(), zoom=30)['D']['dates'], ['2026-02-02', '2026-02-03', '2026-03-02'])
        days = [f'{y}-{m:02d}-{d:02d}' for y in (2024, 2025, 2026) for m in range(1, 13) for d in (3, 17)]
        C = {'series': {k: {'d': days, 'v': [1.0] * len(days)} for k in ('hy_oas', 'bbb_oas', 'ccc_oas')}}
        phone, desk = run(C, width=320)['lab'], run(C, width=800)['lab']
        self.assertTrue(3 <= len(phone) <= 4)
        self.assertGreater(len(desk), len(phone))


if __name__ == '__main__':
    unittest.main()
