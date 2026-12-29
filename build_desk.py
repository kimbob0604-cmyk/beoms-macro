"""금리 데스크와 변동성·자금흐름 화면의 재료 → public/data/rates.json, snap.json.  수집은 collect_rates.py, collect_snap.py

  python3 build_desk.py

rates.json  곡선(11만기, 지금·1주·1달·1년 전), 구간 스프레드, 내재 정책금리 경로, 입찰 결과, 앞으로 3주 달력, 나우캐스트
snap.json   옵션 만기 구조와 기울기(그날 뜬 체인), ETF 발행주식수로 본 자금 흐름. 쌓인 날 수를 같이 싣는다.
둘 다 자료가 없으면 파일을 지운다(앞 실행 것을 새것처럼 보이지 않게).
"""
import json
import math
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta

import config
import store
from collect_rates import AHEAD, NOW, TENORS
from collect_snap import ETFS

SPREADS = [('2s10s', '10년 − 2년', '10y', '2y'), ('3m10y', '10년 − 3개월', '10y', '3m'), ('5s30s', '30년 − 5년', '30y', '5y'), ('2s5s', '5년 − 2년', '5y', '2y')]
COUPON = ('Note', 'Bond', 'TIPS', 'FRN')
PREV = 6                       # 입찰을 견주는 직전 같은 만기 횟수
STEP = 0.25                    # 정책금리 한 번의 폭


def series(c, key, start='1900-01-01'):
    return c.execute('SELECT date, value FROM series WHERE key=? AND date>=? AND value IS NOT NULL ORDER BY date', (key, start)).fetchall()


def at_or_before(rows, day):
    """rows 는 날짜순. day 이하의 마지막 (날짜, 값)"""
    out = None
    for d, v in rows:
        if d > day:
            break
        out = (d, v)
    return out


def back(day, days):
    return (date.fromisoformat(day) - timedelta(days=days)).isoformat()


def rank(vals, v):
    return round(sum(1 for x in vals if x <= v) / len(vals) * 100) if len(vals) >= 250 else None


# ── 곡선 ──
def curve(c):
    R = {key: series(c, f'curve:{key}') for _, key, _ in TENORS}
    if not R['10y']:
        return None
    day = R['10y'][-1][0]
    marks = {'now': day, 'd1': R['10y'][-2][0] if len(R['10y']) > 1 else day, 'w1': back(day, 7), 'm1': back(day, 30), 'y1': back(day, 365)}
    tenors = []
    for _, key, nm in TENORS:
        row = {'k': key, 'name': nm}
        for tag, d in marks.items():
            hit = at_or_before(R[key], d)
            row[tag] = hit[1] if hit and hit[0] >= back(d, 10) else None        # 열흘 넘게 묵은 값은 그 시점 값으로 치지 않는다
        tenors.append(row)
    D = {key: dict(rows) for key, rows in R.items()}
    spreads = []
    for k, nm, a, b in SPREADS:
        days = sorted(set(D[a]) & set(D[b]))
        vals = [round((D[a][d] - D[b][d]) * 100, 1) for d in days]            # bp
        if len(vals) < 30:
            continue
        ago = lambda n: next((v for d, v in zip(reversed(days), reversed(vals)) if d <= back(day, n)), None)
        last5y = [v for d, v in zip(days, vals) if d >= back(day, 365 * 5)]
        tail = list(zip(days, vals))[-520:]
        spreads.append({'k': k, 'name': nm, 'now': vals[-1], 'w1': ago(7), 'm1': ago(30), 'y1': ago(365), 'pct5y': rank(last5y, vals[-1]),
                        'inverted_days': next((i for i, v in enumerate(reversed(vals)) if v >= 0), len(vals)) if vals[-1] < 0 else 0,
                        'hist': {'d': [d for d, _ in tail[::2]], 'v': [v for _, v in tail[::2]]}})
    return {'day': day, 'marks': marks, 'tenors': tenors, 'spreads': spreads, 'from': R['10y'][0][0]}


