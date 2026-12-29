// 변동성·자금흐름: 옵션 만기 구조와 기울기(그날 뜬 체인), ETF 발행주식수로 본 흐름. 재료는 build_desk.py(snap.json)
MU.page(async () => {
  MU.shell('vol');
  const { num, esc, pm, md } = MU;
  let D;
  try { D = await MU.get('snap.json'); } catch (e) { return MU.fail(e); }
  MU.built(D.built);
  const $ = id => document.getElementById(id);
  const V = D.vol, E = D.etf;
  const NAMES = { SPY: 'S&P500 (SPY)', QQQ: '나스닥100 (QQQ)' };
  const v1 = x => x == null ? '<span class="muted">–</span>' : num(x, 1);

  function chart(s) {
    const W = 520, H = 210, L = 36, R = 10, T = 10, B = 24, t = s.terms.filter(r => r.days >= 5);        // 만기 직전 것은 값이 튀어 그림에서 뺀다(표에는 있다)
    const all = t.flatMap(r => [r.atm, r.put95, r.call105]).filter(x => x != null), lo = Math.min(...all), hi = Math.max(...all), pad = (hi - lo || 1) * 0.12, a = lo - pad, b = hi + pad;
    const xmax = Math.sqrt(Math.max(...t.map(r => r.days))), x = d => L + Math.sqrt(d) / xmax * (W - L - R), y = v => T + (b - v) / (b - a) * (H - T - B);
    const line = (k, cls) => `<path class="${cls}" d="${t.filter(r => r[k] != null).map((r, i) => `${i ? 'L' : 'M'}${x(r.days).toFixed(1)},${y(r[k]).toFixed(1)}`).join('')}"/>`;
    const ticks = [0, 1, 2, 3].map(i => a + (b - a) * (i + 0.5) / 4);
    return `<svg class="dk-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(s.sym)} 만기 구조">
      ${ticks.map(v => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text class="ax" x="${L - 5}" y="${y(v) + 3}" text-anchor="end">${num(v, 0)}</text>`).join('')}
      ${[7, 30, 90, 180, 365].filter(d => Math.sqrt(d) <= xmax).map(d => `<text class="ax" x="${x(d)}" y="${H - 7}" text-anchor="middle">${d}일</text>`).join('')}
      ${line('put95', 'w1')}${line('call105', 'm1')}${line('atm', 'now')}
      ${t.map(r => `<circle class="pt" cx="${x(r.days)}" cy="${y(r.atm)}" r="2.2"><title>${esc(r.expiry)} 등가격 ${num(r.atm, 1)}%</title></circle>`).join('')}</svg>
      <div class="dk-key"><span><i></i>등가격</span><span><i class="w1"></i>풋 95%</span><span><i class="m1"></i>콜 105%</span></div>`;
  }

  // ── 결론 ──
  const lead = [];
  if (V) for (const s of V.syms) {
    const shape = s.slope == null ? '' : s.slope > 0.5 ? '먼 만기가 더 높다(평소 모양)' : s.slope < -0.5 ? '<b>가까운 만기가 더 높다(지금 불안을 가격에 넣은 모양)</b>' : '만기별로 거의 같다';
    lead.push(`<p><b>${esc(NAMES[s.sym] || s.sym)}.</b> 1개월 등가격 변동성 <b>${v1(s.m1)}%</b>, 3개월 ${v1(s.m3)}%${s.slope == null ? '' : ` (차이 ${pm(s.slope, 1, '%p')}, ${shape})`}. 1개월 기울기(풋 95% − 콜 105%) <b>${v1(s.skew_m1)}%p</b>.</p>`);
  }
  if (E) {
    const mv = E.rows.filter(r => r.d1 != null).sort((a, b) => Math.abs(b.d1) - Math.abs(a.d1)).slice(0, 3);
    lead.push(mv.length ? `<p><b>자금 흐름.</b> 하루 새 가장 크게 움직인 곳: ${mv.map(r => `${esc(r.name)} ${pm(r.d1 / 1000, 2, '십억달러')}`).join(', ')}.</p>`
      : `<p><b>자금 흐름.</b> <span class="muted">오늘(${esc(md(E.to))}) 처음 떴다. 흐름은 이틀치가 쌓이는 다음 거래일부터 나온다.</span></p>`);
  }
  $('lead').innerHTML = !V && !E ? `<h2>지금</h2><div class="dk-wait">옵션 체인과 ETF 스냅샷을 아직 뜨지 못했다. 뉴욕 장이 끝난 뒤(한국 시각 아침 6시 이후) 첫 실행에서 뜬다. 아래 VIX 기간구조 면은 지금도 볼 수 있다.</div>`
    : `<h2>지금 <span class="small muted">${esc(md(D.asof))} 마감 뒤 뜬 것</span></h2><div class="dk-lead">${lead.join('') || '<p class="muted">자료 없음</p>'}</div>
    ${V ? `<p class="note">옵션 체인 ${V.days}일치(${esc(md(V.from))}부터). 지난 값과 견주는 백분위는 60일치가 쌓인 뒤에 붙인다.</p>` : ''}`;

  // ── 만기 구조 ──
  $('terms').innerHTML = !V ? '<section class="card"><h2>옵션 만기 구조</h2><div class="dk-wait">자료 없음 — 옵션 체인을 아직 뜨지 못했다</div></section>' : V.syms.map(s => `<section class="card"><h2>${esc(NAMES[s.sym] || s.sym)} 만기 구조 <span class="small muted">${esc(md(V.day))}</span></h2>
    <div class="grid2"><div>${chart(s)}</div>
    <div class="scroll-x"><table class="tbl"><thead><tr><th>만기</th><th>남은 날</th><th>등가격</th><th>풋 90%</th><th>풋 95%</th><th>콜 105%</th><th>기울기</th><th>풋÷콜 미결제</th></tr></thead>
    <tbody>${s.terms.map(r => `<tr><td>${esc(md(r.expiry))}</td><td>${r.days}</td><td class="b">${v1(r.atm)}</td><td>${v1(r.put90)}</td><td>${v1(r.put95)}</td><td>${v1(r.call105)}</td><td>${r.skew == null ? '–' : pm(r.skew, 1, '')}</td><td>${r.pc_oi == null ? '–' : num(r.pc_oi)}</td></tr>`).join('')}</tbody></table></div></div></section>`).join('');

  MU.surf('surf', '변동성 기간구조 면 (VIX)', D.surface, { unit: 'pt', what: '기간구조가 언제 뒤집혔고 얼마나 깊었나.', red: '뒤집힘(30일 > 3개월)', blue: '평소(3개월 > 30일)' });

  // ── ETF 흐름 ──
  const flow = v => v == null ? '<span class="muted">–</span>' : `<span class="${MU.sgn(v)}">${pm(v / 1000, 2, '')}</span>`;
  $('etf').innerHTML = !E ? '<h2>ETF 자금 흐름</h2><div class="dk-wait">자료 없음 — 발행주식수를 아직 뜨지 못했다</div>' : `<h2>ETF 자금 흐름 <span class="small muted">${E.days}일치, ${esc(md(E.from))}부터</span></h2>
    ${E.days < 2 ? '<div class="dk-wait">첫 장이다. 흐름(발행주식수 변화 × 기준가)은 다음 거래일부터 채워진다. 지금은 규모만 보인다.</div>' : ''}
    <div class="scroll-x"><table class="tbl"><thead><tr><th>ETF</th><th>순자산(십억달러)</th><th>발행주식수(백만)</th><th>하루 흐름</th><th>5일 흐름</th><th>20일 흐름</th><th>5일 주식수 변화</th></tr></thead>
    <tbody>${E.rows.map(r => `<tr><td>${esc(r.name)} <span class="muted small">${esc(r.sym)}</span></td><td>${r.aum == null ? '–' : num(r.aum, 1)}</td><td>${num(r.shares, 1)}</td><td>${flow(r.d1)}</td><td>${flow(r.d5)}</td><td>${flow(r.d20)}</td><td>${r.pct5 == null ? '<span class="muted">–</span>' : pm(r.pct5, 2)}</td></tr>`).join('')}</tbody></table></div>
    <p class="note">흐름 단위 십억달러. + 는 새로 설정되어 돈이 들어온 것, − 는 환매되어 나간 것이다. 가격이 오르내린 것은 흐름이 아니다.</p>`;

  $('how').innerHTML = `
    <p><b>변동성.</b> 야후가 주는 내재변동성은 금리와 배당 가정이 달라 긴 만기에서 콜이 부풀고 풋이 눌린다. 그래서 호가 중간값에서 직접 다시 풀었다. 콜과 풋 값이 같아지는 행사가에서 선도가격을 잡고, 그 선도가격 기준으로 계산한다. 할인 금리는 국채 1년.</p>
    <p><b>기울기.</b> 선도가격의 95% 풋 변동성에서 105% 콜 변동성을 뺀 값이다. 클수록 하락 쪽 보험이 비싸다. 마감 뒤 호가라 넓게 벌어진 행사가는 값이 튈 수 있다.</p>
    <p><b>왜 쌓는가.</b> 만기 × 행사가의 변동성 면과 ETF 발행주식수는 지난 날짜 것을 무료로 받을 곳이 없다. 하루 한 장씩 떠 두면 몇 달 뒤 "지금 기울기가 지난 반년 가운데 어디인가"를 물을 수 있다. 뜨는 것: SPY, QQQ 의 만기 11개 안팎, 현재가 ±25% 행사가.</p>`;
  $('foot').textContent = `기준일 ${D.asof} · build_desk.py`;
});
