"""2단계 화면용 JSON: weight.json(비중) · flow.json(수급·포지셔닝) · sentiment.json(공탐지수) · credit.json(AI 크레딧).
build.py 가 불러 쓴다. 여기서 만든 파생 계열(한국판 공탐지수·AI 크레딧 스트레스·주식위험프리미엄)은 S·M 에 넣어 페어 화면 목록에도 나오게 한다."""
import json

import numpy as np
import pandas as pd

import config
import evstat

H = {'1개월': 20, '3개월': 60, '6개월': 120, '12개월': 250}


def r(v, d=2):
    return None if v is None or v != v or np.isinf(v) else round(float(v), d)


def pct_rank(s, window=500):
    s = s.dropna().tail(window)
    return None if len(s) < 60 else float((s <= s.iloc[-1]).mean() * 100)


def roll_pct(s, window=500, minp=120):
    """날짜마다 '그날 값이 직전 window 개 중 몇 %인가' (그날까지의 값만 사용)"""
    return s.rolling(window, min_periods=minp).rank(pct=True) * 100


def tail(s, n=750, d=2):
    s = s.dropna().tail(n)
    return {'d': list(s.index), 'v': [r(v, d) for v in s]}


def last(S, k, d=2):
    return None if k not in S or not len(S[k].dropna()) else r(S[k].dropna().iloc[-1], d)


def asof(S, k):
    return None if k not in S or not len(S[k].dropna()) else S[k].dropna().index[-1]


def chg(S, k, n, pct=True):
    s = S[k].dropna()
    if len(s) <= n:
        return None
    return r((s.iloc[-1] / s.iloc[-1 - n] - 1) * 100 if pct else s.iloc[-1] - s.iloc[-1 - n], 2)


def events(idx, mask, start, gap=evstat.GAP):
    """신호가 새로 켜진 날의 목록 (규칙은 evstat.py)"""
    return evstat.events(idx, mask, start, gap)


def evidence(px, mask, start):
    """신호(mask) 뒤 px 의 수익률 vs 아무 날 (규칙은 evstat.py: 새로 켜진 날, 다음 거래일 진입, 겹치지 않는 창, 90% 구간)"""
    return evstat.evidence(px, mask, start, H)


# ── 유동성·크레딧 축 (국면) ──
MIN_PARTS = 4       # 국면의 한 축은 구성 중 이만큼 값이 있어야 점수를 낸다(구성이 5개 이하인 축은 하나 모자란 것까지). 모자라면 점수 None → 화면에 '자료 부족'
BAND = (45, 55)     # 국면 경계의 완충. 점수가 이 사이에 있는 동안은 앞의 칸을 그대로 둔다


def need(spec):
    return min(MIN_PARTS, max(2, len(spec) - 1))


def bundles(parts, spec):
    """구성별 백분위 → 묶음별 평균. 서로 상관이 높은 구성은 한 묶음으로 넣어 한 번만 센다"""
    g = {}
    for name, *_, bundle in spec:
        if parts.get(name) is not None:
            g.setdefault(bundle, []).append(parts[name])
    return {b: float(np.mean(v)) for b, v in g.items()}


def axis(S, spec, at=None, raw=None):
    """spec: [(이름, 계열 key, 변환, 백분위 창, 뒤집기, 묶음)]. 점수 = 묶음 평균들의 평균.
    돌려주는 값: (점수 또는 None, {이름: 백분위}, {이름: 기준일}). at 이 있으면 그날까지만 본다.
    S 는 '알 수 있게 된 날' 기준(evstat.known_all)이고, raw 를 주면 기준일은 원래 관측일로 적는다"""
    parts, asof_ = {}, {}
    for name, key, fn, window, invert, _ in spec:
        x = None
        if key in S:
            x = fn(S[key]) if at is None else fn(S[key])[lambda v: v.index <= at]
            x = x.dropna()
        p = None if x is None else pct_rank(x, window)
        parts[name] = None if p is None else 100 - p if invert else p
        when = None
        if p is not None:                                             # 점수에 쓴 값이 있을 때만
            src = fn(raw[key]).dropna() if raw is not None and at is None and key in raw else x
            when = src.index[-1]
        asof_[name] = when
    v = [x for x in parts.values() if x is not None]
    B = bundles(parts, spec)
    ok = len(v) >= need(spec) and len(B) >= 2
    return (r(np.mean(list(B.values())), 0) if ok else None), {k: r(x, 0) for k, x in parts.items()}, asof_


