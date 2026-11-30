"""참고 차트 탭 JSON: ref.json. build.py 가 불러 쓴다. 재료는 collect_ref.py(하루 두 번 07·19시).

칸: 메모리 현물가 · KOSPI 쏠림(반도체 5종목 뺀 지수) · 한국 vs 대만 낙폭(현지·달러) · 대만 외국인 수급 · AI 토큰 사용량.
2026-11-30 사용자: 나쁜양파 채널 차트 중 원자료로 다시 만들 수 있고, 이미 있는 차트와 뜻이 겹치지 않으며, 시황 판단에 쓸 만한 것.
"""
import pandas as pd

from build2 import r, tail

MEM_KEYS = ['ddr5_16g', 'ddr4_16g', 'ddr4_8g', 'rdimm32', 'udimm16', 'w512', 'w256', 'mlc64']


def _s(S, k):
    s = S.get(k)
    return None if s is None else s.dropna()


def _ytd(s):
    if s is None or s.empty:
        return None
    y = s.index[-1][:4]
    base = s[s.index < f'{y}-01-01']
    return r((s.iloc[-1] / base.iloc[-1] - 1) * 100, 1) if len(base) else None


def _back(s, days):
    """마지막 날에서 달력 days 일 전 이전 마지막 값 대비 변화율(%)"""
    if s is None or len(s) < 2:
        return None
    cut = (pd.Timestamp(s.index[-1]) - pd.Timedelta(days=days)).strftime('%Y-%m-%d')
    b = s[s.index <= cut]
    return r((s.iloc[-1] / b.iloc[-1] - 1) * 100, 1) if len(b) else None


def build(S, M, dump, now):
    out = {'built': now}

    # ① 메모리 현물가
    items = []
    for k in MEM_KEYS:
        s, ch = _s(S, f'mem:{k}'), _s(S, f'mem:{k}:chg')
        if s is None or s.empty:
            continue
        items.append({'k': k, 'name': M[f'mem:{k}']['name'].replace(' 현물가', ''), 'last': r(s.iloc[-1], 3), 'date': s.index[-1],
                      'chg': r(ch.iloc[-1], 2) if ch is not None and len(ch) else None, 'w1': _back(s, 7), 'm1': _back(s, 30), 'n': len(s), 'series': tail(s, 400, 3)})
    dxi = _s(S, 'mem:dxi')
    out['mem'] = {'items': items, 'dxi': None if dxi is None or dxi.empty else {'last': r(dxi.iloc[-1], 0), 'date': dxi.index[-1], 'series': tail(dxi, 400, 0), 'w1': _back(dxi, 7)},
                  'sk': tail(S['px:sox'], 300) if 'px:sox' in S else None}

    # ② KOSPI 쏠림
    a, x, s5, sh = (_s(S, k) for k in ('kr:cw_all', 'kr:cw_ex5', 'kr:cw_semi5', 'kr:semi5_share'))
    if a is not None and len(a):
        hi = lambda s: r((s.iloc[-1] / s.tail(250).max() - 1) * 100, 1)
        out['conc'] = {'date': a.index[-1], 'all': tail(a, 1300), 'ex5': tail(x, 1300), 'semi5': tail(s5, 1300), 'share': tail(sh, 1300, 1),
                       'ytd': {'all': _ytd(a), 'ex5': _ytd(x), 'semi5': _ytd(s5)}, 'm1': {'all': _back(a, 30), 'ex5': _back(x, 30), 'semi5': _back(s5, 30)},
                       'dd': {'all': hi(a), 'ex5': hi(x), 'semi5': hi(s5)}, 'share_last': r(sh.iloc[-1], 1), 'share_y': r(sh[sh.index < a.index[-1][:4] + '-01-01'].iloc[-1], 1) if len(sh[sh.index < a.index[-1][:4] + '-01-01']) else None}

    # ③ 한국 vs 대만 낙폭 (250거래일 고점 대비, 현지 통화·달러)
    def dd(s):
        return (s / s.rolling(250, min_periods=20).max() - 1) * 100
    k, t, krw, twd = (_s(S, x) for x in ('px:kospi', 'px:twii', 'px:usdkrw', 'px:usdtwd'))
    if k is not None and t is not None:
        D = {'kospi': dd(k), 'twii': dd(t)}
        if krw is not None:
            D['kospi_usd'] = dd((k / krw.reindex(k.index).ffill()).dropna())
        if twd is not None and len(twd) > 30:
            D['twii_usd'] = dd((t / twd.reindex(t.index).ffill()).dropna())
        out['krtw'] = {'date': min(k.index[-1], t.index[-1]), 'last': {n: r(v.dropna().iloc[-1], 1) for n, v in D.items()},
                       'series': {n: tail(v, 750, 1) for n, v in D.items()}}

    # ④ 대만 외국인 수급
    f, tr, fm = _s(S, 'tw:frgn'), _s(S, 'tw:trust'), _s(S, 'tw:frgn_m')
    if f is not None and len(f):
        out['twflow'] = {'date': f.index[-1], 'last': r(f.iloc[-1], 0), 'd5': r(f.tail(5).sum(), 0), 'd20': r(f.tail(20).sum(), 0), 'n': len(f),
                         'trust20': r(tr.tail(20).sum(), 0) if tr is not None and len(tr) else None,
                         'cum': tail(f.cumsum(), 400, 0), 'sum20': tail(f.rolling(20, min_periods=5).sum(), 400, 0),
                         'monthly': tail(fm, 180, 0) if fm is not None else None, 'm_n': 0 if fm is None else len(fm),
                         'm12': r(fm.tail(12).sum(), 0) if fm is not None and len(fm) >= 12 else None, 'twii': tail(t[t.index >= f.index[0]], 400, 0) if t is not None else None}

    # ⑤ AI 토큰 사용량 (OpenRouter)
    tk = _s(S, 'ai:or_tokens')
    if tk is not None and len(tk):
        shares = {g: r(_s(S, f'ai:or_share:{g}').iloc[-1], 1) for g in ('anthropic', 'google', 'openai', 'x-ai', 'cn', 'etc') if _s(S, f'ai:or_share:{g}') is not None}
        out['ai'] = {'date': tk.index[-1], 'last': r(tk.iloc[-1], 1), 'prev': r(tk.iloc[-2], 1) if len(tk) > 1 else None, 'n': len(tk), 'series': tail(tk, 200, 1), 'share': shares,
                     'share_s': {g: tail(_s(S, f'ai:or_share:{g}'), 200, 1) for g in shares}}
    dump('ref.json', out)
    return []
