"""숏커버·펀딩숏 화면 자료 → public/data/short.json.  python3 build_short.py   (build.py 다음에 돈다)

1) 숏커버 진행률 — 단위별로 있는 자료만 쓴다
   시장: 대차잔고 주수(KOSPI·KOSDAQ·합계, 한국투자증권 API, 2023-10~) ↔ 지수
   업종·종목(한국): 종목별 공매도 '잔고'가 없다 → 공매도 거래 비중(20일, short_daily) 대용. 잔고가 아니라고 화면에 적는다
   미국: FINRA 공매도 잔고(월 2회) ↔ 가격
   옆에 범스보드 리비전(최신 growth 파일의 k.y0.op.m1 = 내년 영업이익 추정 1개월 변화, 여럿이면 이익 합의 변화)
2) 펀딩숏 페어 — inputs/short_pairs.json 구성대로 가격비·60일 z·잔고(공매도 비중) 변화. 바스켓 계열은 페어·상관 탭에서도 고를 수 있게 s/ 와 catalog 에 더한다
3) 모의 포트 규율 — 개인 자료(private/)라 여기에 싣지 않는다. 규칙 문장만 싣고 숫자는 paper.py report·md 로 본다
"""
import json
import os
import re
import sys
from datetime import datetime

import numpy as np
import pandas as pd

import config
import short_calc as sc
import store
from build3 import kr_prices

CFG = config.ROOT / 'inputs' / 'short_pairs.json'
GROWTH = config.DASH / 'public' / 'data' / 'growth'
TAIL = 750
PX_ALT = {'QQQ': 'px:ndx'}      # 미국 ETF 가격이 없을 때 쓰는 같은 지수
MIN_SECTOR = 2          # 업종 대용은 공매도 자료가 있는 종목이 이 수 이상인 업종만


def r(v, d=2):
    return None if v is None or v != v or np.isinf(v) else round(float(v), d)


def tail(s, n=TAIL, d=2):
    s = s.dropna().iloc[-n:]
    return {'d': list(s.index), 'v': [r(v, d) for v in s]}


def series(c, key):
    rows = c.execute('SELECT date, value FROM series WHERE key=? ORDER BY date', (key,)).fetchall()
    return pd.Series({d: v for d, v in rows}, dtype=float) if rows else None


def growth():
    """범스보드 최신 리비전 파일 (없으면 None — 클라우드에서 혼자 돌 때)"""
    if not GROWTH.exists():
        return None
    fs = sorted(p for p in GROWTH.glob('*.json') if re.fullmatch(r'\d{4}-\d{2}-\d{2}', p.stem))
    if not fs:
        return None
    j = json.loads(fs[-1].read_text(encoding='utf-8'))
    return {'date': j.get('date') or fs[-1].stem, 'stocks': j.get('stocks') or []}


def clean(o):
    """화면용: 계열(Series)은 빼고 숫자만"""
    return {k: v for k, v in (o or {}).items() if not isinstance(v, pd.Series)}


def market_rows(c, G):
    out = {}
    k, q = series(c, 'kr:kospi'), series(c, 'kr:kosdaq')
    bk, bq = series(c, 'drv:loan_kospi_sh'), series(c, 'drv:loan_kosdaq_sh')
    if bk is None or bq is None:
        return out, None
    tot = (bk + bq).dropna()
    st = G['stocks'] if G else []
    for mid, name, bal, px, pxn, mk in (('all', 'KOSPI + KOSDAQ', tot, k, 'KOSPI', None), ('kospi', 'KOSPI', bk, k, 'KOSPI', 'KOSPI'), ('kosdaq', 'KOSDAQ', bq, q, 'KOSDAQ', 'KOSDAQ')):
        o = sc.cover_progress(bal, px)
        rv = sc.rev_agg(st, market=mk) if G else None
        rev = rv and rv['m1']
        out[mid] = {'name': name, 'px_name': pxn, **o, 'rev': rev, 'rev_n': rv and rv['n'], 'rev_sum': rv and rv['sum'], 'rev_prev': rv and rv['sum_prev'],
                    'text': sc.cover_sentence(o, f'{name} 대차잔고(주수)', pxn), 'read': sc.cover_read(o, rev),
                    'd20': r(bal.pct_change(20).iloc[-1] * 100, 1)}
    chart = {'bal': tail(tot / 1e0, TAIL, 2), 'kospi': tail(k, TAIL, 1), 'bal_kq': tail(bq, TAIL, 2), 'kosdaq': tail(q, TAIL, 1)}
    return out, chart


