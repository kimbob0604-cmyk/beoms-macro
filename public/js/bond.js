// 채권·유동성: 채권 공포·탐욕(미국·한국) · 과거 근거 · 미국 단기자금 표 · SOFR−IORB와 SRF · 준비금과 TGA · 재무부 현금 흐름
MU.page(async () => {
  MU.shell('bond');
  const { num, use, asof, esc, pm } = MU;
  let D;
  try { D = await MU.get('bond.json'); } catch (e) { return MU.fail(e); }
  MU.built(D.built);
  const $ = id => document.getElementById(id);
  const hide = id => { $(id).style.display = 'none'; };
  const ser = (o, name, x = {}) => ({ name, d: o.d, v: o.v, ...x });

  // 반원 계기판: 0~100, 왼쪽 공포(파랑) → 오른쪽 탐욕(빨강)
  function dial(v) {
    const cx = 100, cy = 100, R = 80, w = 22;
    const pt = (a, rr) => [cx - rr * Math.cos(a), cy - rr * Math.sin(a)];
    const arc = (a0, a1, col) => {
      const [x0, y0] = pt(a0, R), [x1, y1] = pt(a1, R), [x2, y2] = pt(a1, R - w), [x3, y3] = pt(a0, R - w);
      return `<path d="M${x0} ${y0} A${R} ${R} 0 0 1 ${x1} ${y1} L${x2} ${y2} A${R - w} ${R - w} 0 0 0 ${x3} ${y3}Z" fill="${col}"/>`;
    };
    const seg = [[0, 25, 'var(--down)', 1], [25, 45, 'var(--down)', .55], [45, 55, 'var(--c5)', .6], [55, 75, 'var(--up)', .55], [75, 100, 'var(--up)', 1]];
    const a = x => x / 100 * Math.PI;
    const [nx, ny] = pt(a(Math.max(0, Math.min(100, v))), R - 6);
    return `<svg viewBox="0 0 200 118" role="img" aria-label="공포·탐욕 ${v}">${seg.map(([s, e, c, o]) => `<g opacity="${o}">${arc(a(s), a(e), c)}</g>`).join('')}
      <line x1="${cx}" y1="${cy}" x2="${nx}" y2="${ny}" stroke="var(--text)" stroke-width="3" stroke-linecap="round"/><circle cx="${cx}" cy="${cy}" r="6" fill="var(--text)"/>
      <text x="14" y="114" font-size="10" fill="var(--muted)">공포</text><text x="186" y="114" font-size="10" fill="var(--muted)" text-anchor="end">탐욕</text></svg>`;
  }

  function side(id, X) {
    if (!X) return hide(id);
    const ago = Object.entries(X.ago).map(([k, v]) => `<div>${esc(k)}<b>${num(v, 1)}</b>${v == null ? '' : `<span class="${X.last - v > 0 ? 'up' : X.last - v < 0 ? 'down' : ''}">${X.last - v > 0 ? '▲' : X.last - v < 0 ? '▼' : ''} ${num(Math.abs(X.last - v), 1)}</span>`}</div>`).join('');
    $(id).innerHTML = `<h2>${esc(X.name)} 공포·탐욕 ${use('타이밍')} ${asof(X.date)}</h2>
      <p class="sub">높을수록 '탐욕' — 채권이 강하고(금리 하락) 시장이 안심한 상태. 10년 금리 ${num(X.y10, 3)}%.</p>
      <div class="fgw">${dial(X.last)}<div class="fgv"><b>${num(X.last, 1)}</b><span class="lab">${esc(X.label)}</span>
        <div class="sub2">재료 ${Object.keys(X.parts).length}개의 최근 3년 분위 평균</div></div></div>
      <div class="ago">${ago}</div>
      <div class="merit"><span style="white-space:nowrap">가격 메리트</span> <b>${num(X.merit, 1)}</b> <span class="tag">${esc(X.merit_label || '–')}</span><span class="small muted">10년 금리가 최근 5년 중 어디인가 — 높을수록 싸다</span></div>
      ${MU.parts(X.parts)}
      <div class="ch"></div>`;
    MChart.line($(id).querySelector('.ch'), { series: [ser(X.series, '공포·탐욕'), ser(X.y10s, '10년 금리', { axis: 'r', color: 'var(--c5)', width: 1.1 })], hlines: [{ y: 25, label: '공포 25' }, { y: 75, label: '탐욕 75' }], dec: 0, decR: 2, height: 200 });
  }
  side('us', D.us);
  side('kr', D.kr);

  // 과거 근거: 공포·탐욕 구간에 새로 들어간 날 뒤 10년 금리 변화
  (function ev() {
    const rows = [['미국', D.us], ['한국', D.kr]].filter(([, x]) => x);
    if (!rows.length) return hide('ev');
    const HZ = ['1개월', '3개월', '6개월'];
    // 금리는 내릴수록 채권에 좋다 → 평균이 기준보다 낮을 때 빨강. 구간이 기준을 벗어날 때만 색을 칠한다(규칙은 evstat.py)
    const cell = x => (x.thin || x.mean == null ? `<td class="muted small">표본 부족<br>n=${x.n ?? 0}</td>` : `<td><b class="${x.sig ? (x.mean < x.base ? 'up' : 'down') : ''}">${pm(x.mean, 1, 'bp')}</b> <span class="small muted">내림 ${x.down}%</span><br><span class="small muted">${x.lo == null ? '' : `${pm(x.lo, 1, '')}~${pm(x.hi, 1, '')} · `}n=${x.n}</span></td>`)
      + `<td class="muted">${pm(x.base, 1, 'bp')} <span class="small">내림 ${x.base_down}%</span></td>`;
    const body = rows.flatMap(([nm, X]) => X.evidence.map(e => `<tr><td><b>${esc(nm)}</b> ${esc(e.name)}</td><td>${e.n}</td>${HZ.map(h => cell(e[h])).join('')}<td class="small muted" style="text-align:left">${(e.dates || []).join(', ')}</td></tr>`)).join('');
    const kr = D.kr && D.kr.evidence, us = D.us && D.us.evidence;
    const off = (e, up) => e && !e['3개월'].thin && e['3개월'].sig && (up ? e['3개월'].mean > e['3개월'].base : e['3개월'].mean < e['3개월'].base);      // 구간이 기준을 그쪽으로 벗어났나
    const fearUp = kr && off(kr[0], true), greedDown = kr && off(kr[1], false);
    const trend = fearUp || greedDown;
    $('ev').innerHTML = `<h2>과거 근거 — 공포·탐욕 뒤 10년 금리 ${use('타이밍')}</h2>
      <p class="sub">지수가 25 아래(공포)·75 위(탐욕)로 새로 들어간 날 뒤 1·3·6개월 동안 10년 금리가 평균 몇 bp 움직였나, 같은 기간 아무 날과 비교. 금리가 내리면 채권 가격이 오른다.</p>
      <div class="scroll-x"><table class="tbl"><thead><tr><th class="l">신호</th><th>횟수</th>${HZ.map(h => `<th>${h} 뒤</th><th>아무 날</th>`).join('')}<th class="l">최근 발생</th></tr></thead><tbody>${body}</tbody></table></div>
      <div class="read">지금 읽으면 — ${trend ? `<b>한국은 거꾸로 잡는 신호가 아니다</b>: ${[fearUp ? '공포 뒤에 금리가 더 올랐고' : '', greedDown ? '탐욕 뒤에 금리가 더 내렸다' : ''].filter(Boolean).join(', ')}(3개월, 구간이 기준을 벗어남. 추세가 이어지는 쪽)${fearUp ? '' : '. 공포 뒤는 아무 날과 가르기 어렵다'}. 공포 구간을 바로 매수 자리로 읽으면 안 된다` : '구간이 아무 날 평균과 겹친다 — 참고용'}.
        ${us && us[0].n < 10 ? ` 미국은 공포 ${us[0].n}번, 탐욕 ${us[1].n}번뿐이라 숫자를 내지 않는다.` : ''}</div>
      <p class="note">새로 들어간 날의 다음 거래일부터 잰다. 보유 기간이 겹치는 사건은 빼고, 작은 글씨는 평균의 90% 구간과 사건 수다. 구간이 아무 날 평균을 벗어날 때만 색을 칠한다(빨강 = 금리가 더 내림, 채권에 좋음 / 파랑 = 더 오름). 사건이 10번 미만이면 숫자를 내지 않는다. 지수는 그날까지의 값만 써서 계산했고 CFTC 포지션은 공표된 날부터 쓴다. 미국은 2010년대 초부터, 한국은 국고채 자료가 있는 날부터.</p>`;
  })();

  // 미국 단기자금 표 (Fed Monitor 식)
  (function mon() {
    const G = D.monitor;
    if (!G || !G.length) return hide('mon');
    const v = (x, k) => x[k] == null || Object.is(x[k], -0) ? '<td class="muted">–</td>' : `<td class="${x[k] > 0 ? 'up' : x[k] < 0 ? 'down' : ''}">${pm(x[k], x.chu === 'bp' ? 1 : x.unit === '곳' ? 0 : 1, '')}</td>`;
    const body = G.map(g => `<tr><td class="g" colspan="9">${esc(g.g)}</td></tr>` + g.rows.map(x => `<tr><td>${esc(x.name)} <span class="small muted">${esc(x.unit)}</span></td><td class="b">${num(x.last, x.unit === '%' ? (x.k === 'liq:zq1' ? 3 : 2) : x.unit === 'bp' ? 0 : x.unit === '곳' ? 0 : 1)}</td>${v(x, 'd1')}${v(x, 'w1')}${v(x, 'm1')}${v(x, 'ytd')}${v(x, 'qt')}<td>${MU.spark(x.spark)}</td><td class="small ${x.weekly ? 'w' : 'muted'}">${esc(MU.md(x.date))}</td></tr>`).join('')).join('');
    $('mon').innerHTML = `<h2>미국 단기자금 ${use('흐름')}</h2>
      <p class="sub">정책금리·레포 금리·유동성을 한 표로. 금리의 변화는 bp, 금액은 십억달러. 'QT 종료' 열은 연준이 대차대조표 축소를 끝낸 ${esc(MU.md(D.qt_end))} 대비.</p>
      ${(D.read || []).length ? `<div class="read">지금 읽으면 — ${D.read.map(esc).join(' · ')}</div>` : ''}
      <div class="scroll-x"><table class="tbl mon"><thead><tr><th class="l">항목</th><th>현재</th><th>전일</th><th>1주</th><th>1개월</th><th>연초</th><th>QT 종료</th><th>60일</th><th>기준</th></tr></thead><tbody>${body}</tbody></table></div>
      <p class="note">EFFR·SOFR·TGCR 은 뉴욕 연은이 다음 날 아침(미국 시간) 내는 당일 값, 99% 분위는 그날 거래 중 비싼 쪽 1% 금리 — 이것이 먼저 튀면 일부 은행이 돈 구하기 어렵다는 뜻. SRF 는 아침·오후 운용 낙찰액 합. 준비금·SOMA 는 주간(H.4.1). 연방기금선물 내재 금리 = 100 − 근월물 가격. 원본 표의 '준비금 수요 탄력성'은 뉴욕 연은 페이지가 자동 접속을 막아 뺐다.</p>`;
  })();

  // SOFR−IORB 와 SRF
  (function srf() {
    const C = D.ch_srf;
    if (!C || !C.spread) return hide('srf');
    $('srf').innerHTML = `<h2>SOFR − IORB 와 상설 레포 이용 ${use('흐름')}</h2>
      <p class="sub">레포 금리가 지준부리(IORB) 위로 올라가고 SRF 이용이 같이 늘면 준비금이 빠듯하다는 뜻 — 2019년 9월 레포 대란 전에 보였던 모양.</p><div class="ch"></div>`;
    MChart.line($('srf').querySelector('.ch'), { series: [ser(C.spread, 'SOFR − IORB (bp)'), ...(C.srf ? [ser(C.srf, 'SRF 이용액 (십억$)', { axis: 'r', bars: true, color: 'var(--c5)' })] : [])], hlines: [{ y: 0, label: '0' }], dec: 0, decR: 0, height: 230 });
  })();

  // 준비금과 TGA
  (function resv() {
    const C = D.ch_resv;
    if (!C || !C.resv) return hide('resv');
    $('resv').innerHTML = `<h2>준비금과 재무부 현금(TGA) ${use('흐름')}</h2>
      <p class="sub">재무부가 국채를 팔아 TGA 를 채우면 그만큼 은행 준비금이 빠진다. 둘이 반대로 움직이는지, 준비금이 어디까지 내려오는지.</p><div class="ch"></div>`;
    MChart.line($('resv').querySelector('.ch'), { series: [ser(C.resv, '준비금 (주간, 십억$)'), ...(C.tga ? [ser(C.tga, 'TGA (일간, 십억$)', { axis: 'r', color: 'var(--c5)' })] : [])], dec: 0, decR: 0, height: 230 });
  })();

  // 재무부 현금 흐름
  (function flows() {
    const F = D.flows;
    if (!F || !F.length) return hide('flows');
    const body = F.map(x => `<tr><td>${esc(x.name)}</td><td class="b">${num(x.d1, 1)}</td><td>${num(x.d5, 1)}</td><td>${num(x.d20, 1)}</td><td class="muted">${num(x.ly20, 1)}</td></tr>`).join('');
    $('flows').innerHTML = `<h2>재무부 현금 흐름 ${use('흐름')} ${asof(F[0].date)}</h2>
      <p class="sub">TGA 가 왜 움직였나 — 세금이 들어왔나, 국채를 많이 팔았나, 돈을 많이 썼나. 단위 십억달러.</p>
      <div class="scroll-x"><table class="tbl"><thead><tr><th class="l">항목</th><th>그날</th><th>5일 합</th><th>20일 합</th><th>작년 같은 20일</th></tr></thead><tbody>${body}</tbody></table></div>
      <p class="note">미 재무부 Daily Treasury Statement(하루 늦게 나온다). 수입·지출은 국채 발행·상환을 뺀 값, 국채 순발행 = 현금 발행 − 현금 상환(시장성·비시장성 합).</p>`;
  })();
  // 한국 물가확산지수
  (function cpi() {
    const C = D.cpi;
    if (!C) return hide('cpi');
    const lag = C.lag.map(x => `<td>${num(x.di6, 2)}</td>`).join(''), lag2 = C.lag.map(x => `<td>${num(x.over2, 2)}</td>`).join('');
    $('cpi').innerHTML = `<h2>한국 물가확산지수 ${use('흐름')} ${asof(C.date, 70)}</h2>
      <p class="sub">물가가 몇몇 품목(석유·농산물)만의 일인지, 여러 품목으로 번졌는지. 소비자물가 458개 품목 중 전월보다 오른 품목 비중(보합은 절반) — 50 위면 오르는 품목이 더 많다. 매달 들쭉날쭉해서 6·12개월 평균으로 본다.</p>
      <div class="stat"><div><span>소비자물가 전년비</span><b>${num(C.yoy, 1)}%</b> <span>근원 ${num(C.core, 1)}%</span></div>
        <div><span>확산지수 6개월 평균</span><b>${num(C.di6, 1)}</b> <span>1년 전보다 ${pm(C.di6_y, 1, '')} · 2000년 이후 상위 ${num(100 - C.di6_pct, 0)}%</span></div>
        <div><span>확산지수 12개월 평균</span><b>${num(C.di12, 1)}</b> <span>그달 ${num(C.di, 1)}</span></div>
        <div><span>전년비 2% 넘는 품목</span><b>${num(C.over2, 1)}%</b> <span>1년 전보다 ${pm(C.over2_y, 1, '%p')}</span></div></div>
      <div class="ch"></div><div class="ch c2"></div>
      <div class="read">지금 읽으면 — 확산지수 6개월 평균 ${num(C.di6, 1)}(2000년 이후 평균 ${num(C.di6_avg, 1)}), 물가목표를 넘는 품목 ${num(C.over2, 1)}%.
        ${C.di6 > C.di6_avg ? '오르는 품목이 평소보다 넓다 — 헤드라인이 내려와도 바닥 물가 압력은 남아 있는 쪽' : '오르는 품목이 평소보다 좁다 — 물가 압력이 일부 품목에 몰린 쪽'}.
        <b>확산지수는 물가를 앞서지 않는다</b>: 소비자물가 전년비와의 상관은 같은 달이 ${num(C.lag[0].di6, 2)}로 가장 높고 몇 달 앞으로 밀수록 약해진다 — 예측보다 '지금 얼마나 넓게 오르나'를 보는 지표.</div>
      <div class="scroll-x"><table class="tbl"><thead><tr><th class="l">소비자물가 전년비와의 상관</th>${C.lag.map(x => `<th>${x.m ? x.m + '개월 앞' : '같은 달'}</th>`).join('')}</tr></thead>
        <tbody><tr><td>확산지수 6개월 평균</td>${lag}</tr><tr><td>2% 넘는 품목 비중</td>${lag2}</tr></tbody></table></div>
      <p class="note">한국은행 ECOS 901Y009 품목별 소비자물가지수(2020=100)로 직접 계산. 지수가 소수 둘째 자리까지라 아주 작은 변화는 보합으로 잡힌다. 통계청 발표(매달 초) 뒤 ECOS 반영까지 며칠 걸린다. 2000년 이후 월간.</p>`;
    const H = C.ch;
    MChart.line($('cpi').querySelector('.ch'), { series: [ser(H.yoy, '소비자물가 전년비 (%)', { color: 'var(--c6)' }), ...(H.core ? [ser(H.core, '근원 (%)', { color: 'var(--c2)', width: 1.2 })] : []),
      ser(H.di6, '확산지수 6개월 평균', { axis: 'r', color: 'var(--c5)' }), ser(H.di12, '확산지수 12개월 평균', { axis: 'r', color: 'var(--c1)' })], hlines: [{ y: 2, label: '물가목표 2%' }], dec: 1, decR: 0, height: 250 });
    if (H.over2) MChart.line($('cpi').querySelector('.c2'), { series: [ser(H.over2, '전년비 2% 넘는 품목 비중 (%)', { color: 'var(--c4)' })], dec: 0, height: 150 });
  })();
});
