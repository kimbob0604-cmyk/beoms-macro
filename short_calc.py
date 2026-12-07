"""숏커버 진행률 · 펀딩숏 페어 · 모의 포트 규율 — 계산만 하는 함수 (네트워크·DB 없음). build_short.py·paper.py 가 부른다.

숏커버 진행률: 잔고(대차잔고 주수 · FINRA 공매도 잔고 · 종목은 공매도 거래 비중 대용)가 최근 고점에서 얼마나 줄었나와
같은 기간 주가가 저점에서 얼마나 올랐나를 나란히 둔다. 메모: 과대낙폭 반등이면 숏커버가 끝나는 때가 고점,
이익 추정(리비전)이 오르면 숏커버가 끝나도 계속 오른다 → 진행률 옆에 리비전을 붙여 문장으로 가른다(점수 합산 없음).
모든 계산은 그날까지의 값만 쓴다(미래 값 미사용).
"""
import math

import numpy as np
import pandas as pd

# ── 문턱값 ──
PEAK_DAYS = 365        # 최근 고점을 찾는 창(달력일) — 매일 자료·격주 자료(FINRA) 모두 같은 기준
BASE_DAYS = 365        # 고점 앞에서 '쌓이기 시작한 바닥'을 찾는 창(달력일)
DONE = 70              # 진행률(쌓인 몫 중 갚은 %) 이 이 이상이면 '숏커버 대부분 끝남'
EARLY = 30             # 이 아래면 '아직 초입'
REV_UP = 1.0           # 내년 영업이익 추정 1개월 변화(%)가 이 이상이면 '추정 상향'
REV_DN = -1.0          # 이 이하면 '추정 하향'
Z_WIN = 60             # 펀딩숏 페어 z-점수 창(거래일)
Z_EXT = 2.0            # |z| 가 이 이상이면 평소 범위 밖
LOSS_LIMIT = -10.0     # 모의 포트: 평단 대비 이 % 이하면 '틀린 매매'
NH_LOOK = 250          # 신고가 기준 창(거래일, 52주)
NH_RECENT = 20         # 52주 최고 종가가 최근 이 거래일 안에 나왔으면 '신고가 유지 중'
SELL_TAGS = ('틀렸다', '더 좋은 게 나왔다')
TAG_ALIAS = {'틀렸다': '틀렸다', '틀림': '틀렸다', 'wrong': '틀렸다',
             '더 좋은 게 나왔다': '더 좋은 게 나왔다', '더좋은게나왔다': '더 좋은 게 나왔다', '더좋은': '더 좋은 게 나왔다', 'better': '더 좋은 게 나왔다'}


def _r(v, d=2):
    return None if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))) else round(float(v), d)


def _batchim(word):
    """마지막 글자에 받침이 있나 (조사 고르기). 영문 약어는 읽는 소리로: KOSDAQ(닥)·L·M·N·R 은 받침"""
    w = str(word).rstrip(' )')
    if '(' in str(word) and str(word).rstrip().endswith(')'):
        w = str(word)[:str(word).rfind('(')].rstrip()          # 괄호 앞 말에 붙인다: 비중(20일) → 비중
    if not w:
        return False
    ch = w[-1]
    if '가' <= ch <= '힣':
        return (ord(ch) - 0xAC00) % 28 != 0
    if w.upper().endswith('DAQ'):
        return True
    if ch.isdigit():
        return ch in '013678'                                   # 영·일·삼·육·칠·팔
    return ch.upper() in 'LMNR'


def josa(word, pair):
    """josa('KOSPI', '은는') → 'KOSPI는', josa('비중', '이가') → '비중이'"""
    return f'{word}{pair[0] if _batchim(word) else pair[1]}'


def _days(a, b):
    return (pd.Timestamp(b) - pd.Timestamp(a)).days


