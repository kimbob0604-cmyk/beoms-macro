// 금리 데스크: 곡선, 내재 정책금리 경로, 입찰, 일정, 나우캐스트. 재료는 build_desk.py(rates.json)
MU.page(async () => {
  MU.shell('rates');
  const { num, esc, pm, md } = MU;
  let D;
  try { D = await MU.get('rates.json'); } catch (e) { return MU.fail(e); }
  MU.built(D.built);
  const $ = id => document.getElementById(id);
  const bp = (a, b) => a == null || b == null ? null : Math.round((a - b) * 100);
  const bpTxt = v => v == null ? '<span class="muted">–</span>' : `<span class="${MU.sgn(v)}">${v > 0 ? '+' : ''}${v}bp</span>`;
  const none = (id, title, why) => { $(id).innerHTML = `<h2>${title}</h2><div class="dk-wait">자료 없음 — ${why}</div>`; };
  // 카드 하나가 깨져도 나머지는 그린다
  const card = (id, title, fn) => { try { fn(); } catch (e) { console.error(id, e); none(id, title, `그리다 멈췄다(${esc(e.message)})`); } };

  // 선 그림: 값 배열 여러 개를 같은 축에
  function lines(xs, sets, { W = 520, H = 230, ref, fmt = v => num(v, 2) } = {}) {
    const all = sets.flatMap(s => s.v).concat(ref == null ? [] : [ref]).filter(v => v != null);
    const lo = Math.min(...all), hi = Math.max(...all), pad = (hi - lo || 1) * 0.12, a = lo - pad, b = hi + pad;
    const L = 40, R = 10, T = 10, B = 24, x = i => L + i / Math.max(1, xs.length - 1) * (W - L - R), y = v => T + (b - v) / (b - a) * (H - T - B);
    const ticks = [0, 1, 2, 3].map(i => a + (b - a) * (i + 0.5) / 4);
    const path = s => { let out = '', pen = false; s.v.forEach((v, i) => { if (v == null) { pen = false; return; } out += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true; }); return out; };
    const every = Math.ceil(xs.length / 11);
    return `<svg class="dk-chart" viewBox="0 0 ${W} ${H}" role="img">
      ${ticks.map(t => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"/><text class="ax" x="${L - 5}" y="${y(t) + 3}" text-anchor="end">${fmt(t)}</text>`).join('')}
      ${xs.map((t, i) => i % every ? '' : `<text class="ax" x="${x(i)}" y="${H - 7}" text-anchor="middle">${esc(t)}</text>`).join('')}
      ${ref == null ? '' : `<line class="ref" x1="${L}" x2="${W - R}" y1="${y(ref)}" y2="${y(ref)}"/>`}
      ${sets.slice().reverse().map(s => `<path class="${s.cls}" d="${path(s)}"/>`).join('')}
      ${sets[0].v.map((v, i) => v == null ? '' : `<circle class="pt" cx="${x(i)}" cy="${y(v)}" r="2.2"><title>${esc(xs[i])} ${fmt(v)}</title></circle>`).join('')}</svg>`;
  }
  const key = items => `<div class="dk-key">${items.map(([cls, t]) => `<span><i class="${cls}"></i>${esc(t)}</span>`).join('')}</div>`;

  const C = D.curve, P = D.path, A = D.auctions, N = D.nowcast, CAL = D.calendar || [];
  const t10 = C.tenors.find(t => t.k === '10y'), t2 = C.tenors.find(t => t.k === '2y');
  const s210 = C.spreads.find(s => s.k === '2s10s');
  const stepWord = v => v == null ? '–' : Math.abs(v) < 0.25 ? '동결' : `${v > 0 ? '인상' : '인하'} ${num(Math.abs(v), 1)}회분`;

  // ── 결론 ──
  card('lead', '지금', () => {
    const today = new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' });
    const next = CAL.filter(e => e.kind === '발표' || !/^Bill/.test(e.title)).slice(0, 4);
    const weak = A ? A.coupon.filter(r => r.btc_avg != null && r.btc < r.btc_avg && r.dealer > r.dealer_avg).slice(0, 2) : [];
    $('lead').innerHTML = `<h2>지금 <span class="small muted">곡선 ${esc(md(C.day))} 마감${P ? `, 선물 ${esc(md(P.day))}` : ''}</span></h2><div class="dk-lead">
      <p><b>곡선.</b> 10년 <b>${num(t10.now)}%</b>(1주 ${bpTxt(bp(t10.now, t10.w1))}, 1달 ${bpTxt(bp(t10.now, t10.m1))}), 2년 <b>${num(t2.now)}%</b>(1주 ${bpTxt(bp(t2.now, t2.w1))}).
        ${s210 ? `10년 − 2년 <b>${pm(s210.now, 0, 'bp')}</b>${s210.pct5y == null ? '' : `, 최근 5년 가운데 ${s210.pct5y}번째 백분위`}${s210.inverted_days ? `, ${s210.inverted_days}거래일째 역전` : ''}.` : ''}</p>
      ${P ? `<p><b>정책 경로.</b> 연방기금 선물은 ${esc(P.far)}까지 지금(EFFR ${num(P.effr)}%)보다 <b>${stepWord(P.steps_far)}</b>을 가격에 넣었다${P.steps_far_w1 == null ? '' : ` (1주 전 ${stepWord(P.steps_far_w1)})`}.
        경로의 꼭대기는 ${esc(P.peak.ym)} ${num(P.peak.v)}%.</p>` : '<p><b>정책 경로.</b> <span class="muted">자료 없음</span></p>'}
      ${A ? `<p><b>입찰.</b> ${weak.length ? weak.map(r => `${esc(md(r.date))} ${esc(r.tenor)} 입찰은 응찰률 ${num(r.btc)}배(직전 ${r.n_prev}회 평균 ${num(r.btc_avg)}배), 딜러 인수 ${num(r.dealer, 1)}%(평균 ${num(r.dealer_avg, 1)}%)로 약했다`).join('. ') + '.' : '최근 이표채 입찰에서 응찰률이 평균을 밑돌고 딜러 인수가 평균을 넘은 것은 없다.'}</p>` : ''}
      <p><b>일정.</b> ${next.length ? next.map(e => `${esc(md(e.date))}${e.date === today ? '(오늘)' : ''} ${esc(e.title)}`).join(', ') : '<span class="muted">3주 안에 잡힌 주요 일정 자료 없음</span>'}</p></div>`;
  });

  // ── 곡선 ──
  card('curve', '국채 수익률 곡선', () => {
    const xs = C.tenors.map(t => t.name), set = (k, cls) => ({ cls, v: C.tenors.map(t => t[k]) });
    $('curve').innerHTML = `<h2>국채 수익률 곡선 <span class="small muted">${esc(md(C.day))}</span></h2>
      ${lines(xs, [set('now', 'now'), set('w1', 'w1'), set('m1', 'm1'), set('y1', 'y1')])}
      ${key([['', '지금'], ['w1', '1주 전'], ['m1', '1달 전'], ['y1', '1년 전']])}
      <div class="scroll-x"><table class="tbl"><thead><tr><th>만기</th><th>지금</th><th>하루</th><th>1주</th><th>1달</th><th>1년</th></tr></thead>
      <tbody>${C.tenors.map(t => `<tr><td>${esc(t.name)}</td><td class="b">${num(t.now)}%</td><td>${bpTxt(bp(t.now, t.d1))}</td><td>${bpTxt(bp(t.now, t.w1))}</td><td>${bpTxt(bp(t.now, t.m1))}</td><td>${bpTxt(bp(t.now, t.y1))}</td></tr>`).join('')}</tbody></table></div>
      <p class="note">미 재무부가 매일 내는 액면 수익률(par yield). ${esc(C.from.slice(0, 4))}년부터 쌓았다. 하루 늦게 들어온다.</p>`;
  });

  // ── 정책 경로 ──
  card('path', '내재 정책금리 경로', () => {
    if (!P) return none('path', '내재 정책금리 경로', '연방기금 선물 월물을 받지 못했다');
    const xs = P.months.map(m => `${+m.ym.slice(5)}월`);
    $('path').innerHTML = `<h2>내재 정책금리 경로 <span class="small muted">${esc(md(P.day))}</span></h2>
      ${lines(xs, [{ cls: 'now', v: P.months.map(m => m.now) }, { cls: 'w1', v: P.months.map(m => m.w1) }], { ref: P.effr, fmt: v => num(v, 2) })}
      ${key([['', '지금'], ['w1', `1주 전(${md(P.w1 || '')})`], ['ref', `지금 EFFR ${num(P.effr)}%`]])}
      <div class="scroll-x"><table class="tbl"><thead><tr><th>달</th><th>내재 금리</th><th>EFFR 대비</th><th>하루</th><th>1주</th></tr></thead>
      <tbody>${P.months.filter((m, i) => i % 2 === 0 || i === P.months.length - 1).map(m => `<tr><td>${esc(m.ym)}</td><td class="b">${num(m.now, 3)}%</td><td>${bpTxt(bp(m.now, P.effr))}</td><td>${bpTxt(bp(m.now, m.d1))}</td><td>${bpTxt(bp(m.now, m.w1))}</td></tr>`).join('')}</tbody></table></div>
      <p class="note">100 − 연방기금 선물 가격 = 그 달 평균 연방기금금리에 대한 시장 가격. 한 번 = ${0.25}%p 로 셌다. 회의 날짜별 확률이 아니라 달 평균이다. 야후 시세라 15분쯤 늦다.</p>`;
  });

  // ── 구간 스프레드 ──
  card('spreads', '구간 스프레드', () => {
    $('spreads').innerHTML = `<h2>구간 스프레드</h2><div class="scroll-x"><table class="tbl"><thead><tr><th>구간</th><th>지금</th><th>1주</th><th>1달</th><th>1년</th><th>5년 백분위</th><th>최근 2년</th></tr></thead>
      <tbody>${C.spreads.map(s => `<tr><td>${esc(s.name)}</td><td class="b">${pm(s.now, 0, 'bp')}</td><td>${bpTxt(s.w1 == null ? null : Math.round(s.now - s.w1))}</td><td>${bpTxt(s.m1 == null ? null : Math.round(s.now - s.m1))}</td>
        <td>${bpTxt(s.y1 == null ? null : Math.round(s.now - s.y1))}</td><td>${s.pct5y == null ? '–' : s.pct5y}</td><td>${MU.spark(s.hist.v, 120, 24)}</td></tr>`).join('')}</tbody></table></div>
      <p class="note">백분위가 낮을수록 곡선이 평평하거나 역전된 쪽이다. 변화는 bp 차이.</p>`;
  });

  // ── 입찰 ──
  card('auctions', '국채 입찰', () => {
    if (!A) return none('auctions', '국채 입찰', '입찰 결과를 받지 못했다');
    const cmp = (v, avg, goodHigh) => avg == null || v == null ? '' : `<small class="${(v > avg) === goodHigh ? '' : 'down'}">평균 ${num(avg, v > 10 ? 1 : 2)}</small>`;
    $('auctions').innerHTML = `<h2>국채 입찰 <span class="small muted">이표채 최근 ${A.coupon.length}건</span></h2>
      <div class="scroll-x"><table class="tbl dk-tbl"><thead><tr><th>날짜</th><th>종목</th><th>규모(십억달러)</th><th>낙찰 금리</th><th>응찰률(배)</th><th>간접 %</th><th>직접 %</th><th>딜러 %</th></tr></thead>
      <tbody>${A.coupon.map(r => `<tr><td>${esc(md(r.date))}</td><td>${esc(r.tenor)}<small>${esc(r.term)}</small></td><td>${num(r.offer, 0)}</td><td>${r.high == null ? '–' : num(r.high, 3) + (r.type === 'FRN' ? '%p' : '%')}</td>
        <td class="b">${num(r.btc)}${cmp(r.btc, r.btc_avg, true)}</td><td>${num(r.indirect, 1)}${cmp(r.indirect, r.indirect_avg, true)}</td><td>${num(r.direct, 1)}</td><td>${num(r.dealer, 1)}${cmp(r.dealer, r.dealer_avg, false)}</td></tr>`).join('')}</tbody></table></div>
      <p class="note">작은 글씨 = 같은 만기 직전 6회 평균. 응찰률과 간접 낙찰이 평균보다 낮거나 딜러 인수가 평균보다 높으면 붉게 적는다(수요가 약한 쪽). 꼬리(낙찰 금리 − 입찰 직전 시장 금리)는 직전 시장 금리를 받을 곳이 없어 싣지 못했다.
        ${A.bills ? `단기채(Bill) 최근 ${A.bills.n}건 평균: 응찰률 ${num(A.bills.btc)}배, 간접 ${num(A.bills.indirect, 1)}%.` : ''} 출처 TreasuryDirect, ${esc(A.from)}부터 ${A.n}건.</p>`;
  });

  // ── 일정 ──
  card('calendar', '앞으로 3주', () => {
    const today = new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' });
    const hasRel = CAL.some(e => e.kind === '발표');
    $('calendar').innerHTML = `<h2>앞으로 3주</h2>${CAL.length ? `<ul class="dk-cal">${CAL.map(e => `<li class="${e.date === today ? 'today' : ''}"><span class="d">${esc(md(e.date))} ${'일월화수목금토'[new Date(e.date + 'T00:00:00').getDay()]}</span><span class="k">${esc(e.kind)}</span><span>${esc(e.title)}${e.note && e.kind === '입찰' ? ` <span class="muted">${esc(e.note)}</span>` : ''}</span></li>`).join('')}</ul>` : '<div class="dk-wait">자료 없음</div>'}
      <p class="note">날짜는 미국 기준. 입찰은 TreasuryDirect 공고, 발표는 FRED 발표 일정에서 고른 것이다.${hasRel ? '' : ' 발표 일정은 아직 받지 못했다.'} FOMC 날짜와 발표 시각, 시장 예상치는 받을 곳이 없어 싣지 못했다.</p>`;
  });

  // ── 나우캐스트 ──
  card('nowcast', '나우캐스트', () => {
    if (!N || !N.rows.length) return none('nowcast', '나우캐스트', '클리블랜드 연은 자료를 받지 못했다');
    const g = N.gdpnow;
    $('nowcast').innerHTML = `<h2>나우캐스트</h2><div class="scroll-x"><table class="tbl dk-tbl"><thead><tr><th>지표</th><th>지금 추정</th><th>1주 전</th><th>기간 첫 추정</th></tr></thead>
      <tbody>${N.rows.map(r => `<tr><td>${esc(r.name)}<small>${esc(r.period)}</small></td><td class="b">${num(r.now)}%<small>${esc(md(r.day))}</small></td><td>${r.w1 == null ? '–' : num(r.w1) + '%'}</td><td>${r.first == null ? '–' : num(r.first) + '%'}<small>${esc(md(r.first_day || ''))}</small></td></tr>`).join('')}
      ${g ? `<tr><td>실질 GDP (GDPNow)<small>${esc(g.quarter || '')} 시작 분기, 전기비 연율</small></td><td class="b">${num(g.now)}%<small>${esc(md(g.day))}</small></td><td>${g.prev == null ? '–' : num(g.prev) + '%'}</td><td class="muted small">${g.days}일치 쌓임</td></tr>` : ''}</tbody></table></div>
      <p class="note">물가는 클리블랜드 연은이 매일 고쳐 내는 추정(유가와 휘발유값에 민감하다), GDP 는 애틀랜타 연은 GDPNow. 발표 전까지 매일 바뀌므로 그날 값을 쌓아 둔다. 뉴욕 연은 나우캐스트는 받을 주소를 찾지 못했다.</p>`;
  });

  card('surf', '수익률 곡선 면', () => MU.surf('surf', '수익률 곡선 면', D.surface, { unit: '%p', lvl: '%', what: '곡선 전체가 언제 들렸고 언제 역전됐다가 풀렸나.', red: '역전(2년 > 10년)', blue: '정상(10년 > 2년)' }));

  $('foot').textContent = `곡선 ${C.day} · 선물 ${P ? P.day : '없음'} · build_desk.py`;
});
