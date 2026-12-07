"""모의 롱온리 펀드 — 목표 비중으로 기록하고, 다음 거래일 시가에 체결해 매일 종가로 평가한다.

롱온리: 숏 없음. 부정적인 종목은 '안 산다' = BM 대비 언더웨이트로 드러난다.
BM = KOSPI200·KOSDAQ150 혼합(기본은 구성 종목 시총 비중). 중립 = BM 과 같은 비중(지수 ETF로 들고 감).
파일: private/paper/book.json (장부), px.json (가격 캐시), pdf/ (지수 구성 비중 캐시) — git 제외.
시작일 이전·마지막 장 이전으로 거슬러 기록하지 않는다(앞으로만 쌓아야 트랙 레코드가 된다).

코드: 국내 주식·ETF 6자리 (BM 그대로 들기: 069500 KODEX 200, 229200 KODEX 코스닥150).
목표 비중(%): 0~100, 0 은 청산. 합계 100% 넘으면 거부(레버리지 없음). 판단일 다음 거래일 시가 체결.

  python3 paper.py init --start 2026-11-30 [--nav 100000000] [--cost-bps 15] [--bm K200=0.94,KQ150=0.06]
  python3 paper.py neutral 2026-11-28             # BM 과 같은 비중으로 (ETF 두 개)
  python3 paper.py set 2026-11-28 000660 30 "이유"  # 판단일 코드 목표% 이유
  python3 paper.py stance 2026-11-28 "중립"        # 그 주 기조 (매매 없이도 남김)
  python3 paper.py report|md|chart [--week 2026-12-04]
  python3 paper.py bm                              # BM 구성 상위 종목 (오버·언더웨이트 기준)

규율(2026-12-08, 메모): 평단 대비 −10% = '틀린 매매' 표시 · 매도 사유 태그(틀렸다 / 더 좋은 게 나왔다) · 신고가 유지 여부.
  python3 paper.py set 2026-12-08 000660 10 "이유" --why 틀렸다    # 줄이는(파는) 기록에 사유 태그
  python3 paper.py tag T0003 "더 좋은 게 나왔다"                    # 지난 매도 기록에 태그만 붙이기 (장부 형식은 그대로, 필드만 더함)
  report·md 에 보유별 평단 대비·−10% 표시·52주 최고 대비·신고가 유지 중, 매도 사유 집계가 나온다. 문턱값은 short_calc.py.
"""
import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import config
import short_calc as sc

DIR = config.ROOT / 'private' / 'paper'
BOOK, PX, PDFDIR = DIR / 'book.json', DIR / 'px.json', DIR / 'pdf'
KST = timezone(timedelta(hours=9))
NAMES = {'K200': 'KOSPI200', 'KQ150': 'KOSDAQ150'}
BM_ETF = {'K200': ('069500', 'KODEX 200'), 'KQ150': ('229200', 'KODEX 코스닥150')}     # 중립용 ETF, 구성 비중(PDF) 출처
ETF_PDF = {code: fund for code, fund in BM_ETF.values()}


def now():
    return datetime.now(KST)


# ---------- 장부 ----------
def load_book(path=None):
    p = Path(path) if path else BOOK
    if not p.exists():
        sys.exit('장부가 없음 — python3 paper.py init --start YYYY-MM-DD')
    b = json.loads(p.read_text(encoding='utf-8'))
    if b.get('mode') != 'long_only':
        sys.exit('예전(롱숏) 장부임 — init --force 로 다시 만들 것')
    return b


def save_book(b, path=None):
    p = Path(path) if path else BOOK
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding='utf-8')


# ---------- 달력·이름 ----------
def hist():
    return sqlite3.connect(f'file:{config.HIST_DB}?mode=ro', uri=True)


def trading_days(start, end):
    with hist() as c:
        return [d for (d,) in c.execute("select date from hidx where code='KOSPI' and date>=? and date<=? order by date", (start, end))]


def name_of(code):
    if code in NAMES:
        return NAMES[code]
    if code in ETF_PDF:
        return ETF_PDF[code]
    with hist() as c:
        r = c.execute('select name from hname where code=?', (code,)).fetchone()
    return r[0] if r else code