# ── 숏커버 진행률 ──
def cover_progress(bal, px=None, peak_days=PEAK_DAYS, base_days=BASE_DAYS):
    """bal: 잔고 계열(index = 'YYYY-MM-DD'), px: 가격 계열(같은 형식, 없어도 됨).
    고점 = 마지막 날 기준 peak_days 안의 최대 잔고. 바닥 = 고점 앞 base_days 안의 최소 잔고.
    진행률 = (고점 − 지금) ÷ (고점 − 바닥) × 100 — 고점까지 쌓인 몫 중 몇 %를 갚았나.
    주가: 고점일 이후(고점일 포함) 최저 종가 → 지금까지 반등률, 고점일 종가 대비 변화."""
    bal = pd.Series(bal).dropna().sort_index()
    if len(bal) < 5:
        return None
    end = bal.index[-1]
    win = bal[[_days(d, end) <= peak_days for d in bal.index]]
    pk_d = win.idxmax()
    pk, now = float(win.max()), float(bal.iloc[-1])
    before = bal[[(0 < _days(d, pk_d) <= base_days) for d in bal.index]]
    bs_d, bs = (before.idxmin(), float(before.min())) if len(before) else (None, None)
    o = {'start': bal.index[0], 'date': end, 'n': len(bal), 'now': _r(now, 4), 'peak': _r(pk, 4), 'peak_date': pk_d, 'base': _r(bs, 4), 'base_date': bs_d,
         'from_peak': _r((now / pk - 1) * 100, 1) if pk else None,
         'progress': _r((pk - now) / (pk - bs) * 100, 0) if bs is not None and pk > bs else None,
         'days_since_peak': _days(pk_d, end)}
    if px is not None:
        px = pd.Series(px).dropna().sort_index()
        after = px[px.index >= pk_d]
        if len(after):
            lo_d = after.idxmin()
            o.update({'px_date': px.index[-1], 'px_now': _r(px.iloc[-1], 2), 'px_low': _r(after.min(), 2), 'px_low_date': lo_d,
                      'rebound': _r((px.iloc[-1] / after.min() - 1) * 100, 1), 'px_since_peak': _r((px.iloc[-1] / after.iloc[0] - 1) * 100, 1)})
    return o


def cover_sentence(o, what='잔고', px_name='주가', flow=False):
    """숫자 문장: '잔고가 고점(날짜) 대비 x% 줄고 주가는 저점(날짜) 대비 y% 올랐다'. flow=True 는 잔고가 아닌 거래 비중 대용"""
    if not o:
        return '자료 없음'
    if o['days_since_peak'] == 0 or o['from_peak'] is None or o['from_peak'] >= -0.05:
        s = f"{josa(what, '이가')} 지금 최근 1년 최고다 — " + ('새 공매도가 늘고 있다' if flow else '숏이 쌓이는 중이라 숏커버는 아직 시작 전')
    else:
        s = f"{josa(what, '이가')} 고점({o['peak_date']}) 대비 {abs(o['from_peak']):.1f}% {'낮아졌다' if flow else '줄었다'}"
        if o.get('progress') is not None:
            s += f" (바닥 {o['base_date']} 이후 오른 몫의 {o['progress']:.0f}% 되돌림)" if flow else f" (바닥 {o['base_date']} 이후 쌓인 몫의 {o['progress']:.0f}% 상환)"
    if o.get('rebound') is not None and o['days_since_peak'] > 0:
        s += f". {josa(px_name, '은는')} 그 뒤 저점({o['px_low_date']}) 대비 {o['rebound']:+.1f}%, 고점일 대비 {o['px_since_peak']:+.1f}%"
    return s


def cover_read(o, rev=None, flow=False):
    """진행률 × 리비전 → 메모 기준 판단 한 줄 (규칙 문장, 점수 아님). rev = 내년 영업이익 추정 1개월 변화 %(없으면 None)"""
    if not o or o.get('progress') is None:
        return '진행률을 셀 수 없다(고점 앞 바닥이 없음).'
    p = o['progress']
    if flow:      # 거래 비중 대용: 갚은 양이 아니라 새 공매도의 강도
        stage = '새 공매도 대부분 빠짐' if p >= DONE else '새 공매도 아직 많음' if p < EARLY else '새 공매도 줄어드는 중'
    else:
        stage = '숏커버 대부분 끝남' if p >= DONE else '아직 초입' if p < EARLY else '숏커버 진행 중'
    if o['days_since_peak'] == 0:
        stage = '새 공매도가 늘고 있음' if flow else '잔고가 아직 늘고 있음'
    if rev is None:
        tail = '리비전 자료 없음 — 펀더로 가를 수 없다'
    elif rev >= REV_UP:
        tail = f'이익 추정 상향({rev:+.1f}%) — 숏커버가 끝나도 펀더가 받칠 수 있는 쪽'
    elif rev <= REV_DN:
        tail = f'이익 추정 하향({rev:+.1f}%) — 과대낙폭 반등이면 숏커버가 끝나는 때가 고점인 쪽'
    else:
        tail = f'이익 추정 보합({rev:+.1f}%) — 펀더 신호 약함'
    return f'{stage} (진행률 {p:.0f}%, 기준 {EARLY}·{DONE}%) · {tail}'


def short_ratio(vol, sqty, n=20):
    """공매도 거래 비중(%) n일 합 기준: Σ공매도 수량 ÷ Σ거래량 × 100 (잔고 아님 — 대용)"""
    v, q = pd.Series(vol).rolling(n).sum(), pd.Series(sqty).rolling(n).sum()
    return (q / v * 100).where(v > 0).dropna()


# ── 리비전 (범스보드 growth 파일) ──
def rev_of(stock, item='op'):
    """종목 하나의 내년 추정 1개월 변화(%) — k.y0.<item>.m1"""
    try:
        m1 = stock['k']['y0'][item]['m1']
    except (KeyError, TypeError):
        return None
    return None if m1 is None else m1 * 100


