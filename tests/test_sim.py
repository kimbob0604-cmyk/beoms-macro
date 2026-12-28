"""시뮬레이션 탭: 지난 날의 국면 점수가 오늘 점수와 같은 식인지, 이웃 목록과 자료가 온전한지, 화면 엔진(sim-engine.js)의 계산이 맞는지."""
import base64
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

import build
import build2
import build_sim
import collect_hist
from tests.test_ui import series

ROOT = Path(__file__).resolve().parent.parent
B, K, GAP = build_sim.B, build_sim.K, build_sim.GAP


class History(unittest.TestCase):
    def test_axis_history_matches_todays_score(self):
        S = series()
        cal = pd.Index(S['px:spx'].index)
        D, spec = build.risk_parts(S)
        risk, _ = build_sim.axis_hist(D, spec, cal)
        liq, _ = build_sim.axis_hist(S, build2.LIQ_SPEC, cal)
        for at in (cal[-1], cal[-6], cal[-200]):
            self.assertAlmostEqual(risk[at], build.risk_score(S, at)[0], delta=1e-9)
            self.assertAlmostEqual(liq[at], build2.liq_score(S, at)[0], delta=1e-9)

    def test_too_few_parts_gives_no_score(self):
        S = series()
        cal = pd.Index(S['px:spx'].index)
        few = {k: S[k] for k in ('px:dxy', 'fred:nfci', 'fred:netliq')}
        score, n = build_sim.axis_hist(few, build2.LIQ_SPEC, cal)
        self.assertEqual(int(n.max()), 3)
        self.assertTrue(score.isna().all())

    def test_splice_keeps_current_values(self):
        S = {'x': pd.Series([5.0, 6.0], index=['2015-01-02', '2015-01-09'])}
        build_sim.splice(S, 'x', pd.Series([1.0, 9.0], index=['2014-12-26', '2015-01-02']))
        self.assertEqual(S['x'].to_dict(), {'2014-12-26': 1.0, '2015-01-02': 5.0, '2015-01-09': 6.0})

    def test_csv_parser_drops_blanks_and_rejects_pages(self):
        self.assertEqual(collect_hist.parse_csv('observation_date,NFCI\n2026-01-02,-0.5\n2026-01-09,.\n2026-01-16,0.1\n'), [('2026-01-02', -0.5), ('2026-01-16', 0.1)])
        with self.assertRaises(ValueError):
            collect_hist.parse_csv('<html><body>Access denied, please</body></html>\nx,y\n')


class Neighbors(unittest.TestCase):
    def test_neighbors_are_spaced_valid_and_start_with_self(self):
        m, first = 900, 40
        U = np.random.default_rng(3).random((m, 3)).astype(np.float32)
        nn = build_sim.neighbors(U, first).astype(int)
        self.assertEqual(nn.shape, (first + m, K))
        rows = nn[first:]
        self.assertTrue((rows >= first).all() and (rows <= first + m - 2 - B).all())      # 뒤에 묶음 하나와 하루가 남는다
        for i in (0, 300, m - 2 - B):
            self.assertEqual(rows[i][0], first + i)
            self.assertGreater(np.diff(np.sort(rows[i])).min(), GAP)


def sample(n=700, first=20):
    rng = np.random.default_rng(5)
    dates = [x.strftime('%Y-%m-%d') for x in pd.bdate_range('2020-01-01', periods=n)]
    r = {k: [int(x) for x in rng.normal(20, 1200, n)] for k in ('us1', 'us2', 'kr')}
    v = rng.random(n) * 10
    U = v[first:].argsort().argsort().reshape(-1, 1).astype(np.float32) / (n - first)
    knn = build_sim.neighbors(U, first)
    D = {'dates': dates, 'first': first, 'B': B, 'K': K, 'asof': dates[-1],
         'assets': [{'k': k, 'name': k, 'lag': int(k == 'kr'), 'last': 100, 'dropped': 0, 'r': r[k]} for k in r],
         'vars': [{'k': 'v', 'name': 'v', 'unit': '', 'dec': 1, 'note': '', 'from': dates[0], 'v': [round(float(x), 3) for x in v]}]}
    return D, knn