# ── 3D 면의 재료: 날짜 × 항목 × 수준 ──
def surface(c, keys, names, tint, start, every=5):
    """keys 의 계열을 같은 날짜에 맞춰 every 거래일마다 한 줄씩. 빈 칸은 그날 가장 가까운 항목 값으로 메운다(면에 구멍이 나지 않게, filled 에 센다).
    tint(값 목록) → 그날의 색 값(+ 면 붉게). 값이 모자라면 None"""
    D = [dict(series(c, k, start)) for k in keys]
    days = sorted(set().union(*[set(d) for d in D]))
    rows, dates, tints, filled = [], [], [], 0
    for day in days[::-1][::every][::-1]:                 # 마지막 날이 꼭 들어가게 뒤에서부터 센다
        raw = [d.get(day) for d in D]
        have = [i for i, v in enumerate(raw) if v is not None]
        if len(have) < max(2, len(keys) // 2):
            continue
        row = [raw[i] if raw[i] is not None else raw[min(have, key=lambda j: abs(j - i))] for i in range(len(keys))]
        filled += len(keys) - len(have)
        dates.append(day)
        rows.append([round(v, 2) for v in row])
        t = tint(raw)
        tints.append(None if t is None else round(t, 2))
    return {'d': dates, 'cats': names, 'v': rows, 'tint': tints, 'filled': filled} if len(rows) >= 30 else None


def curve_surface(c):
    i2, i10 = [k for _, k, _ in TENORS].index('2y'), [k for _, k, _ in TENORS].index('10y')
    return surface(c, [f'curve:{k}' for _, k, _ in TENORS], [nm for _, _, nm in TENORS], lambda r: None if r[i2] is None or r[i10] is None else r[i2] - r[i10], '2005-01-01')


VIX_TERM = [('vol:vix9d', '9일'), ('px:vix', '30일'), ('vol:vix3m', '3개월'), ('vol:vix6m', '6개월')]


def vix_surface(c):
    return surface(c, [k for k, _ in VIX_TERM], [n for _, n in VIX_TERM], lambda r: None if r[1] is None or r[2] is None else r[1] - r[2], '2011-01-01', every=3)


# ── 내재 정책금리 경로 ──
def ym_add(ym, k):
    y, m = int(ym[:4]), int(ym[5:7])
    y, m = y + (m - 1 + k) // 12, (m - 1 + k) % 12 + 1
    return f'{y}-{m:02d}'


def path_at(P, day):
    """그날 가격에 든 경로 {달: 금리}. ffp:mK 는 '그날이 속한 달에서 K개월 뒤'이므로 달력의 달로 풀어 쓴다"""
    out = {}
    for k, rows in P.items():
        hit = at_or_before(rows, day)
        if hit and hit[0][:7] == day[:7]:
            out[ym_add(hit[0][:7], k)] = hit[1]
    return out


def path(c):
    P = {k: series(c, f'ffp:m{k:02d}') for k in range(AHEAD)}
    days = sorted({d for rows in P.values() for d, _ in rows})
    if not days:
        return None
    day = days[-1]
    now = path_at(P, day)
    prev_day = lambda n: next((d for d in reversed(days) if d <= back(day, n)), None)
    d1 = days[-2] if len(days) > 1 else None
    w1 = prev_day(7)
    cmp1, cmpw = (path_at(P, d1) if d1 else {}), (path_at(P, w1) if w1 else {})
    effr = (series(c, 'liq:effr') or [(None, None)])[-1]
    months = [{'ym': ym, 'now': now[ym], 'd1': cmp1.get(ym), 'w1': cmpw.get(ym)} for ym in sorted(now)]
    far = months[min(12, len(months) - 1)]
    anchor = effr[1] if effr[1] is not None else months[0]['now']
    steps = lambda v: None if v is None else round((v - anchor) / STEP, 1)        # + 인상, − 인하
    peak = max(months, key=lambda m: m['now'])
    trough = min(months, key=lambda m: m['now'])
    return {'day': day, 'd1': d1, 'w1': w1, 'effr': effr[1], 'effr_day': effr[0], 'months': months, 'far': far['ym'], 'steps_far': steps(far['now']),
            'steps_far_w1': steps(far['w1']), 'peak': {'ym': peak['ym'], 'v': peak['now']}, 'trough': {'ym': trough['ym'], 'v': trough['now']}}


# ── 입찰 ──
def auctions(c):
    try:
        rows = c.execute('SELECT cusip, date, type, term, btc, high, median, indirect, direct, dealer, offer, at_high FROM auction ORDER BY date, cusip').fetchall()
    except sqlite3.OperationalError:
        return None
    if not rows:
        return None
    seen, out = {}, []
    for cusip, d, kind, term, btc, high, med, ind, dire, deal, offer, at_high in rows:
        yrs = term.split('-Year')[0] if term and '-Year' in term else term
        tenor = f'{kind} {round(float(yrs) + (1 if "Month" in term else 0))}년' if kind in COUPON and yrs and yrs.replace('.', '').isdigit() else f'{kind} {term}'
        past = seen.setdefault(tenor, [])
        base = past[-PREV:]
        avg = lambda i: round(sum(p[i] for p in base if p[i] is not None) / max(1, sum(1 for p in base if p[i] is not None)), 2) if len(base) >= 3 else None
        out.append({'date': d, 'type': kind, 'term': term, 'tenor': tenor, 'btc': btc, 'high': high, 'median': med, 'indirect': ind, 'direct': dire, 'dealer': deal, 'offer': offer,
                    'btc_avg': avg(0), 'indirect_avg': avg(1), 'dealer_avg': avg(2), 'n_prev': len(base)})
        past.append((btc, ind, deal))
    coupon = [r for r in out if r['type'] in COUPON][-14:][::-1]
    bills = [r for r in out if r['type'] == 'Bill']
    recent = bills[-12:]
    return {'coupon': coupon, 'from': rows[0][1], 'to': rows[-1][1], 'n': len(out),
            'bills': {'n': len(recent), 'btc': round(sum(r['btc'] for r in recent) / len(recent), 2), 'indirect': round(sum(r['indirect'] or 0 for r in recent) / len(recent), 1),
                      'last': recent[-1]['date']} if recent else None}


def calendar(c, today, ahead=21):
    try:
        rows = c.execute('SELECT date, kind, title, note FROM event WHERE date>=? AND date<=? ORDER BY date, kind DESC, title', (today, back(today, -ahead))).fetchall()
    except sqlite3.OperationalError:
        return []
    return [{'date': d, 'kind': k, 'title': t, 'note': n} for d, k, t, n in rows]


# ── 나우캐스트 ──
def same_period(a, b, tag):
    q = lambda d: (d[:4], (int(d[5:7]) - 1) // 3)
    return a[:7] == b[:7] if tag == 'm' else q(a) == q(b)


def nowcast(c):
    out = []
    for key, kor in NOW.values():
        for tag, word in (('m', '이번 달, 전월비'), ('q', '이번 분기, 전기비 연율')):
            rows = series(c, f'now:{key}_{tag}', back(date.today().isoformat(), 200))
            if not rows:
                continue
            d, v = rows[-1]
            w = at_or_before(rows, back(d, 7))
            first = next((r for r in rows if same_period(r[0], d, tag)), None)
            out.append({'k': f'{key}_{tag}', 'name': kor, 'period': word, 'day': d, 'now': v, 'w1': w[1] if w and same_period(w[0], d, tag) else None, 'first': first[1] if first else None,
                        'first_day': first[0] if first else None})
    g = series(c, 'now:gdpnow')
    f = series(c, 'fred:gdpnow')
    return {'rows': out, 'gdpnow': {'now': g[-1][1], 'day': g[-1][0], 'days': len(g), 'quarter': f[-1][0][:7] if f else None, 'prev': g[-2][1] if len(g) > 1 else None} if g else None}


# ── 옵션 만기 구조 ──
def black(fwd, k, t, vol, df, cp):
    """Black-76 값(선도가격 기준)"""
    if t <= 0 or vol <= 0:
        return df * max(0.0, (fwd - k) if cp == 'C' else (k - fwd))
    sd = vol * math.sqrt(t)
    d1 = (math.log(fwd / k) + sd * sd / 2) / sd
    N = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    return df * (fwd * N(d1) - k * N(d1 - sd)) if cp == 'C' else df * (k * N(sd - d1) - fwd * N(-d1))


def implied(mid, fwd, k, t, df, cp):
    """중간값에서 내재변동성(%)을 다시 푼다. 야후가 준 변동성은 금리·배당 가정이 달라 긴 만기에서 콜이 부풀고 풋이 눌린다 → 선도가격으로 직접 푼다"""
    if mid is None or mid <= df * max(0.0, (fwd - k) if cp == 'C' else (k - fwd)) + 1e-6:
        return None
    lo, hi = 0.005, 3.0
    if black(fwd, k, t, hi, df, cp) < mid:
        return None
    for _ in range(60):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if black(fwd, k, t, m, df, cp) < mid else (lo, m)
    return (lo + hi) / 2 * 100


def term_row(day, expiry, opts, rate=0.045):
    """한 만기의 체인 [(행사가, 콜풋, 야후 변동성, 미결제, 중간값)] → 등가격 변동성과 기울기 (변동성은 중간값에서 다시 푼 것)"""
    days = (date.fromisoformat(expiry) - date.fromisoformat(day)).days
    t, df = max(days, 0.5) / 365, math.exp(-rate * max(days, 0) / 365)
    C = {k: mid for k, cp, iv, oi, mid in opts if cp == 'C' and mid}
    P = {k: mid for k, cp, iv, oi, mid in opts if cp == 'P' and mid}
    both = sorted(set(C) & set(P))
    if not both:
        return None
    k0 = min(both, key=lambda k: abs(C[k] - P[k]))                  # 콜과 풋 값이 같아지는 행사가 = 선도가격 언저리
    fwd = k0 + (C[k0] - P[k0]) / df

    def at(book, cp, target, tol=0.02):
        if not book:
            return None
        k = min(book, key=lambda x: abs(x - target))
        return implied(book[k], fwd, k, t, df, cp) if abs(k / target - 1) <= tol else None
    a, b = implied(C[k0], fwd, k0, t, df, 'C'), implied(P[k0], fwd, k0, t, df, 'P')
    atm = (a + b) / 2 if a and b else (a or b)
    if atm is None:
        return None
    put90, put95, call105 = at(P, 'P', fwd * 0.9), at(P, 'P', fwd * 0.95), at(C, 'C', fwd * 1.05)
    oi_c, oi_p = sum(oi or 0 for k, cp, iv, oi, mid in opts if cp == 'C'), sum(oi or 0 for k, cp, iv, oi, mid in opts if cp == 'P')
    r = lambda v: None if v is None else round(v, 1)
    return {'expiry': expiry, 'days': days, 'fwd': round(fwd, 2), 'atm': r(atm), 'put90': r(put90), 'put95': r(put95), 'call105': r(call105),
            'skew': r(put95 - call105) if put95 is not None and call105 is not None else None, 'pc_oi': round(oi_p / oi_c, 2) if oi_c else None, 'n': len(opts)}


def vol(c):
    try:
        days = [r[0] for r in c.execute('SELECT DISTINCT day FROM optsnap ORDER BY day')]
    except sqlite3.OperationalError:
        return None
    if not days:
        return None
    day, out = days[-1], []
    y1 = at_or_before(series(c, 'curve:1y'), day)
    rate = y1[1] / 100 if y1 else 0.045                               # 할인에 쓰는 금리 = 국채 1년
    for (sym,) in c.execute('SELECT DISTINCT sym FROM optsnap WHERE day=? ORDER BY sym', (day,)).fetchall():
        by = {}
        for e, k, cp, iv, oi, mid in c.execute('SELECT expiry, strike, cp, iv, oi, mid FROM optsnap WHERE day=? AND sym=? ORDER BY expiry, strike', (day, sym)):
            by.setdefault(e, []).append((k, cp, iv, oi, mid))
        terms = [t for t in (term_row(day, e, o, rate) for e, o in by.items()) if t and t['days'] >= 2]
        if terms:
            m1 = min(terms, key=lambda t: abs(t['days'] - 30))
            m3 = min(terms, key=lambda t: abs(t['days'] - 90))
            out.append({'sym': sym, 'terms': terms, 'm1': m1['atm'], 'm3': m3['atm'], 'slope': round(m3['atm'] - m1['atm'], 1) if m1 is not m3 else None, 'skew_m1': m1['skew']})
    return {'day': day, 'days': len(days), 'from': days[0], 'syms': out} if out else None


# ── ETF 자금 흐름 ──
def etf(c):
    out, days = [], set()
    for sym, kor in ETFS.items():
        sh, nav = series(c, f'etf:{sym.lower()}:shares'), dict(series(c, f'etf:{sym.lower()}:nav'))
        if not sh:
            continue
        days |= {d for d, _ in sh}
        d, v = sh[-1]
        px = nav.get(d)
        flow = lambda n: round((v - sh[-1 - n][1]) * px, 1) if len(sh) > n and px else None          # 백만 주 × 달러 = 백만 달러
        out.append({'sym': sym, 'name': kor, 'day': d, 'shares': v, 'nav': px, 'aum': round(v * px / 1000, 2) if px else None, 'd1': flow(1), 'd5': flow(5), 'd20': flow(20),
                    'pct5': round((v / sh[-6][1] - 1) * 100, 2) if len(sh) > 5 and sh[-6][1] else None, 'n': len(sh)})
    return {'rows': out, 'days': len(days), 'from': min(days), 'to': max(days)} if out else None


def write(name, body, now):
    out = config.DATA / name
    if body is None:
        out.unlink(missing_ok=True)
        return False
    config.DATA.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'built': now, **body}, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    return True


def main():
    c = store.connect()
    now = os.environ.get('MACRO_BUILT') or datetime.now().strftime('%Y-%m-%d %H:%M')
    try:
        cv = curve(c)
        rates = None if cv is None else {'asof': cv['day'], 'curve': cv, 'path': path(c), 'auctions': auctions(c), 'calendar': calendar(c, date.today().isoformat()), 'nowcast': nowcast(c), 'surface': curve_surface(c)}
        v, e = vol(c), etf(c)
        vs = vix_surface(c)                 # 스냅샷이 아직 없어도(첫 장 전, 뉴욕 장중) VIX 면은 있다 → 화면이 오류 대신 '아직 없음'을 보인다
        snap = None if v is None and e is None and vs is None else {'asof': (v or {}).get('day') or (e or {}).get('to') or vs['d'][-1], 'vol': v, 'etf': e, 'surface': vs}
    except Exception as ex:
        for name in ('rates.json', 'snap.json'):
            (config.DATA / name).unlink(missing_ok=True)
        store.log(c, 'build_desk', False, f'{type(ex).__name__}: {ex}')
        print(f'build_desk: 실패 — {type(ex).__name__}: {ex}')
        return 1
    a, b = write('rates.json', rates, now), write('snap.json', snap, now)
    msg = (f"곡선 {cv['day']}, 정책 경로 {'있음' if rates['path'] else '없음'}, 입찰 {rates['auctions']['n'] if rates['auctions'] else 0}건, 달력 {len(rates['calendar'])}건" if a else '금리 자료 없음') + \
          (f" · 옵션 {snap['vol']['days'] if snap['vol'] else 0}일치, ETF {snap['etf']['days'] if snap['etf'] else 0}일치" if b and (snap['vol'] or snap['etf']) else ' · 스냅샷 없음')
    store.log(c, 'build_desk', a or b, msg)
    print('build_desk:', msg)
    return 0 if a or b else 1


if __name__ == '__main__':
    sys.exit(main())
