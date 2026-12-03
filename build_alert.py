"""투기 온도계 — 시장경보(KIND) 건수로 '테마 과열'이 얼마나 번졌나. 계획: 대시보드 저장소 docs/market-alert-plan.md §3 A·D

온도 = ① 투자경고·위험 걸린 종목 수(20일 평균) ② 투자경고 지정예고 공시(20일 합) — 각각 그날까지 최근 3년(750거래일) 중 백분위, 둘의 평균(0~100).
  규정 개정·상장 종목 수 증가로 건수 수준이 시기마다 달라서 고정 기간 분위는 쓰지 않고 3년 이동창만 쓴다.
과거 근거 = 온도 90 이상에 새로 들어간 날(20거래일 안 반복은 한 번) 뒤 코스닥·코스피 수익률 vs 아무 날 — build2.evidence 와 같은 방식.
3단계(2026-12-03): 번진 정도(경고·위험 종목 시총 ÷ 코스피+코스닥 시총, 시총 100위 안 종목에 붙은 경보) · 경보 몰린 업종(20일) ·
  페어용 계열 al:temp·al:cap_pct(S·M 에 더해 페어 탭 목록에 뜬다). 종목 시총은 kr_px 가 전 종목을 덮는 날(2025-08~)만.
"""
from collections import Counter
import pandas as pd

import build2
from build2 import r

START = '2011-09-01'      # 지정예고(2008-08~) 3년 창이 찬 뒤
HOT = 90
TOP = 100          # 시총 순위 이 안의 종목에 경보가 붙으면 '대형주까지 번짐'
FULL = 2000        # kr_px 가 그날 이만큼 넘게 있어야 전 종목을 덮은 날로 본다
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


def _codes(c):
    """경보 공시의 종목 이름 → 6자리 코드 (이름이 같으면 보통주 우선). 이름이 없으면 공시의 앞 5자리 + '0'"""
    by = {}
    for code, name in c.execute("SELECT code, name FROM kr_name ORDER BY code"):
        if name not in by or (code.endswith('0') and not by[name].endswith('0')):
            by[name] = code
    known = {r[0] for r in c.execute('SELECT code FROM kr_name')}
    return lambda name, c5=None: by.get(name) or (c5 + '0' if c5 and c5 + '0' in known else None)


def spread(c, days20):
    """번진 정도: 날짜별 경고·위험 종목 시총 비중(%), 최근 20거래일 시총 100위 안 종목에 붙은 경보"""
    code_of = _codes(c)
    px = pd.read_sql("SELECT p.date, p.code, p.mcap FROM kr_px p JOIN kr_name n USING(code) WHERE n.market IN ('KOSPI','KOSDAQ') AND p.mcap>0 AND p.date>='2025-01-01'", c)
    full = px.groupby('date').code.count()
    full = sorted(full[full >= FULL].index)
    if not full:
        return None
    px = px[px.date.isin(full)]
    cap = px.pivot(index='date', columns='code', values='mcap')
    tot = cap.sum(axis=1)
    rank = cap.rank(axis=1, ascending=False)
    held = pd.DataFrame(False, index=cap.index, columns=cap.columns)
    for name, c5, st, en in c.execute("SELECT name, code5, start, end FROM alert_ev WHERE kind IN ('warn','risk') AND (end IS NULL OR end>?)", (full[0],)):
        cd = code_of(name, c5)
        if cd in held.columns:
            held.loc[(held.index >= st) & ((held.index < en) if en else True), cd] = True
    pct = (cap.where(held).sum(axis=1) / tot * 100)
    # 시총 100위 안 종목에 붙은 경보 (최근 20거래일): 투자주의·지정예고·경고·위험
    big, last = [], full[-1]
    top = set(rank.loc[last][rank.loc[last] <= TOP].index)
    rows = c.execute("SELECT 'caution', name, code5, start FROM alert_ev WHERE kind='caution' AND start>=? UNION ALL "
                     "SELECT kind, name, code5, start FROM alert_ev WHERE kind IN ('warn','risk') AND (end IS NULL OR end>=?) UNION ALL "
                     "SELECT 'notice', name, code5, substr(at,1,10) FROM alert_dis WHERE kind='notice' AND substr(at,1,10)>=?", (days20, days20, days20)).fetchall()
    lab = {'caution': '투자주의', 'notice': '지정예고', 'warn': '투자경고', 'risk': '투자위험'}
    seen = {}
    for kind, name, c5, d in rows:
        cd = code_of(name, c5)
        if cd in top:
            k = (name, kind)
            seen[k] = max(seen.get(k, ''), d)
    for (name, kind), d in sorted(seen.items(), key=lambda x: (-['caution', 'notice', 'warn', 'risk'].index(x[0][1]), x[1]), reverse=False):
        cd = code_of(name)
        big.append({'name': name, 'kind': lab[kind], 'date': d, 'rank': int(rank.loc[last].get(cd)) if cd in rank.columns else None})
    big.sort(key=lambda x: (x['rank'] or 999))
    return {'pct': pct, 'last': r(pct.iloc[-1], 2), 'max': r(pct.max(), 2), 'max_d': pct.idxmax(), 'since': full[0], 'date': last, 'big': big}


