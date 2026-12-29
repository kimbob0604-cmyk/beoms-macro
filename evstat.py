"""과거 근거를 세는 규칙 한 벌 — 신호가 켜진 뒤 값이 어떻게 됐는가.

모든 탭의 '과거 근거' 표가 이 파일의 규칙으로 계산한다(build2.evidence, build.boards, build_bond.evidence).

  사건      신호가 새로 켜진 날만 센다(전날은 꺼져 있었다). 켜져 있는 동안을 여러 번 세지 않는다.
            새로 켜졌더라도 앞 사건에서 GAP 거래일 안이면 같은 사건으로 본다.
  진입      사건 다음 거래일 종가. 신호를 만든 값은 그날 장이 끝난 뒤(또는 다음 날 아침)에야 알 수 있다.
  겹침      기간마다, 앞 사건의 보유 기간이 끝난 뒤의 사건만 쓴다. 같은 수익률을 두 번 세지 않는다.
  구간      평균의 90% 부트스트랩 구간(사건을 복원 추출). 구간이 '아무 날' 평균을 벗어나야 차이가 있다고 본다.
  표본      기간별 사건이 MIN_N 번보다 적으면 숫자를 내지 않는다(thin). 화면은 '표본 부족'만 적는다.
  공표 시차  늦게 공표되는 자료는 known() 으로 '알 수 있게 된 날'로 옮긴 뒤에 쓴다(LAG 표).

신호 수십 개와 기간 여럿을 한꺼번에 보므로, 구간이 기준을 벗어난 칸도 열에 하나쯤은 우연이다.
"""
import os

import numpy as np
import pandas as pd

H = {'1개월': 20, '3개월': 60, '6개월': 120, '12개월': 250}
GAP = 20            # 거래일. 이 안에 다시 켜진 것은 같은 사건
ENTRY = 1           # 사건 뒤 며칠째 종가에 들어가는가
MIN_N = 10          # 기간별 사건 수가 이보다 적으면 숫자를 내지 않는다
DRAWS = 2000
CI = (5, 95)        # 90% 구간
SEED = 20261230
RULE = {'event': '새로 켜진 날', 'gap': GAP, 'entry': ENTRY, 'overlap': False, 'ci': CI[1] - CI[0], 'min_n': MIN_N}

# 관측일(계열의 날짜)에서 알 수 있게 되는 날까지의 달력 일수. 공표 일정으로 정한 값이다(늦는 쪽으로 잡았다).
# 없는 계열은 0 = 그날 밤 안에 나온다. 하루 늦는 자료는 '다음 거래일 진입'으로도 덮이지만, 지난 날의 점수를 다시 낼 때 필요하다.
LAG = {
    'fred:margin_q': 165,       # 연준 자금순환(Z.1) 분기 자료. 날짜는 분기 첫날, 공표는 분기가 끝나고 10~11주 뒤
    'fred:mmf_retail': 28,      # H.6 은 한 달에 한 번
    'fred:gdpnow': 119,         # 날짜는 분기 첫날, 남는 값은 그 분기의 마지막 추정
    'fred:recprob': 75, 'fred:sahm': 37, 'fred:umich': 56,
    'fred:claims': 5,           # 토요일 기준 주간, 다음 목요일
    'fred:nfci': 5,             # 금요일 기준 주간, 다음 수요일
    'fred:netliq': 2, 'fred:walcl': 2, 'fred:tga': 2,      # 수요일 기준, 목요일 오후(H.4.1)
    'fred:tp10y': 4,
}
LAG_PREFIX = {
    'cpi:': 45,                 # 날짜는 그 달 첫날, 공표는 다음 달 중순
    'si:': 11,                  # FINRA 공매도 잔고: 결제일 뒤 7영업일쯤
    'cftc:': 4,                 # 화요일 기준, 금요일 장 마감 무렵 공표 → 다음 거래일부터
    'fred:': 1,                 # 그 밖의 FRED 일간(스프레드, 금리): 다음 영업일
    'kr:credit': 1, 'kr:deposit': 1, 'kr:forced': 1, 'kr:misu': 1, 'kr:stock_loan': 1,     # 금융투자협회: 다음 날
}


def lag_days(key):
    if os.environ.get('MACRO_NO_LAG'):          # 시차를 넣기 전후를 견줄 때만 쓴다(README '통계 정비')
        return 0
    if key in LAG:
        return LAG[key]
    for p, n in LAG_PREFIX.items():
        if key.startswith(p):
            return n
    return 0