def axis_path(D, spec, cal):
    """axis 를 달력 전체에 한꺼번에: 날마다 (점수, 값이 있는 구성 수, 묶음 사이 흩어짐)"""
    cols, tags = [], []
    for _, key, fn, window, invert, bundle in spec:
        tags.append(bundle)
        if key not in D:
            cols.append(pd.Series(np.nan, index=cal))
            continue
        x = fn(D[key]).dropna()
        p = x.rolling(window, min_periods=60).rank(method='max', pct=True) * 100
        p = p.reindex(p.index.union(cal)).ffill().reindex(cal)
        cols.append(100 - p if invert else p)
    X = pd.concat(cols, axis=1)
    X.columns = range(len(cols))
    cnt = X.notna().sum(axis=1)
    G = pd.concat({b: X[[i for i, t in enumerate(tags) if t == b]].mean(axis=1) for b in dict.fromkeys(tags)}, axis=1)
    ok = (cnt >= need(spec)) & (G.notna().sum(axis=1) >= 2)
    return G.mean(axis=1).where(ok).round(0), cnt, G.std(axis=1, ddof=0).where(ok)


def sides(path, band=BAND):
    """점수 경로 → 날마다 높은 쪽(1)인지 낮은 쪽(0)인지. 완충을 넘어야 바뀐다. 점수가 없는 날은 앞의 쪽을 이어 간다"""
    lo, hi = band
    out, cur = [], None
    for v in path.to_numpy():
        if v == v:
            if cur is None:
                cur = 1 if v >= 50 else 0
            elif v >= hi:
                cur = 1
            elif v <= lo:
                cur = 0
        out.append(np.nan if cur is None else cur)
    return pd.Series(out, index=path.index)


def spread(parts, spec):
    """묶음 사이 흩어짐(표준편차). 크면 구성이 서로 다른 말을 하고 있다"""
    B = list(bundles(parts, spec).values())
    return r(np.std(B), 0) if len(B) >= 2 else None


# 유동성·크레딧 축 구성. 묶음: 신용 / 유동성 / 달러와 실질금리. build.regime 과 build_sim.py(지난 날의 점수)가 같이 쓴다
LIQ_SPEC = [
    ('하이일드 스프레드 60일 변화(역)', 'fred:hy_oas', lambda s: -s.diff(60), 500, False, '신용'),
    ('CCC 스프레드 60일 변화(역)', 'fred:ccc_oas', lambda s: -s.diff(60), 500, False, '신용'),
    ('Baa 스프레드 60일 변화(역)', 'fred:baa10y', lambda s: -s.diff(60), 500, False, '신용'),
    ('연준 순유동성 13주 변화', 'fred:netliq', lambda s: s.diff(13), 260, False, '유동성'),
    ('금융여건 NFCI(역)', 'fred:nfci', lambda s: -s, 260, False, '유동성'),
    ('달러 60일 변화(역)', 'px:dxy', lambda s: -s.pct_change(60), 500, False, '달러와 실질금리'),
    ('실질금리 60일 변화(역)', 'fred:real10y', lambda s: -s.diff(60), 500, False, '달러와 실질금리'),
]
_pos = lambda s: s.where(s > 0)       # 유가는 2020-04 에 음수가 있었다
# 시장이 가격에 넣은 성장과 물가. 지표 발표가 아니라 값이 매일 나오는 가격으로 본다
GROWTH_SPEC = [
    ('구리÷금 60일 변화', 'px:copper|px:gold', lambda s: s.pct_change(60), 500, False, '원자재'),
    ('산업재÷유틸리티 60일 변화', 'px:xli|px:xlu', lambda s: s.pct_change(60), 500, False, '업종'),
    ('소형주÷대형주 60일 변화', 'px:rut|px:spx', lambda s: s.pct_change(60), 500, False, '소형주'),
    ('신규 실업수당 청구 13주 변화(역)', 'fred:claims', lambda s: -s.rolling(4).mean().pct_change(13), 260, False, '고용'),
]
INFL_SPEC = [
    ('기대인플레 10년 60일 변화', 'fred:bei10y', lambda s: s.diff(60), 500, False, '기대인플레'),
    ('원자재 지수 60일 수익률', 'px:dbc', lambda s: s.pct_change(60), 500, False, '원자재'),
    ('유가 60일 수익률', 'px:wti', lambda s: _pos(s).pct_change(60), 500, False, '원자재'),
]
MACRO_PAIRS = [('px:copper', 'px:gold'), ('px:xli', 'px:xlu'), ('px:rut', 'px:spx')]


