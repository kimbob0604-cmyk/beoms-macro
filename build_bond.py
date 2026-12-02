"""채권·유동성 탭 JSON: bond.json. build.py 가 불러 쓴다. 재료는 collect_liq.py(단기자금·재무부·MOVE)와 기존 금리 계열.
계획: 대시보드 저장소 docs/yieldnspread-ref.md (2026-12-02, YIELD & SPREAD 채널의 '채권 Fear & Greed'·'Fed Monitor' 구성을 참고).
그 채널은 계산법을 공개하지 않아서 아래 지수는 우리 식이다 — 같은 모양, 다른 계산. 숫자는 원자료에서 직접 만든다.

채권 공포·탐욕 (0~100, 높을수록 '탐욕' = 채권 강세·안심) = 아래 재료의 평균. 재료마다 최근 3년(750거래일) 안에서의 위치(분위)로 바꾼다.
  미국: ① 모멘텀 — 10년 금리 − 125일 평균 (낮을수록 탐욕) ② 52주 위치 — 10년 금리가 1년 범위 어디 (낮을수록 탐욕)
        ③ 변동성 — MOVE (낮을수록 탐욕) ④ 포지션 — CFTC 자산운용사 국채 10년 선물 순매수 (많을수록 탐욕)
  한국: ① 모멘텀 — 국고 10년 ② 52주 위치 ③ 변동성 — 국고 10년 일간 변화의 20일 표준편차 ④ 크레딧 — 회사채 AA− − 국고 3년 (좁을수록 탐욕)
가격 메리트 (0~100) = 10년 금리가 최근 5년(1250거래일) 중 어디인가 — 높을수록 금리가 높아 싸다.
과거 근거 = 지수가 25 아래(공포)·75 위(탐욕)로 새로 들어간 날 뒤 1·3·6개월 10년 금리 변화(bp) vs 아무 날.
"""
import numpy as np
import pandas as pd

import store
from build2 import r, tail

QT_START, QT_END = '2022-06-01', '2025-12-01'       # 연준 대차대조표 축소 시작·종료(종료 = 2025-12-01 부터 만기 상환분 재투자)
W3, W5 = 750, 1250
LABEL = [(25, '극단적 공포'), (45, '공포'), (55, '중립'), (75, '탐욕'), (101, '극단적 탐욕')]
MERIT = [(20, '매우 낮음'), (40, '낮음'), (60, '보통'), (80, '높음'), (101, '매우 높음')]


def _s(S, k):
    s = S.get(k)
    return None if s is None else s.dropna()


def label(v, table=LABEL):
    return None if v is None else next(n for cut, n in table if v < cut)


def rpct(s, w=W3, minp=250):
    """그날까지의 값만 써서, 직전 w 개 중 오늘 값 이하인 비율(0~100)"""
    return s.rolling(w, min_periods=minp).apply(lambda a: (a <= a[-1]).mean() * 100, raw=True)


def daily(s, idx):
    return s.reindex(s.index.union(idx)).ffill().reindex(idx)


def fg(y, extra):
    """y: 10년 금리(일간). extra: {이름: (계열, 높을수록 탐욕이면 True)} → 점수 표·지수"""
    idx = y.index
    P = {'모멘텀': 100 - rpct(y - y.rolling(125, min_periods=100).mean()),
         '52주 위치': 100 - (y - y.rolling(250, min_periods=200).min()) / (y.rolling(250, min_periods=200).max() - y.rolling(250, min_periods=200).min()) * 100}
    for nm, (s, up) in extra.items():
        p = rpct(daily(s, idx))
        P[nm] = p if up else 100 - p
    D = pd.DataFrame(P)
    idxv = D.mean(axis=1, skipna=False) if len(D.columns) else None
    return D, idxv.dropna()


def back(s, days):
    """마지막 날에서 달력 days 일 전 값"""
    cut = (pd.Timestamp(s.index[-1]) - pd.Timedelta(days=days)).strftime('%Y-%m-%d')
    b = s[s.index <= cut]
    return r(b.iloc[-1], 1) if len(b) else None


