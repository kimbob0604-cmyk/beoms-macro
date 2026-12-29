// 국면: 두 평면의 지금 자리와 최근 궤적, 칸마다 그 뒤 자산 수익률(겹치지 않는 구간, 90% 구간). 재료는 build_regime.py
MU.page(async () => {
  MU.shell('regime');
  const { num, esc, pm } = MU;
  let D, T = null;
  try { D = await MU.get('regime.json'); } catch (e) { return MU.fail(e); }
  try { T = await MU.get('today.json'); } catch (e) { T = null; }          // 지금 점수의 구성(없어도 화면은 나온다)
  MU.built(D.built);
  const $ = id => document.getElementById(id);
  const HZ = Object.keys(D.horizons);
  let hz = HZ.includes('3개월') ? '3개월' : HZ[0];
  const band = D.band || [45, 55];

  // ── 판정: 국면이라는 말이 쓸모가 있었나 ──
  const judge = p => { const v = p.verdict, share = v.cells ? v.sig / v.cells * 100 : 0; return { ...v, share, useful: share >= v.chance * 2 }; };
  $('verdict').innerHTML = `<h2>판정 — 칸이 그 뒤 수익률을 갈랐나</h2>
    <div class="rg-verdict">${D.planes.map(p => { const j = judge(p); return `<p><b>${esc(p.name)}</b>: 자산 × 칸 × 기간 ${j.cells}칸 가운데 평균의 90% 구간이 '아무 때나' 평균을 벗어난 칸은 <b>${j.sig}칸(${num(j.share, 0)}%)</b>.
      우연으로도 ${j.chance}%쯤은 벗어난다 → ${j.useful ? '<b>칸에 따라 그 뒤 수익률이 달랐다.</b> 아래 표에서 색이 칠해진 칸을 본다' : '<b>칸은 그 뒤 수익률을 가르지 못했다.</b> 지금 상태를 묘사하는 말로만 쓰고, 칸만 보고 비중을 정하지 않는다'}.</p>`; }).join('')}</div>
    <p class="note">${esc(D.planes[0].from.slice(0, 4))}년부터 ${esc(D.asof)}까지. 판정 기준: 벗어난 칸이 우연 기대(${D.planes[0].verdict.chance}%)의 두 배를 넘어야 쓸모 있다고 본다.</p>`;

  // ── 평면 그림: 최근 궤적 ──
  function map(p) {
    const W = 360, P = 30, S = W - P * 2, x = v => P + v / 100 * S, y = v => P + (100 - v) / 100 * S;
    const pts = p.path.d.map((d, i) => [p.path.x[i], p.path.y[i], d]).filter(a => a[0] != null && a[1] != null);
    const cellAt = (cx, cy) => p.cells[(cx ? 0 : 2) + (cy ? 0 : 1)];        // cells 순서: (높음, 높음), (높음, 낮음), (낮음, 높음), (낮음, 낮음)
    const quad = (cx, cy) => { const nm = cellAt(cx, cy); return `<rect class="q${nm === p.now ? ' now' : ''}" x="${x(cx ? 50 : 0)}" y="${y(cy ? 100 : 50)}" width="${S / 2}" height="${S / 2}"/>
      <text class="ql" x="${x(cx ? 75 : 25)}" y="${y(cy ? 94 : 6)}" text-anchor="middle">${esc(nm)}</text>`; };
    const last = pts[pts.length - 1], first = pts[0];
    const marks = [60, 20].map(n => pts[pts.length - 1 - n]).filter(Boolean);
    return `<svg class="rg-map" viewBox="0 0 ${W} ${W}" role="img" aria-label="${esc(p.name)} 최근 궤적">
      ${quad(1, 1)}${quad(1, 0)}${quad(0, 1)}${quad(0, 0)}
      <rect class="band" x="${x(band[0])}" y="${P}" width="${x(band[1]) - x(band[0])}" height="${S}"/><rect class="band" x="${P}" y="${y(band[1])}" width="${S}" height="${y(band[0]) - y(band[1])}"/>
      <polyline class="trail" points="${pts.map(a => `${x(a[0]).toFixed(1)},${y(a[1]).toFixed(1)}`).join(' ')}"/>
      ${marks.map(a => `<circle class="old" cx="${x(a[0])}" cy="${y(a[1])}" r="3"><title>${esc(a[2])}</title></circle>`).join('')}
      ${first ? `<circle class="old" cx="${x(first[0])}" cy="${y(first[1])}" r="2"><title>${esc(first[2])}</title></circle>` : ''}
      ${last ? `<circle class="dot" cx="${x(last[0])}" cy="${y(last[1])}" r="5.5"><title>${esc(last[2])}</title></circle>` : ''}
      <text class="ax" x="${W / 2}" y="${W - 8}" text-anchor="middle">${esc(p.x)} 낮음 ← → 높음</text>
      <text class="ax" x="11" y="${W / 2}" text-anchor="middle" transform="rotate(-90 11 ${W / 2})">${esc(p.y)} 낮음 ← → 높음</text></svg>
      <p class="note">선 = 최근 ${pts.length}거래일의 자리(가로 ${esc(p.x)}, 세로 ${esc(p.y)}), 큰 점 = 지금, 작은 점 = 20일 전·60일 전·시작. 가운데 띠(${band.join('~')})는 완충이다. 이 띠 안에서는 칸을 바꾸지 않는다.</p>`;
  }

  // ── 칸별 자산 성과표 ──
  const box = (c, isNow) => {
    if (c.thin || c.mean == null) return `<td class="muted small${isNow ? ' now' : ''}">표본 부족<small>n=${c.n}</small></td>`;
    return `<td class="${isNow ? 'now' : ''}"><b class="${c.sig ? (c.mean > c.base ? 'up' : 'down') : ''}">${pm(c.mean)}</b><small>${pm(c.lo, 1, '')}~${pm(c.hi, 1, '')} · n=${c.n}</small></td>`;
  };
  function table(p) {
    return `<div class="scroll-x"><table class="tbl rg-tbl"><thead><tr><th>${hz} 뒤 수익률</th>${p.cells.map(c => `<th class="${c === p.now ? 'now' : ''}">${esc(c)}${c === p.now ? ' ← 지금' : ''}<br><span class="small muted">전체의 ${num(p.share[c], 0)}% · ${p.spells[c]}번</span></th>`).join('')}<th>아무 때나</th></tr></thead>
      <tbody>${p.table.map(r => `<tr><td>${esc(r.name)}</td>${p.cells.map(c => box(r[hz][c], c === p.now)).join('')}<td class="muted">${pm(r[hz][p.cells[0]].base)}</td></tr>`).join('')}</tbody></table></div>`;
  }
  const R = T && T.regime;
  const now = p => {
    if (!R) return '';
    const m = p.key === 'risk_liq' ? [['위험선호', R.risk, R.risk_split, R.risk_band], ['유동성·크레딧', R.liq, R.liq_split, R.liq_band]]
      : R.macro ? [['성장', R.macro.growth, R.macro.growth_split, R.macro.growth_band], ['물가', R.macro.infl, R.macro.infl_split, R.macro.infl_band]] : [];
    return m.map(([nm, v, split, inband]) => `<span>${nm} <b>${v == null ? '–' : num(v, 0)}</b>${inband ? ' <span class="small muted">완충 안</span>' : ''}${split ? ' <span class="small warn-text">구성 엇갈림</span>' : ''}</span>`).join('');
  };
  function draw() {
    $('planes').innerHTML = D.planes.map(p => `<section class="card"><h2>${esc(p.name)}</h2>
      <div class="rg-now"><span>지금 <b>${esc(p.now)}</b></span><span class="muted small">${esc(MU.md(p.since))}부터</span>${now(p)}</div>
      <div class="rg-grid"><div>${map(p)}</div>
        <div><div class="frow"><span class="seg" data-seg>${HZ.map(h => `<button type="button" class="${h === hz ? 'on' : ''}" data-h="${h}">${h} 뒤</button>`).join('')}</span></div>${table(p)}</div></div></section>`).join('');
    document.querySelectorAll('[data-h]').forEach(b => b.addEventListener('click', () => { hz = b.dataset.h; draw(); }));
  }
  draw();

  const parts = (o, when) => Object.entries(o || {}).map(([k, v]) => `${esc(k)} <b>${v == null ? '–' : num(v, 0)}</b>${when && when[k] ? ` <span class="muted">(${esc(MU.md(when[k]))})</span>` : ''}`).join(', ');
  $('how').innerHTML = `
    <p><b>칸을 정하는 법.</b> 축마다 구성 지표를 최근 2~5년 안의 백분위(0~100)로 바꾸고, 서로 상관이 높은 것은 한 묶음으로 평균한 뒤 묶음끼리 다시 평균한다. 50 한 줄로 자르면 52와 48이 다른 칸이 되므로, 점수가 ${band[1]}을 넘거나 ${band[0]} 아래로 내려가야 쪽이 바뀐다.</p>
    <p><b>성과표를 세는 법.</b> 달력을 보유 기간(${HZ.map(h => `${h} = ${D.horizons[h]}거래일`).join(', ')})마다 끊어, 끊은 날의 칸으로 나눈다. 구간이 겹치지 않아 n 이 작다. 진입은 그다음 거래일 종가. 작은 글씨는 평균의 90% 구간과 구간 수이고, 구간이 '아무 때나' 평균을 벗어날 때만 색을 칠한다(빨강 = 더 높음, 파랑 = 더 낮음). 구간 수가 ${D.rule.min_n} 미만이면 숫자를 내지 않는다. 늦게 공표되는 자료(금융여건지수, 순유동성, 실업수당 청구)는 알 수 있게 된 날부터 쓴다.</p>
    <p><b>성장 × 물가는 지표 발표가 아니다.</b> 구리÷금, 산업재÷유틸리티, 소형주÷대형주, 실업수당 청구(성장)와 기대인플레, 원자재, 유가(물가)의 60일 변화로 본 '시장이 가격에 넣은 방향'이다. 나우캐스트가 쌓이면 따로 견준다.</p>
    ${R ? `<p><b>지금 구성(0~100, 괄호는 기준일).</b> 위험선호: ${parts(R.risk_parts, R.risk_asof)}<br>유동성·크레딧: ${parts(R.liq_parts, R.liq_asof)}${R.macro ? `<br>성장: ${parts(R.macro.growth_parts, R.macro.growth_asof)}<br>물가: ${parts(R.macro.infl_parts, R.macro.infl_asof)}` : ''}</p>` : ''}
    <p class="muted">하이일드·CCC 스프레드는 3년치만 받을 수 있어, 그 앞 구간의 신용 묶음은 Baa 스프레드 하나다. 2005~2010년은 고베타÷저변동 ETF 가 없어 위험선호 구성이 하나 적다.</p>`;
  $('foot').textContent = `기준일 ${D.asof} · ${D.planes[0].from}부터 · build_regime.py`;
});