def liq_score(S, at=None, raw=None):
    return axis(S, LIQ_SPEC, at, raw)


def macro_parts(S):
    """성장·물가 축의 재료(비율 계열 포함)"""
    D = dict(S)
    for a, b in MACRO_PAIRS:
        if a in S and b in S:
            x = pd.concat([S[a], S[b]], axis=1).dropna()
            D[f'{a}|{b}'] = x.iloc[:, 0] / x.iloc[:, 1]
    return D


# ── 파생 계열 ──
def derive(S, M):
    def add(key, s, name, grp, unit, use, dec=1, diff=1, source='자체 계산', freq='매일'):
        s = s.dropna()
        if len(s):
            S[key] = s
            M[key] = {'name': name, 'grp': grp, 'unit': unit, 'source': source, 'freq': freq, 'use': use, 'diff': diff, 'dec': dec, 'note': None, 'asof': s.index[-1], 'fetched_at': None}
    k = S['kr:kospi']
    idx = S['kr:adr20'].index
    on = lambda s: s.reindex(s.index.union(idx)).ffill().reindex(idx)
    comp = {
        'ADR(20일)': roll_pct(S['kr:adr20']), '60일선 위 종목 비율': roll_pct(S['kr:ma60']), '신고가 − 신저가': roll_pct(S['kr:nh'] - S['kr:nl']),
        'KOSPI ÷ 125일 평균': roll_pct(on(k / k.rolling(125).mean())), 'VKOSPI(역)': 100 - roll_pct(on(S['vol:vkospi'])) if 'vol:vkospi' in S else None,
        '신용잔고 20일 변화': roll_pct(on(S['kr:credit'].pct_change(20))) if 'kr:credit' in S else None,
        '반대매매 비중(역)': 100 - roll_pct(on(S['kr:forced_pct'].rolling(5).mean())) if 'kr:forced_pct' in S else None,
        '원/달러 20일 변화(역)': 100 - roll_pct(on(S['px:usdkrw'].pct_change(20))),
    }
    comp = {n: s for n, s in comp.items() if s is not None}
    fg = pd.concat(comp, axis=1)
    krfg = fg.mean(axis=1, skipna=True)[fg.notna().sum(axis=1) >= 4]
    add('sent:krfg', krfg, '한국판 공탐지수', '심리', '점', '타이밍')
    # AI 크레딧 스트레스 (0~100, 높을수록 스트레스)
    us = S['fred:hy_oas'].index
    onu = lambda s: s.reindex(s.index.union(us)).ffill().reindex(us)
    dd = lambda key: onu((1 - S[key] / S[key].rolling(250, min_periods=60).max()) * 100) if key in S else None
    ac = {'CCC 스프레드': roll_pct(S['fred:ccc_oas']), '하이일드 스프레드': roll_pct(S['fred:hy_oas']), 'B 스프레드': roll_pct(S['fred:b_oas']),
          'BDC ETF 60일 수익률(역)': 100 - roll_pct(onu(S['px:bizd'].pct_change(60))), '레버리지론 ETF 60일 수익률(역)': 100 - roll_pct(onu(S['px:bkln'].pct_change(60))),
          '오라클 고점 대비 낙폭': roll_pct(dd('px:orcl')), '코어위브 고점 대비 낙폭': roll_pct(dd('px:crwv'), 500, 60), '네비우스 고점 대비 낙폭': roll_pct(dd('px:nbis'), 500, 60)}
    af = pd.concat(ac, axis=1)
    stress = af.mean(axis=1, skipna=True)[af.notna().sum(axis=1) >= 4]
    add('credit:ai_stress', stress, 'AI 크레딧 스트레스 지수', '크레딧', '점', '비중,섹터')
    if 'val:sp_ey' in S:
        x = pd.concat([S['val:sp_ey'], S['fred:real10y'].reindex(S['fred:real10y'].index.union(S['val:sp_ey'].index)).ffill()], axis=1).dropna()
        add('val:erp', x.iloc[:, 0] - x.iloc[:, 1], '주식위험프리미엄 (이익수익률 − 실질금리)', '밸류에이션', '%p', '비중', dec=2)
    return {'krfg': {n: r(s.dropna().iloc[-1], 0) if len(s.dropna()) else None for n, s in comp.items()}, 'stress': {n: r(s.dropna().iloc[-1], 0) if len(s.dropna()) else None for n, s in ac.items()}}