def known(s, key, today=None):
    """계열의 날짜를 '알 수 있게 된 날'로 옮긴다. DB 에 이미 있는 값은 늦어도 today(기본: 계열의 마지막 날)에는 안다"""
    n = lag_days(key)
    s = s.dropna()
    if not n or not len(s):
        return s
    cap = today or s.index[-1]
    d = (pd.to_datetime(s.index) + pd.Timedelta(days=n)).strftime('%Y-%m-%d')
    out = pd.Series(s.to_numpy(), index=[min(x, cap) for x in d])
    return out[~out.index.duplicated(keep='last')]


def known_all(S, today=None):
    """{key: 계열} 전체를 알 수 있게 된 날 기준으로. 시차가 없는 계열은 그대로 둔다"""
    return {k: (known(s, k, today) if lag_days(k) else s) for k, s in S.items()}


def align(mask, idx):
    """신호를 가격 달력에 맞춘다. 주간·격주 자료는 다음 값이 나올 때까지(최대 10거래일) 이어진다"""
    m = mask.dropna()
    m = m.reindex(m.index.union(idx)).ffill(limit=10).reindex(idx)
    return m.fillna(False).astype(bool)


def onsets(idx, mask, start, gap=GAP):
    """새로 켜진 날의 목록. mask 는 idx 에 맞춘 참·거짓"""
    m = mask.to_numpy(dtype=bool)
    fresh = m & ~np.concatenate([[False], m[:-1]])
    out, last = [], -10 ** 9
    for i in np.flatnonzero(fresh):
        if idx[i] >= start and i - last >= gap:
            out.append(idx[i])
            last = i
    return out


def spaced(pos, n):
    """겹치지 않게: 앞에서 쓴 사건의 보유 기간(n 거래일)이 끝난 뒤의 사건만"""
    out, last = [], -10 ** 9
    for p in pos:
        if p - last >= n:
            out.append(p)
            last = p
    return out


def interval(v):
    """평균의 부트스트랩 구간 (아래, 위)"""
    v = np.asarray(v, dtype=float)
    rng = np.random.default_rng(SEED)
    m = v[rng.integers(0, len(v), size=(DRAWS, len(v)))].mean(axis=1)
    return float(np.percentile(m, CI[0])), float(np.percentile(m, CI[1]))


def r(v, d=1):
    return None if v is None or v != v or np.isinf(v) else round(float(v), d)


def forward(px, n, how='ret', entry=ENTRY):
    """다음 거래일 종가에 들어가 n 거래일 뒤 종가까지. how='ret' 수익률(%), 'diff' 값의 차이 × 100(금리면 bp)"""
    a, b = px.shift(-entry), px.shift(-entry - n)
    return (b / a - 1) * 100 if how == 'ret' else (b - a) * 100


def cell(v, base):
    """기간 하나의 칸. v = 사건별 결과, base = 같은 기간 아무 날의 결과"""
    out = {'n': int(len(v)), 'thin': len(v) < MIN_N, 'base': r(base.mean()), 'base_win': r((base > 0).mean() * 100, 0),
           'mean': None, 'med': None, 'win': None, 'lo': None, 'hi': None, 'sig': False}
    if out['thin']:
        return out
    lo, hi = interval(v)
    bm = float(base.mean())
    out.update(mean=r(v.mean()), med=r(v.median()), win=r((v > 0).mean() * 100, 0), lo=r(lo), hi=r(hi), sig=bool(lo > bm or hi < bm))
    return out


def study(px, ev, start, horizons=H, how='ret'):
    """사건 날짜 목록 → {n, dates, 기간: 칸}. px 는 결측 없는 가격(또는 금리)"""
    pos = {d: i for i, d in enumerate(px.index)}
    where = [pos[d] for d in ev if d in pos]
    row = {'n': len(ev), 'dates': list(ev[-4:]), 'since': start}
    for h, n in horizons.items():
        f = forward(px, n, how)
        use = [px.index[p] for p in spaced(where, n)]
        row[h] = cell(f.reindex(use).dropna(), f[f.index >= start].dropna())
    return row


def evidence(px, mask, start, horizons=H, how='ret'):
    """신호(mask) 뒤 px 의 결과 vs 아무 날"""
    px = px.dropna()
    return study(px, onsets(px.index, align(mask, px.index), start), start, horizons, how)


def events(idx, mask, start, gap=GAP):
    return onsets(idx, align(mask, idx), start, gap)
