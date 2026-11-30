"""텔레그램 알림용 차트 캡처. 빌드된 화면(public/, 잠그기 전)을 이 컴퓨터 안에서 잠깐 띄워 칸(section)별로 찍는다.

  python3 snap.py            # _snap/NN.png 로 찍고 (파일, 한 줄 설명) 목록을 찍는다

- 클라우드(Actions)는 러너에 깔린 Google Chrome 을 쓰고(브라우저 내려받기 없음), 없으면 playwright 의 chromium 을 받는다.
- 다크 모드, 칸 안의 그래프(.ch)만 찍는다. 한 줄 설명은 그 칸의 '지금 읽으면 — …' 문장 첫 문장을 쓴다(없으면 칸 제목).
- 2026-11-24 사용자 요청: 정기 알림(08·16·20시)은 주요 차트 캡처 + 한 줄 설명으로.
- 위클리(2026-11-30 사용자: 주 단위로 끊어야 매주 변화량을 쌓아 본다): shoot(..., weekly=True, until='YYYY-MM-DD') 는
  캡처 아래에 주간 변화(금→금) 막대 띠를 붙이고 설명도 주간 변화로 쓴다. 찍은 계열은 _snap/series.json 에 남긴다.
  이미 찍은 그림에 띠만 붙이려면 add_strips({png: shot}, until).
"""
import functools
import http.server
import json
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import config

OUT = config.ROOT / '_snap'
ZOOM = 180            # 최근 며칠만 보이게 찍을지 (2026-11-24 사용자: 당겨서 최근 변화를 보이게)
# (화면, 칸 id, 짧은 이름, 변화 표시 방식, 단위, 몇 번째 계열) — pct: 변화율(%), diff: 차이(단위)
SHOTS = [
    ('timing', 'c-count', '바닥 신호 개수', 'diff', '개', 0),
    ('timing', 'c-adr', 'ADR (20일)', 'pct', '', 0),
    ('timing', 'c-vix', 'VIX', 'pct', '', 1),
    ('timing', 'c-vkospi', 'VKOSPI', 'pct', '', 0),
    ('timing', 'fg-kr', '한국판 공탐지수', 'diff', 'pt', 0),
    ('ib', 'rai', '위험선호 지수', 'diff', '', 0),
    ('flow', 'cta', 'CTA S&P500 포지션', 'diff', '%p', 0),
    ('flow', 'credit', '한국 신용잔고', 'pct', '', 0),
    ('credit', 'stress', 'AI 크레딧 스트레스', 'diff', 'pt', 0),
    ('credit', 'gpu', 'H100 임대가격', 'pct', '', 0),
    ('weight', 'credit', '하이일드 스프레드', 'pct', '', 0),
    ('trend', 'state', '시장 상태 (IBD식)', 'diff', '', 0),
    ('trend', 'tt-kr', '트렌드 템플릿 통과 — 한국', 'diff', '%p', 0),
    ('trend', 'tt-us', '트렌드 템플릿 통과 — S&P500', 'diff', '%p', 0),
]


def _browser(p):
    for kw in ({'channel': 'chrome'}, {}):
        try:
            return p.chromium.launch(**kw)
        except Exception:
            continue
    subprocess.run([sys.executable, '-m', 'playwright', 'install', 'chromium'], check=False, capture_output=True)
    return p.chromium.launch()


def _ensure_playwright():
    try:
        import playwright  # noqa: F401
    except ImportError:
        subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'playwright'], check=False)


def caption(text: str, name: str) -> str:
    t = re.sub(r'\s+', ' ', text or '').strip()
    t = re.sub(r'^지금 읽으면\s*[—-]\s*', '', t)
    first = re.split(r'(?<=\.)\s', t, maxsplit=1)[0] if t else ''
    if len(first) > 110:
        first = first[:108].rstrip() + '…'
    return f'{name} — {first}' if first else name


LEVEL_UNIT = {'트렌드 템플릿 통과 — 한국': '%', '트렌드 템플릿 통과 — S&P500': '%', 'CTA S&P500 포지션': '%', '하이일드 스프레드': '%p', '한국 신용잔고': '조원', 'ADR (20일)': '%'}