def build(S, M, dump, now, regime):
    parts = derive(S, M)
    k = S['kr:kospi']
    extra = []          # 오늘 바뀐 것에 더할 항목

    def cross(key, level, below, text, use):
        s = S[key].dropna()
        if len(s) < 2:
            return
        a, b = s.iloc[-2], s.iloc[-1]
        if (a >= level > b) if below else (a <= level < b):
            extra.append({'use': use, 'text': text.format(v=r(b, 1)), 'date': s.index[-1]})

    # ── 공탐지수 ──
    word = lambda v: None if v is None else '극단 공포' if v < 25 else '공포' if v < 45 else '중립' if v < 55 else '탐욕' if v < 75 else '극단 탐욕'
    cnn, kf = S.get('sent:cnn'), S['sent:krfg']
    dump('sentiment.json', {
        'built': now,
        'cnn': None if cnn is None else {'last': last(S, 'sent:cnn', 1), 'date': asof(S, 'sent:cnn'), 'word': word(last(S, 'sent:cnn')), 'series': tail(cnn, 400, 1),
                                         'parts': {M[x]['name'].replace('CNN 구성 — ', ''): last(S, x, 0) for x in sorted(S) if x.startswith('sent:cnn:')}},
        'kr': {'last': r(kf.iloc[-1], 1), 'date': kf.index[-1], 'word': word(kf.iloc[-1]), 'series': tail(kf, 750, 1), 'parts': parts['krfg'],
               'fear': evidence(k, kf <= 20, '2012-01-01'), 'greed': evidence(k, kf >= 80, '2012-01-01')},
        'crypto': {'last': last(S, 'sent:crypto', 0), 'date': asof(S, 'sent:crypto'), 'word': word(last(S, 'sent:crypto'))},
        'pc': {x: {'last': last(S, f'sent:{x}'), 'date': asof(S, f'sent:{x}'), 'n': len(S[f'sent:{x}'])} for x in ('pc_total', 'pc_equity', 'pc_index') if f'sent:{x}' in S}})
    cross('sent:cnn', 25, True, 'CNN 공탐지수가 25 아래로 내려왔다 ({v}) — 극단 공포', '타이밍')
    cross('sent:cnn', 25, False, 'CNN 공탐지수가 25 위로 올라왔다 ({v}) — 극단 공포 탈출', '타이밍')
    cross('sent:cnn', 75, False, 'CNN 공탐지수가 75를 넘었다 ({v}) — 극단 탐욕', '타이밍')
    cross('sent:krfg', 20, True, '한국판 공탐지수가 20 아래로 내려왔다 ({v}) — 극단 공포', '타이밍')
    cross('sent:krfg', 80, False, '한국판 공탐지수가 80을 넘었다 ({v}) — 극단 탐욕', '타이밍')

    # ── 수급·포지셔닝 ──
    cr = S['kr:credit']
    c5 = cr.pct_change(5) * 100
    fp = S['kr:forced_pct']
    dix5 = S['flow:dix'].rolling(5).mean()
    cf = []
    for key, _, kor in __import__('collect_sent').CFTC:
        lev, am = S.get(f'cftc:{key}:lev'), S.get(f'cftc:{key}:am')
        if lev is None:
            continue
        cf.append({'key': key, 'name': kor, 'date': lev.index[-1], 'lev': r(lev.iloc[-1], 1), 'lev_w': r(lev.iloc[-1] - lev.iloc[-2], 1), 'lev_pct': r(pct_rank(lev, 156), 0),
                   'am': r(am.iloc[-1], 1), 'am_w': r(am.iloc[-1] - am.iloc[-2], 1), 'am_pct': r(pct_rank(am, 156), 0), 'series': {'d': list(lev.index[-156:]), 'lev': [r(v, 1) for v in lev.iloc[-156:]], 'am': [r(v, 1) for v in am.iloc[-156:]]}})
    dump('flow.json', {
        'built': now,
        'credit': {'date': cr.index[-1], 'last': last(S, 'kr:credit'), 'kospi': last(S, 'kr:credit_kospi'), 'kosdaq': last(S, 'kr:credit_kosdaq'), 'd5': r(c5.iloc[-1], 1), 'd20': chg(S, 'kr:credit', 20), 'pct': r(pct_rank(cr, 750), 0),
                   'deposit': last(S, 'kr:deposit'), 'deposit_d20': chg(S, 'kr:deposit', 20), 'ratio': last(S, 'kr:credit_ratio', 1), 'ratio_pct': r(pct_rank(S['kr:credit_ratio'], 750), 0),
                   'forced': last(S, 'kr:forced', 0), 'forced_pct': last(S, 'kr:forced_pct', 1), 'forced_rank': r(pct_rank(fp, 750), 0), 'loan': last(S, 'kr:stock_loan'),
                   'series': {x: tail(S[f'kr:{x}'], 750) for x in ('credit', 'deposit', 'credit_ratio', 'forced_pct')}, 'kospi_s': tail(k, 750, 1),
                   'ev_drop': evidence(k, c5 <= -3, '2011-01-01'), 'ev_forced': evidence(k, fp.rolling(5).mean() >= fp.rolling(5).mean().rolling(750, min_periods=250).quantile(0.95).shift(1), '2011-06-01')},
        'china': {'date': asof(S, 'cn:margin'), 'last': last(S, 'cn:margin', 0), 'd20': chg(S, 'cn:margin', 20), 'series': tail(S['cn:margin'], 750, 0), 'sh': tail(S['px:shcomp'], 750, 1)},
        'cftc': cf,
        'dix': {'date': asof(S, 'flow:dix'), 'last': last(S, 'flow:dix', 1), 'avg5': r(dix5.iloc[-1], 1), 'pct': r(pct_rank(S['flow:dix'], 750), 0), 'gex': last(S, 'flow:gex'), 'gex_pct': r(pct_rank(S['flow:gex'], 750), 0),
                'series': tail(S['flow:dix'], 500, 1), 'avg5_s': tail(dix5, 500, 1), 'gex_s': tail(S['flow:gex'], 500, 2), 'spx': tail(S['flow:dix_spx'], 500, 0),
                'ev45': evidence(S['flow:dix_spx'], dix5 >= 45, '2011-06-01'), 'ev_gexneg': evidence(S['flow:dix_spx'], S['flow:gex'] < 0, '2011-06-01')}})
    if c5.iloc[-1] <= -3 < c5.iloc[-2]:
        extra.append({'use': '타이밍', 'date': cr.index[-1], 'text': f'신용잔고가 5일 동안 {c5.iloc[-1]:.1f}% 줄었다 — 반대매매·투매 신호'})
    cross('flow:dix', 45, False, 'DIX가 45%를 넘었다 ({v}%) — 장외에서 매수 우위', '타이밍')

    # ── 비중: 크레딧·금리·유동성·경기·밸류에이션 ──
    hy = S['fred:hy_oas']
    hy20 = (hy - hy.shift(20)) * 100
    if hy20.iloc[-1] >= 50 > hy20.iloc[-2]:
        extra.append({'use': '비중', 'date': hy.index[-1], 'text': f'하이일드 스프레드가 20일 동안 {hy20.iloc[-1]:.0f}bp 벌어졌다 — 신용 위험 경보'})
    cross('fred:t10y2y', 0, True, '미국 10년 − 2년 금리차가 0 아래로 (역전)', '비중')
    cross('credit:ai_stress', 80, False, 'AI 크레딧 스트레스 지수가 80을 넘었다 ({v})', '비중')
    row = lambda key, d=2, n=20, pct=False: {'k': key, 'name': M[key]['name'], 'unit': M[key]['unit'], 'last': last(S, key, d), 'date': asof(S, key), 'chg': chg(S, key, n, pct), 'pct': r(pct_rank(S[key], 750), 0)}
    eco = []
    for key, d, note in (('fred:gdpnow', 2, '분기 성장률 실시간 추정'), ('fred:sahm', 2, '0.5 이상이면 침체 시작 신호'), ('fred:recprob', 1, '평활 침체 확률'), ('fred:claims', 0, '늘면 고용 악화'),
                         ('fred:epu', 0, '뉴스 기반 불확실성'), ('fred:umich', 1, '소비자심리')):
        s = S[key].dropna()
        eco.append({'name': M[key]['name'], 'last': r(s.iloc[-1], d), 'prev': r(s.iloc[-2], d), 'date': s.index[-1], 'note': note, 'freq': M[key]['freq'], 'dec': d})
    dump('weight.json', {
        'built': now, 'regime': regime,
        'credit': {'rows': [row(x, 2) for x in ('fred:hy_oas', 'fred:ccc_oas', 'fred:b_oas', 'fred:bb_oas', 'fred:bbb_oas', 'fred:ig_oas')], 'hy20': r(hy20.iloc[-1], 0),
                   'series': {x: tail(S[f'fred:{x}'], 750) for x in ('hy_oas', 'ccc_oas', 'bbb_oas')}},
        'rates': {'rows': [row(x, 2) for x in ('fred:us2y', 'fred:us10y', 'fred:t10y2y', 'fred:t10y3m', 'fred:real10y', 'fred:bei10y', 'fred:tp10y')],
                  'series': {x: tail(S[f'fred:{x}'], 750) for x in ('us2y', 'us10y', 'real10y', 't10y2y')}},
        'kr': {'rows': [row(x, 3 if 'spread' not in x and 'curve' not in x else 1) for x in ('kr:ktb3y', 'kr:ktb10y', 'kr:ktb_curve', 'kr:corp_spread', 'kr:bbb_spread', 'kr:cd91')],
               'series': {x: tail(S[f'kr:{x}'], 750, 3) for x in ('ktb3y', 'ktb10y', 'corp_spread')}},
        'liq': {'netliq': last(S, 'fred:netliq', 0), 'netliq_13w': r(S['fred:netliq'].diff(13).iloc[-1], 0), 'date': asof(S, 'fred:netliq'), 'nfci': last(S, 'fred:nfci', 3), 'nfci_date': asof(S, 'fred:nfci'),
                'rrp': last(S, 'fred:rrp', 1), 'tga': r(S['fred:tga'].iloc[-1] / 1000, 0), 'walcl': r(S['fred:walcl'].iloc[-1] / 1000, 0), 'sofr_iorb': last(S, 'fred:sofr_iorb'), 'cp_spread': last(S, 'fred:cp_spread'),
                'series': {'netliq': tail(S['fred:netliq'], 300, 0), 'nfci': tail(S['fred:nfci'], 300, 3), 'ndx': tail(S['px:ndx'], 1300, 0), 'sofr_iorb': tail(S['fred:sofr_iorb'], 500), 'cp_spread': tail(S['fred:cp_spread'], 500)}},
        'eco': eco,
        'val': {'ey': last(S, 'val:sp_ey'), 'real': last(S, 'fred:real10y'), 'erp': last(S, 'val:erp'), 'cape': last(S, 'val:sp_cape'), 'pe': last(S, 'val:sp_pe'), 'date': asof(S, 'val:sp_ey'), 'n': len(S['val:erp']) if 'val:erp' in S else 0,
                'margin_q': r(S['fred:margin_q'].iloc[-1] / 1000, 0), 'margin_date': asof(S, 'fred:margin_q'), 'margin_yoy': r((S['fred:margin_q'].iloc[-1] / S['fred:margin_q'].iloc[-5] - 1) * 100, 1),
                'mmf': last(S, 'fred:mmf_retail', 0), 'mmf_date': asof(S, 'fred:mmf_retail')}})

    # ── AI 크레딧 ──
    st = S['credit:ai_stress']
    cds = {}
    try:
        for e in json.loads((config.ROOT / 'cds_input.json').read_text(encoding='utf-8'))['entries']:
            cds.setdefault(e['key'], []).append(e)
    except Exception:
        pass
    names = []
    for key, name, grp in (('orcl', '오라클', '하이퍼스케일러'), ('msft', '마이크로소프트', '하이퍼스케일러'), ('googl', '알파벳', '하이퍼스케일러'), ('amzn', '아마존', '하이퍼스케일러'), ('meta', '메타', '하이퍼스케일러'),
                           ('crwv', '코어위브', '네오클라우드'), ('nbis', '네비우스', '네오클라우드'), ('nvda', '엔비디아', '반도체')):
        s = S[f'px:{key}'].dropna()
        e = sorted(cds.get(key, []), key=lambda x: x['date'])
        names.append({'key': key, 'name': name, 'grp': grp, 'px': r(s.iloc[-1], 2), 'date': s.index[-1], 'm1': chg(S, f'px:{key}', 21), 'm3': chg(S, f'px:{key}', 63),
                      'dd': r((1 - s.iloc[-1] / s.tail(250).max()) * 100, 1), 'cds': e[-1] if e else None, 'cds_prev': e[-2] if len(e) > 1 else None, 'spark': [r(v, 2) for v in s.tail(120)]})
    dump('credit.json', {'built': now, 'stress': {'last': r(st.iloc[-1], 0), 'date': st.index[-1], 'prev20': r(st.iloc[-21], 0) if len(st) > 21 else None, 'series': tail(st, 600, 1), 'parts': parts['stress']},
                         'names': names, 'grades': [row(x, 2) for x in ('fred:ccc_oas', 'fred:b_oas', 'fred:bb_oas', 'fred:bbb_oas', 'fred:hy_oas')],
                         'series': {'ccc': tail(S['fred:ccc_oas'], 750), 'hy': tail(S['fred:hy_oas'], 750), 'bizd': tail(S['px:bizd'], 500), 'bkln': tail(S['px:bkln'], 500), 'smh': tail(S['px:smh'], 500), 'orcl': tail(S['px:orcl'], 500), 'crwv': tail(S['px:crwv'], 500)},
                         'etf': [row(x, 2, 60, True) for x in ('px:bizd', 'px:bkln', 'px:hyg')], 'gpu': gpu_block(S)})
    return extra


