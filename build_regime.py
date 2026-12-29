"""국면 탭 자료: 두 평면(위험선호 × 유동성·크레딧, 성장 × 물가)의 지난 궤적과, 칸마다 그 뒤 자산이 어땠는지.

  python3 build_regime.py     # run_daily.py 가 build_sim 뒤에 부른다

내보내는 것  public/data/regime.json
국면이라는 말이 쓸모가 있는지 여기서 판정한다: 칸에 따라 그 뒤 수익률이 '아무 때나'와 다른가.
  - 점수와 칸은 build.py, build2.py 의 구성과 완충(45~55)을 그대로 쓴다. 늦게 공표되는 자료는 알 수 있게 된 날부터 쓴다(evstat.LAG).
  - 달력을 보유 기간(20, 60거래일)마다 끊어, 끊은 날의 칸으로 나눈다. 구간이 겹치지 않는다.
  - 진입은 다음 거래일 종가. 칸마다 평균과 90% 부트스트랩 구간, 구간 수가 10 미만이면 숫자를 내지 않는다.
  - 2005년부터. 하이일드·CCC 스프레드는 3년치뿐이라 그 앞은 Baa 스프레드가 신용 묶음을 맡는다.
"""
import json
import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd

import build
import build2
import build_sim
import collect_hist
import config
import evstat
import store

HZ = {'1개월': 20, '3개월': 60}
TRAIL = 250                   # 궤적에 싣는 거래일
MIN_DAYS = 3000


def long_history(S, H):
    """2005년부터 보려고 옛 자료를 잇는다(build_sim.py 와 같은 방식)"""
    build_sim.splice(S, 'fred:netliq', build_sim.netliq(H))
    build_sim.splice(S, 'fred:nfci', H['NFCI'])
    build_sim.splice(S, 'fred:real10y', H['DFII10'])
    build_sim.splice(S, 'fred:baa10y', H['BAA10Y'])
    if 'px:us10y' in S:
        x = pd.concat([S['px:us10y'], H['DFII10']], axis=1).dropna()
        build_sim.splice(S, 'fred:bei10y', (x.iloc[:, 0] - x.iloc[:, 1]).round(2))       # 기대인플레 = 명목 10년 − 실질 10년
    return S


def one_plane(key, name, cal, X, Y, names, S, M):
    """X, Y = (축 이름, 재료, 구성). 돌려주는 값: 화면에 싣는 평면 하나"""
    px, _, _ = build2.axis_path(X[1], X[2], cal)
    py, _, _ = build2.axis_path(Y[1], Y[2], cal)
    both = pd.concat([build2.sides(px), build2.sides(py)], axis=1).dropna()
    if len(both) < MIN_DAYS:
        raise ValueError(f'{name}: 두 축이 다 있는 날이 {len(both)}일뿐이다(최소 {MIN_DAYS})')
    cells = pd.Series([names[(int(a), int(b))] for a, b in both.to_numpy()], index=both.index)
    order = [names[k] for k in ((1, 1), (1, 0), (0, 1), (0, 0))]
    run = (cells != cells.shift()).cumsum()
    since = cells.index[(run == run.iloc[-1]).to_numpy().argmax()]
    pos = {d: i for i, d in enumerate(cal)}
    first = pos[cells.index[0]]
    table = []
    for k, _ in build_sim.ASSETS:
        if k not in S:
            continue
        p = S[k].dropna()
        p = p.where(p > 0).reindex(p.index.union(cal)).ffill(limit=5).reindex(cal)
        row = {'k': k, 'name': M[k]['name'], 'grp': M[k]['grp']}
        for h, n in HZ.items():
            f = evstat.forward(p, n)
            at = [cal[i] for i in range(first, len(cal) - n - evstat.ENTRY, n)]          # 겹치지 않는 구간의 첫날
            v = f.reindex(at).dropna()
            c = cells.reindex(v.index)
            row[h] = {nm: evstat.cell(v[c == nm], v) for nm in order}
        table.append(row)
    boxes = [x[h][nm] for x in table for h in HZ for nm in order]
    shown = [b for b in boxes if not b['thin']]
    tail = lambda s: [None if v != v else float(v) for v in s.reindex(cal[-TRAIL:])]
    return {'key': key, 'name': name, 'x': X[0], 'y': Y[0], 'cells': order, 'now': cells.iloc[-1], 'since': since, 'from': cells.index[0],
            'share': {nm: round(float((cells == nm).mean() * 100), 0) for nm in order},
            'spells': {nm: int(((cells == nm) & (cells != cells.shift())).sum()) for nm in order},
            'path': {'d': list(cal[-TRAIL:]), 'x': tail(px), 'y': tail(py)}, 'table': table,
            'verdict': {'cells': len(shown), 'sig': sum(b['sig'] for b in shown), 'thin': len(boxes) - len(shown), 'chance': 100 - (evstat.CI[1] - evstat.CI[0])}}


def build_all(S, M, H):
    S = long_history(S, H)
    cal = pd.Index(S['px:spx'].dropna().index)
    K = evstat.known_all(S, cal[-1])
    D, rspec = build.risk_parts(K)
    Q = build2.macro_parts(K)
    return {'asof': cal[-1], 'band': list(build2.BAND), 'rule': evstat.RULE, 'horizons': HZ,
            'planes': [one_plane('risk_liq', '위험선호 × 유동성·크레딧', cal, ('위험선호', D, rspec), ('유동성·크레딧', K, build2.LIQ_SPEC), build.CELLS, S, M),
                       one_plane('growth_infl', '성장 × 물가 (시장이 가격에 넣은 것)', cal, ('성장', Q, build2.GROWTH_SPEC), ('물가', Q, build2.INFL_SPEC), build.MACRO_CELLS, S, M)]}


def main():
    c = store.connect()
    now = os.environ.get('MACRO_BUILT') or datetime.now().strftime('%Y-%m-%d %H:%M')
    out = config.DATA / 'regime.json'
    try:
        H = collect_hist.load(c)
        miss = [k for k in collect_hist.IDS if k not in H]
        if miss:
            raise ValueError(f'옛 자료가 없다: {", ".join(miss)} (collect_hist.py 를 먼저 돌린다)')
        D = build_all(*build.load(c), H)
    except Exception as e:
        out.unlink(missing_ok=True)               # 앞 실행의 파일을 남겨 두면 지난 자료를 새것처럼 보인다
        store.log(c, 'build_regime', False, f'{type(e).__name__}: {e}')
        print(f'build_regime: 실패 — {type(e).__name__}: {e}')
        return 1
    config.DATA.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'built': now, **D}, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    msg = ' · '.join(f"{p['name'].split(' (')[0]} {p['now']} ({p['verdict']['sig']}/{p['verdict']['cells']}칸이 평균과 다름)" for p in D['planes'])
    store.log(c, 'build_regime', True, msg)
    print(f'build_regime: {D["planes"][0]["from"]}~{D["asof"]} · {msg}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
