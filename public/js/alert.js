// 시장경보 계산기: 종목별 해제·지정·정지 문턱 가격 + 오늘 투자주의 (alert_calc.py → data/alert_calc.json)
// 시장경보 탭(alert.html: sum·list·caution·rules)과 타이밍 탭(timing.html: alc-sum·alc-list·alc-caution) 둘 다 이 파일로 그린다
MU.page(async () => {
  const P = document.getElementById('alc-list') ? 'alc-' : '';
  if (!P) MU.shell('alert');
  const { num, esc, md, pm } = MU;
  let D;
  try { D = await MU.get('alert_calc.json'); } catch (e) { return P ? null : MU.fail(e); }
  if (!P) MU.built(D.built);
  const $ = id => document.getElementById(P + id);
  const won = v => v == null ? '–' : `${num(v, 0)}원`;
  const MODE = { pre: '장 시작 전 — 판단일이 오늘이면 오늘 종가로 정해진다', live: '장중 — 오늘 값은 지금 가격(잠정)', final: '장 마감 뒤 — 오늘 종가 확정', closed: '휴장일 — 다음 거래일 종가로 판단' };
  const REL = k => k === 'release_warn' || k === 'release_risk';
  const INFO = {
    release_risk: '투자위험 종목. 판단일 종가가 아래 유지 조건에 하나도 안 걸리면 다음 거래일 투자경고로 내려간다.',
    release_warn: '투자경고 종목. 판단일 종가가 아래 유지 조건에 하나도 안 걸리면 다음 거래일 해제. 최초 판단일은 지정일로부터 10거래일째, 그 뒤는 매일 다시 본다.',
    halt: '투자경고 중 정지예고가 나온 종목. 판단일 종가가 조건을 다 채우면 다음 거래일 하루 매매정지.',
    risk_notice: '투자위험 지정예고. 판단일 종가가 한 묶음의 조건을 다 채우면 다음 거래일 투자위험.',
    notice: '투자경고 지정예고. 예고 기간(10거래일) 안의 어느 날이든 한 묶음의 조건을 다 채우면 다음 거래일 투자경고.',
    rewarn: '해제 뒤 재지정 예고. 기간 안에 조건을 다 채우면 다시 투자경고.',
  };
  const ORDER = ['release_risk', 'release_warn', 'halt', 'risk_notice', 'notice', 'rewarn'];
  const L = D.items || [];

  // 한 줄 결론: 무엇이 언제 어떻게 되나
  const verdict = x => {
    if (x.error) return { tag: 'q', t: '계산 못 함', s: esc(x.error) };
    if (x.halted) return { tag: 'q', t: '매매거래정지 중', s: `${md(x.last_day)} 뒤 거래가 없다 — 거래가 재개되면 그날부터 다시 센다` };
    const T = md(x.T), ap = x.apply ? md(x.apply) : '다음 거래일';
    const sure = D.mode === 'final' && x.T === D.today;
    const p = x.price ? won(x.price) : null;
    if (REL(x.kind)) {
      const what = x.kind === 'release_risk' ? '투자경고로 내려감' : '해제';
      if (x.result === 'release') return { tag: 'go', t: `${ap} ${what}${sure ? '' : ' (잠정)'}`, s: `${T} ${sure ? '종가' : '지금 값'} ${won(x.p_T)} ≤ 문턱 ${p ?? '–'}` };
      if (x.result === 'keep') return { tag: 'stay', t: sure ? `${ap}에도 유지` : '지금 값이면 유지', s: `${T} 종가가 ${p ?? '–'} 이하로 끝나면 ${ap} ${what}` };
      return { tag: 'wait', t: `${T} 판단`, s: p ? `${T} 종가 ${p} 이하면 ${ap} ${what}` : esc(x.blocks?.[0]?.why || '판단일 기준 값이 아직 없다') };
    }
    const what = { halt: '하루 매매정지', risk_notice: '투자위험 지정', notice: '투자경고 지정', rewarn: '투자경고 재지정' }[x.kind];
    if (x.result === 'designate') return { tag: 'hot', t: `${ap} ${what}${sure ? '' : ' (잠정)'}`, s: `${T} ${sure ? '종가' : '지금 값'} ${won(x.p_T)} ≥ 문턱 ${p ?? '–'}` };
    if (x.result === 'unknown') return { tag: 'q', t: '가격 조건은 충족 · 계좌 조건은 모름', s: `불건전 요건(특정 계좌 관여율)은 거래소만 안다 — ${ap} 지정 가능성 있음` };
    const until = x.end ? ` (예고 기간 ~${md(x.end)})` : '';
    if (!p) return { tag: 'none', t: x.result === 'none' ? '오늘은 해당 없음' : `${T} 판단`, s: esc((x.blocks || []).map(b => b.why).filter(Boolean)[0] || '문턱을 못 구했다') + until };
    return { tag: x.result === 'none' ? 'none' : 'wait', t: x.result === 'none' ? (sure ? '오늘은 해당 없음' : '지금 값이면 해당 없음') : `${T} 판단`, s: `${T} 종가 ${p} 이상이면 ${ap} ${what}${until}` };
  };
  const mark = o => o === true ? '<b class="ok">●</b>' : o === false ? '<span class="muted">○</span>' : '<span class="muted">?</span>';
  const cond = (c, rel) => {
    const need = c.need != null ? `${rel ? '' : ''}${won(c.need)}` : c.rank != null ? `${c.rank}위` : '';
    const base = c.base != null ? `<span class="muted small"> · 기준 ${md(c.base_day)} ${won(c.base)}</span>` : c.base_day ? `<span class="muted small"> · ${md(c.base_day)}</span>` : '';
    return `<li>${mark(c.ok)} ${esc(c.label)} ${need ? `→ <b>${need}</b>` : ''}${base}${c.note ? ` <span class="muted small">(${esc(c.note)})</span>` : ''}</li>`;
  };
  const detail = x => {
    const rel = REL(x.kind);
    const bl = (x.blocks || []).map(b => `<div class="ab"><div class="ab-h"><b>${esc(b.name)}</b> ${b.price ? `<span class="small">${rel ? '이 값 이하면 해제' : '이 값 이상이면 충족'}: <b>${won(b.price)}</b></span>` : ''} ${b.why ? `<span class="small muted">${esc(b.why)}</span>` : ''} ${b.hit === true ? `<span class="tag ${rel ? 'stay' : 'hot'}">${rel ? '유지 조건 해당' : '충족'}</span>` : b.hit === false ? `<span class="tag none">${rel ? '유지 조건 없음' : '미충족'}</span>` : ''}</div>
      <ul class="conds">${b.conds.map(c => cond(c, rel)).join('')}</ul></div>`).join(rel ? '' : '<div class="small muted ab-or">또는</div>');
    return `<div class="small muted">${rel ? '아래 중 하나라도 해당하면 유지(=해제 안 됨), 하나도 없으면 해제.' : '묶음 안의 조건은 모두 채워야 하고, 묶음끼리는 하나만 채우면 된다.'}
      판단일 ${md(x.T)}${x.first && x.first !== x.T ? ` · 최초 판단일 ${md(x.first)}` : ''}${x.end ? ` · 예고 기간 끝 ${md(x.end)}` : ''} · 직전 종가 ${won(x.prev_close)}${x.prev_close ? ` (상한가 ≈ ${won(x.prev_close * 1.3)})` : ''}
      ${x.default ? ' · <b>공시 본문이 아직 없어 기본 규칙(60%·100%·15일 최고가)으로 계산</b>' : ''}</div>${bl}
      ${x.reason ? `<p class="small muted">공시 사유: ${esc(x.reason)}</p>` : ''}`;
  };

  // 요약
  const by = Object.fromEntries(ORDER.map(k => [k, L.filter(x => x.kind === k)]));
  const moves = L.filter(x => x.result === 'release' || x.result === 'designate');
  const near = L.filter(x => !moves.includes(x) && x.dist != null && Math.abs(x.dist) <= 5);
  const pill = x => { const v = verdict(x); return `<span class="pill"><b>${esc(x.name)}</b> <span class="tag ${v.tag}">${esc(v.t)}</span></span>`; };
  if ($('sum')) $('sum').innerHTML = `<h2>${P ? '종목별 시장경보 — 오늘 판정' : '오늘 판정'} <span class="asof">${esc(md(D.today))} · ${esc(MODE[D.mode] || D.mode)}</span></h2>
    <div class="kpis">${ORDER.map(k => `<div><span>${esc(by[k][0]?.label || { release_warn: '투자경고 해제 심사', release_risk: '투자위험 해제 심사', halt: '매매거래정지 심사', risk_notice: '투자위험 지정 심사', notice: '투자경고 지정 심사', rewarn: '해제 뒤 재지정 심사' }[k])}</span><b>${by[k].length}</b></div>`).join('')}</div>
    <div class="read">${moves.length ? `<b>다음 거래일(${esc(md(D.next))}) 바뀔 것 ${moves.length}종목</b>${D.mode === 'final' ? '' : ' (지금 값 기준 잠정)'}: ${moves.map(pill).join(' ')}` : `지금 값으로는 다음 거래일(${esc(md(D.next))}) 바뀌는 종목이 없다.`}
      ${near.length ? `<br>문턱까지 5% 안: ${near.map(x => `<span class="pill"><b>${esc(x.name)}</b> <span class="small">${esc(REL(x.kind) ? '해제' : '지정')}까지 ${pm(x.dist, 1)}</span></span>`).join(' ')}` : ''}</div>
    <p class="note">'문턱'은 판단일 종가가 그 값 이하(해제) 또는 이상(지정)이면 결과가 바뀌는 가격 — 호가 단위로 맞췄다. 거리 = 문턱 ÷ ${D.mode === 'pre' || D.mode === 'closed' ? '최근 종가' : '지금 값'} − 1.</p>`;

  // 목록
  let q = '';
  const draw = () => {
    const rows = ORDER.map(k => {
      const xs = by[k].filter(x => !q || x.name.includes(q) || x.code === q);
      if (!xs.length) return '';
      return `<tr class="grp"><td colspan="8">${esc(xs[0].label)} · ${xs.length}종목 <span class="muted small" style="font-weight:400">— ${esc(INFO[k])}</span></td></tr>` + xs.map((x, i) => {
        const v = verdict(x), id = `${k}-${i}`;
        return `<tr class="click" data-id="${id}"><td><b>${esc(x.name)}</b> <span class="muted small">${esc(x.market)}</span>${x.link ? ` <a class="lnk small" href="${esc(x.link)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">공시</a>` : ''}</td>
          <td>${esc(md(x.since))}</td><td>${esc(md(x.T))}${x.end && !REL(x.kind) ? `<br><span class="muted small">~${esc(md(x.end))}</span>` : ''}</td><td>${won(x.T_known ? x.p_T : x.last)}<br><span class="muted small">${(x.T_known ? x.T : x.last_day) === D.today && D.mode === 'live' ? '지금' : `${md(x.T_known ? x.T : x.last_day)} 종가`}</span></td>
          <td class="b">${x.price ? `${REL(x.kind) ? '≤' : '≥'} ${won(x.price)}` : '–'}</td><td>${x.dist != null ? pm(x.dist, 1) : '–'}</td>
          <td class="l"><span class="tag ${v.tag}">${esc(v.t)}</span><br><span class="small muted">${v.s}</span></td><td class="muted">▾</td></tr>
          <tr class="det" id="${P}d-${id}" hidden><td colspan="8" class="l">${detail(x)}</td></tr>`;
      }).join('');
    }).join('');
    $('tb').innerHTML = rows || '<tr><td colspan="8" class="muted">해당 종목 없음</td></tr>';
    $('tb').querySelectorAll('tr.click').forEach(tr => tr.onclick = () => { const d = $('d-' + tr.dataset.id); d.hidden = !d.hidden; tr.classList.toggle('sel', !d.hidden); });
  };
  $('list').innerHTML = `<h2>종목별 문턱 가격 — 투자경고·위험 해제, 지정예고</h2><p class="sub">걸린 조건·해제 조건·판단일을 종목마다. 줄을 누르면 조건별 기준가·필요 가격(● 충족 ○ 아님 ? 모름)이 펼쳐진다.</p>
    <div class="inp-row stick-in"><input type="search" id="${P}q" aria-label="종목명 또는 코드 검색" placeholder="종목명·코드" style="width:180px;height:34px;border:1px solid var(--line);border-radius:8px;padding:0 10px;background:var(--card)"></div>
    <div class="scroll-x"><table class="tbl"><thead><tr><th>종목</th><th>지정·예고일</th><th>판단일</th><th>지금/종가</th><th>문턱</th><th>거리</th><th class="l">판정</th><th></th></tr></thead><tbody id="${P}tb"></tbody></table></div>`;
  $('q').oninput = e => { q = e.target.value.trim(); draw(); };
  draw();

  // 오늘 투자주의 (1일 지정)
  const CA = D.caution || [];
  if ($('caution')) {
    const days = [...new Set(CA.map(x => x.day))];
    const rowsC = days.map(d => {
      const xs = CA.filter(x => x.day === d);
      return `<tr class="grp"><td colspan="6">${esc(md(d))} 하루 투자주의 · ${xs.length}종목 <span class="muted small" style="font-weight:400">— 1일 지정이라 다음 거래일 자동 해제. 같은 사유로 자주 걸리면(5일·15일 횟수) 투자경고 지정예고로 이어질 수 있다</span></td></tr>` + xs.map((x, i) => {
        const id = `c-${d}-${i}`;
        return `<tr class="click" data-id="${id}"><td><b>${esc(x.name)}</b> <span class="muted small">${esc(x.market)}</span> <a class="lnk small" href="${esc(x.link)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">공시</a></td>
          <td class="l">${esc(x.reason)}</td><td>${esc(md(x.day))}${x.days > 1 ? ` (${x.days}일)` : ''}</td><td>${x.n5 ?? '–'} / ${x.n15 ?? '–'}</td>
          <td class="l small">${(x.also || []).map(a => `<span class="tag wait">${esc(a)}</span>`).join(' ')}</td><td class="muted">▾</td></tr>
          <tr class="det" id="${P}d-${id}" hidden><td colspan="6" class="l"><div class="small"><b>지정 요건</b>${x.logic ? ` <span class="muted">(${esc(x.logic)})</span>` : ''}</div>
            <ul class="conds small">${(x.conds || []).map(c => `<li>${esc(c)}</li>`).join('')}</ul>
            ${x.table ? `<div class="small b" style="margin-top:6px">공시에 나온 수치</div><pre class="kind-tbl">${esc(x.table)}</pre>` : ''}
            ${(x.notes || []).length ? `<ul class="small muted conds">${x.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}
            <p class="small muted">공시 ${esc(x.disclosed)}</p></td></tr>`;
      }).join('');
    }).join('');
    $('caution').innerHTML = `<h2>투자주의 종목 — 걸린 사유와 지정 요건</h2><p class="sub">KIND 투자주의 공시 본문 그대로: 사유별 지정 요건, 그날 수치(관여율·상승률 등), 같은 사유 지정 횟수(5일/15일). 줄을 누르면 펼쳐진다.</p>
      <div class="scroll-x"><table class="tbl"><thead><tr><th>종목</th><th class="l">사유</th><th>지정일</th><th>횟수 5일/15일</th><th class="l">같이 걸린 것</th><th></th></tr></thead><tbody id="${P}tbc">${rowsC || '<tr><td colspan="6" class="muted">투자주의 공시 없음</td></tr>'}</tbody></table></div>`;
    $('tbc').querySelectorAll('tr.click').forEach(tr => tr.onclick = () => { const d = $('d-' + tr.dataset.id); d.hidden = !d.hidden; tr.classList.toggle('sel', !d.hidden); });
  }

  // 규칙 · 검증
  const C = D.check;
  if (!$('rules')) return;
  $('rules').innerHTML = `<h2>규칙과 검증</h2>
    <div class="grid2"><div><h3 class="small b">어떻게 계산하나</h3><ul class="small conds">
      <li>지정예고·재지정예고·위험예고·정지예고는 <b>그 공시 본문 표</b>의 조건(T-5·T-15 상승률, 15일 최고가, 지수 대비 배수, 시총 100위, 기준일 종가)을 읽어 판단일 종가에 대입한다.</li>
      <li>경고·위험 해제는 지정 공시의 해제 요건(보통 T-5 +60%·T-15 +100%·15일 최고가 — 지정 사유에 따라 45%·75% 등)으로, 공시 본문이 없으면 기본 규칙으로.</li>
      <li>지정 쪽 문턱 = 한 묶음 안 조건 중 가장 높은 필요 가격, 묶음끼리는 가장 낮은 값. 해제 쪽 = 유지 조건 중 가장 낮은 값보다 한 호가 아래.</li>
      <li>지수 배수 조건은 판단일 지수를 모르면 지금 지수로 추정. 상한가(+30%)로도 못 닿는 묶음은 문턱에서 뺀다.</li></ul></div>
    <div><h3 class="small b">과거 해제일 맞추기</h3>${C ? `<p class="small">${esc(md(C.since))} 뒤 투자경고 해제 <b>${C.n}</b>건을 종가로 다시 계산: <b>${C.ok}건 일치 (${num(C.ok / C.n * 100, 1)}%)</b>, 문턱 45%·75% 로 ${C.alt}건 더 설명, 액면분할 등 ${C.split}건, 안 맞음 ${C.bad_n}건${C.skip ? ` · 위험으로 올라간 경고 등 ${C.skip}건 제외` : ''}.</p>
      ${(C.bad || []).length ? `<p class="small muted">안 맞은 예: ${C.bad.slice(0, 6).map(b => `${esc(b.name)}(실제 ${esc(md(b.end))} · 계산 ${esc(md(b.pred))})`).join(', ')} — 원인은 아직 다 확인하지 못했다(중간 매매정지, 지정 사유별로 다른 문턱, 대형주 특례 등이 후보).</p>` : ''}` : '<p class="small muted">검증 전 — <code>python3 alert_calc.py --check</code></p>'}</div></div>`;
});