GPU_NAMES = {'h100': 'H100', 'h200': 'H200', 'b200': 'B200', 'b300': 'B300', 'gb200': 'GB200', 'a100': 'A100', 'l40s': 'L40S', 'pro6000': 'RTX PRO 6000', 'rtx5090': 'RTX 5090', 'rtx4090': 'RTX 4090', 'mi300x': 'MI300X'}


def gpu_block(S):
    """GPU 임대가격(2026-11-30 사용자): 모델별 클라우드 주간 중앙값(GetDeploying) + 매일 값(같은 중앙값의 날짜별 기록·Vast.ai 장터·RunPod 게시가)"""
    def two(k):          # (마지막, 직전, 마지막 날짜) — 직전은 값이 다른 날이 아니라 바로 앞 기록
        s = S.get(k)
        s = s.dropna() if s is not None else None
        if s is None or s.empty:
            return None, None, None
        return r(s.iloc[-1], 3), (r(s.iloc[-2], 3) if len(s) > 1 else None), s.index[-1]
    def p(a, b):
        return r((a / b - 1) * 100, 1) if a is not None and b else None
    rows = []
    for k, name in GPU_NAMES.items():
        w = S.get(f'gpu:gd:{k}')
        if w is None or w.dropna().empty:
            continue
        w = w.dropna()
        d, dp, dd = two(f'gpu:gd:{k}:d')
        v, vp, vd = two(f'gpu:vast:{k}')
        f, fp, _ = two(f'gpu:vast:{k}:free')
        rp, rpp, _ = two(f'gpu:runpod:{k}')
        rs = S.get(f'gpu:runpod:{k}')
        rchg = None
        if rs is not None and len(rs.dropna()) > 1:      # 게시가가 마지막으로 바뀐 날
            x = rs.dropna()
            diff = x[x.diff().fillna(0) != 0]
            rchg = diff.index[-1] if len(diff) else None
        n = S.get(f'gpu:gd:{k}:n')
        rows.append({'k': k, 'name': name, 'wk': r(w.iloc[-1], 3), 'wk_date': w.index[-1], 'w1': p(w.iloc[-1], w.iloc[-2] if len(w) > 1 else None),
                     'w4': p(w.iloc[-1], w.iloc[-5] if len(w) > 4 else None), 'w13': p(w.iloc[-1], w.iloc[-14] if len(w) > 13 else None), 'y1': p(w.iloc[-1], w.iloc[0] if len(w) > 50 else None),
                     'lo': r(w.min(), 3), 'hi': r(w.max(), 3), 'prov': None if n is None or n.dropna().empty else int(n.dropna().iloc[-1]),
                     'day': d, 'day_p': dp, 'day_date': dd, 'vast': v, 'vast_p': vp, 'vast_date': vd, 'free': f, 'free_p': fp, 'rp': rp, 'rp_p': rpp, 'rp_chg': rchg,
                     'spark': [r(x, 3) for x in w.tail(53)]})
    ser = {k: tail(S[f'gpu:gd:{k}'], 60, 3) for k in ('h100', 'h200', 'b200', 'b300', 'a100', 'rtx5090') if S.get(f'gpu:gd:{k}') is not None}
    day = {'gd': tail(S['gpu:gd:h100:d'], 400, 3) if S.get('gpu:gd:h100:d') is not None else None,
           'vast': tail(S['gpu:vast:h100'], 400, 3) if S.get('gpu:vast:h100') is not None else None,
           'free': tail(S['gpu:vast:h100:free'], 400, 0) if S.get('gpu:vast:h100:free') is not None else None}
    return {'rows': rows, 'series': ser, 'day': day, 'smh': tail(S['px:smh'], 300) if S.get('px:smh') is not None else None}
