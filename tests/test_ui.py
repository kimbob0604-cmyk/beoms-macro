"""매크로 점수의 전주 값(build.regime)과, 화면이 부르는 js·css 가 배포본(site_crypt.py)에 들어가는지 확인."""
import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

import build
import evstat
import config
import site_crypt

ASSET = re.compile(r'(?:src|href)="((?:js|css)/[^"?]+)(\?v=[0-9a-f]{8})?"')


def series(n=900):
    """regime() 이 읽는 계열을 난수 걸음으로 만든다(값의 뜻은 없고, 날짜로 자르는 계산만 본다)"""
    rng = np.random.default_rng(7)
    d = [x.strftime('%Y-%m-%d') for x in pd.bdate_range('2022-01-03', periods=n)]
    keys = ['px:sphb', 'px:splv', 'px:xly', 'px:xlp', 'px:rsp', 'px:spy', 'px:eem', 'px:vix', 'kr:ma60', 'px:spx', 'px:dxy',
            'fred:hy_oas', 'fred:ccc_oas', 'fred:netliq', 'fred:nfci', 'fred:real10y']
    return {k: pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.02, n))), index=d) for k in keys}


class Weekly(unittest.TestCase):
    def test_week_and_day_use_same_score(self):
        S = series()
        R = build.regime(S)
        days = S['px:spx'].index
        K = evstat.known_all(S, days[-1])               # 늦게 공표되는 자료는 그날 알 수 있던 값까지만 자른다
        self.assertEqual(R['w1_date'], days[-6])       # 5거래일 전
        self.assertEqual(R['d1_date'], days[-2])
        for tag in ('w1', 'd1'):
            # 그날까지 자른 데이터로 오늘 점수를 낸 것과 같아야 한다 = 계산식을 따로 두지 않았다
            past = build.regime({k: s[s.index <= R[f'{tag}_date']] for k, s in K.items()}, lagged=False)
            self.assertEqual(R[f'risk_{tag}'], past['risk'], tag)
            self.assertEqual(R[f'liq_{tag}'], past['liq'], tag)
        self.assertNotEqual((R['risk_w1'], R['liq_w1']), (R['risk'], R['liq']))      # 비교가 뜻이 있게 값이 달라야 한다


class Assets(unittest.TestCase):
    pages = sorted(config.PUBLIC.glob('*.html'))

    def test_every_page_has_state_ui(self):
        self.assertTrue(self.pages)
        for page in self.pages:
            found = [a for a, _ in ASSET.findall(page.read_text(encoding='utf-8'))]
            for need in ('css/macro.css', 'css/ui.css', 'js/ui.js', 'js/mu.js'):
                self.assertIn(need, found, page.name)
            self.assertLess(found.index('js/ui.js'), found.index('js/mu.js'), page.name)      # mu.js 가 UI 를 쓴다
            for a in found:
                self.assertTrue((config.PUBLIC / a).is_file(), f'{page.name}: {a}')

    def test_deploy_copy_includes_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'data').mkdir()
            (tmp / 'data' / 'x.json').write_text('{}')
            (tmp / 'salt').write_text('00' * 16)
            out = tmp / 'site'
            with mock.patch.dict(os.environ, {'MACRO_PASS': 'test-only'}), mock.patch.object(config, 'DATA', tmp / 'data'), \
                    mock.patch.object(site_crypt, 'SALT', tmp / 'salt'), mock.patch.object(sys, 'argv', ['site_crypt.py', str(out)]), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(site_crypt.main(), 0)
            for page in self.pages:
                refs = ASSET.findall((out / page.name).read_text(encoding='utf-8'))
                self.assertTrue(refs, page.name)
                for a, ver in refs:
                    self.assertTrue((out / a).is_file(), f'{page.name}: {a}')
                    self.assertTrue(ver, f'{page.name}: {a} 에 내용 해시가 없다')
            self.assertIn('const LOCKED = true;', (out / 'js' / 'mu.js').read_text(encoding='utf-8'))


class JobFailureTest(unittest.TestCase):
    def test_group_failure_is_cleared_by_later_part_success(self):
        import json
        import shutil
        import subprocess
        node = shutil.which('node')
        if not node:
            self.skipTest('node 없음')
        src = (Path(__file__).resolve().parents[1] / 'public' / 'js' / 'mu.js').read_text(encoding='utf-8')
        start = src.index('const openFailures')
        fn = src[start:src.index('function paint()', start)]
        jobs = {'vol': {'ok': False, 'at': '2026-12-01 09:00:00'}, 'vol.cboe': {'ok': True, 'at': '2026-12-02 09:00:00'},
                'kr': {'ok': False, 'at': '2026-12-03 09:00:00'}, 'kr.ecos': {'ok': True, 'at': '2026-12-02 09:00:00'},
                'sent.cnn': {'ok': False, 'at': '2026-12-01 09:00:00'}}
        out = subprocess.run([node, '-e', fn + f'console.log(JSON.stringify(openFailures({json.dumps(jobs)}).map(x => x[0])))'],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), ['kr', 'sent.cnn'])


if __name__ == '__main__':
    unittest.main()
