"""투기 온도계 — 시장경보(KIND) 건수로 '테마 과열'이 얼마나 번졌나. 계획: 대시보드 저장소 docs/market-alert-plan.md §3 A·D

온도 = ① 투자경고·위험 걸린 종목 수(20일 평균) ② 투자경고 지정예고 공시(20일 합) — 각각 그날까지 최근 3년(750거래일) 중 백분위, 둘의 평균(0~100).
  규정 개정·상장 종목 수 증가로 건수 수준이 시기마다 달라서 고정 기간 분위는 쓰지 않고 3년 이동창만 쓴다.
과거 근거 = 온도 90 이상에 새로 들어간 날(20거래일 안 반복은 한 번) 뒤 코스닥·코스피 수익률 vs 아무 날 — build2.evidence 와 같은 방식.
"""
import pandas as pd

import build2
from build2 import r

START = '2011-09-01'      # 지정예고(2008-08~) 3년 창이 찬 뒤
HOT = 90
H = build2.H


def _rp(s):
    """그날까지 최근 750일 중 그날 값 이하인 날의 비율(%) — 미래 값을 쓰지 않는다"""
    return s.rolling(750, min_periods=250).apply(lambda a: (a <= a[-1]).mean() * 100, raw=True)


def word(t):
    return None if t is None else '과열' if t >= 95 else '뜨거움' if t >= 80 else '차가움' if t < 20 else '보통'


def _beat(px, ev, until=None):
    """중앙값 기준으로 아무 날을 이긴 기간 수 (평균은 2025~26 급등 몇 번에 끌려가서 같이 본다)"""
    out = 0
    for n in H.values():
        f = (px.shift(-n) / px - 1) * 100
        b = f[(f.index >= START) & ((f.index < until) if until else True)].dropna()
        v = f.reindex([d for d in ev if not until or d < until]).dropna()
        out += int(len(v) > 0 and v.median() > b.median())
    return out


def build(S, c):
    if 'al:all:warn' not in S or 'al:all:notice' not in S:
        return None
    end = S['al:all:warn'].dropna().index[-1]
    kq = S['kr:kosdaq'].dropna()
    ix = kq.index[(kq.index >= '2008-08-26') & (kq.index <= end)]
    g = lambda k: S[k].reindex(ix)
    w = g('al:all:warn') + g('al:all:risk').fillna(0)
    w20, n20 = w.rolling(20).mean(), g('al:all:notice').rolling(20).sum()
    pw, pn = _rp(w20), _rp(n20)
    T = (pw + pn) / 2

    ev, check = {}, []
    for key, nm in (('kr:kosdaq', '코스닥'), ('kr:kospi', '코스피')):
        px = S[key].dropna()
        mask = (T >= HOT).reindex(px.index)
        ev[key] = build2.evidence(px, mask, START)
        days = build2.events(px.index, mask, START)
        check.append({'name': nm, 'all': _beat(px, days), 'pre25': _beat(px, days, '2025-01-01'), 'n_pre25': sum(d < '2025-01-01' for d in days)})
    ev['warn'] = build2.evidence(kq, (pw >= 95).reindex(kq.index), START)
    ev['notice'] = build2.evidence(kq, (pn >= 95).reindex(kq.index), START)

    last = lambda k: int(S[k].get(end, 0) or 0) if k in S else None
    held = c.execute("SELECT name, market, start, kind FROM alert_ev WHERE kind IN ('warn','risk') AND start<=? AND (end IS NULL OR end>?) ORDER BY kind DESC, start DESC", (end, end)).fetchall()
    tail = lambda s, n=750: [r(x, 1) for x in s.iloc[-n:]]
    d = list(ix[-750:])
    t5 = T.iloc[-6] if len(T) > 6 else None
    return {
        'date': end, 'temp': r(T.iloc[-1], 0), 'temp5': r(t5, 0), 'word': word(r(T.iloc[-1], 0)), 'hot': HOT, 'since': START,
        'parts': {'투자경고·위험 종목 수 (20일 평균)': {'v': r(w20.iloc[-1], 1), 'p': r(pw.iloc[-1], 0)},
                  '투자경고 지정예고 (20일 합)': {'v': r(n20.iloc[-1], 0), 'p': r(pn.iloc[-1], 0)}},
        'today': {'경고': last('al:all:warn'), '위험': last('al:all:risk'), '주의': last('al:all:caution'), '지정예고': last('al:all:notice'), '단기과열': last('al:all:overheat')},
        'held': [{'name': n, 'mk': {'ks': '코스피', 'kq': '코스닥'}.get(m, m), 'start': s, 'risk': k == 'risk'} for n, m, s, k in held],
        'max': {'temp': r(T.max(), 0), 'w_peak': r(w20.max(), 1), 'w_peak_d': w20.idxmax()},
        'ev': ev, 'check': check,
        'series': {'d': d, 'temp': tail(T), 'warn': [None if x != x else int(x) for x in w.iloc[-750:]], 'n20': tail(n20), 'kosdaq': [r(x, 2) for x in kq.reindex(d)]},
    }