def short_frame(c):
    df = pd.read_sql('SELECT date, code, vol, sqty FROM short_daily ORDER BY date', c)
    return {code: g.set_index('date')[['vol', 'sqty']] for code, g in df.groupby('code')}


def stock_rows(SD, KP, names, G):
    by = {s['c']: s for s in (G['stocks'] if G else [])}
    rows = []
    for code, g in SD.items():
        if len(g) < 45 or code not in KP:
            continue
        ratio = sc.short_ratio(g.vol, g.sqty, 20)
        o = sc.cover_progress(ratio, KP[code].adj)
        if not o:
            continue
        s = by.get(code)
        rev = sc.rev_of(s) if s else None
        rows.append({'code': code, 'name': names.get(code, code), 'sector': s and s.get('w'), 'mc': r(s['mc'] / 1e4, 1) if s and s.get('mc') else None,
                     'ratio': o['now'], 'ratio_peak': o['peak'], **{k: o.get(k) for k in ('peak_date', 'from_peak', 'progress', 'rebound', 'px_low_date', 'px_since_peak', 'date', 'n', 'start', 'days_since_peak')},
                     'rev': r(rev, 1), 'text': sc.cover_sentence(o, '공매도 거래 비중(20일)', '주가', flow=True), 'read': sc.cover_read(o, rev, flow=True)})
    rows.sort(key=lambda x: -(x['mc'] or 0))
    return rows


def sector_rows(SD, KP, G, sec_fallback):
    by = {s['c']: s for s in (G['stocks'] if G else [])}
    groups = {}
    for code in SD:
        w = (by.get(code) or {}).get('w') or sec_fallback.get(code)
        if w and code in KP:
            groups.setdefault(w, []).append(code)
    rows = []
    for w, codes in groups.items():
        if len(codes) < MIN_SECTOR:
            continue
        v = pd.concat([SD[x].vol for x in codes], axis=1).sum(axis=1, min_count=1)
        q = pd.concat([SD[x].sqty for x in codes], axis=1).sum(axis=1, min_count=1)
        ratio = sc.short_ratio(v.sort_index(), q.sort_index(), 20)
        px = sc.basket({x: KP[x].adj[KP[x].adj.index >= ratio.index[0]] for x in codes}, codes) if len(ratio) else None
        o = sc.cover_progress(ratio, px)
        if not o:
            continue
        rv = sc.rev_agg(G['stocks'], codes=set(codes)) if G else None
        rev = rv and rv['m1']
        rows.append({'sector': w, 'n': len(codes), 'codes': codes, 'ratio': o['now'], **{k: o.get(k) for k in ('peak_date', 'from_peak', 'progress', 'rebound', 'px_low_date', 'date', 'days_since_peak')},
                     'rev': rev, 'rev_n': rv and rv['n'], 'text': sc.cover_sentence(o, '공매도 거래 비중(20일)', '같은 비중 바스켓', flow=True), 'read': sc.cover_read(o, rev, flow=True)})
    rows.sort(key=lambda x: -(x['progress'] if x['progress'] is not None else -1))
    return rows


def us_rows(c):
    from collect_ib import SI
    rows = []
    for tk, name in SI.items():
        bal = series(c, f'si:{tk.lower()}')
        if bal is None:
            continue
        px = series(c, f'px:{tk.lower()}')
        alt = None
        if px is None and tk in PX_ALT:
            alt, px = PX_ALT[tk], series(c, PX_ALT[tk])
        o = sc.cover_progress(bal, px)
        if not o:
            continue
        rows.append({'tk': tk, 'name': name, **o, 'px_missing': px is None, 'px_alt': alt, 'text': sc.cover_sentence(o, '공매도 잔고', '가격'), 'read': sc.cover_read(o, None)})
    return rows