# ---------- 가격 ----------
def naver_daily(symbol):
    t = requests.get(f'https://fchart.stock.naver.com/sise.nhn?symbol={symbol}&timeframe=day&count=400&requestType=0', timeout=20).text
    return {f'{x[:4]}-{x[4:6]}-{x[6:8]}': [float(o), float(cl)]
            for x, o, h, l, cl, v in re.findall(r'data="(\d{8})\|([\d.]+)\|([\d.]+)\|([\d.]+)\|([\d.]+)\|(\d+)"', t)}


class Prices:
    """{code: {date: [open, close]}}. 종목 history.db → 없으면 네이버 일봉. K200 네이버, KQ150 KRX Open API."""

    def __init__(self):
        self.c = json.loads(PX.read_text()) if PX.exists() else {}
        self.dirty, self.tried = False, set()

    def save(self):
        if self.dirty:
            PX.parent.mkdir(parents=True, exist_ok=True)
            PX.write_text(json.dumps(self.c, ensure_ascii=False), encoding='utf-8')

    def get(self, code, d):
        s = self.c.setdefault(code, {})
        if d not in s and (code, d) not in self.tried:
            self.tried.add((code, d))
            try:
                self.fill(code, d)
            except Exception as e:  # noqa: BLE001 — 출처 하나가 막혀도 다음 실행에서 다시 받는다
                print(f'경고: {code} {d} 가격 받기 실패 ({str(e)[:60]})', file=sys.stderr)
        return s.get(d)

    def fill(self, code, d):
        s = self.c[code]
        if code == 'K200':
            s.update(naver_daily('KPI200'))
        elif code == 'KQ150':
            j = requests.get('https://data-dbg.krx.co.kr/svc/apis/idx/kosdaq_dd_trd', headers={'AUTH_KEY': config.key('KRX_API_KEY')},
                             params={'basDd': d.replace('-', '')}, timeout=30).json()
            row = next((r for r in j.get('OutBlock_1', []) if r.get('IDX_NM') == '코스닥 150'), None)
            if row and row.get('CLSPRC_IDX') not in (None, '', '-'):
                s[d] = [float(row['OPNPRC_IDX']), float(row['CLSPRC_IDX'])]
        else:
            with hist() as c:
                rows = c.execute('select date, open, close from hp where code=? and date>=? order by date', (code, d)).fetchall()
            if rows:
                s.update({dd: [float(o), float(cl)] for dd, o, cl in rows if o and cl})
            else:
                s.update(naver_daily(code))
        self.dirty = True


# ---------- 지수 구성 비중 (KODEX ETF PDF, KBJ 수집분) ----------
def pdf_weights(fund, asof):
    """{코드: (이름, 비중)} — asof 이전 가장 가까운 PDF. 못 구하면 {}"""
    PDFDIR.mkdir(parents=True, exist_ok=True)
    hit = sorted(p for p in PDFDIR.glob(f'{fund}_*.json') if p.stem.split('_')[-1] <= asof)
    try:
        sys.path.insert(0, str(config.DASH))
        import build_rebal as br
        if br.kbj_ok():
            dates = [x for x in br.pdf_dates([fund]).get(fund, []) if x <= asof]
            if dates and (not hit or hit[-1].stem.split('_')[-1] < dates[-1]):
                w = {c: [v['n'], v['w']] for c, v in br.pdf(fund, dates[-1]).items()}
                out = PDFDIR / f'{fund}_{dates[-1]}.json'
                out.write_text(json.dumps(w, ensure_ascii=False), encoding='utf-8')
                hit.append(out)
    except Exception as e:  # noqa: BLE001
        print(f'경고: {fund} 구성 비중 못 받음 ({str(e)[:60]}) — 캐시 사용', file=sys.stderr)
    return {c: tuple(v) for c, v in json.loads(hit[-1].read_text()).items()} if hit else {}


def bm_weights(b, asof):
    """혼합 BM 의 종목별 비중(%)"""
    out = {}
    for k, mix in b['bm'].items():
        for c, (n, w) in pdf_weights(BM_ETF[k][1], asof).items():
            o = out.setdefault(c, [n, 0.0])
            o[1] += mix * w * 100
    return out


