"""시뮬레이션 탭 자료: 2005년부터의 자산 수익률, 출발 조건에 쓰는 상태 변수(그날까지의 값만), 비슷한 날 이웃 목록.

  python3 build_sim.py     # run_daily.py 가 build_short 뒤에 부른다

내보내는 것  public/data/sim.json (자산, 변수) · public/data/sim_knn.json (이웃 목록. Uint16 을 base64 로)
시뮬레이션 자체는 브라우저 안에서 돈다(public/js/sim.js). 여기서는 재료만 만든다.
국면 점수와 신호 개수는 build.py, build2.py 의 구성과 조건 표를 그대로 불러 지난 날까지 낸다(식을 따로 두지 않는다).
"""
import base64
import json
import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd

import build
import build2
import collect_hist
import config
import store

B, K, GAP = 5, 32, 10            # 묶음 길이(거래일), 이웃 수, 이웃끼리 떨어진 최소 거리(거래일)
CORE = ['vix', 'spx_dd', 'spx_r60', 'spx_rv20', 'baa', 'us10y_d60', 'dxy_r60']      # 비슷한 날을 고르는 상태 변수
# 자산과 lag. 아시아, 유럽 자산은 미국 종가 조건을 본 다음 날에야 살 수 있어 하루 늦게 출발한다
ASSETS = [('px:spx', 0), ('px:ndx', 0), ('px:sox', 0), ('px:rut', 0), ('px:kospi', 1), ('px:kosdaq', 1), ('px:nikkei', 1), ('px:hsi', 1), ('px:stoxx', 1),
          ('px:tlt', 0), ('px:gold', 0), ('px:wti', 0), ('px:copper', 0), ('px:dxy', 0), ('px:usdkrw', 0)]
MIN_DAYS = 4000                  # 표본이 이보다 짧으면 자료가 빠진 것이다


def splice(S, key, old):
    """series 가 시작하기 전은 옛 자료로 잇는다. 겹치는 구간은 series 값을 쓴다"""
    db = S[key].dropna() if key in S else pd.Series(dtype=float)
    S[key] = old if not len(db) else pd.concat([old[old.index < db.index[0]], db]).sort_index()


def netliq(H):
    """연준 순유동성(십억달러) = (총자산 − 재무부 계좌) ÷ 1000 − 역레포. collect_fred.py 와 같은 식"""
    w, t, rr = H['WALCL'], H['WTREGEN'], H['RRPONTSYD']
    at = lambda s: s.reindex(w.index.union(s.index)).ffill().reindex(w.index)
    return ((w - at(t)) / 1000 - at(rr).fillna(0)).dropna().round(1)


def axis_hist(D, spec, cal):
    """build2.axis 를 달력 전체에 한꺼번에: 날마다 (점수, 값이 있는 구성 수)"""
    cols = []
    for _, key, fn, window, invert in spec:
        if key not in D:
            cols.append(pd.Series(np.nan, index=cal))
            continue
        x = fn(D[key]).dropna()
        p = x.rolling(window, min_periods=60).rank(method='max', pct=True) * 100
        p = p.reindex(p.index.union(cal)).ffill().reindex(cal)
        cols.append(100 - p if invert else p)
    X = pd.concat(cols, axis=1)
    cnt = X.notna().sum(axis=1)
    return X.mean(axis=1).where(cnt >= build2.MIN_PARTS).round(0), cnt