@unittest.skipUnless(shutil.which('node'), 'node 없음')
class Engine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.D, cls.knn = sample()
        js = f"""const S=require({json.dumps(str(ROOT / 'public/js/sim-engine.js'))}),fs=require('fs'),I=JSON.parse(fs.readFileSync(0));
          const knn=S.decodeKnn(I.b64),E=S.create(I.D,knn),H=20,w={{us1:60,kr:50,us2:-30}},pf=E.portfolio(w),p=E.buildPool([{{k:'v',op:'ge',x:8}}]);
          const an=S.stats(E.analog(pf,p.days,H),H),sim=E.simulate(pf,p.days,H,3000,1),again=E.simulate(pf,p.days,H,3000,1),mc=S.stats(sim,H),d=E.decompose(pf,sim,H);
          let path=0,jump=0;for(let q=0;q<50;q++){{let c=0;for(let j=0;j<H;j++)c+=pf.rf[sim.starts[q*sim.nb+(j/E.B|0)]+pf.lag+j%E.B+1];path=Math.max(path,Math.abs(c-sim.cum[q*(H+1)+H]));
            for(let b=1;b<sim.nb;b++){{const s=sim.starts[q*sim.nb+b-1]+E.B;if(!Array.from(knn.subarray(s*E.K,(s+1)*E.K)).includes(sim.starts[q*sim.nb+b]))jump++;}}}}
          console.log(JSON.stringify({{knn:Array.from(knn.slice(-64)),lag:pf.lag,rf:Array.from(pf.rf.slice(100,110)),days:Array.from(p.days),eps:p.eps.length,med:an.q50[H],q05:an.q05[H],up:an.up[H],N:an.N,es:d.es,esStats:mc.es[H],
            sum:d.c.reduce((a,b)=>a+b,0),same:sim.cum.every((x,i)=>x===again.cum[i]),path,jump,order:pf.parts.map(q=>q.a.k),empty:E.portfolio({{}}).parts.length,none:S.stats(E.analog(pf,new Int32Array(0),H),H)}}))"""
        inp = json.dumps({'D': cls.D, 'b64': base64.b64encode(cls.knn.tobytes()).decode()})
        cls.o = json.loads(subprocess.run(['node', '-e', js], input=inp, capture_output=True, text=True, check=True).stdout)

    def test_neighbor_list_survives_the_trip(self):
        self.assertEqual(self.o['knn'], [int(x) for x in self.knn.reshape(-1)[-64:]])

    def test_portfolio_pairs_same_calendar_day(self):
        """하루 늦은 자산이 섞이면 묶음은 하루 늦게 출발하고, 미국 자산은 하루 당겨 같은 날짜끼리 짝이 된다"""
        self.assertEqual(self.o['lag'], 1)
        x = {a['k']: np.expm1(np.array(a['r']) / 1e5) for a in self.D['assets']}
        want = [np.log(1 + 0.6 * x['us1'][t - 1] + 0.5 * x['kr'][t] - 0.3 * x['us2'][t - 1]) for t in range(100, 110)]
        np.testing.assert_allclose(self.o['rf'], want, atol=1e-6)

    def test_pool_and_actual_cases(self):
        D, H = self.D, 20
        v, n = np.array(D['vars'][0]['v']), len(D['dates'])
        days = [i for i in range(D['first'], n - 1 - B) if v[i] >= 8]
        self.assertEqual(self.o['days'], days)
        self.assertEqual(self.o['eps'], 1 + int((np.diff(days) > 20).sum()))
        x = {a['k']: np.expm1(np.array(a['r']) / 1e5) for a in D['assets']}
        rf = np.zeros(n)
        rf[1:] = np.log(1 + 0.6 * x['us1'][:-1] + 0.5 * x['kr'][1:] - 0.3 * x['us2'][:-1])
        P = np.cumsum(rf)
        e = np.sort([np.expm1(P[t + 1 + H] - P[t + 1]) * 100 for t in days if t + 1 + H <= n - 1])
        self.assertEqual(self.o['N'], len(e))
        self.assertAlmostEqual(self.o['med'], e[int(0.5 * (len(e) - 1))], places=3)
        self.assertAlmostEqual(self.o['q05'], e[int(0.05 * (len(e) - 1))], places=3)
        self.assertAlmostEqual(self.o['up'], (e > 0).mean() * 100, places=3)

    def test_paths_use_real_blocks_and_repeat_with_same_seed(self):
        self.assertTrue(self.o['same'])
        self.assertLess(self.o['path'], 1e-5)       # 경로 = 실제 5일 묶음을 이은 것
        self.assertEqual(self.o['jump'], 0)         # 다음 묶음은 늘 이웃 목록 안에서 고른다

    def test_loss_by_position_adds_up(self):
        self.assertAlmostEqual(self.o['sum'], self.o['es'], places=4)
        self.assertAlmostEqual(self.o['esStats'], self.o['es'], places=3)
        self.assertLess(self.o['es'], 0)

    def test_empty_inputs(self):
        self.assertEqual(self.o['empty'], 0)
        self.assertIsNone(self.o['none'])


class Page(unittest.TestCase):
    def test_module_files_exist(self):
        """html 의 src·href 가 아닌 곳(import map, 3D 모형)에서 부르는 파일도 배포본에 있어야 한다"""
        html = (ROOT / 'public/sim.html').read_text(encoding='utf-8')
        imp = json.loads(html.split('<script type="importmap">')[1].split('</script>')[0])['imports']
        self.assertTrue((ROOT / 'public' / imp['three']).is_file())
        js = (ROOT / 'public/js/sim3d.js').read_text(encoding='utf-8')
        for line in js.splitlines():
            if "from 'three/addons/" in line:
                self.assertTrue((ROOT / 'public' / imp['three/addons/'] / line.split("three/addons/")[1].split("'")[0]).is_file(), line)
        self.assertTrue((ROOT / 'public/img/stage.glb').is_file())


if __name__ == '__main__':
    unittest.main()