# ---------- 평가 ----------
def run(b, upto=None):
    """날마다 {date, nav, cash, pos:{code: 주수}, close:{code: 가격}, contrib:{code: 원}, bm_o, bm}"""
    end = upto or now().strftime('%Y-%m-%d')
    days = trading_days(b['start'], end)
    known = trading_days('2000-01-01', '2100-01-01')
    P = Prices()
    cash, qty, out, last_px, entry, avg = float(b['nav0']), {}, [], {}, {}, {}
    cost = b.get('cost_bps', 15) / 1e4

    def fill_day(dec):
        nxt = next((d for d in known if d > dec), None)
        return max(nxt, b['start']) if nxt else None

    orders = {}
    for t in b['trades']:
        fd = fill_day(t['decided'])
        if fd:
            orders.setdefault(fd, []).append(t)
    for d in days:
        px = {}
        for code in set(qty) | {t['code'] for t in orders.get(d, [])} | set(NAMES):
            p = P.get(code, d)
            if p:
                px[code] = p
                last_px[code] = p[1]
            elif code in qty:            # 거래정지 등: 직전 종가로 둔다
                px[code] = [last_px[code], last_px[code]]
                print(f'경고: {d} {code} 가격 없음 — 직전 종가로 평가', file=sys.stderr)
        contrib = {}
        prev = {c: out[-1]['close'][c] for c in qty if c in out[-1]['close']} if out else {}
        if orders.get(d):
            nav_open = cash + sum(q * px[c][0] for c, q in qty.items())
            for t in orders[d]:
                c = t['code']
                if c not in px:
                    print(f"경고: {d} {c} 시가 없음 — 체결 못 함", file=sys.stderr)
                    continue
                o = px[c][0]
                want = t['target'] / 100 * nav_open / o
                if want > qty.get(c, 0.0):          # 사는 쪽은 비용만큼 덜 사서 현금이 음수가 되지 않게
                    want = qty.get(c, 0.0) + (want - qty.get(c, 0.0)) / (1 + cost)
                delta = want - qty.get(c, 0.0)
                if qty.get(c, 0.0) <= 1e-9 and want > 1e-9:
                    entry[c] = o                    # 새로 담은 종목의 진입가 = 체결 시가
                    avg[c] = o
                elif want > qty.get(c, 0.0):        # 더 살 때만 평단이 바뀐다(팔 때는 그대로)
                    q0 = qty.get(c, 0.0)
                    avg[c] = (q0 * avg.get(c, o) + (want - q0) * o) / want
                contrib[c] = contrib.get(c, 0.0) + qty.get(c, 0.0) * (o - prev.get(c, o)) - abs(delta * o) * cost
                prev[c] = o
                cash -= delta * o + abs(delta * o) * cost
                qty[c] = want
            qty = {c: q for c, q in qty.items() if q > 1e-9}
            entry = {c: v for c, v in entry.items() if c in qty}
            avg = {c: v for c, v in avg.items() if c in qty}
        for c, q in qty.items():
            contrib[c] = contrib.get(c, 0.0) + q * (px[c][1] - prev.get(c, px[c][1]))
        nav = cash + sum(q * px[c][1] for c, q in qty.items())
        out.append({'date': d, 'nav': nav, 'cash': cash, 'pos': dict(qty), 'close': {c: px[c][1] for c in px},
                    'contrib': contrib, 'entry': dict(entry), 'avg': dict(avg), 'bm': {k: px[k][1] for k in NAMES if k in px},
                    'bm_o': {k: px[k][0] for k in NAMES if k in px}})
    P.save()
    return out


def mix_ret(b, a, z):
    """혼합 BM 수익률(%): 지수별 수익률을 비중대로 (기간 중 재조정 안 함)"""
    if not all(k in a and k in z for k in b['bm']):
        return None
    return sum(w * (z[k] / a[k] - 1) for k, w in b['bm'].items()) * 100