def evidence(ix, y):
    """공포·탐욕 구간에 새로 들어간 날 뒤 10년 금리 변화(bp)"""
    H = {'1개월': 21, '3개월': 63, '6개월': 126}
    y = y.reindex(ix.index)
    fwd = {h: (y.shift(-n) - y) * 100 for h, n in H.items()}
    base = {h: f.dropna() for h, f in fwd.items()}
    out = []
    for nm, mask in (('공포 (25 아래로)', ix < 25), ('탐욕 (75 위로)', ix > 75)):
        days, last = [], -99
        for i, d in enumerate(ix.index):
            if mask.iloc[i] and (i == 0 or not mask.iloc[i - 1]) and i - last >= 20:
                days.append(d)
                last = i
        row = {'name': nm, 'n': len(days), 'dates': days[-4:]}
        for h, f in fwd.items():
            v = f.reindex(days).dropna()
            row[h] = {'mean': r(v.mean(), 1) if len(v) else None, 'down': r((v < 0).mean() * 100, 0) if len(v) else None, 'n': len(v),
                      'base': r(base[h].mean(), 1), 'base_down': r((base[h] < 0).mean() * 100, 0)}
        out.append(row)
    return out


def side(name, y, D, ix, merit_src, key, c):
    if ix is None or ix.empty:
        return None
    m = rpct(merit_src, W5, 500).dropna()
    for k, s, nm in ((f'bond:fg_{key}', ix, f'채권 공포·탐욕 ({name})'), (f'bond:merit_{key}', m, f'채권 가격 메리트 ({name})')):
        store.put(c, k, [(d, r(v, 1)) for d, v in s.tail(30).items()] if store.get(c, k) else [(d, r(v, 1)) for d, v in s.items()],
                  name=nm, grp='채권', unit='점', source='자체 계산 (build_bond.py)', freq='매일', use='타이밍', diff=1, dec=1,
                  note='0~100. 재료마다 최근 3년 분위로 바꿔 평균(높을수록 채권 강세·안심). 계산식은 채권·유동성 탭' if 'fg' in k else '10년 금리의 최근 5년 분위(높을수록 싸다)')
    last = ix.iloc[-1]
    parts = {k: r(v, 0) for k, v in D.reindex([ix.index[-1]]).iloc[0].items()}
    mv = r(m.iloc[-1], 1) if len(m) else None
    return {'name': name, 'date': ix.index[-1], 'last': r(last, 1), 'label': label(last), 'y10': r(y.iloc[-1], 3),
            'ago': {'1주 전': back(ix, 7), '1개월 전': back(ix, 30), '3개월 전': back(ix, 91), '1년 전': back(ix, 365)},
            'parts': parts, 'merit': mv, 'merit_label': label(mv, MERIT), 'series': tail(ix, 1000, 1), 'y10s': tail(y, 1000, 3),
            'evidence': evidence(ix, y)}


# ── 단기자금 표 ──
def _at(s, d):
    b = s[s.index <= d]
    return b.iloc[-1] if len(b) else None


def row(S, k, name, unit, bp=False, dec=2, weekly=False):
    s = _s(S, k)
    if s is None or s.empty:
        return None
    last, d = s.iloc[-1], s.index[-1]
    mult = 100 if bp else 1
    cm = 100 if bp or unit == '%' else 1                   # 금리 변화는 bp 로
    ch = lambda b: None if b is None else (r((last - b) * cm, 1 if cm == 100 else dec) or 0.0)
    y0 = _at(s, f'{d[:4]}-01-01')
    prev = s.iloc[-2] if len(s) > 1 else None
    return {'k': k, 'name': name, 'unit': 'bp' if bp else unit, 'chu': 'bp' if cm == 100 else unit, 'last': r(last * mult, 1 if bp else dec), 'date': d, 'weekly': weekly,
            'd1': ch(prev), 'w1': ch(_at(s, (pd.Timestamp(d) - pd.Timedelta(days=7)).strftime('%Y-%m-%d'))),
            'm1': ch(_at(s, (pd.Timestamp(d) - pd.Timedelta(days=30)).strftime('%Y-%m-%d'))), 'ytd': ch(y0), 'qt': ch(_at(s, QT_END)), 'spark': [r(v * mult, 2) for v in s.tail(60)]}


def flows(S):
    out = []
    for k, nm in (('liq:dts_recv', '수입 (국채 발행 제외)'), ('liq:dts_tax_ind', '└ 개인소득세'), ('liq:dts_tax_corp', '└ 법인세'),
                  ('liq:dts_out', '지출 (국채 상환 제외)'), ('liq:dts_netiss', '국채 순발행')):
        s = _s(S, k)
        if s is None or s.empty:
            continue
        ly = s[(s.index > (pd.Timestamp(s.index[-1]) - pd.Timedelta(days=365 + 28)).strftime('%Y-%m-%d')) & (s.index <= (pd.Timestamp(s.index[-1]) - pd.Timedelta(days=365)).strftime('%Y-%m-%d'))]
        out.append({'name': nm, 'date': s.index[-1], 'd1': r(s.iloc[-1], 1), 'd5': r(s.tail(5).sum(), 1), 'd20': r(s.tail(20).sum(), 1),
                    'ly20': r(ly.sum(), 1) if len(ly) else None})
    return out