def variables(S, H, cal):
    """[(key, 이름, 단위, 소수, 값, 설명)]"""
    on = lambda s, lim=5: s.reindex(s.index.union(cal)).ffill(limit=lim).reindex(cal)
    chg = lambda s, k: (s / s.shift(k) - 1) * 100
    P = lambda k: on(S[k])
    spx, vix, kospi, wti, gold = S['px:spx'].reindex(cal), P('px:vix'), P('px:kospi'), P('px:wti'), P('px:gold')
    wti = wti.where(wti > 0)
    us10y, baa = P('px:us10y'), on(H['BAA10Y'])
    risk, _ = axis_hist(*build.risk_parts(S), cal)
    liq, _ = axis_hist(S, build2.LIQ_SPEC, cal)
    F = build.board_frames(S)
    count = lambda df: on(df.sum(axis=1).loc['2011-06-01':])          # 기준선(3년 상위 5%)이 채워진 뒤부터
    return [
        ('vix', 'VIX', '', 1, vix, ''),
        ('vix_ts', 'VIX ÷ VIX 3개월 (1 넘으면 역전)', '', 2, vix / P('vol:vix3m'), '2009-09부터'),
        ('vix5', 'VIX 5일 변화', '%', 0, chg(vix, 5), ''),
        ('spx_dd', 'S&P500 1년 고점 대비', '%', 1, (spx / spx.rolling(252, min_periods=60).max() - 1) * 100, ''),
        ('spx_ma200', 'S&P500 200일선 대비', '%', 1, (spx / spx.rolling(200).mean() - 1) * 100, ''),
        ('spx_r20', 'S&P500 20일 수익률', '%', 1, chg(spx, 20), ''),
        ('spx_r60', 'S&P500 60일 수익률', '%', 1, chg(spx, 60), ''),
        ('spx_rv20', 'S&P500 20일 실현변동성(연환산)', '%', 1, np.log(spx / spx.shift(1)).rolling(20).std() * 252 ** 0.5 * 100, ''),
        ('baa', 'Baa 회사채 − 국채 10년 스프레드', '%p', 2, baa, 'FRED BAA10Y'),
        ('baa_d60', 'Baa 스프레드 60일 변화', '%p', 2, baa.diff(60), 'FRED BAA10Y'),
        ('hyg_ief60', '하이일드 ÷ 국채 ETF 60일 변화', '%', 1, chg(P('px:hyg') / P('px:ief'), 60), '2007-07부터'),
        ('us10y_d60', '미 10년 금리 60일 변화', 'bp', 0, us10y.diff(60) * 100, ''),
        ('curve', '미 10년 − 3개월', '%p', 2, us10y - P('px:us3m'), ''),
        ('move', 'MOVE (채권 변동성)', '', 0, P('px:move'), ''),
        ('dxy_r60', '달러지수 60일 변화', '%', 1, chg(P('px:dxy'), 60), ''),
        ('wti_r20', 'WTI 20일 변화', '%', 0, chg(wti, 20), '값이 0 이하였던 2020-04 전후는 뺌'),
        ('gold_r60', '금 60일 변화', '%', 1, chg(gold, 60), ''),
        ('cg60', '구리 ÷ 금 60일 변화', '%', 1, chg(P('px:copper') / gold, 60), ''),
        ('krw_r20', '원/달러 20일 변화', '%', 1, chg(P('px:usdkrw'), 20), ''),
        ('kospi_dd', 'KOSPI 1년 고점 대비', '%', 1, (kospi / kospi.rolling(252, min_periods=60).max() - 1) * 100, ''),
        ('kospi_r20', 'KOSPI 20일 수익률', '%', 1, chg(kospi, 20), ''),
        ('risk', '위험선호 점수', '', 0, risk, '구성 4개 이상일 때만'),
        ('liq', '유동성, 크레딧 점수', '', 0, liq, '2024년 봄 전에는 크레딧 스프레드 없이 4개 구성'),
        ('kr_bottom', '바닥 신호 개수 (0~8)', '개', 0, count(F['bottom']), '2011-06부터'),
        ('kr_hot', '과열 신호 개수 (0~5)', '개', 0, count(F['hot']), '2011-06부터'),
    ]


def neighbors(U, first):
    """U: (날 × 상태 변수) 백분위. 날마다 가까운 날 K 개를 서로 GAP 일 넘게 떨어지게 고른다(자기 자신 포함, 가까운 순)"""
    m = len(U)
    cand = m - 1 - B - 1                      # 이웃은 뒤에 5일 묶음(+하루 늦춤)이 남는 날만
    out = np.zeros((first + m, K), dtype='<u2')
    for i in range(m):
        order = np.argsort(((U[:cand + 1] - U[i]) ** 2).sum(axis=1), kind='stable')
        blocked = np.zeros(m + 2 * GAP + 1, dtype=bool)
        got = []
        for j in order:
            if not blocked[j + GAP]:
                got.append(j)
                blocked[j:j + 2 * GAP + 1] = True
                if len(got) == K:
                    break
        out[first + i] = np.array(got) + first
    return out