def summary(b, week=None, active=True):
    rows = run(b, week)
    if not rows:
        return None
    end = datetime.strptime(week or rows[-1]['date'], '%Y-%m-%d').date()
    mon = (end - timedelta(days=end.weekday())).isoformat()
    cur = [r for r in rows if mon <= r['date'] <= end.isoformat()]
    before = [r for r in rows if r['date'] < mon]
    if not cur:
        return None
    last, nav0 = cur[-1], float(b['nav0'])
    base = before[-1] if before else {'nav': nav0, 'bm': rows[0]['bm_o']}     # 첫 주는 시작일 시가가 기준
    first_bm = rows[0]['bm_o']
    nav = last['nav']
    wts = {c: q * last['close'][c] / nav * 100 for c, q in last['pos'].items()}
    wk = {}
    for r in cur:
        for c, v in r['contrib'].items():
            wk[c] = wk.get(c, 0.0) + v
    entry = last['entry']                       # 진입 이후 = 처음 담은 날 체결 시가 기준
    avg = last.get('avg', {})                   # 평단 = 산 수량 가중 체결 시가 (팔 때는 그대로)
    s = {'asof': last['date'], 'start': b['start'], 'nav': nav,
         'week': (nav / base['nav'] - 1) * 100, 'total': (nav / nav0 - 1) * 100,
         'idx_week': {k: (last['bm'][k] / base['bm'][k] - 1) * 100 for k in last['bm'] if k in base['bm']},
         'idx_total': {k: (last['bm'][k] / first_bm[k] - 1) * 100 for k in last['bm'] if k in first_bm},
         'bm_week': mix_ret(b, base['bm'], last['bm']), 'bm_total': mix_ret(b, first_bm, last['bm']),
         'invested': sum(wts.values()), 'cash': last['cash'] / nav * 100,
         'pos': sorted([{'code': c, 'name': name_of(c), 'w': wts[c], 'wk': wk.get(c, 0.0) / base['nav'] * 100,
                         'since': (last['close'][c] / entry[c] - 1) * 100 if c in entry else None,
                         'avg_ret': (last['close'][c] / avg[c] - 1) * 100 if c in avg else None}
                        for c in last['pos']], key=lambda x: -x['w'])}
    for p in s['pos']:                          # 규율: −10% 표시 · 신고가 유지
        p['wrong'] = sc.loss_flag(p['avg_ret'])
        p['nh'] = high_status(p['code'], last['date'])
    if active:
        bm = bm_weights(b, s['asof'])
        look = {}
        for c, w in wts.items():
            if c in ETF_PDF:                 # 지수 ETF 는 구성 종목으로 펼쳐 본다
                for cc, (n, ww) in pdf_weights(ETF_PDF[c], s['asof']).items():
                    look[cc] = look.get(cc, 0.0) + w * ww
            else:
                look[c] = look.get(c, 0.0) + w
        act = {c: look.get(c, 0.0) - bm.get(c, ['', 0.0])[1] for c in set(look) | set(bm)}
        nm = lambda c: bm[c][0] if c in bm else name_of(c)
        s['ow'] = [(nm(c), look.get(c, 0.0), bm.get(c, ['', 0.0])[1], v) for c, v in sorted(act.items(), key=lambda x: -x[1])[:5] if v > 0.05]
        s['uw'] = [(nm(c), look.get(c, 0.0), bm.get(c, ['', 0.0])[1], v) for c, v in sorted(act.items(), key=lambda x: x[1])[:5] if v < -0.05]
        s['active_share'] = (sum(abs(v) for v in act.values()) + s['cash']) / 2 if bm else None
    s['excess_week'] = s['week'] - s['bm_week'] if s['bm_week'] is not None else None
    s['excess_total'] = s['total'] - s['bm_total'] if s['bm_total'] is not None else None
    return s


def closes(code, upto):
    """신고가 판정용 종가(그날까지, 최근 약 300거래일). 종목은 history.db(등락률로 수정), 없으면(ETF 등) 네이버 일봉"""
    import pandas as pd
    try:
        with hist() as c:
            rows = c.execute('select date, close, chg from hp where code=? and date<=? order by date desc limit 300', (code, upto)).fetchall()[::-1]
    except sqlite3.Error:
        rows = []
    if rows:
        d = [x[0] for x in rows]
        cl = pd.Series([x[1] for x in rows], index=d, dtype=float)
        f = pd.Series([1 + (x[2] or 0) / 100 for x in rows], index=d)
        return cl.iloc[-1] / f.iloc[::-1].cumprod().shift(1).fillna(1).iloc[::-1]
    try:
        nd = naver_daily(code)
    except Exception:  # noqa: BLE001
        return None
    return pd.Series({k: v[1] for k, v in sorted(nd.items()) if k <= upto}, dtype=float)