def build(S, M, dump, now, c):
    out = {'built': now, 'qt_end': QT_END}

    # ① 채권 공포·탐욕
    yu = _s(S, 'px:us10y') if _s(S, 'px:us10y') is not None and len(_s(S, 'px:us10y')) > 1000 else _s(S, 'fred:us10y')
    if yu is not None:
        ex = {}
        if _s(S, 'vol:move') is not None:
            ex['변동성 (MOVE)'] = (_s(S, 'vol:move'), False)
        if _s(S, 'cftc:ust10:am') is not None:
            ex['포지션 (CFTC 자산운용사)'] = (_s(S, 'cftc:ust10:am'), True)
        D, ix = fg(yu, ex)
        out['us'] = side('미국 국채', yu, D, ix, yu, 'us', c)
    yk = _s(S, 'kr:ktb10y')
    if yk is not None:
        ex = {'변동성 (국고 10년 20일)': ((yk.diff() * 100).rolling(20, min_periods=15).std().dropna(), False)}
        if _s(S, 'kr:corp_spread') is not None:
            ex['크레딧 (AA− 스프레드)'] = (_s(S, 'kr:corp_spread'), False)
        D, ix = fg(yk, ex)
        out['kr'] = side('한국 국채', yk, D, ix, yk, 'kr', c)

    # ② 미국 단기자금 표 (EFFR·SOFR·TGCR 은 뉴욕 연은 당일 값, IORB 는 FRED)
    io = _s(S, 'fred:iorb')
    if io is not None:
        for a, nm in (('liq:effr', 'effr'), ('liq:sofr_ny', 'sofr'), ('liq:tgcr', 'tgcr'), ('liq:sofr_p99', 'sofr99')):
            s = _s(S, a)
            if s is not None:
                S[f'liq:{nm}_iorb'] = (s - daily(io, s.index)).dropna()
        sp = S.get('liq:sofr_iorb')
        if sp is not None and len(sp):
            store.put(c, 'liq:sofr_iorb_bp', [(d, r(v * 100, 1)) for d, v in sp.tail(30 if store.get(c, 'liq:sofr_iorb_bp') else 5000).items()],
                      name='SOFR − IORB (당일)', grp='단기자금', unit='bp', source='뉴욕 연은·FRED (계산)', freq='매일', use='흐름', diff=1, dec=1,
                      note='0 위로 오르면 레포 금리가 지준부리보다 높다 — 준비금이 빠듯해지는 신호')
    groups = [
        ('정책금리', [row(S, 'fred:iorb', '지준부리 (IORB)', '%'), row(S, 'liq:effr', '연방기금 실효금리 (EFFR)', '%'), row(S, 'liq:effr_p99', 'EFFR 99% 분위', '%'),
                   row(S, 'liq:effr_vol', 'EFFR 거래량', '십억$', dec=0), row(S, 'liq:zq1', '연방기금선물 근월 내재 금리', '%', dec=3)]),
        ('단기자금 (레포)', [row(S, 'liq:sofr_ny', 'SOFR', '%'), row(S, 'liq:sofr_p99', 'SOFR 99% 분위', '%'), row(S, 'liq:sofr_vol', 'SOFR 거래량', '십억$', dec=0),
                        row(S, 'liq:tgcr', 'TGCR (3자 레포)', '%'), row(S, 'liq:tgcr_p99', 'TGCR 99% 분위', '%'), row(S, 'liq:tgcr_vol', 'TGCR 거래량', '십억$', dec=0)]),
        ('시장 압력 (− IORB)', [row(S, 'liq:effr_iorb', 'EFFR − IORB', '', bp=True), row(S, 'liq:sofr_iorb', 'SOFR − IORB', '', bp=True),
                             row(S, 'liq:tgcr_iorb', 'TGCR − IORB', '', bp=True), row(S, 'liq:sofr99_iorb', 'SOFR 99% − IORB', '', bp=True)]),
        ('유동성', [row(S, 'liq:resv', '은행 준비금 (주간)', '십억$', dec=0, weekly=True), row(S, 'liq:rrp_d', '역레포 (ON RRP) 잔액', '십억$', dec=1),
                 row(S, 'liq:rrp_cp', '역레포 참가 기관 수', '곳', dec=0), row(S, 'liq:srf', '상설 레포 (SRF) 이용액', '십억$', dec=1),
                 row(S, 'liq:tga_d', '재무부 일반계정 (TGA, 일간)', '십억$', dec=0)]),
        ('연준 보유증권 (주간)', [row(S, 'liq:soma_total', 'SOMA 합계', '십억$', dec=0, weekly=True), row(S, 'liq:soma_bills', '단기채 (T-bill)', '십억$', dec=0, weekly=True),
                          row(S, 'liq:soma_coupons', '이표채', '십억$', dec=0, weekly=True), row(S, 'liq:soma_mbs', 'MBS', '십억$', dec=0, weekly=True)]),
    ]
    out['monitor'] = [{'g': g, 'rows': [x for x in rows if x]} for g, rows in groups]
    out['flows'] = flows(S)

    # ③ 차트 재료
    cut = lambda s, d: None if s is None else tail(s[s.index >= d], 2000, 2)
    sp, srf = S.get('liq:sofr_iorb'), _s(S, 'liq:srf')
    out['ch_srf'] = {'spread': None if sp is None else tail((sp * 100)[sp.index >= '2025-01-01'], 2000, 1), 'srf': cut(srf, '2025-01-01')}
    out['ch_resv'] = {'resv': cut(_s(S, 'liq:resv'), '2025-01-01'), 'tga': cut(_s(S, 'liq:tga_d'), '2025-01-01')}

    # ③-2 한국 물가확산지수 (collect_cpi.py, 월간)
    y, d6, d12, ov, cy, dw = (_s(S, k) for k in ('cpi:yoy', 'cpi:di6', 'cpi:di12', 'cpi:over2', 'cpi:core_yoy', 'cpi:di'))
    if y is not None and d6 is not None and len(d6) > 60:
        lag = [{'m': L, 'di6': r(y.corr(d6.shift(L)), 2), 'over2': r(y.corr(ov.shift(L)), 2) if ov is not None else None} for L in (0, 3, 6, 9, 12)]
        dd = lambda s: None if s is None or len(s) < 13 else r(s.iloc[-1] - s.iloc[-13], 1)
        out['cpi'] = {'date': dw.index[-1], 'di': r(dw.iloc[-1], 1), 'di6': r(d6.iloc[-1], 1), 'di12': r(d12.iloc[-1], 1), 'over2': r(ov.iloc[-1], 1) if ov is not None else None,
                      'yoy': r(y.iloc[-1], 1), 'core': r(cy.iloc[-1], 1) if cy is not None else None, 'di6_y': dd(d6), 'over2_y': dd(ov),
                      'di6_pct': r((d6 <= d6.iloc[-1]).mean() * 100, 0), 'di6_avg': r(d6.mean(), 1), 'lag': lag,
                      'ch': {k: tail(v[v.index >= '2010-01-01'], 400, 1) for k, v in (('yoy', y), ('core', cy), ('di6', d6), ('di12', d12), ('over2', ov)) if v is not None}}

    # ④ 지금 읽으면 + 알림 재료
    L, alerts = [], []
    spl = None if sp is None or not len(sp) else r(sp.iloc[-1] * 100, 1)
    srl = None if srf is None or not len(srf) else r(srf.iloc[-1], 1)
    if spl is not None:
        L.append(f"SOFR − IORB {spl:+.0f}bp" + (' — 레포 금리가 지준부리 위: 준비금이 빠듯해지는 쪽' if spl > 3 else ' — 지준부리 근처: 단기자금 여유' if spl > -5 else ' — 지준부리 한참 아래: 돈이 넘친다'))
    if srl:
        L.append(f"상설 레포(SRF) {srl:,.1f}십억$ 이용 — 은행이 시장 대신 연준에서 빌렸다")
    # 알림은 '새로 켜질 때만'(직전 운용일엔 기준 아래, 이번에 위) — 조건이 이어지는 동안 매일 울리지 않게
    if srf is not None and len(srf) > 1 and srf.iloc[-1] >= 10 and srf.iloc[-2] < 10:
        alerts.append(f'SRF 이용 {srf.iloc[-1]:,.0f}십억$ ({srf.index[-1]}) — 전날 {srf.iloc[-2]:,.1f}')
    if sp is not None and len(sp) > 1 and sp.iloc[-1] >= 0.10 and sp.iloc[-2] < 0.10:
        alerts.append(f'SOFR − IORB {sp.iloc[-1] * 100:+.0f}bp ({sp.index[-1]}) — 전날 {sp.iloc[-2] * 100:+.0f}bp')
    out['read'] = L
    out['alerts'] = alerts
    dump('bond.json', out)
    return out