def build_all(S, M, H):
    cal = pd.Index(S['px:spx'].dropna().index)
    n = len(cal)
    splice(S, 'fred:netliq', netliq(H))
    splice(S, 'fred:nfci', H['NFCI'])
    splice(S, 'fred:real10y', H['DFII10'])
    V = variables(S, H, cal)
    VD = {v[0]: v[4].replace([np.inf, -np.inf], np.nan) for v in V}
    X = pd.concat([VD[k] for k in CORE + ['spx_ma200']], axis=1)
    full = X.notna().all(axis=1).to_numpy()
    first = int(np.argmax(full))
    # 중간에 한 계열이 며칠 비면(휴장 차이, 늦은 발표) 앞 값으로 잇는다. 길게 비면 자료가 끊긴 것이므로 멈춘다
    gap = (~pd.Series(full[first:])).astype(int)
    longest = int(gap.groupby((gap == 0).cumsum()).sum().max())
    if longest > 10:
        raise ValueError(f'핵심 상태 변수가 {longest}거래일 이어서 비었다')
    if n - first < MIN_DAYS:
        raise ValueError(f'표본이 {n - first}일뿐이다(최소 {MIN_DAYS})')
    U = np.column_stack([VD[k].iloc[first:].ffill().rank(pct=True).to_numpy() for k in CORE]).astype(np.float32)
    knn = neighbors(U, first)

    assets = []
    for k, lag in ASSETS:
        s = S[k]
        p = s.reindex(s.index.union(cal)).ffill(limit=5).reindex(cal)
        good = (p > 0) & (p.shift(1) > 0)
        lr = np.log(p.where(good) / p.shift(1).where(good)).fillna(0.0)
        last = p.dropna()
        assets.append({'k': k, 'name': M[k]['name'], 'grp': M[k]['grp'], 'lag': lag, 'last': round(float(last.iloc[-1]), 3), 'dropped': int((~good).iloc[first + 1:].sum()),
                       'r': [int(round(x * 1e5)) for x in lr]})
    vars_ = [{'k': k, 'name': name, 'unit': unit, 'dec': dec, 'note': note, 'from': VD[k].first_valid_index(),
              'v': [None if x != x else round(float(x), dec + 1) for x in VD[k]]} for k, name, unit, dec, _, note in V]
    return {'asof': cal[-1], 'dates': list(cal), 'first': first, 'B': B, 'K': K, 'core': CORE, 'assets': assets, 'vars': vars_}, knn


def main():
    c = store.connect()
    now = os.environ.get('MACRO_BUILT') or datetime.now().strftime('%Y-%m-%d %H:%M')
    try:
        H = collect_hist.load(c)
        miss = [k for k in collect_hist.IDS if k not in H]
        if miss:
            raise ValueError(f'옛 자료가 없다: {", ".join(miss)} (collect_hist.py 를 먼저 돌린다)')
        D, knn = build_all(*build.load(c), H)
    except Exception as e:
        # 앞 실행의 파일을 남겨 두면 화면이 지난 자료를 새것처럼 보인다 → 지운다
        for f in ('sim.json', 'sim_knn.json'):
            (config.DATA / f).unlink(missing_ok=True)
        store.log(c, 'build_sim', False, f'{type(e).__name__}: {e}')
        print(f'build_sim: 실패 — {type(e).__name__}: {e}')
        return 1
    config.DATA.mkdir(parents=True, exist_ok=True)
    dump = lambda name, obj: (config.DATA / name).write_text(json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    dump('sim.json', {'built': now, **D})
    dump('sim_knn.json', {'built': now, 'asof': D['asof'], 'n': len(knn), 'K': K, 'b64': base64.b64encode(knn.tobytes()).decode()})
    store.log(c, 'build_sim', True, f'{D["dates"][D["first"]]}~{D["asof"]}, {len(knn) - D["first"]}거래일')
    print(f'build_sim: {D["dates"][D["first"]]}~{D["asof"]} · {len(knn) - D["first"]}거래일 · 자산 {len(D["assets"])} · 변수 {len(D["vars"])}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