def leg(c, L, KP, SD):
    """다리 하나: 가격 계열·이름·잔고(공매도 비중) 변화"""
    if L.get('index'):
        px = series(c, L['index'])
        bal = series(c, L['loan']) if L.get('loan') else None
        sh = None if bal is None else {'kind': '대차잔고 주수', 'd20': r(bal.pct_change(20).iloc[-1] * 100, 1), 'd60': r(bal.pct_change(60).iloc[-1] * 100, 1), 'date': bal.index[-1]}
        return px, sh, []
    codes = L['codes']
    have = [x for x in codes if x in KP]
    px = sc.basket({x: KP[x].adj for x in have}, have)
    got = [x for x in codes if x in SD]
    sh = None
    if got:
        v = pd.concat([SD[x].vol for x in got], axis=1).sum(axis=1, min_count=1).sort_index()
        q = pd.concat([SD[x].sqty for x in got], axis=1).sum(axis=1, min_count=1).sort_index()
        r20, r60 = sc.short_ratio(v, q, 20), sc.short_ratio(v, q, 60)
        if len(r20):
            sh = {'kind': '공매도 거래 비중(잔고 아님)', 'r20': r(r20.iloc[-1], 2), 'r60': r(r60.iloc[-1], 2) if len(r60) else None,
                  'r20_prev': r(r20.iloc[-21], 2) if len(r20) > 21 else None, 'date': r20.index[-1], 'cov': f'{len(got)}/{len(codes)}'}
    return px, sh, [x for x in codes if x not in KP]


def pair_rows(c, KP, SD, names, G):
    cfg = json.loads(CFG.read_text(encoding='utf-8'))
    st = G['stocks'] if G else []
    out, extra_series = [], {}
    for p in cfg['pairs']:
        a_px, a_sh, a_miss = leg(c, p['a'], KP, SD)
        b_px, b_sh, b_miss = leg(c, p['b'], KP, SD)
        P = sc.pair_stats(a_px, b_px) if a_px is not None and b_px is not None else None
        side = lambda L: {'name': L['name'], 'draft': bool(L.get('draft')), 'draft_note': L.get('draft_note'), 'members': [{'code': x, 'name': names.get(x, x)} for x in L.get('codes', [])],
                          'index': L.get('index')}
        rev = lambda L: (sc.rev_agg(st, codes=set(L['codes'])) or {}).get('m1') if L.get('codes') and G else (sc.rev_agg(st, market=L['name']) or {}).get('m1') if G and L['name'] in ('KOSPI', 'KOSDAQ') else None
        row = {'id': p['id'], 'name': p['name'], 'note': p.get('note'), 'a': {**side(p['a']), 'short': a_sh, 'rev': rev(p['a']), 'missing': a_miss}, 'b': {**side(p['b']), 'short': b_sh, 'rev': rev(p['b']), 'missing': b_miss},
               'draft': bool(p['a'].get('draft') or p['b'].get('draft'))}
        if P:
            row.update({k: P[k] for k in ('date', 'n', 'start', 'ratio', 'z', 'z20', 'c20', 'c60')})
            row['read'] = sc.pair_read(P, p['a']['name'], p['b']['name'])
            row['series'] = {'d': list(P['z_s'].index[-500:]), 'z': [r(v, 2) for v in P['z_s'].iloc[-500:]], 'ratio': [r(v, 4) for v in P['ratio_s'].reindex(P['z_s'].index).iloc[-500:]]}
        else:
            row['read'] = '자료 없음'
        for L in (p['a'], p['b']):              # 바스켓 계열 → 페어·상관 탭
            if L.get('codes') and len(L['codes']) > 1:
                fk = 'fs_' + '_'.join(sorted(L['codes']))[:60]
                s = a_px if L is p['a'] else b_px
                if s is not None:
                    extra_series[fk] = (f"바스켓 — {L['name']} ({len(L['codes'])}종목 같은 비중)", s)
                    row['a' if L is p['a'] else 'b']['key'] = fk
        out.append(row)
    return out, extra_series