def rev_agg(stocks, codes=None, market=None, item='op'):
    """여러 종목 합산 리비전: Σ 내년 추정(지금) ÷ Σ 내년 추정(1개월 전) − 1. 1개월 전 = n ÷ (1 + m1).
    추정이 양수인 종목만(적자 → 흑자 전환은 비율이 의미 없다). 점수 평균이 아니라 이익 합의 변화."""
    now = prev = 0.0
    used = []
    for s in stocks:
        if codes is not None and s.get('c') not in codes:
            continue
        if market and s.get('mk') != market:
            continue
        try:
            k = s['k']['y0'][item]
            n, m1 = k['n'], k['m1']
        except (KeyError, TypeError):
            continue
        if n is None or m1 is None or n <= 0 or 1 + m1 <= 0:
            continue
        now += n
        prev += n / (1 + m1)
        used.append(s['c'])
    if not used or prev <= 0:
        return None
    return {'m1': _r((now / prev - 1) * 100, 2), 'n': len(used), 'sum': _r(now, 0), 'sum_prev': _r(prev, 0), 'codes': used}


# ── 바스켓·페어 ──
def basket(prices, codes):
    """같은 비중(매일 재조정) 바스켓 지수, 시작 100. prices = {code: 수정종가 Series}. 그날 값이 있는 종목만 평균."""
    xs = [pd.Series(prices[c]).dropna().sort_index() for c in codes if c in prices and len(pd.Series(prices[c]).dropna())]
    if not xs:
        return None
    rets = pd.concat([x.pct_change() for x in xs], axis=1).sort_index()
    m = rets.mean(axis=1, skipna=True)
    m.iloc[0] = 0.0
    m = m.fillna(0.0)
    return 100 * (1 + m).cumprod()


def pair_stats(a, b, win=Z_WIN):
    """가격비 A÷B 와 win 일 z-점수(ln(A÷B) 의 win 일 평균·표준편차). 같은 날짜만 맞춘다."""
    x = pd.concat([pd.Series(a), pd.Series(b)], axis=1).sort_index().dropna()
    x = x[(x.iloc[:, 0] > 0) & (x.iloc[:, 1] > 0)]
    if len(x) < win + 5:
        return None
    ratio = x.iloc[:, 0] / x.iloc[:, 1]
    lr = np.log(ratio)
    z = ((lr - lr.rolling(win).mean()) / lr.rolling(win).std()).dropna()
    ch = lambda n: _r((ratio.iloc[-1] / ratio.iloc[-1 - n] - 1) * 100, 1) if len(ratio) > n else None
    return {'date': ratio.index[-1], 'n': len(ratio), 'start': ratio.index[0], 'ratio': _r(ratio.iloc[-1], 4), 'z': _r(z.iloc[-1], 2), 'z20': _r(z.iloc[-21], 2) if len(z) > 21 else None,
            'c20': ch(20), 'c60': ch(60), 'ratio_s': ratio, 'z_s': z}


def pair_read(p, a_name, b_name):
    if not p or p['z'] is None:
        return '자료 없음'
    z = p['z']
    side = f"{josa(a_name, '이가')} {b_name}보다 {'강했다' if z > 0 else '약했다'}(비율이 {Z_WIN}일 평균 {'위' if z > 0 else '아래'})"
    ext = f' — |z| {Z_EXT:g} 밖, 평소 범위를 벗어남' if abs(z) >= Z_EXT else ''
    return f'z {z:+.2f}: {side}{ext}. 비율 20일 {p["c20"]:+.1f}%'


# ── 모의 포트 규율 ──
def loss_flag(ret_pct, limit=LOSS_LIMIT):
    """평단 대비 수익률(%) ≤ limit → True ('틀린 매매')"""
    return ret_pct is not None and ret_pct <= limit


def new_high(closes, look=NH_LOOK, recent=NH_RECENT):
    """closes: 날짜순 종가(그날까지). 52주 최고 종가·그 날·최고 대비 %·'신고가 유지 중'(최고가 최근 recent 거래일 안).
    자료가 look 보다 짧으면 있는 만큼으로 보고 n 을 같이 낸다."""
    s = pd.Series(closes).dropna()
    if len(s) < 2:
        return None
    w = s.iloc[-look:]
    i = int(np.argmax(w.values))
    hi = float(w.iloc[i])
    ago = len(w) - 1 - i
    return {'hi': _r(hi, 2), 'hi_date': w.index[i] if not isinstance(w.index, pd.RangeIndex) else None, 'from_hi': _r((s.iloc[-1] / hi - 1) * 100, 1),
            'ago': ago, 'holding': ago < recent, 'n': len(w)}


def norm_tag(t):
    """매도 사유 태그를 두 가지 중 하나로. 모르는 값이면 None"""
    if t is None:
        return None
    k = str(t).strip()
    return TAG_ALIAS.get(k) or TAG_ALIAS.get(k.replace(' ', ''))