def _at(d, v, days):
    """마지막 날에서 days 일 전(그날 또는 그 전 가장 가까운 값)"""
    from datetime import date, timedelta
    last = date.fromisoformat(d[-1][:10])
    cut = (last - timedelta(days=days)).isoformat()
    for x, y in zip(reversed(d), reversed(v)):
        if x[:10] <= cut and y is not None:
            return y
    return None


def stats(name, mode, unit, d, v):
    """'VKOSPI 55.83 — 일간 −15.0% (MoM +5.0% / QoQ +25.0% / YoY +27.0%)'"""
    pairs = [(x, y) for x, y in zip(d, v) if y is not None]
    if len(pairs) < 2:
        return ''
    d, v = [x for x, _ in pairs], [y for _, y in pairs]
    last, prev = v[-1], v[-2]
    def ch(old):
        if old is None:
            return '–'
        if mode == 'pct':
            return '–' if not old else f'{(last / old - 1) * 100:+.1f}%'.replace('-', '−')
        dec = 1 if name.startswith('트렌드') else 0 if unit in ('개', '%p') and float(last).is_integer() else (2 if abs(last) < 10 else 1)
        return f'{last - old:+.{dec}f}{unit}'.replace('-', '−')
    lv = f'{last:,.0f}' if abs(last) >= 1000 else f'{last:.2f}'.rstrip('0').rstrip('.') if unit != '개' else f'{last:.0f}'
    if name.startswith('트렌드'):
        lv = f'{last:.1f}'
    lv += LEVEL_UNIT.get(name, '')
    if name.endswith('임대가격'):        # 주간 계열(GetDeploying): 직전 값 = 전주
        return f"{name} ${last:.2f} — 전주 대비 {ch(prev)} (MoM {ch(_at(d, v, 30))} / QoQ {ch(_at(d, v, 91))} / YoY {ch(_at(d, v, 365))})"
    return f"{name} {lv.replace('-', '−')} — 일간 {ch(prev)} (MoM {ch(_at(d, v, 30))} / QoQ {ch(_at(d, v, 91))} / YoY {ch(_at(d, v, 365))})"


# ---------- 위클리: 주간 변화(금→금) ----------
STRIP_BG = '#191c22'          # 다크 화면 칸 바탕과 같은 색
WMODE = {'ADR (20일)': ('diff', 'p', 1), '하이일드 스프레드': ('diff', 'bp', 100)}   # 주간 변화는 차이로 보는 게 읽기 쉬운 것


def week_changes(name, mode, unit, d, v, until=None):
    """(주간 변화 Series, 단위, 원 계열). pct = %, diff = 단위 차이"""
    import pandas as pd
    mode, unit, k = WMODE.get(name, (mode, '%' if mode == 'pct' else unit, 1))
    s = pd.Series([x for x in v], index=pd.to_datetime([x[:10] for x in d]), dtype=float).dropna()
    s = s[~s.index.duplicated(keep='last')].sort_index()
    if until:
        s = s[s.index <= pd.Timestamp(until)]
    w = s.resample('W-FRI').last().dropna()
    ch = w.pct_change() * 100 if mode == 'pct' else w.diff() * k
    return ch.dropna(), unit, s


def _fmt(x, unit):
    dec = 0 if unit in ('개', 'bp') else 1
    return f'{x:+.{dec}f}{unit}'.replace('-', '−')


def week_caption(name, mode, unit, d, v, until=None):
    """'VKOSPI 59.7 — 주간 +12.2% (지난주 −3.1%) · 최근 4주 중 2주 상승'"""
    ch, u, s = week_changes(name, mode, unit, d, v, until)
    if len(ch) < 2:
        return name
    last = float(s.iloc[-1])
    lv = f'{last:,.0f}' if abs(last) >= 1000 else (f'{last:.1f}' if name.startswith('트렌드') else f'{last:.2f}'.rstrip('0').rstrip('.'))
    lv += LEVEL_UNIT.get(name, '')
    up = int((ch.iloc[-4:] > 0).sum())
    asof = '' if s.index[-1] == ch.index[-1] else f' ({s.index[-1].month}/{s.index[-1].day}까지)'
    return f"{name} {lv.replace('-', '−')} — 주간 {_fmt(ch.iloc[-1], u)}{asof} (지난주 {_fmt(ch.iloc[-2], u)}) · 최근 4주 중 {up}주 상승"