def high_status(code, upto):
    if code in NAMES:
        return None
    s = closes(code, upto)
    return sc.new_high(s) if s is not None and len(s) > 1 else None


def sells(b):
    """목표 비중을 줄인 기록(= 매도). 사유 태그 why 는 있을 때만"""
    prev, out = {}, []
    for t in b['trades']:
        p = prev.get(t['code'], 0.0)
        if t['target'] < p:
            out.append({**t, 'from': p})
        prev[t['code']] = t['target']
    return out


def rules_lines(b, s):
    """report·md 공통: 규율 줄들"""
    L = []
    for p in s['pos']:
        nh = p.get('nh')
        hi = '' if not nh else (f"신고가 유지 중(52주 최고 {nh['ago']}거래일 전)" if nh['holding'] else f"52주 최고 대비 {nh['from_hi']:+.1f}% ({nh['ago']}거래일 전 최고)")
        L.append((p['name'], p['avg_ret'], p['wrong'], hi))
    S = sells(b)
    cnt = {t: sum(1 for x in S if x.get('why') == t) for t in sc.SELL_TAGS}
    none = [x['id'] for x in S if x.get('why') not in sc.SELL_TAGS and not str(x.get('note', '')).startswith('중립')]
    return L, S, cnt, none


def stance_at(b, d):
    xs = [x for x in b.get('stances', []) if x['date'] <= d]
    return xs[-1] if xs else None


def pct(x):
    return '-' if x is None else f'{x:+.2f}%'


def bm_label(b):
    return '혼합 BM (' + ' · '.join(f"{NAMES[k]} {w * 100:.0f}" for k, w in b['bm'].items()) + ')'


# ---------- 명령 ----------
def cmd_report(a):
    b = load_book(a.book)
    s = summary(b, a.week)
    if not s:
        st = (b.get('stances') or [None])[-1]
        print(f"아직 평가할 날이 없음 (시작 {b['start']}, 기록된 판단 {len(b['trades'])}건)" + (f" · 기조: {st['text']}" if st else ''))
        for t in b['trades']:
            print(f"  {t['id']} {t['decided']} {t['name']} {t['target']:.1f}% — {t['note']}")
        return
    st = stance_at(b, s['asof'])
    print(f"{s['asof']} 기준 · 시작 {s['start']} · NAV {s['nav']:,.0f}원" + (f"\n기조({st['date']}): {st['text']}" if st else ''))
    print(f"모의 펀드: 이번 주 {pct(s['week'])} · 시작 이후 {pct(s['total'])}")
    print(f"{bm_label(b)}: 이번 주 {pct(s['bm_week'])} · 시작 이후 {pct(s['bm_total'])} → 초과 {pct(s['excess_week'])} / {pct(s['excess_total'])}")
    for k in s['idx_week']:
        print(f"  {NAMES[k]}: 이번 주 {pct(s['idx_week'][k])} · 시작 이후 {pct(s['idx_total'][k])}")
    print(f"편입비 {s['invested']:.1f}% · 현금 {s['cash']:.1f}%" + (f" · 액티브 셰어 {s['active_share']:.0f}%" if s.get('active_share') is not None else ''))
    for p in s['pos']:
        print(f"  {p['name']}({p['code']}) {p['w']:.1f}% · 주간 기여 {pct(p['wk'])} · 진입 이후 {pct(p['since'])}")
    for lab, xs in (('오버웨이트', s.get('ow', [])), ('언더웨이트', s.get('uw', []))):
        if xs:
            print(lab + ': ' + ' · '.join(f'{n} {h:.1f}% vs BM {w:.1f}% ({v:+.1f}%p)' for n, h, w, v in xs))
    L, S, cnt, untagged = rules_lines(b, s)
    print(f'규율 (평단 대비 {sc.LOSS_LIMIT:.0f}% = 틀린 매매 · 신고가 = 52주 최고가 최근 {sc.NH_RECENT}거래일 안):')
    for n, ar, wrong, hi in L:
        print(f"  {n}: 평단 대비 {pct(ar)}{' ← 틀린 매매(−10%)' if wrong else ''}{' · ' + hi if hi else ''}")
    print(f"  매도 {len(S)}건 — " + ' · '.join(f'{t} {v}' for t, v in cnt.items()) + (f" · 사유 없음 {len(untagged)} ({', '.join(untagged)})" if untagged else ''))


