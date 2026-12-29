// 원장: 판정 원장(바뀐 것만 쌓인 줄)을 시각순으로 되감아 그때 화면 판정을 보여 준다. 보낸 알림과 고쳐진 값도 같이.
MU.page(async () => {
  MU.shell('ledger');
  MU.auto(false);          // 고른 것과 그림을 잃지 않게: 새 데이터가 와도 스스로 다시 그리지 않고 알림만 띄운다
  const { num, esc } = MU;
  let L;
  try { L = await MU.get('ledger.json'); } catch (e) { return MU.fail(e); }
  MU.built(L.built);
  const $ = id => document.getElementById(id);
  const when = at => UI.when(at);
  const iso = s => String(s).replace(' ', 'T');                       // 'YYYY-MM-DD HH:MM' ↔ datetime-local
  const now = L.built;

  // ── 그때 판정 ──
  function stateAt(t) {
    const S = {};
    Object.entries(L.base || {}).forEach(([m, x]) => { S[m] = { v: x.v, t: x.t, at: x.at }; });
    for (const r of L.rows) { if (r.at > t) break; S[r.m] = { v: r.v, t: r.t, at: r.at, ver: r.ver }; }
    return S;
  }
  const list = (S, prefix) => Object.keys(S).filter(m => m.startsWith(prefix) && !/\.(count|known)$/.test(m)).map(m => ({ name: m.slice(prefix.length), ...S[m] }));
  function drawState(t) {
    const S = stateAt(t), el = $('state');
    if (!Object.keys(S).length) {
      el.innerHTML = `<p class="lg-empty">${esc(when(t))} 에는 남은 판정이 없다. 원장은 <b>${esc(when(L.start))}</b> 부터 쌓였고, 그 앞은 다시 만들 수 없다.</p>`;
      return;
    }
    const top = (label, x, body, sub) => `<div><span>${label}</span><b>${body}</b><small>${x ? `${esc(when(x.at))} 부터${sub ? ` · ${sub}` : ''}` : ''}</small></div>`;
    const cnt = side => { const c = S[`${side}.count`], k = S[`${side}.known`], n = list(S, `${side}.`).length; return c ? `${num(c.v, 0)} / ${n}${k && k.v < n ? ` <small>(자료 없음 ${n - k.v})</small>` : ''}` : '–'; };
    const conds = side => list(S, `${side}.`).map(c => `<tr><td class="${c.v == null ? 'lg-na' : c.v ? 'lg-on' : ''}">${esc(c.name)}</td><td>${c.v == null ? '자료 없음' : c.v ? '켜짐' : '꺼짐'}</td><td class="muted small">${esc(when(c.at))}</td></tr>`).join('');
    const parts = axis => list(S, `regime.${axis}.`).map(p => `<tr><td>${esc(p.name)}</td><td>${p.v == null ? '–' : num(p.v, 0)}</td><td class="muted small">${esc(when(p.at))}</td></tr>`).join('');
    const A = S['alert.temp'];
    el.innerHTML = `<div class="lg-top">
        ${top('국면', S['regime.cell'], esc(S['regime.cell']?.t ?? '–'))}
        ${top('위험선호', S['regime.risk'], S['regime.risk'] ? num(S['regime.risk'].v, 0) : '–')}
        ${top('유동성과 크레딧', S['regime.liq'], S['regime.liq'] ? num(S['regime.liq'].v, 0) : '–')}
        ${top('바닥 신호', S['bottom.count'], cnt('bottom'))}
        ${top('과열 신호', S['hot.count'], cnt('hot'))}
        ${top('투기 온도', A, A ? `${num(A.v, 0)} <small>${esc(A.t || '')}</small>` : '–')}
      </div>
      <div class="lg-two">
        <div><h3>위험선호 구성</h3><table class="tbl"><thead><tr><th>구성</th><th>점수</th><th>이 값이 된 때</th></tr></thead><tbody>${parts('risk') || '<tr><td colspan="3" class="muted">기록 없음</td></tr>'}</tbody></table></div>
        <div><h3>유동성과 크레딧 구성</h3><table class="tbl"><thead><tr><th>구성</th><th>점수</th><th>이 값이 된 때</th></tr></thead><tbody>${parts('liq') || '<tr><td colspan="3" class="muted">기록 없음</td></tr>'}</tbody></table></div>
        <div><h3>바닥 신호판</h3><table class="tbl"><thead><tr><th>조건</th><th>상태</th><th>이 상태가 된 때</th></tr></thead><tbody>${conds('bottom')}</tbody></table></div>
        <div><h3>과열 신호판</h3><table class="tbl"><thead><tr><th>조건</th><th>상태</th><th>이 상태가 된 때</th></tr></thead><tbody>${conds('hot')}</tbody></table></div>
      </div>`;
  }
  const input = $('when');
  function setWhen(t) { input.value = iso(t).slice(0, 16); drawState(t); }
  input.min = iso(L.start || L.since).slice(0, 16);
  input.max = iso(now).slice(0, 16);
  input.onchange = () => { if (input.value) drawState(input.value.replace('T', ' ')); };
  const shift = (d, hm) => { const x = new Date(`${iso(now)}:00+09:00`); x.setUTCDate(x.getUTCDate() - d); const s = new Date(x.getTime() + 9 * 36e5).toISOString().slice(0, 10); return `${s} ${hm || now.slice(11, 16)}`; };
  const QUICK = [['지금', now], ['오늘 08:00', shift(0, '08:00')], ['어제 16:00', shift(1, '16:00')], ['1주 전', shift(7)], ['한 달 전', shift(30)]].filter(([, t]) => t <= now && t >= (L.start || ''));
  $('quick').innerHTML = QUICK.map(([n], i) => `<button data-i="${i}">${n}</button>`).join('');
  document.querySelectorAll('#quick button').forEach(b => b.onclick = () => setWhen(QUICK[+b.dataset.i][1]));
  $('when-sub').textContent = `원장 시작 ${when(L.start)}. 이 화면에는 최근 ${Math.round((Date.parse(iso(now)) - Date.parse(iso(L.since))) / 864e5)}일 치 기록이 실린다(전부는 DB 에 있다).`;
  setWhen(now);

  // ── 바뀐 기록 ──
  const KIND = [['큰 것', m => m === 'regime.cell' || m === 'macro.cell' || /\.count$/.test(m) || m === 'alert.temp'], ['신호판 조건', m => /^(bottom|hot)\./.test(m) && !/\.(count|known)$/.test(m)], ['점수', m => /^(regime\.(risk|liq)|macro\.(growth|infl))/.test(m)], ['전부', () => true]];
  const label = m => m === 'regime.cell' ? '국면' : m === 'macro.cell' ? '성장 × 물가 칸' : m === 'macro.growth' ? '성장 점수' : m === 'macro.infl' ? '물가 점수' : m === 'regime.risk' ? '위험선호 점수' : m === 'regime.liq' ? '유동성과 크레딧 점수' : m === 'alert.temp' ? '투기 온도'
    : m.replace(/^regime\.risk\./, '위험선호 · ').replace(/^regime\.liq\./, '유동성 · ').replace(/^bottom\.count$/, '바닥 신호 개수').replace(/^hot\.count$/, '과열 신호 개수')
      .replace(/^bottom\.known$/, '바닥 판정한 조건 수').replace(/^hot\.known$/, '과열 판정한 조건 수').replace(/^bottom\./, '바닥 · ').replace(/^hot\./, '과열 · ');
  const show = (m, v, t) => /^(bottom|hot)\./.test(m) && !/\.(count|known)$/.test(m) ? (v == null ? '자료 없음' : v ? '켜짐' : '꺼짐') : v == null ? esc(t ?? '–') : `${num(v, 0)}${t ? ` ${esc(t)}` : ''}`;
  let kind = 0;
  function drawChanges() {
    const prev = {};
    Object.entries(L.base || {}).forEach(([m, x]) => { prev[m] = x; });
    const out = [];
    for (const r of L.rows) { const p = prev[r.m]; if (KIND[kind][1](r.m)) out.push({ ...r, pv: p?.v, pt: p?.t, first: !p }); prev[r.m] = { v: r.v, t: r.t }; }
    const rows = out.reverse().slice(0, 200);
    $('changes').innerHTML = rows.length ? `<table class="tbl"><thead><tr><th>때</th><th class="l">무엇이</th><th>앞</th><th>뒤</th><th>코드</th></tr></thead><tbody>${
      rows.map(r => `<tr class="click" data-at="${esc(r.at)}"><td>${esc(when(r.at))}</td><td class="l">${esc(label(r.m))}</td><td class="muted">${r.first ? '(첫 기록)' : show(r.m, r.pv, r.pt)}</td><td class="b">${show(r.m, r.v, r.t)}</td><td class="muted small">${esc(r.ver || '')}</td></tr>`).join('')
    }</tbody></table>${out.length > 200 ? `<p class="note">최근 200줄만 보인다(이 기간 ${out.length}줄).</p>` : ''}` : '<p class="lg-empty">이 기간에 바뀐 것이 없다.</p>';
    document.querySelectorAll('#changes tr.click').forEach(tr => tr.onclick = () => { setWhen(tr.dataset.at); $('when-card').scrollIntoView({ behavior: 'smooth', block: 'start' }); });
  }
  $('filter').innerHTML = KIND.map(([n], i) => `<button data-i="${i}"${i === kind ? ' class="on"' : ''}>${n}</button>`).join('');
  document.querySelectorAll('#filter button').forEach(b => b.onclick = () => { kind = +b.dataset.i; document.querySelectorAll('#filter button').forEach(x => x.classList.toggle('on', x === b)); drawChanges(); });
  drawChanges();

  // ── 보낸 알림 ──
  const SENT = { report: '정기 보고', signal: '신호', al: '투기 온도', liq: '자금 경색', mkalert08: '시장경보 08시', mkalert16: '시장경보 16시', chartbook: '차트북' };
  const DEST = { me: '개인', group: '그룹방', stock: '종목 봇' };
  const plain = s => String(s).replace(/<[^>]+>/g, '').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
  const NOWV = {};
  await Promise.all([['kr:kospi', 'kr_kospi'], ['px:spx', 'px_spx']].map(async ([k, f]) => { try { const s = await MU.get(`s/${f}.json`, { quiet: true }); NOWV[k] = s.v[s.v.length - 1]; } catch (e) {} }));
  const since = (b, k) => b?.[k] && NOWV[k] ? (NOWV[k] / b[k].value - 1) * 100 : null;
  const pm = v => { if (v == null) return '–'; const x = Math.round(v * 10) / 10 || 0; return `<span class="${MU.sgn(x)}">${x > 0 ? '+' : ''}${num(x, 1)}%</span>`; };
  $('sent').innerHTML = L.sent.length ? `<div class="scroll-x"><table class="tbl"><thead><tr><th>때</th><th class="l">종류</th><th class="l">첫 줄</th><th>그 뒤 KOSPI</th><th>그 뒤 S&amp;P500</th></tr></thead><tbody>${
    L.sent.map((s, i) => { const first = plain(s.body).split('\n').find(x => x.trim()) || ''; return `<tr class="click" data-i="${i}"><td>${esc(when(s.at))}</td><td class="l"><span class="lg-kind">${esc(SENT[s.kind] || s.kind)}</span> <span class="muted small">${esc(DEST[s.dest] || s.dest)}</span></td><td class="l">${esc(first.slice(0, 70))}</td><td>${pm(since(s.basis, 'kr:kospi'))}</td><td>${pm(since(s.basis, 'px:spx'))}</td></tr>`; }).join('')
  }</tbody></table></div>` : `<p class="lg-empty">아직 남은 것이 없다. 원장을 켠 뒤(${esc(when(L.start))})에 보낸 글부터 쌓인다.</p>`;
  document.querySelectorAll('#sent tr.click').forEach(tr => tr.onclick = () => {
    const nx = tr.nextElementSibling;
    if (nx && nx.classList.contains('det')) { nx.remove(); return; }
    const s = L.sent[+tr.dataset.i], det = document.createElement('tr');
    det.className = 'det';
    det.innerHTML = `<td colspan="5" class="l"><pre class="lg-msg"></pre><p class="note">보낼 때: ${Object.entries(s.basis || {}).map(([k, b]) => `${esc(k)} ${num(b.value, 2)}`).join(' · ') || '기록 없음'}${s.ver ? ` · 코드 ${esc(s.ver)}` : ''}</p></td>`;
    det.querySelector('pre').textContent = plain(s.body);
    tr.after(det);
  });

  // ── 새 형식 브리핑(세 층). 재료는 brief.py ──
  let B = null;
  try { B = await MU.get('brief.json', { quiet: true }); } catch (e) { B = null; }
  if (!B) { $('brief-sub').textContent = ''; $('brief').innerHTML = '<p class="lg-empty">아직 만들어진 글이 없다.</p>'; }
  else {
    const KIND = { l1: '긴급', l2: '브리핑', l3: '주간' };
    $('brief-sub').textContent = `긴급(하루 ${B.rule.cap}건 상한, 같은 주제 ${B.rule.rest}일 쉼, 평소의 ${B.rule.cut}배 넘는 움직임), 브리핑(${B.rule.l2.join(', ')}), 주간(${B.rule.l3}). ${B.tiers === 'me' ? '텔레그램으로도 나가고 있다.' : '지금은 화면에만 싣는다. 지금 형식과 견줘 보고 텔레그램으로 켠다.'}`;
    const block = (title, text) => `<details class="lg-brief"${title.startsWith('지금') ? ' open' : ''}><summary>${esc(title)}</summary><pre class="lg-msg"></pre></details>`;
    const parts = [['지금 보낸다면: 브리핑', B.preview.l2], ['지금 보낸다면: 주간', B.preview.l3], ...B.items.map(x => [`${when(x.at)} ${KIND[x.kind] || x.kind}`, x.text])];
    const sc = h => { const s = B.score[h], by = Object.entries(s.by); return by.length ? by.map(([k, v]) => `${esc(SENT[k] || KIND[k] || k)} n=${v.n}: KOSPI ${pm(v.kospi)}, S&P500 ${pm(v.spx)}`).join(' · ') : `아직 ${h}거래일이 지난 알림이 없다(대기 ${s.waiting}건)`; };
    $('brief').innerHTML = parts.map(([t, x]) => block(t, x)).join('') + `<p class="note">채점(보낸 날 수준 대비): 20일 뒤 ${sc('20')} / 60일 뒤 ${sc('60')}</p>`;
    $('brief').querySelectorAll('pre').forEach((el, i) => { el.textContent = parts[i][1]; });
  }

  // ── 고쳐진 값 ──
  $('rev').innerHTML = L.rev.length ? `<table class="tbl"><thead><tr><th class="l">계열</th><th>날짜</th><th>앞 값</th><th>새 값</th><th>차이</th><th>다시 본 때</th></tr></thead><tbody>${
    L.rev.map(r => { const d = r.old ? (r.new / r.old - 1) * 100 : null; return `<tr><td class="l">${esc(r.name)}</td><td>${esc(r.date.slice(2))}</td><td class="muted">${num(r.old, 4)}</td><td>${num(r.new, 4)}</td><td>${d == null ? '–' : `<span class="${MU.sgn(d)}">${d > 0 ? '+' : ''}${num(d, Math.abs(d) < 0.1 ? 3 : 2)}%</span>`}</td><td class="muted small">${esc(when(r.seen))}</td></tr>`; }).join('')
  }</tbody></table>` : '<p class="lg-empty">아직 고쳐진 값이 잡히지 않았다. 하루가 지나 같은 날짜를 다시 받으면 쌓이기 시작한다.</p>';
  $('foot').textContent = `쌓인 줄 수: 관측 ${num(L.n.obs, 0)}, 판정 ${num(L.n.verdict, 0)}, 발송 ${num(L.n.sent, 0)}. 관측 원장은 매일 자료는 최근 10일, 주간과 월간 자료는 최근 400일 안의 날짜만 본다. 수정주가처럼 전 구간이 통째로 바뀌는 것은 남기지 않는다.`;
});