def sectors(c, days20):
    """최근 20거래일 투자경고·위험 지정 + 지정예고 종목의 업종 분포"""
    code_of = _codes(c)
    nm = {n: c5 for n, c5 in c.execute("SELECT name, code5 FROM alert_ev WHERE kind IN ('warn','risk') AND start>=? AND market IN ('ks','kq')", (days20,))}
    nm.update({n: c5 for n, c5 in c.execute("SELECT name, code5 FROM alert_dis WHERE kind='notice' AND substr(at,1,10)>=? AND market IN ('ks','kq')", (days20,))})
    by = {}
    for n, c5 in nm.items():
        cd = code_of(n, c5)
        sec = c.execute('SELECT sector FROM kr_sector WHERE code=?', (cd,)).fetchone() if cd else None
        by.setdefault(sec[0] if sec and sec[0] else '분류 없음', []).append(n)
    cnt = Counter({k: len(v) for k, v in by.items() if k not in ('분류 없음', '기타')})
    return {'n': len(nm), 'since': days20, 'top': [{'sector': k, 'n': v, 'names': sorted(by[k])[:6]} for k, v in cnt.most_common(6)], 'etc': len(by.get('기타', [])) + len(by.get('분류 없음', []))}


def build(S, c, M=None):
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
    d20 = ix[-20] if len(ix) >= 20 else ix[0]
    try:
        SP = spread(c, d20)
    except Exception as e:
        SP = None
        print(f'build_alert: 번진 정도 실패 — {type(e).__name__}: {e}')
    SEC = sectors(c, d20)
    if M is not None:            # 페어 탭에서 고를 수 있게 (s/<key>.json 은 build.py 가 S·M 전부를 내보낸다)
        meta = dict(grp='시장경보', source='KIND 시장경보(자체 계산)', freq='매일', use='타이밍', diff=1, dec=1, fetched_at=None, asof=end)
        S['al:temp'] = T.dropna()
        M['al:temp'] = {**meta, 'name': '투기 온도 (시장경보 3년 백분위)', 'unit': '', 'note': None}
        if SP:
            S['al:cap_pct'] = SP['pct'].dropna()
            M['al:cap_pct'] = {**meta, 'name': '투자경고·위험 종목 시총 비중', 'unit': '%', 'note': '코스피+코스닥 시총 대비', 'dec': 2, 'asof': SP['date']}
    return {
        'spread': None if not SP else {k: v for k, v in SP.items() if k != 'pct'} | {'d': list(SP['pct'].index), 'v': [r(x, 3) for x in SP['pct']]},
        'sectors': SEC,
        'date': end, 'temp': r(T.iloc[-1], 0), 'temp5': r(t5, 0), 'word': word(r(T.iloc[-1], 0)), 'hot': HOT, 'since': START,
        'parts': {'투자경고·위험 종목 수 (20일 평균)': {'v': r(w20.iloc[-1], 1), 'p': r(pw.iloc[-1], 0)},
                  '투자경고 지정예고 (20일 합)': {'v': r(n20.iloc[-1], 0), 'p': r(pn.iloc[-1], 0)}},
        'today': {'경고': last('al:all:warn'), '위험': last('al:all:risk'), '주의': last('al:all:caution'), '지정예고': last('al:all:notice'), '단기과열': last('al:all:overheat')},
        'held': [{'name': n, 'mk': {'ks': '코스피', 'kq': '코스닥'}.get(m, m), 'start': s, 'risk': k == 'risk'} for n, m, s, k in held],
        'max': {'temp': r(T.max(), 0), 'w_peak': r(w20.max(), 1), 'w_peak_d': w20.idxmax()},
        'ev': ev, 'check': check,
        'series': {'d': d, 'temp': tail(T), 'warn': [None if x != x else int(x) for x in w.iloc[-750:]], 'n20': tail(n20), 'kosdaq': [r(x, 2) for x in kq.reindex(d)]},
    }