def cmd_md(a):
    b = load_book(a.book)
    s = summary(b, a.week)
    if not s:
        print(f"모의 펀드: 시작 전 (시작 {b['start']}).")
        return
    st = stance_at(b, s['asof'])
    if st:
        print(f"기조({st['date'][5:].replace('-', '/')}): {st['text']}\n")
    print(f"| | 이번 주 | 시작 이후 ({s['start'][5:].replace('-', '/')}~) |\n|---|---|---|")
    print(f"| 모의 펀드 | **{pct(s['week'])}** | **{pct(s['total'])}** |")
    print(f"| {bm_label(b)} | {pct(s['bm_week'])} | {pct(s['bm_total'])} |")
    print(f"| 초과수익 | **{pct(s['excess_week'])}** | **{pct(s['excess_total'])}** |")
    for k in s['idx_week']:
        print(f"| {NAMES[k]} | {pct(s['idx_week'][k])} | {pct(s['idx_total'][k])} |")
    print(f"\n편입비 {s['invested']:.0f}% · 현금 {s['cash']:.0f}%" + (f" · 액티브 셰어 {s['active_share']:.0f}%" if s.get('active_share') is not None else ''))
    if s['pos']:
        print('\n| 보유 | 비중 | 주간 기여 | 진입 이후 |\n|---|---|---|---|')
        for p in s['pos'][:10]:
            print(f"| {p['name']} | {p['w']:.1f}% | {pct(p['wk'])} | {pct(p['since'])} |")
    for lab, xs in (('오버웨이트', s.get('ow', [])), ('언더웨이트', s.get('uw', []))):
        if xs:
            print(f'\n| {lab} | 보유 | BM | 차이 |\n|---|---|---|---|')
            for n, h, w, v in xs:
                print(f'| {n} | {h:.1f}% | {w:.1f}% | {v:+.1f}%p |')
    L, S, cnt, untagged = rules_lines(b, s)
    if L:
        print(f'\n| 규율 | 평단 대비 | {sc.LOSS_LIMIT:.0f}% | 신고가 |\n|---|---|---|---|')
        for n, ar, wrong, hi in L:
            print(f"| {n} | {pct(ar)} | {'**틀린 매매**' if wrong else '-'} | {hi or '-'} |")
    if S:
        print(f"\n매도 {len(S)}건: " + ' · '.join(f'{t} {v}' for t, v in cnt.items()) + (f' · 사유 없음 {len(untagged)}' if untagged else ''))