def strip(png, name, mode, unit, d, v, until=None, n=26):
    """캡처(png) 아래에 같은 폭의 주간 변화 막대 띠를 붙여 다시 저장한다"""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from PIL import Image
    ch, u, _ = week_changes(name, mode, unit, d, v, until)
    ch = ch.iloc[-n:]
    if len(ch) < 2:
        return
    im = Image.open(png).convert('RGB')
    W = im.size[0]
    dpi = 200
    fig = plt.figure(figsize=(W / dpi, 1.55), dpi=dpi)
    fig.patch.set_facecolor(STRIP_BG)
    try:
        import chartbook
        chartbook.font()
    except Exception:
        pass
    ax = fig.add_axes([0.06, 0.2, 0.9, 0.6])
    ax.set_facecolor(STRIP_BG)
    fg, mu = '#e6edf3', '#8b949e'
    x = np.arange(len(ch))
    bars = ax.bar(x, ch.values, color=['#ff6b6b' if y >= 0 else '#4c8dff' for y in ch.values], width=0.72, alpha=0.55)
    bars[-1].set_alpha(1)
    bars[-1].set_edgecolor(fg)
    bars[-1].set_linewidth(0.8)
    ax.axhline(0, color=mu, lw=0.6)
    span = float(np.nanmax(np.abs(ch.values))) or 1
    ax.set_ylim(-span * 1.4, span * 1.4)
    last = float(ch.iloc[-1])
    ax.text(x[-1] - 0.7, last + (span * 0.12 if last >= 0 else -span * 0.12), _fmt(last, u), ha='right', va='bottom' if last >= 0 else 'top',
            color=fg, fontsize=6.5, fontweight='bold')
    step = max(1, len(ch) // 8)
    idx = list(range(len(ch) - 1, -1, -step))[::-1]
    ax.set_xticks(idx)
    ax.set_xticklabels([f'{t.month}/{t.day}' for t in ch.index[idx]], fontsize=5.5, color=fg)
    ax.tick_params(axis='y', labelsize=5.5, colors=fg, length=2)
    ax.tick_params(axis='x', length=2, colors=mu)
    ax.set_xlim(-0.6, len(ch) - 0.4)
    for sp_ in ax.spines.values():
        sp_.set_color('#30363d')
    ax.grid(True, axis='y', ls=':', color='#30363d', lw=0.5)
    up = int((ch.iloc[-4:] > 0).sum())
    fig.text(0.06, 0.88, f"주간 변화(금→금, 최근 {len(ch)}주) · 이번 주 {_fmt(last, u)} · 최근 4주 중 {up}주 상승", fontsize=6.5, color=fg, va='center')
    tmp = Path(png).with_suffix('.strip.png')
    fig.savefig(tmp, facecolor=STRIP_BG, metadata={'Software': None})
    plt.close(fig)
    st = Image.open(tmp).convert('RGB')
    st = st.resize((W, round(st.size[1] * W / st.size[0])))
    out = Image.new('RGB', (W, im.size[1] + st.size[1]), STRIP_BG)
    out.paste(im, (0, 0))
    out.paste(st, (0, im.size[1]))
    out.save(png)
    tmp.unlink()


def _serve():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    handler = functools.partial(Quiet, directory=str(config.PUBLIC))
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f'http://127.0.0.1:{srv.server_address[1]}'


SER_JS = "e => {{ const c = e.matches('.ch') ? e : e.querySelector('.ch'); const s = c && c.__spec && c.__spec.series[{si}]; return s ? {{d: s.d, v: s.v}} : null; }}"


def add_strips(files, until=None, width=760):
    """이미 찍은 그림에 주간 띠만 붙인다. files = {png 경로: (화면, 칸 id, 이름, 방식, 단위, 계열 번호)} → {png: 주간 설명}"""
    _ensure_playwright()
    from playwright.sync_api import sync_playwright
    srv, base = _serve()
    out, ser_all = {}, {}
    try:
        with sync_playwright() as p:
            b = _browser(p)
            pg = b.new_page(viewport={'width': width, 'height': 1000}, color_scheme='dark')
            cur = None
            for png, (page, sec, name, mode, unit, si) in files.items():
                try:
                    if page != cur:
                        pg.goto(f'{base}/{page}.html?zoom={ZOOM}', wait_until='networkidle', timeout=60000)
                        pg.wait_for_timeout(1500)
                        cur = page
                    el = pg.locator(f'#{sec}').first
                    el.scroll_into_view_if_needed(timeout=10000)
                    ser = el.evaluate(SER_JS.format(si=si))
                    if not ser:
                        print(f'snap: {page}#{sec} 계열 없음')
                        continue
                    strip(png, name, mode, unit, ser['d'], ser['v'], until)
                    out[png] = week_caption(name, mode, unit, ser['d'], ser['v'], until)
                    ser_all[name] = {'mode': mode, 'unit': unit, 'd': ser['d'], 'v': ser['v']}
                except Exception as e:
                    print(f'snap: {page}#{sec} 띠 못 붙임 — {type(e).__name__}: {str(e)[:120]}')
            b.close()
    finally:
        srv.shutdown()
    OUT.mkdir(exist_ok=True)
    (OUT / 'series.json').write_text(json.dumps({'until': until, 'series': ser_all}, ensure_ascii=False))
    return out


def shoot(shots=SHOTS, width=760, weekly=False, until=None):
    """[(png 경로, 설명)] — 설명 = 숫자 변화 한 줄 + 해석 한 줄. weekly=True 면 주간 막대 띠를 붙이고 설명도 주간 변화로"""
    _ensure_playwright()
    from playwright.sync_api import sync_playwright
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
    srv, base = _serve()
    out, ser_all = [], {}
    try:
        with sync_playwright() as p:
            b = _browser(p)
            pg = b.new_page(viewport={'width': width, 'height': 1000}, device_scale_factor=2, color_scheme='dark')
            pg.add_init_script("try { localStorage.setItem('theme', 'dark'); } catch (e) {}")   # 2026-11-24 사용자: 다크 모드로
            cur = None
            for i, (page, sec, name, mode, unit, si) in enumerate(shots, 1):
                try:
                    if page != cur:
                        pg.goto(f'{base}/{page}.html?zoom={ZOOM}', wait_until='networkidle', timeout=60000)
                        pg.wait_for_timeout(1500)
                        cur = page
                    el = pg.locator(f'#{sec}').first
                    el.scroll_into_view_if_needed(timeout=10000)
                    read = el.locator('.read').first
                    text = read.inner_text(timeout=2000) if read.count() else ''
                    f = OUT / f'{i:02d}-{page}-{sec}.png'
                    chart = el.locator('.ch:has(svg)').first      # 그래프 부분만(글 카드·설명 빼고) — 2026-11-24 사용자 요청
                    (chart if chart.count() else el).screenshot(path=str(f), timeout=20000)
                    ser = (chart if chart.count() else el).evaluate(SER_JS.format(si=si))
                    if ser:
                        ser_all[name] = {'mode': mode, 'unit': unit, 'd': ser['d'], 'v': ser['v']}
                    if weekly and ser:
                        strip(f, name, mode, unit, ser['d'], ser['v'], until)
                        num = week_caption(name, mode, unit, ser['d'], ser['v'], until)
                    else:
                        num = stats(name, mode, unit, ser['d'], ser['v']) if ser else ''
                    read = caption(text, '').lstrip(' —') if text else ''
                    out.append((f, '\n'.join(x for x in (num or name, read) if x)))
                except Exception as e:
                    print(f'snap: {page}#{sec} 못 찍음 — {type(e).__name__}: {str(e)[:120]}')
            b.close()
    finally:
        srv.shutdown()
    (OUT / 'series.json').write_text(json.dumps({'until': until, 'series': ser_all}, ensure_ascii=False))
    return out


if __name__ == '__main__':
    for f, c in shoot():
        print(f.name, '|', c.replace(chr(10), ' / '))
