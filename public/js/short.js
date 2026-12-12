// 숏커버·펀딩숏: 시장 숏커버 진행률(대차잔고) · 펀딩숏 페어 · 업종·종목(공매도 거래 비중 대용) · 미국 공매도 잔고 · 모의 포트 규율(규칙만)
MU.page(async () => {
  MU.shell('short');
  const { num, use, asof, esc, pm } = MU;
  let D;
  try { D = await MU.get('short.json'); } catch (e) { return MU.fail(e); }
  MU.built(D.built);
  const $ = id => document.getElementById(id);
  const TH = D.th;
  const none = (id, title, why) => { $(id).innerHTML = `<h2>${title}</h2><p class="muted">${why}</p>`; };
  const pc = v => v == null ? '<span class="muted">–</span>' : `<span class="${MU.sgn(v)}">${pm(v)}</span>`;
  const prog = v => v == null ? '<span class="muted">–</span>' : `${MU.gauge(Math.max(0, Math.min(100, v)))}<b>${num(v, 0)}%</b>`;
  const rev = v => v == null ? '<span class="muted">자료 없음</span>' : `<span class="${v >= TH.rev_up ? 'up' : v <= TH.rev_dn ? 'down' : ''}">${pm(v, 1)}</span>`;
  const revNote = D.rev ? `리비전 = 범스보드 ${MU.md(D.rev.date)} 파일(${D.rev.n}종목)의 내년 영업이익 추정 1개월 변화, 여러 종목은 이익 합의 변화(Σ지금 ÷ Σ1개월 전 − 1).` : '리비전 자료 없음(범스보드 growth 파일을 찾지 못함 — 클라우드에서 혼자 돌 때).';

  // ── 시장: 대차잔고 숏커버 진행률 ──
  const M = D.market || {};
  if (M.all) {
    const rows = ['all', 'kospi', 'kosdaq'].filter(k => M[k]);
    $('market').innerHTML = `<h2>시장 숏커버 진행률 — 대차잔고 ${use('타이밍,흐름')} ${asof(M.all.date)}</h2>
      <p class="sub">진행률 = (최근 1년 고점 − 지금) ÷ (고점 − 고점 앞 1년의 바닥) — 쌓인 대차잔고(주수) 중 몇 %를 갚았나. 주가는 잔고 고점일 이후 최저 종가 대비. 기준: ${TH.early}% 아래 초입 · ${TH.done}% 위 대부분 끝남.</p>
      <div class="read">지금 읽으면 — ${esc(M.all.text)}. <b>${esc(M.all.read)}</b></div>
      <div class="scroll-x"><table class="tbl"><thead><tr><th>시장</th><th>잔고 (억 주)</th><th>고점 (날짜)</th><th>고점 대비</th><th>진행률</th><th>20일 변화</th><th>지수 저점 대비</th><th>고점일 대비</th><th>리비전 (종목 수)</th><th class="l">판단</th></tr></thead><tbody>
      ${rows.map(k => { const x = M[k]; return `<tr><td>${esc(x.name)}</td><td>${num(x.now)}</td><td>${num(x.peak)} <span class="muted small">${esc(MU.md(x.peak_date))}</span></td><td>${pc(x.from_peak)}</td><td>${prog(x.progress)}</td><td>${pc(x.d20)}</td><td>${x.days_since_peak ? pc(x.rebound) : '<span class="muted">–</span>'}</td><td>${x.days_since_peak ? pc(x.px_since_peak) : '<span class="muted">–</span>'}</td><td>${rev(x.rev)} <span class="muted small">${x.rev_n ?? ''}</span></td><td class="l small">${esc(x.read)}</td></tr>`; }).join('')}</tbody></table></div>
      ${rows.map(k => `<p class="small">${esc(M[k].text)}.</p>`).join('')}
      <div class="ch"></div>
      <p class="note">대차잔고에는 공매도 말고도 헤지·결제용 차입이 섞여 있다. 금액은 주가에 따라 움직여 <b>주수</b>로 본다. 자료 ${M.all.n}일(${esc(MU.md(M.all.start))}~) — 2023-11 ~ 2025-03 공매도 금지 기간이 끼어 있다. ${revNote} 점수로 합치지 않고 규칙 문장으로만 가른다 — <b>참고용</b>.</p>`;
    const C = D.chart;
    MChart.line($('market').querySelector('.ch'), { series: [{ name: '대차잔고 KOSPI+KOSDAQ (억 주)', d: C.bal.d, v: C.bal.v }, { name: 'KOSPI', d: C.kospi.d, v: C.kospi.v, axis: 'r', color: 'var(--c5)', width: 1.2 }], dec: 1, decR: 0, height: 230 });
  } else none('market', '시장 숏커버 진행률', '자료 없음 — 대차잔고(drv:loan_*)가 macro.db 에 없다.');

  // ── 펀딩숏 페어 ──
  const PR = D.pairs || [];
  if (PR.length) {
    let sel = PR[0].id;
    const shortTxt = L => !L.short ? '<span class="muted">자료 없음</span>' : L.short.d20 !== undefined
      ? `${esc(L.short.kind)} 20일 ${pm(L.short.d20)} · 60일 ${pm(L.short.d60)}`
      : `${esc(L.short.kind)} 20일 ${num(L.short.r20, 1)}% (20일 전 ${L.short.r20_prev == null ? '–' : num(L.short.r20_prev, 1) + '%'}) · 60일 ${num(L.short.r60, 1)}% <span class="muted small">자료 있는 종목 ${esc(L.short.cov)}</span>`;
    const legTxt = L => `${esc(L.name)}${L.draft ? ' <span class="tag">초안, 검수 필요</span>' : ''}${L.members.length ? ` <span class="muted small">(${L.members.map(m => esc(m.name)).join('·')}${L.missing.length ? ` — 일봉 없음 ${L.missing.join(',')}` : ''})</span>` : ''}`;
    const draw = () => {
      const x = PR.find(p => p.id === sel), ext = PR.filter(p => Math.abs(p.z ?? 0) >= TH.z_ext);
      $('pairs').innerHTML = `<h2>펀딩숏 페어 ${use('섹터,흐름')} ${asof(PR[0].date)}</h2>
        <p class="sub">펀딩숏 = 사고 싶은 쪽(B)을 사려고 크고 유동성 많은 쪽(A)을 판다. 가격비 A÷B(바스켓은 같은 비중, 매일 재조정)와 ${TH.z_win}일 z-점수, 각 다리의 잔고(대차) 또는 공매도 거래 비중 변화.</p>
        <div class="read">지금 읽으면 — ${PR.map(p => `<b>${esc(p.name)} ${pm(p.z, 2, '')}</b>`).join(' · ')}. ${ext.length ? `±${TH.z_ext} 밖: ${ext.map(p => esc(p.name)).join(', ')} — A 를 판 돈이 B 로 쏠린(또는 반대) 정도가 평소 범위를 벗어났다.` : `모두 ±${TH.z_ext} 안 — 평소 범위.`}</div>
        <div class="scroll-x"><table class="tbl"><thead><tr><th>페어</th><th>가격비</th><th>${TH.z_win}일 z</th><th>20일 전 z</th><th>비율 20일</th><th>60일</th><th class="l">A 잔고·공매도</th><th class="l">B 잔고·공매도</th><th>리비전 A / B</th></tr></thead><tbody>
        ${PR.map(p => `<tr class="click${p.id === sel ? ' sel' : ''}" data-id="${esc(p.id)}"><td>${esc(p.name)}${p.draft ? ' <span class="tag">초안</span>' : ''}</td><td>${num(p.ratio, 3)}</td><td>${MU.zbar(p.z)}<b class="${Math.abs(p.z ?? 0) >= TH.z_ext ? MU.sgn(p.z) : ''}">${pm(p.z, 2, '')}</b></td><td class="muted">${pm(p.z20, 2, '')}</td><td>${pc(p.c20)}</td><td>${pc(p.c60)}</td><td class="l small">${shortTxt(p.a)}</td><td class="l small">${shortTxt(p.b)}</td><td>${rev(p.a.rev)} / ${rev(p.b.rev)}</td></tr>`).join('')}</tbody></table></div>
        <p class="small"><b>${esc(x.name)}</b>: ${esc(x.read)}. A = ${legTxt(x.a)} · B = ${legTxt(x.b)}${x.b.draft_note || x.a.draft_note ? `<br><span class="muted">${esc(x.b.draft_note || x.a.draft_note)}</span>` : ''}</p>
        <div class="ch narrow"></div>
        <p class="note">줄을 누르면 그 페어의 z·가격비를 그린다. 자료 ${x.n ?? '–'}일(${esc(MU.md(x.start))}~). ${TH.z_win}일 z 는 짧은 창이라 추세가 길면 한쪽에 오래 머문다 — <b>참고용</b>. 지수 다리의 잔고 = 그 시장 대차잔고 주수 변화, 종목 바스켓 = 공매도 거래 비중(잔고 아님). 바스켓 계열은 <a class="lnk" href="pair.html">페어·상관 탭</a>에서도 고를 수 있다.</p>`;
      if (x.series) MChart.line($('pairs').querySelector('.ch'), { series: [{ name: `${x.name} ${TH.z_win}일 z`, d: x.series.d, v: x.series.z }, { name: '가격비', d: x.series.d, v: x.series.ratio, axis: 'r', color: 'var(--c5)', width: 1.2 }], hlines: [{ y: TH.z_ext, label: `+${TH.z_ext}` }, { y: -TH.z_ext, label: `−${TH.z_ext}` }, { y: 0, label: '0' }], dec: 2, decR: 3, height: 240 });
      else $('pairs').querySelector('.ch').innerHTML = '<p class="muted small">자료 없음</p>';
      $('pairs').querySelectorAll('tr.click').forEach(tr => tr.onclick = () => { sel = tr.dataset.id; draw(); });
    };
    draw();
  } else none('pairs', '펀딩숏 페어', '자료 없음 — inputs/short_pairs.json 을 확인.');

  // ── 업종 (대용) ──
  const SE = D.sectors || [];
  const SDR = D.short_daily || {};
  if (SE.length) {
    $('sector').innerHTML = `<h2>업종 — 공매도 거래 비중 대용 ${use('섹터')} ${asof(SE[0].date)}</h2>
      <p class="sub"><b>잔고가 아니다.</b> 업종별 종목 공매도 잔고가 없어, 공매도 자료가 있는 ${SDR.codes}종목(시총 상위·페어)을 WICS 업종으로 묶어 20일 공매도 거래 비중(Σ공매도 ÷ Σ거래량)의 고점 대비와 같은 비중 바스켓의 반등을 본다. ${SE.length}개 업종(종목 2개 이상).</p>
      <div class="scroll-x" style="max-height:420px;overflow-y:auto"><table class="tbl"><thead><tr><th>업종</th><th>종목</th><th>비중 20일</th><th>고점 대비</th><th>되돌림</th><th>바스켓 저점 대비</th><th>리비전</th></tr></thead><tbody>
      ${SE.map(x => `<tr title="${esc(x.text)}"><td>${esc(x.sector)}</td><td>${x.n}</td><td>${num(x.ratio, 1)}%</td><td>${pc(x.from_peak)}</td><td>${prog(x.progress)}</td><td>${x.days_since_peak ? pc(x.rebound) : '–'}</td><td>${rev(x.rev)}</td></tr>`).join('')}</tbody></table></div>
      <p class="note">되돌림 = 고점까지 오른 거래 비중 중 몇 %가 빠졌나(새 공매도가 줄었다는 뜻이지 갚았다는 뜻은 아니다). 줄에 마우스를 올리면 숫자 문장. 자료 ${esc(MU.md(SDR.from))}~.</p>`;
  } else none('sector', '업종 숏커버', '자료 없음 — 업종별 공매도 잔고를 받지 않는다(종목 공매도 거래 자료도 없음).');

  // ── 미국: FINRA 공매도 잔고 ──
  const US = D.us || [];
  if (US.length) {
    const top = US.filter(x => x.progress != null).sort((a, b) => b.progress - a.progress)[0];
    $('us').innerHTML = `<h2>미국 — 공매도 잔고 숏커버 진행률 ${use('흐름')} ${asof(US[0].date, 35)}</h2>
      <p class="sub">FINRA 공매도 잔고(월 2회, 2주쯤 늦음) — 이건 진짜 잔고다. 가격은 최신 종가까지.</p>
      <div class="read">지금 읽으면 — ${top ? `진행률이 가장 높은 것: <b>${esc(top.name)} ${num(top.progress, 0)}%</b> — ${esc(top.text)}.` : '자료 없음'} 리비전은 미국 종목에 없어 펀더로 가르지 못한다.</div>
      <div class="scroll-x"><table class="tbl"><thead><tr><th>종목</th><th>잔고 (백만 주)</th><th>고점 대비</th><th>진행률</th><th>가격 저점 대비</th><th>고점일 대비</th></tr></thead><tbody>
      ${US.map(x => `<tr title="${esc(x.text)}"><td>${esc(x.name)}${x.px_alt ? ' <span class="muted small">(가격 = 나스닥100)</span>' : ''}</td><td>${num(x.now, 1)}</td><td>${pc(x.from_peak)}</td><td>${prog(x.progress)}</td><td>${x.px_missing ? '<span class="muted">가격 없음</span>' : x.days_since_peak ? pc(x.rebound) : '–'}</td><td>${x.px_missing ? '' : x.days_since_peak ? pc(x.px_since_peak) : '–'}</td></tr>`).join('')}</tbody></table></div>`;
  } else none('us', '미국 공매도 잔고', '자료 없음');

  // ── 종목 (대용) ──
  const ST = D.stocks || [];
  if (ST.length) {
    const done = ST.filter(x => x.progress >= TH.done), dn = done.filter(x => x.rev != null && x.rev <= TH.rev_dn), up = done.filter(x => x.rev != null && x.rev >= TH.rev_up);
    $('stocks').innerHTML = `<h2>종목 — 공매도 거래 비중 대용 + 리비전 ${use('타이밍,섹터')} ${asof(ST[0].date)}</h2>
      <p class="sub"><b>잔고가 아니다.</b> 종목별 공매도 잔고를 받지 않아 20일 공매도 거래 비중의 고점 대비·되돌림을 본다(새 공매도가 얼마나 빠졌나). 시총 순. 옆에 내년 영업이익 추정 1개월 변화.</p>
      <div class="read">지금 읽으면 — ${ST.length}종목 중 새 공매도가 ${TH.done}% 넘게 빠진 종목 <b>${done.length}개</b>. 그중 이익 추정 하향(${TH.rev_dn}% 이하) <b>${dn.length}개</b>${dn.length ? ` (${dn.slice(0, 6).map(x => `${esc(x.name)} ${pm(x.rev, 1)}`).join(', ')})` : ''} — 메모 기준 과대낙폭 반등의 끝물 후보. 상향(+${TH.rev_up}% 이상) <b>${up.length}개</b>${up.length ? ` (${up.slice(0, 6).map(x => `${esc(x.name)} ${pm(x.rev, 1)}`).join(', ')})` : ''} — 펀더가 받치는 쪽.</div>
      <div class="scroll-x" style="max-height:560px;overflow-y:auto"><table class="tbl"><thead><tr><th>종목</th><th>시총 (조)</th><th class="l">업종</th><th>비중 20일</th><th>고점 (날짜)</th><th>고점 대비</th><th>되돌림</th><th>주가 저점 대비</th><th>고점일 대비</th><th>리비전</th></tr></thead><tbody>
      ${ST.map(x => `<tr title="${esc(x.text)} — ${esc(x.read)}"><td>${esc(x.name)}</td><td>${x.mc == null ? '–' : num(x.mc, 1)}</td><td class="l small muted">${esc(x.sector || '')}</td><td>${num(x.ratio, 1)}%</td><td>${num(x.ratio_peak, 1)}% <span class="muted small">${esc(MU.md(x.peak_date))}</span></td><td>${pc(x.from_peak)}</td><td>${prog(x.progress)}</td><td>${x.days_since_peak ? pc(x.rebound) : '–'}</td><td>${x.days_since_peak ? pc(x.px_since_peak) : '–'}</td><td>${rev(x.rev)}</td></tr>`).join('')}</tbody></table></div>
      <p class="note">자료 ${esc(MU.md(SDR.from))}~${esc(MU.md(SDR.to))}, ${SDR.codes}종목(시총 상위 40 + 페어 종목, 한국투자증권 API). 줄에 마우스를 올리면 숫자 문장과 판단. ${revNote}</p>`;
  } else none('stocks', '종목 숏커버', '자료 없음 — 종목별 공매도 잔고를 받지 않고, 공매도 거래 자료(short_daily)도 없다.');

  // ── 모의 포트 규율 (규칙만) ──
  $('rules').innerHTML = `<h2>모의 롱온리 규율 ${use('비중')}</h2>
    <p class="sub">개인 자료(<code>private/</code>, git 제외)라 이 화면에는 숫자를 싣지 않는다. 규칙과 보는 곳만.</p>
    <ul class="small">${(D.rules || []).map(t => `<li>${esc(t)}</li>`).join('')}</ul>
    <p class="note">보기: <code>python3 paper.py report</code> · 위클리 표 <code>python3 paper.py md</code> — 보유 종목마다 평단 대비 수익률·'틀린 매매' 표시·52주 최고 대비·신고가 유지 여부, 매도 기록의 사유 태그 집계. 매도할 때 <code>paper.py set 날짜 코드 목표% "이유" --why 틀렸다</code>, 지난 매도에 붙이기 <code>paper.py tag T0003 "더 좋은 게 나왔다"</code>.</p>`;
});