def cmd_chart(a):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    b = load_book(a.book)
    rows = run(b, a.week)
    if len(rows) < 2:
        print('그릴 날이 부족함')
        return
    for f in font_manager.findSystemFonts():
        if 'Pretendard-Regular' in f:
            font_manager.fontManager.addfont(f)
            plt.rcParams['font.family'] = 'Pretendard'
    nav0, b0 = float(b['nav0']), rows[0]['bm_o']
    x = [r['date'][5:].replace('-', '/') for r in rows]
    fig, ax = plt.subplots(figsize=(9, 4.2), dpi=150)
    ax.plot(x, [(r['nav'] / nav0 - 1) * 100 for r in rows], color='#d62728', lw=2.2, label='모의 펀드')
    ax.plot(x, [mix_ret(b, b0, r['bm']) for r in rows], color='#222222', lw=1.4, ls='--', label=bm_label(b))
    for k, col in (('K200', '#888888'), ('KQ150', '#1f77b4')):
        if k in b0:
            ax.plot(x, [(r['bm'][k] / b0[k] - 1) * 100 if k in r['bm'] else None for r in rows], color=col, lw=1.0, label=NAMES[k])
    ax.axhline(0, color='#999', lw=0.6)
    ax.set_ylabel('시작 이후 %')
    ax.grid(axis='y', color='#eee')
    for sp in ('top', 'right'):
        ax.spines[sp].set_visible(False)
    ax.set_xticks(x[::max(1, len(x) // 8)])
    ax.legend(frameon=False, loc='upper left', fontsize=8)
    ax.set_title(f"모의 롱온리 펀드 vs BM ({rows[-1]['date']})", loc='left', fontsize=11)
    out = DIR / f"nav_{rows[-1]['date']}.png"
    fig.tight_layout()
    fig.savefig(out, metadata={'Software': None})
    print(out)


def cmd_bm(a):
    b = load_book(a.book)
    d = a.week or now().strftime('%Y-%m-%d')
    w = bm_weights(b, d)
    print(f'{bm_label(b)} 구성 상위 15 ({d} 이전 최신 PDF)')
    for c, (n, v) in sorted(w.items(), key=lambda x: -x[1][1])[:15]:
        print(f'  {n}({c}) {v:.2f}%')


def default_mix():
    """구성 종목 시총 합 비중 (history.db 최근 종가, 실패하면 94:6)"""
    try:
        d = trading_days('2000-01-01', now().strftime('%Y-%m-%d'))[-1]
        caps = {}
        with hist() as c:
            for k, (_, fund) in BM_ETF.items():
                codes = list(pdf_weights(fund, d))
                caps[k] = c.execute(f"select sum(mcap) from hp where date=? and code in ({','.join('?' * len(codes))})", [d, *codes]).fetchone()[0]
        tot = sum(caps.values())
        return {k: round(v / tot, 2) for k, v in caps.items()}
    except Exception:  # noqa: BLE001
        return {'K200': 0.94, 'KQ150': 0.06}


def cmd_init(a):
    p = Path(a.book) if a.book else BOOK
    if p.exists() and not a.force:
        sys.exit(f'{p} 가 이미 있음 (--force 로 덮어쓰기)')
    mix = {k: float(v) for k, v in (x.split('=') for x in a.bm.split(','))} if a.bm else default_mix()
    if abs(sum(mix.values()) - 1) > 1e-6 or set(mix) - set(NAMES):
        sys.exit('--bm 은 K200=0.9,KQ150=0.1 처럼 합이 1')
    save_book({'name': '모의 롱온리 펀드', 'mode': 'long_only', 'start': a.start, 'nav0': a.nav, 'cost_bps': a.cost_bps, 'bm': mix,
               'note': '목표 비중(%) 0~100, 숏 없음. 판단일 다음 거래일 시가 체결. 시작·마지막 장 이전으로 기록하지 않음.',
               'trades': [], 'stances': []}, a.book)
    print(f'{p} 만듦: 시작 {a.start}, NAV {a.nav:,}원, 비용 편도 {a.cost_bps}bp, BM ' +
          ' · '.join(f'{NAMES[k]} {v * 100:.0f}%' for k, v in mix.items()))


def targets(b):
    t = {}
    for x in b['trades']:
        t[x['code']] = x['target']
    return {c: v for c, v in t.items() if v > 0}


def add_trade(b, decided, code, target, note, check_date=True, why=None):
    if target < 0:
        sys.exit('롱온리 장부라 음수(숏)는 받지 않음 — 안 사려면 0 (청산)')
    if not (len(code) == 6 and code.isalnum()):
        sys.exit('코드는 6자리')
    today = now().strftime('%Y-%m-%d')
    if decided > today:
        sys.exit('판단일이 미래임')
    known = trading_days('2000-01-01', today)
    if check_date and known and decided < known[-1]:
        sys.exit(f'판단일은 마지막 장({known[-1]}) 이후여야 함 — 지난 시가로 체결하면 사후 편향이 생김')
    t = targets(b)
    cur = t.get(code, 0.0)
    tag = sc.norm_tag(why) if why else None
    if why and not tag:
        sys.exit(f"매도 사유는 둘 중 하나: {' / '.join(sc.SELL_TAGS)}")
    if tag and target >= cur:
        sys.exit('사유 태그는 줄이는(파는) 기록에만 붙인다')
    t[code] = target
    if sum(t.values()) > 100 + 1e-6:
        sys.exit(f'목표 비중 합계 {sum(t.values()):.1f}% — 100% 를 넘을 수 없음 (먼저 다른 종목을 줄일 것)')
    n = len(b['trades']) + 1
    rec = {'id': f'T{n:04d}', 'decided': decided, 'code': code, 'name': name_of(code), 'target': target,
           'note': note or '', 'logged': now().isoformat(timespec='seconds')}
    if tag:
        rec['why'] = tag                          # 매도 사유 태그 (필드만 더함)
    b['trades'].append(rec)
    print(f"T{n:04d}: {decided} 판단 · {name_of(code)} {target:.1f}%{' (청산)' if target == 0 else ''} → 다음 거래일 시가 체결" + (f' · 사유: {tag}' if tag else ''))
    if target < cur and not tag and not (note or '').startswith('중립'):
        print(f"  알림: 줄이는 기록인데 사유 태그가 없다 — paper.py tag T{n:04d} \"{sc.SELL_TAGS[0]}\" 또는 \"{sc.SELL_TAGS[1]}\"")


def cmd_set(a):
    b = load_book(a.book)
    add_trade(b, a.decided, a.code, a.target, a.note, why=a.why)
    save_book(b, a.book)


def cmd_tag(a):
    """지난 매도 기록에 사유 태그만 붙인다 (체결·비중은 그대로)"""
    b = load_book(a.book)
    tag = sc.norm_tag(a.why)
    if not tag:
        sys.exit(f"매도 사유는 둘 중 하나: {' / '.join(sc.SELL_TAGS)}")
    ids = {x['id'] for x in sells(b)}
    t = next((x for x in b['trades'] if x['id'] == a.id), None)
    if not t:
        sys.exit(f'{a.id} 기록이 없음')
    if a.id not in ids:
        sys.exit(f'{a.id} 는 줄이는(파는) 기록이 아님')
    t['why'] = tag
    save_book(b, a.book)
    print(f"{a.id} {t['name']} {t['target']:.1f}% · 사유: {tag}")


def cmd_neutral(a):
    b = load_book(a.book)
    for c in targets(b):                          # 지수 ETF 가 아닌 보유는 정리
        if c not in ETF_PDF:
            add_trade(b, a.decided, c, 0, '중립: BM 비중으로')
    for k, w in b['bm'].items():
        add_trade(b, a.decided, BM_ETF[k][0], round(w * (100 - a.cash), 2), '중립: BM 비중으로')
    save_book(b, a.book)


def cmd_stance(a):
    b = load_book(a.book)
    b['stances'].append({'date': a.date, 'text': a.text, 'logged': now().isoformat(timespec='seconds')})
    save_book(b, a.book)
    print(f'{a.date} 기조: {a.text}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book', help='다른 장부 파일(시험용)')
    sp = ap.add_subparsers(dest='cmd', required=True)
    p = sp.add_parser('init')
    p.add_argument('--start', required=True), p.add_argument('--nav', type=int, default=100_000_000)
    p.add_argument('--cost-bps', type=float, default=15), p.add_argument('--bm'), p.add_argument('--force', action='store_true')
    p = sp.add_parser('set')
    p.add_argument('decided'), p.add_argument('code'), p.add_argument('target', type=float), p.add_argument('note', nargs='?')
    p.add_argument('--why', help='매도 사유: 틀렸다 / 더 좋은 게 나왔다')
    p = sp.add_parser('tag')
    p.add_argument('id'), p.add_argument('why')
    p = sp.add_parser('neutral')
    p.add_argument('decided'), p.add_argument('--cash', type=float, default=0, help='현금으로 남길 %%')
    p = sp.add_parser('stance')
    p.add_argument('date'), p.add_argument('text')
    for c in ('report', 'md', 'chart', 'bm'):
        p = sp.add_parser(c)
        p.add_argument('--week')
    a = ap.parse_args()
    {'init': cmd_init, 'set': cmd_set, 'tag': cmd_tag, 'neutral': cmd_neutral, 'stance': cmd_stance, 'report': cmd_report,
     'md': cmd_md, 'chart': cmd_chart, 'bm': cmd_bm}[a.cmd](a)


if __name__ == '__main__':
    main()