RULES = [f'평단(매수 평균가) 대비 {sc.LOSS_LIMIT:.0f}% 이하 = "틀린 매매" 표시 — 손절을 미루지 않는다',
         f'매도할 때 사유를 둘 중 하나로 남긴다: {" / ".join(sc.SELL_TAGS)}',
         f'보유 종목의 52주 최고 종가가 최근 {sc.NH_RECENT}거래일 안에 나왔으면 "신고가 유지 중" — 신고가는 들고 간다']


def main():
    c = store.connect()
    out = config.DATA
    (out / 's').mkdir(parents=True, exist_ok=True)
    dump = lambda name, obj: (out / name).write_text(json.dumps(obj, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    now = os.environ.get('MACRO_BUILT') or datetime.now().strftime('%Y-%m-%d %H:%M')     # 위 build.py 와 같은 시각
    G = growth()
    mk, chart = market_rows(c, G)
    SD = short_frame(c)
    cfg_codes = {x for p in json.loads(CFG.read_text(encoding='utf-8'))['pairs'] for L in (p['a'], p['b']) for x in L.get('codes', [])}
    KP, names = kr_prices(sorted(set(SD) | cfg_codes), '2023-01-01')
    names = {**dict(c.execute('SELECT code, name FROM kr_name')), **names}
    sec_fb = dict(c.execute('SELECT code, sector FROM kr_sector'))
    stocks, sectors, us = stock_rows(SD, KP, names, G), sector_rows(SD, KP, G, sec_fb), us_rows(c)
    pairs, extra = pair_rows(c, KP, SD, names, G)
    sd_range = c.execute('SELECT min(date), max(date), count(DISTINCT code) FROM short_daily').fetchone()
    dump('short.json', {'built': now, 'market': mk, 'chart': chart, 'sectors': sectors, 'stocks': stocks, 'us': us, 'pairs': pairs, 'rules': RULES,
                        'rev': {'date': G['date'], 'n': len(G['stocks'])} if G else None,
                        'short_daily': {'from': sd_range[0], 'to': sd_range[1], 'codes': sd_range[2]},
                        'th': {'done': sc.DONE, 'early': sc.EARLY, 'rev_up': sc.REV_UP, 'rev_dn': sc.REV_DN, 'z_win': sc.Z_WIN, 'z_ext': sc.Z_EXT, 'peak_days': sc.PEAK_DAYS, 'base_days': sc.BASE_DAYS,
                               'loss': sc.LOSS_LIMIT, 'nh_recent': sc.NH_RECENT}})
    # 바스켓 계열 → 페어·상관 탭에서 고를 수 있게
    cat_p = out / 'catalog.json'
    cat = json.loads(cat_p.read_text(encoding='utf-8')) if cat_p.exists() else []
    cat = [x for x in cat if not x['k'].startswith('fs_')]
    for fk, (nm, s) in extra.items():
        s = s.dropna()
        dump(f's/{fk}.json', {'k': fk, 'name': nm, 'unit': '지수(시작 100)', 'd': list(s.index), 'v': [r(v, 4) for v in s]})
        cat.append({'k': fk, 'name': nm, 'grp': '펀딩숏 바스켓'})
    dump('catalog.json', cat)
    m = mk.get('all') or {}
    print(f"build_short: 시장 진행률 {m.get('progress')}% (잔고 고점 대비 {m.get('from_peak')}%) · 업종 대용 {len(sectors)} · 종목 대용 {len(stocks)} · 미국 {len(us)} · 페어 "
          + ', '.join(f"{p['name']} z {p.get('z')}" for p in pairs))
    return 0


if __name__ == '__main__':
    sys.exit(main())
