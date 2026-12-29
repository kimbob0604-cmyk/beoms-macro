// 시뮬레이션 탭: 비슷했던 날에서 출발하는 포트폴리오 손익 분포. 계산은 sim-engine.js, 3D 는 sim3d.js, 자료는 build_sim.py 가 만든 sim.json · sim_knn.json
(() => {
  const NB = 64, STORE = 'macro.sim.v1';
  const $ = s => document.getElementById(s), all = s => document.querySelectorAll(s), esc = MU.esc;
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const sg = (v, d = 1) => { const a = Math.abs(v).toFixed(d); return (+a === 0 ? '' : v > 0 ? '+' : '−') + a; };
  const pct = (v, d = 1) => (v == null || v !== v ? '–' : `${sg(v, d)}%`);
  const num = v => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString('ko-KR') : v.toFixed(2));
  const cls = v => (v >= 0 ? 'up' : 'down');
  const css = k => getComputedStyle(document.documentElement).getPropertyValue(k).trim();
  const press = (box, on) => all(`#${box} button`).forEach(b => b.setAttribute('aria-pressed', on(b)));

  let E = null, PF = null, A = [], R = null, V3 = null, bound = false, selD = 60, runId = 0, ciTimer = 0;
  const st = { a: 0, H: 60, N: 16000, seed: 1, conds: [], preset: 0, w: {}, pfPreset: 0 };
  const baseCache = new Map(), b2 = new Map();

  // ── 미리 짠 묶음과 조건 ──
  const PF_PRE = [
    ['미국 60/40', { 'px:spx': 60, 'px:tlt': 40 }],
    ['한미 주식 반반', { 'px:spx': 50, 'px:kospi': 50 }],
    ['채권 중심 분산', { 'px:spx': 30, 'px:tlt': 55, 'px:gold': 7.5, 'px:wti': 7.5 }],
    ['위험 균형', {}],                                        // 자료를 받은 뒤 변동성의 역수로 채운다
    ['반도체 매수, S&P 매도', { 'px:sox': 50, 'px:kospi': 50, 'px:spx': -60 }],
    ['KOSPI + 달러 매수', { 'px:kospi': 100, 'px:usdkrw': 30 }],
    ['비우기', {}],
  ];
  const half = k => ({ k, op: E.VAR[k].now >= 50 ? 'ge' : 'le', x: E.VAR[k].now >= 50 ? 50 : 49 });
  const PRESETS = [
    ['지금과 비슷한 때', () => [{ k: 'vix', op: 'near' }, { k: 'spx_dd', op: 'near' }, { k: 'baa', op: 'near' }]],
    ['지금 국면 칸', () => [half('risk'), half('liq')]],
    ['VIX 30 이상', () => [{ k: 'vix', op: 'ge', x: 30 }]],
    ['VIX 역전', () => [{ k: 'vix_ts', op: 'ge', x: 1 }]],
    ['VIX 5일 +50%', () => [{ k: 'vix5', op: 'ge', x: 50 }]],
    ['S&P 고점 대비 −10%', () => [{ k: 'spx_dd', op: 'le', x: -10 }]],
    ['S&P 200일선 아래', () => [{ k: 'spx_ma200', op: 'le', x: 0 }]],
    ['유가 20일 +20%', () => [{ k: 'wti_r20', op: 'ge', x: 20 }]],
    ['신용 악화', () => [{ k: 'baa_d60', op: 'ge', x: 0.5 }]],
    ['금리 급등', () => [{ k: 'us10y_d60', op: 'ge', x: 50 }]],
    ['장단기 역전', () => [{ k: 'curve', op: 'le', x: 0 }]],
    ['달러 급등', () => [{ k: 'dxy_r60', op: 'ge', x: 5 }]],
    ['원/달러 급등', () => [{ k: 'krw_r20', op: 'ge', x: 4 }]],
    ['바닥 신호 3개 이상', () => [{ k: 'kr_bottom', op: 'ge', x: 3 }]],
    ['과열 신호 2개 이상', () => [{ k: 'kr_hot', op: 'ge', x: 2 }]],
    ['조건 없음', () => []],
  ];
  // 넣은 비중과 조건은 이 브라우저에만 남긴다
  const save = () => { try { localStorage.setItem(STORE, JSON.stringify({ w: st.w, pfPreset: st.pfPreset, H: st.H, preset: st.preset, conds: st.preset >= 0 ? null : st.conds })); } catch (e) {} };
  function restore() {
    let o = null;
    try { o = JSON.parse(localStorage.getItem(STORE)); } catch (e) {}
    const has = o && typeof o === 'object';
    st.pfPreset = has && PF_PRE[o.pfPreset] ? o.pfPreset : has && o.w ? -1 : 0;
    st.w = {};
    const src = st.pfPreset >= 0 ? PF_PRE[st.pfPreset][1] : o.w;
    for (const a of E.assets) if (Number.isFinite(src[a.k])) st.w[a.k] = clamp(src[a.k], -300, 300);
    if (has && [20, 60, 120].includes(o.H)) st.H = o.H;
    st.preset = has && PRESETS[o.preset] ? o.preset : 0;
    st.conds = PRESETS[st.preset][1]();
    if (has && Array.isArray(o.conds)) {
      const ok = o.conds.filter(c => c && E.VAR[c.k] && (c.op === 'near' || (['ge', 'le'].includes(c.op) && Number.isFinite(c.x))));
      if (ok.length) { st.conds = ok.slice(0, 4); st.preset = -1; }
    }
  }

  // ── 실행 ──
  function pfBuild() {
    PF = E.portfolio(st.w);
    A = [PF, ...E.assets];
    for (const m of [baseCache, b2]) for (const k of [...m.keys()]) if (k.startsWith('pf:')) m.delete(k);
  }
  function baseline(a, H) {
    const key = `${a.k}:${H}`;
    if (!baseCache.has(key)) baseCache.set(key, SimEngine.stats(E.analog(a, E.allDays, H), H));
    return baseCache.get(key);
  }
  function blank(msg) {
    R = null;
    $('empty').hidden = false; $('empty').textContent = msg;
    $('cost').textContent = '';
    if (V3) V3.clear();
    $('t').textContent = '시뮬레이션';
    for (const id of ['read', 'tb', 'verdict', 'risk', 'divline', 'era', 'xa', 'th', 'rh', 'bh', 'xh', 'lg', 'note', 'eps']) $(id).innerHTML = '';
    for (const id of ['ca', 'cb']) { const c = $(id); c.getContext('2d').clearRect(0, 0, c.width, c.height); }
  }
  function run() {
    runId++;
    save();
    const a = A[st.a], { H, N } = st, pool = E.buildPool(st.conds);
    renderSample(pool, a);
    if (a === PF && !PF.parts.length) return blank('포트폴리오가 비어 있다. 포트폴리오 칸에서 비중을 넣는다.');
    if (!pool.days.length) return blank(`이 조건이 모두 맞았던 날이 ${E.years}년 동안 하루도 없다. 조건을 느슨하게 바꿔 본다.`);
    $('empty').hidden = !!V3;
    const t0 = performance.now();
    const mcRaw = E.simulate(a, pool.days, H, N, st.seed), mc = SimEngine.stats(mcRaw, H), ms = performance.now() - t0;
    const chkRaw = E.simulate(a, E.allDays, H, 8000, st.seed + 7919), chk = SimEngine.stats(chkRaw, H);          // 검증용: 조건 없이 돌린 것
    const an = SimEngine.stats(E.analog(a, pool.days, H), H), base = baseline(a, H);
    let lo = Math.min(mc.q005[H], base.q005[H], -1), hi = Math.max(mc.q995[H], base.q995[H], 1);
    const pad = (hi - lo) * 0.06;
    lo -= pad; hi += pad;
    R = { A: a, H, N, NB, pool, mc, an, base, chk, lo, hi, ms, mcRaw, chkRaw, ci: new Map(), risk: new Map(), dates: E.D.dates };
    selD = H;
    $('day').max = H;
    if (V3) V3.build({ ...R, g: SimEngine.density(mc.cum, H, N, lo, hi, NB) });
    panelStatic();
    panel();
    renderEpisodes();
    crossAsset(runId);
  }

  // ── 왼쪽 판 ──
  const fmtVar = (v, x) => (x == null || x !== x ? '–' : (/^(%|bp|%p)$/.test(v.unit) ? sg(x, v.dec) : x.toFixed(v.dec)) + v.unit);
  function renderConds() {
    $('presets').innerHTML = PRESETS.map(([name], i) => `<button data-i="${i}" aria-pressed="${st.preset === i}">${esc(name)}</button>`).join('');
    $('conds').innerHTML = st.conds.map((c, i) => {
      const v = E.VAR[c.k], sel = o => (c.op === o ? ' selected' : '');
      let band = '';
      if (c.op === 'near') { const at = p => fmtVar(v, v.sorted[Math.floor(p * (v.sorted.length - 1))]), [lo, hi] = E.nearBand(v); band = `, ${at(lo)} ~ ${at(hi)} 사이`; }
      return `<div class="scond" data-i="${i}"><div class="r1"><select class="k" aria-label="변수">${E.vars.map(o => `<option value="${o.k}"${o.k === c.k ? ' selected' : ''}>${esc(o.name)}</option>`).join('')}</select><button class="x" aria-label="조건 지우기">✕</button></div>
        <div class="r2"><select class="op" aria-label="비교"><option value="near"${sel('near')}>지금 근처</option><option value="ge"${sel('ge')}>이상</option><option value="le"${sel('le')}>이하</option></select>
        <input class="val" type="number" step="any" aria-label="기준값" value="${c.op === 'near' ? '' : c.x}"${c.op === 'near' ? ' disabled placeholder="자동"' : ''}></div>
        <div class="nowv">지금 ${fmtVar(v, v.now)} (${E.years}년 중 아래에서 ${Math.round(v.nowP * 100)}%)${band}${v.note ? `. ${esc(v.note)}` : ''}</div></div>`;
    }).join('') || `<p class="small muted">조건 없음: ${E.years}년 전체에서 출발한다.</p>`;
    $('add').hidden = st.conds.length >= 4;
  }
  function renderSample(pool, a) {
    const m = pool.days.length, n = pool.eps.length, D = E.D.dates;
    if (!m) { $('sample').innerHTML = '맞는 날 <b>0일</b>'; $('cap').textContent = '조건에 맞는 날 없음'; return; }
    const top = Math.max(...pool.eps.map(e => e.n)), big = pool.eps.find(e => e.n === top), share = top / m * 100, w = [];
    if (n < 12) w.push(`사례가 ${n}개뿐이라 숫자를 믿기 어렵다`);
    if (share > 40) w.push(`${D[big.a].slice(0, 7)}에 시작한 한 사례가 표본의 ${share.toFixed(0)}%를 차지한다`);
    $('sample').innerHTML = `맞는 날 <b>${m.toLocaleString()}일</b> (${E.years}년의 ${(m / E.allDays.length * 100).toFixed(1)}%), 서로 떨어진 사례 <b>${n}개</b><br>
      <span class="soft">${MU.md(D[pool.days[0]])} ~ ${MU.md(D[pool.days[m - 1]])}</span>${w.length ? `<br><span class="warn">주의: ${w.join('. ')}.</span>` : ''}`;
    const cond = st.conds.map(c => { const v = E.VAR[c.k]; return esc(v.name.split(' (')[0]) + (c.op === 'near' ? ' 지금 근처' : ` ${fmtVar(v, c.x)} ${c.op === 'ge' ? '이상' : '이하'}`); }).join(', ');
    const pf = a === PF ? `<b>${esc(PF.parts.map(q => `${q.a.name} ${sg(q.w * 100, 0)}%`).join(', ') || '비어 있음')}</b><br>` : '';
    $('cap').innerHTML = `${pf}출발 조건: <b>${cond || `없음 (${E.years}년 전체)`}</b>. 맞는 날 ${m.toLocaleString()}일, 사례 ${n}개`;
  }
  function renderEpisodes() {
    const { pool, A: a, H } = R, D = E.D.dates, show = pool.eps.slice(-14).reverse();
    $('eph').textContent = `사례 ${pool.eps.length}개 중 최근 ${show.length}개, 첫날 뒤 ${H}일 ${a.name}`;
    $('eps').innerHTML = show.map(e => {
      const v = e.a + a.lag + H <= E.n - 1 ? Math.expm1(a.P[e.a + a.lag + H] - a.P[e.a + a.lag]) * 100 : null;
      return `<div><span>${MU.md(D[e.a])} ~ ${MU.md(D[e.b])} <span class="soft">${e.n}일</span></span><span class="${v == null ? '' : cls(v)}">${v == null ? '진행 중' : pct(v)}</span></div>`;
    }).join('');
  }
  function renderPf() {
    $('pfpre').innerHTML = PF_PRE.map(([name], i) => `<button data-i="${i}" aria-pressed="${st.pfPreset === i}">${esc(name)}</button>`).join('');
    $('pfw').innerHTML = '<tr><th>자산</th><th>연 변동성</th><th>비중 %</th></tr>' + E.assets.map(a =>
      `<tr><td>${esc(a.name)}</td><td class="soft">${(a.vol * 100).toFixed(0)}%</td><td><input type="number" step="5" data-k="${a.k}" aria-label="${esc(a.name)} 비중" value="${st.w[a.k] || ''}" placeholder="0"></td></tr>`).join('');
    pfSum();
  }
  function pfSum() {
    const ws = PF.parts.map(q => q.w * 100), net = ws.reduce((a, b) => a + b, 0), gross = ws.reduce((a, b) => a + Math.abs(b), 0), w = [];
    if (!ws.length) w.push('비중을 하나 이상 넣어야 한다');
    if (gross > 100.5) w.push('총 노출이 100%를 넘는다. 빌린 돈의 이자는 넣지 않았다');
    if (ws.some(x => x < 0)) w.push('매도 자리의 빌리는 비용은 넣지 않았다');
    $('pfsum').innerHTML = `순 노출 <b>${sg(net, 0)}%</b>, 총 노출 <b>${gross.toFixed(0)}%</b>${PF.lag ? '<br><span class="soft">아시아, 유럽 자산이 있어 하루 늦게 출발</span>' : ''}${w.length ? `<br><span class="warn">주의: ${w.join('. ')}.</span>` : ''}`;
  }
  function pfChanged() { pfBuild(); pfSum(); st.a = 0; $('asset').value = 0; }

  // ── 오른쪽 판 ──
  function panelStatic() {
    const { A: a, chk, base, ms, H, N } = R, D = E.D, q = s => `${pct(s.q05[H])} / ${pct(s.q50[H])} / ${pct(s.q95[H])}`;
    $('t').textContent = `앞으로 ${H}거래일, ${a.name}`;
    $('cost').innerHTML = `경로 ${N.toLocaleString()}개 × ${H}일, 이 브라우저 안에서 <b>${ms.toFixed(0)}ms</b>`;
    $('lg').innerHTML = [['--c1', '시뮬레이션'], ['--c3', '실제 사례'], ['--c2', `평소: ${E.years}년 전체 실제 (점선)`]].map(([c, t]) => `<span><i style="background:var(${c})"></i>${t}</span>`).join('');
    $('note').innerHTML = `<ul>
      <li><b>표본</b> ${MU.md(D.dates[E.first])}부터 ${MU.md(D.asof)}까지 ${(E.n - E.first).toLocaleString()}거래일. 2008년, 2011년, 2020년, 2022년이 모두 들어 있다. 맨 끝 날은 미국 장중이면 그때 값이다.</li>
      <li><b>시뮬레이션</b> 조건에 맞은 날 뒤의 실제 ${E.B}일을 붙이고, 그 ${E.B}일이 끝난 날과 상태가 비슷했던 날(VIX, 낙폭, 60일 수익률, 실현변동성, 신용 스프레드, 금리 변화, 달러 변화 7개가 가까운 ${E.K}일, 서로 10일 넘게 떨어진 날) 중 하나로 옮겨 다음 ${E.B}일을 붙인다. 가까울수록 자주 뽑고 4번에 1번은 실제 역사를 그대로 잇는다. 분포를 가정하지 않는다.</li>
      <li><b>시뮬레이션과 실제 사례가 다를 때</b> 시뮬레이션은 첫 ${E.B}일만 조건에 맞은 날에서 뽑고 그 뒤는 비슷한 상태를 따라가므로 실제 사례보다 평소 쪽으로 당겨진다. 사례가 적으면 실제 사례 쪽도 몇 번의 우연에 크게 흔들린다. 둘이 크게 다르면 어느 쪽도 단정하지 않는다.</li>
      <li><b>엔진 검증</b> 조건 없이 돌리면 ${H}일 뒤 5% / 중앙 / 95%가 ${q(chk)}, ${E.years}년 실제는 ${q(base)}. 이 차이가 엔진 자체의 오차다.</li>
      <li><b>90% 구간</b> 붙어 있는 날을 한 사례로 묶고(20거래일 넘게 떨어지면 다른 사례) 사례 단위로 2,000번 다시 뽑았다. 평소 값이 이 구간 밖이면 "평소와 다르다"고 본다. 조건을 여러 개 눌러 보면 우연히 다르게 나오는 것도 늘어난다.</li>
      <li><b>미리 보기 없음</b> 조건은 그날까지의 값만 쓴다. ${a.lag && a !== PF ? `${esc(a.name)}은 미국 종가를 본 뒤에야 살 수 있으므로 하루 늦게 출발한다. ` : ''}단, 금융여건지수(NFCI)는 뒤에 고쳐진 값이라 유동성 점수는 당시 화면과 다를 수 있다.</li>
      <li><b>포트폴리오</b> 매일 비중을 다시 맞춘다고 봤다. 수익률은 각 자산의 현지 통화 기준이라 환율 손익은 원/달러나 달러지수를 따로 넣어야 잡힌다. 비중의 합이 100%가 아니면 나머지는 이자 0%의 현금이고, 빌린 돈의 이자와 매도 자리의 빌리는 비용은 넣지 않았다. 주가지수는 배당이 빠져 있다.</li>
      <li><b>예측이 아니다</b> 과거에 이런 자리에서 실제로 있었던 범위다. 비용, 세금, 체결 미끄러짐은 넣지 않았다.${a.dropped ? ` ${esc(a.name)}은 값이 빈 ${a.dropped}일을 0으로 뒀다.` : ''}</li></ul>`;
  }
  function ciFor(d) {
    const { an, pool, ci, H } = R;
    if (!an) return null;
    if (!ci.has(d)) {
      const vals = new Float32Array(an.N);
      for (let i = 0; i < an.N; i++) vals[i] = Math.expm1(an.cum[i * (H + 1) + d]) * 100;
      ci.set(d, SimEngine.clusterCI(vals, pool.epi, 2000, 11 + d));
    }
    return ci.get(d);
  }
  // heavy=false: 마우스가 움직이는 동안. 90% 구간과 자리별 분해는 이미 계산한 날만 보인다
  function panel(heavy = true) {
    if (!R) return;
    const d = selD, { A: a, mc, an, base, H } = R, lv = v => num(a.last * (1 + v / 100)), ci = heavy ? ciFor(d) : R.ci.get(d);
    $('day').value = d;
    $('day').setAttribute('aria-valuetext', `${d}거래일 뒤`);
    $('read').innerHTML = `<div class="soft small">${d}거래일 뒤, 시뮬레이션</div>
      <div class="v ${cls(mc.q50[d])}">중앙 ${pct(mc.q50[d])} <span>(${lv(mc.q50[d])})</span></div>
      <div>열 번에 아홉 번은 ${pct(mc.q05[d])} ~ ${pct(mc.q95[d])} 안 (${lv(mc.q05[d])} ~ ${lv(mc.q95[d])})</div>`;
    const rng = k => (ci ? `<br><span class="ci">${k === 'up' ? `${ci[k][0].toFixed(0)}~${ci[k][1].toFixed(0)}%` : `${pct(ci[k][0])} ~ ${pct(ci[k][1])}`}</span>` : '');
    const row = (name, f, k) => `<tr><td>${name}</td><td class="me">${f(mc)}</td><td>${an ? f(an) + (k ? rng(k) : '') : '–'}</td><td>${f(base)}</td></tr>`;
    const size = s => (s.es[d] >= 0 ? '제한 없음' : `${Math.min(999, 2 / -s.es[d] * 100).toFixed(0)}%`);
    $('th').textContent = `${d}거래일 뒤 숫자`;
    $('tb').innerHTML = `<tr><th></th><th>시뮬레이션</th><th>실제 사례${an ? ` ${an.N.toLocaleString()}일` : ''}<br>90% 구간</th><th>평소<br>${E.years}년 전체</th></tr>`
      + row('중앙값', s => pct(s.q50[d]), 'med') + row('오를 확률', s => `${s.up[d].toFixed(0)}%`, 'up')
      + row('나쁜 5% 경계', s => pct(s.q05[d]), 'q05') + row('나쁜 5%의 평균', s => pct(s.es[d])) + row('좋은 5% 경계', s => pct(s.q95[d]))
      + row(`${H}일 중 최대 낙폭, 중앙`, s => pct(s.mddMed)) + row(`${H}일 중 최대 낙폭, 나쁜 5%`, s => pct(s.mdd05))
      + row(a === PF ? '손실 한도 2%에 맞는 크기 (이 묶음 대비)' : '손실 한도 2%에 맞는 비중', size);
    let vd = '';
    if (!an) vd = '<span class="warn">조건에 맞은 날이 모두 최근이라 아직 결과가 없다.</span>';
    else if (!ci) vd = heavy ? '<span class="warn">사례가 3개 미만이라 평소와 다른지 판정할 수 없다.</span>' : '';
    else {
      const out = (k, v) => v < ci[k][0] || v > ci[k][1], say = (name, k, v) => `${name}은 평소와 <b>${out(k, v) ? '다르다' : '구별되지 않는다'}</b>`;
      vd = `${ci.E < 12 ? `<span class="warn">사례가 ${ci.E}개뿐이라 약한 근거다.</span> ` : ''}판정(사례 ${ci.E}개 기준): ${say('중앙값', 'med', base.q50[d])}, ${say('나쁜 5% 경계', 'q05', base.q05[d]).replace('경계은', '경계는')}, ${say('오를 확률', 'up', base.up[d])}.`;
    }
    $('verdict').innerHTML = vd;
    fan($('ca'), d);
    $('bh').textContent = `${d}거래일 뒤의 분포 (막대는 시뮬레이션), 세로 점선은 나쁜 5% 경계`;
    hist($('cb'), d);
    eras(d);
    riskTable(d, heavy);
    if (V3) V3.day(d);
  }
  function pickDay(d) {
    selD = d;
    panel(false);
    clearTimeout(ciTimer);
    ciTimer = setTimeout(panel, 220);
  }
  function riskTable(d, heavy) {
    const on = R.A === PF;
    $('rh').hidden = $('risk').hidden = $('divline').hidden = !on;
    if (!on) return;
    if (!R.risk.has(d)) { if (!heavy) return; R.risk.set(d, [E.decompose(PF, R.mcRaw, d), E.decompose(PF, R.chkRaw, d)]); }
    const [c, b] = R.risk.get(d), net = PF.parts.reduce((s, q) => s + q.w * 100, 0);
    $('rh').textContent = `${d}거래일 뒤, 나쁜 5% 경로에서 어디서 잃나 (시뮬레이션)`;
    $('risk').innerHTML = '<tr><th>자리</th><th>비중</th><th>혼자일 때<br>나쁜 5% 평균</th><th>묶음이 나쁠 때<br>기여</th><th>평소<br>기여</th></tr>'
      + PF.parts.map((q, i) => `<tr><td>${esc(q.a.name)}</td><td>${sg(q.w * 100, 0)}%</td><td>${pct(c.solo[i])}</td><td class="me ${cls(c.c[i])}">${pct(c.c[i])}</td><td>${pct(b.c[i])}</td></tr>`).join('')
      + `<tr><td><b>묶음</b></td><td>${sg(net, 0)}%</td><td>${pct(c.sumSolo)}</td><td class="me">${pct(c.es)}</td><td>${pct(b.es)}</td></tr>`;
    const f = x => (x === x ? `${(x * 100).toFixed(0)}%` : '–'), gap = (c.div - b.div) * 100;
    $('divline').innerHTML = `분산 효과(헤지 포함): 자리를 따로 들면 나쁜 5% 평균의 합이 ${pct(c.sumSolo)}, 묶으면 ${pct(c.es)}로 <b>${f(c.div)} 줄어든다</b>. 평소에는 ${f(b.div)} 줄어든다. `
      + (gap !== gap ? '' : gap < -5 ? '<span class="warn">이 조건에서는 분산이 평소보다 덜 듣는다.</span>' : gap > 5 ? '이 조건에서는 분산이 평소보다 더 잘 듣는다.' : '분산이 듣는 정도는 평소와 비슷하다.');
  }
  function eras(d) {
    const { an, pool, H } = R, D = E.D.dates, y1 = D[E.n - 1].slice(0, 4);
    $('era').innerHTML = '<tr><th>시기</th><th>사례</th><th>날</th><th>중앙값</th><th>오를 확률</th></tr>' + [['2005~2011', '2005', '2012'], ['2012~2018', '2012', '2019'], [`2019~${y1}`, '2019', '9999']].map(([name, a, b]) => {
      const v = [], ep = new Set();
      if (an) for (let i = 0; i < an.N; i++) { const t = D[an.days[i]]; if (t >= a && t < b) { v.push(Math.expm1(an.cum[i * (H + 1) + d]) * 100); ep.add(pool.epi[i]); } }
      v.sort((p, q) => p - q);
      return `<tr><td>${name}</td><td>${ep.size}</td><td>${v.length}</td><td class="me">${v.length ? pct(v[Math.floor(0.5 * (v.length - 1))]) : '–'}</td><td>${v.length ? `${(v.filter(x => x > 0).length / v.length * 100).toFixed(0)}%` : '–'}</td></tr>`;
    }).join('');
  }
  // 같은 조건에서 다른 자산은 어땠나: 실제 사례 기준. 자산마다 나눠 계산해 화면이 멈추지 않게 한다
  function crossAsset(id) {
    const { H, pool } = R;
    const after = (a, days, epi0) => { const v = [], epi = []; for (let j = 0; j < days.length; j++) { const t = days[j] + a.lag; if (t + H <= E.n - 1) { v.push(Math.expm1(a.P[t + H] - a.P[t]) * 100); if (epi0) epi.push(epi0[j]); } } return { v: Float32Array.from(v), epi }; };
    const sum = v => { const s = Float32Array.from(v).sort(), q = f => s[Math.floor(f * (s.length - 1))]; let up = 0; for (const x of v) if (x > 0) up++; return { med: q(0.5), q05: q(0.05), up: up / v.length * 100 }; };
    const name = (a, i) => `<td><button class="pick" title="이 자산으로 보기">${esc(a.name)}</button></td>`;
    $('xh').textContent = `같은 조건, 다른 자산 (${H}거래일 뒤, 실제 사례 / 평소)`;
    $('xa').innerHTML = '<tr><th>자산</th><th>중앙값</th><th>오를 확률</th><th>나쁜 5% 경계</th><th>다름</th></tr>' + A.map((a, i) => `<tr data-i="${i}" class="${i === st.a ? 'on' : ''}">${name(a)}<td colspan="4" class="soft">${a === PF && !PF.parts.length ? '비어 있음' : '계산 중'}</td></tr>`).join('');
    let i = 0;
    const step = () => {
      if (id !== runId || i >= A.length) return;
      const a = A[i], tr = document.querySelector(`#xa tr[data-i="${i}"]`);
      if (!(a === PF && !PF.parts.length)) {
        const key = `${a.k}:${H}`, { v, epi } = after(a, pool.days, pool.epi);
        if (!b2.has(key)) b2.set(key, sum(after(a, E.allDays).v));
        if (!v.length) tr.innerHTML = `${name(a)}<td colspan="4" class="soft">결과 없음</td>`;
        else {
          const s = sum(v), b = b2.get(key), ci = SimEngine.clusterCI(v, epi, 300, 5 + i), diff = ci && (b.med < ci.med[0] || b.med > ci.med[1]), say = !ci ? '사례가 적어 판정 못 함' : diff ? '중앙값이 평소와 다르다' : '평소와 구별되지 않는다';
          tr.innerHTML = `${name(a)}<td><b class="${cls(s.med)}">${pct(s.med)}</b> <small>/ ${pct(b.med)}</small></td><td><b>${s.up.toFixed(0)}%</b> <small>/ ${b.up.toFixed(0)}%</small></td>
            <td><b>${pct(s.q05)}</b> <small>/ ${pct(b.q05)}</small></td><td><span class="sdot${diff ? ' on' : ''}" role="img" aria-label="${say}" title="${say}"></span></td>`;
        }
      }
      i++;
      setTimeout(step, 0);
    };
    setTimeout(step, 0);
  }

  // ── 평면 그림 둘 ──
  const FONT = '21px "Pretendard Variable", Pretendard, -apple-system, sans-serif';
  function fan(cv, mark) {
    const { mc: a, an, base: b, H } = R, c = cv.getContext('2d'), W = cv.width, Hh = cv.height, L = 82, Rr = 16, T = 14, Bm = 40, col = { c1: css('--c1'), c2: css('--c2'), c3: css('--c3'), text: css('--text'), muted: css('--muted'), line: css('--line') };
    c.clearRect(0, 0, W, Hh);
    let lo = 0, hi = 0;
    for (let d = 1; d <= H; d++) { lo = Math.min(lo, a.q05[d], b.q05[d], an ? an.q05[d] : 0); hi = Math.max(hi, a.q95[d], b.q95[d], an ? an.q95[d] : 0); }
    const pad = (hi - lo) * 0.1;
    lo -= pad; hi += pad;
    const X = d => L + (W - L - Rr) * d / H, Y = v => T + (Hh - T - Bm) * (1 - (v - lo) / (hi - lo));
    c.font = FONT; c.textBaseline = 'middle';
    for (const v of [lo + (hi - lo) * 0.08, 0, hi - (hi - lo) * 0.08]) {
      c.strokeStyle = v === 0 ? col.muted : col.line; c.lineWidth = 1;
      c.beginPath(); c.moveTo(L, Y(v)); c.lineTo(W - Rr, Y(v)); c.stroke();
      c.fillStyle = col.muted; c.textAlign = 'right';
      c.fillText(pct(v, 0), L - 10, Y(v));
    }
    const band = (p, q, alpha) => {
      c.beginPath();
      for (let d = 0; d <= H; d++) c.lineTo(X(d), Y(q[d]));
      for (let d = H; d >= 0; d--) c.lineTo(X(d), Y(p[d]));
      c.closePath(); c.globalAlpha = alpha; c.fillStyle = col.c1; c.fill(); c.globalAlpha = 1;
    };
    const ln = (q, color, w, dash) => {
      c.beginPath(); c.setLineDash(dash ? [8, 7] : []); c.strokeStyle = color; c.lineWidth = w;
      for (let d = 0; d <= H; d++) c.lineTo(X(d), Y(q[d]));
      c.stroke(); c.setLineDash([]);
    };
    band(a.q05, a.q95, 0.2);
    band(a.q25, a.q75, 0.3);
    ln(a.q50, col.text, 3);
    for (const k of ['q05', 'q50', 'q95']) ln(b[k], col.c2, 2, true);
    if (an) for (const k of ['q05', 'q50', 'q95']) ln(an[k], col.c3, 2.5);
    c.strokeStyle = col.text; c.lineWidth = 1.5;
    c.beginPath(); c.moveTo(X(mark), T); c.lineTo(X(mark), Hh - Bm); c.stroke();
    c.fillStyle = col.muted; c.textAlign = 'center';
    for (const d of [0, Math.round(H / 2), H]) c.fillText(d ? `${d}일` : '지금', clamp(X(d), L + 24, W - Rr - 24), Hh - 18);
  }
  function hist(cv, d) {
    const { mc: a, base: b, lo, hi, H } = R, c = cv.getContext('2d'), W = cv.width, Hh = cv.height, L = 20, Rr = 20, T = 14, Bm = 40, nb = 40;
    c.clearRect(0, 0, W, Hh);
    const cnt = s => {
      const h = new Float32Array(nb);
      for (let p = 0; p < s.N; p++) { const k = Math.floor((Math.expm1(s.cum[p * (H + 1) + d]) * 100 - lo) / (hi - lo) * nb); if (k >= 0 && k < nb) h[k] += 1 / s.N; }
      return h;
    };
    const ha = cnt(a), hb = cnt(b), mx = Math.max(...ha, ...hb) * 1.08, up = css('--up'), dn = css('--down'), muted = css('--muted');
    const X = v => L + (W - L - Rr) * (v - lo) / (hi - lo), Y = m => T + (Hh - T - Bm) * (1 - m / mx), bw = (W - L - Rr) / nb;
    for (let k = 0; k < nb; k++) {
      const v = lo + (k + 0.5) / nb * (hi - lo);
      c.fillStyle = v >= 0 ? up : dn;
      c.globalAlpha = v < a.q05[d] ? 1 : 0.55;
      c.fillRect(L + k * bw + 1, Y(ha[k]), bw - 2, Hh - Bm - Y(ha[k]));
    }
    c.globalAlpha = 1;
    c.beginPath(); c.strokeStyle = css('--c2'); c.lineWidth = 2; c.setLineDash([8, 7]);
    for (let k = 0; k < nb; k++) { c.lineTo(L + k * bw, Y(hb[k])); c.lineTo(L + (k + 1) * bw, Y(hb[k])); }
    c.stroke();
    c.strokeStyle = css('--text'); c.lineWidth = 1.5;
    c.beginPath(); c.moveTo(X(a.q05[d]), T); c.lineTo(X(a.q05[d]), Hh - Bm); c.stroke();
    c.setLineDash([]);
    c.strokeStyle = muted;
    c.beginPath(); c.moveTo(X(0), T); c.lineTo(X(0), Hh - Bm); c.stroke();
    c.font = FONT; c.textBaseline = 'middle'; c.fillStyle = muted; c.textAlign = 'center';
    c.fillText(pct(lo, 0), L + 30, Hh - 18); c.fillText('0%', X(0), Hh - 18); c.fillText(pct(hi, 0), W - Rr - 30, Hh - 18);
  }

  // ── 조작 (한 번만 건다. '다시 받기' 때는 자료만 바뀐다) ──
  function bind() {
    if (bound) return;
    bound = true;
    const seg = (id, key) => $(id).addEventListener('click', e => { const b = e.target.closest('button'); if (!b || !E) return; st[key] = +b.dataset.v; press(id, x => x === b); run(); });
    seg('hz', 'H'); seg('np', 'N');
    $('asset').addEventListener('change', e => { st.a = +e.target.value; run(); });
    $('again').addEventListener('click', () => { st.seed += 1; run(); });
    $('day').addEventListener('input', e => { if (R) pickDay(clamp(+e.target.value, 1, R.H)); });
    $('presets').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; st.preset = +b.dataset.i; st.conds = PRESETS[st.preset][1](); renderConds(); run(); });
    $('add').addEventListener('click', () => { st.conds.push({ k: 'vix', op: 'near' }); st.preset = -1; renderConds(); run(); });
    let typing = 0;
    $('conds').addEventListener('click', e => { if (!e.target.classList.contains('x')) return; st.conds.splice(+e.target.closest('.scond').dataset.i, 1); st.preset = -1; renderConds(); run(); });
    $('conds').addEventListener('input', e => {
      const c = st.conds[+e.target.closest('.scond').dataset.i], v = e.target.value, has = k => e.target.classList.contains(k), now = () => +E.VAR[c.k].now.toFixed(E.VAR[c.k].dec);
      if (has('k')) { c.k = v; if (c.op !== 'near') c.x = now(); }
      else if (has('op')) { c.op = v; if (v !== 'near' && c.x == null) c.x = now(); }
      else { if (v === '' || Number.isNaN(+v)) return; c.x = +v; }
      st.preset = -1;
      clearTimeout(typing);
      if (has('val')) { press('presets', () => false); typing = setTimeout(run, 350); } else { renderConds(); run(); }
    });
    $('xa').addEventListener('click', e => { const tr = e.target.closest('tr[data-i]'); if (!tr) return; st.a = +tr.dataset.i; $('asset').value = st.a; run(); });
    $('ltab').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; press('ltab', x => x === b); $('pane-pf').hidden = b.dataset.t !== 'pf'; $('pane-cond').hidden = b.dataset.t !== 'cond'; });
    $('pfpre').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; st.pfPreset = +b.dataset.i; st.w = { ...PF_PRE[st.pfPreset][1] }; pfChanged(); renderPf(); run(); });
    let pfTimer = 0;
    $('pfw').addEventListener('input', e => {
      const k = e.target.dataset.k, v = +e.target.value;
      if (!k || Number.isNaN(v)) return;
      st.w[k] = clamp(v, -300, 300);
      st.pfPreset = -1;
      press('pfpre', () => false);
      pfChanged();
      clearTimeout(pfTimer);
      pfTimer = setTimeout(run, 350);
    });
    $('cams').addEventListener('click', e => { const b = e.target.closest('button'); if (b && V3) V3.setCam(b.dataset.c); });
    document.addEventListener('themechange', () => panel(false));
  }
  async function load3d() {
    if (V3) return;
    try {
      const m = await import($('sim3d').href);
      V3 = m.create({ view: $('view'), labels: $('labels'), onDay: pickDay, onCam: name => press('cams', b => b.dataset.c === name), pct, num });
    } catch (e) {
      console.warn('3D 를 그릴 수 없어 숫자 판만 보인다:', e);
      $('view').classList.add('flat');
      $('cams').hidden = true;
    }
  }

  MU.page(async () => {
    MU.shell('sim');
    MU.auto(false);          // 고른 것과 그림을 잃지 않게: 새 데이터가 와도 스스로 다시 그리지 않고 알림만 띄운다
    let D, K;
    try { [D, K] = await Promise.all([MU.get('sim.json'), MU.get('sim_knn.json')]); } catch (e) { if (!R) { $('empty').hidden = false; $('empty').textContent = '자료를 받지 못했다.'; } return MU.fail(e); }      // 이미 그린 것이 있으면 그대로 둔다
    MU.built(D.built);
    if (K.asof !== D.asof) throw new Error('두 자료의 날짜가 다르다(배포가 바뀌는 중일 수 있다)');
    E = SimEngine.create(D, SimEngine.decodeKnn(K.b64));
    baseCache.clear(); b2.clear();
    const ks = ['px:spx', 'px:tlt', 'px:gold', 'px:kospi'], inv = ks.map(k => 1 / E.assets.find(a => a.k === k).vol), tot = inv.reduce((a, b) => a + b, 0);
    PF_PRE[3][1] = Object.fromEntries(ks.map((k, i) => [k, Math.round(inv[i] / tot * 100)]));
    if (!bound) restore();
    pfBuild();
    $('asset').innerHTML = A.map((a, i) => `<option value="${i}"${i === st.a ? ' selected' : ''}>${esc(a.name)}</option>`).join('');
    bind();
    press('hz', b => +b.dataset.v === st.H); press('np', b => +b.dataset.v === st.N); press('ltab', b => (b.dataset.t === 'pf') === !$('pane-pf').hidden);
    renderConds();
    renderPf();
    await load3d();
    if (!V3) { $('empty').textContent = '이 기기에서는 3D 를 그릴 수 없어 숫자만 보인다.'; $('empty').hidden = false; }
    run();
  });
  // 시험과 점검용(tests/, 브라우저 대조)
  window.__sim = { st, run, renderConds, renderPf, pfChanged, get E() { return E; }, get R() { return R; }, get PF() { return PF; }, get V3() { return V3; }, PRESETS, PF_PRE };
})();
