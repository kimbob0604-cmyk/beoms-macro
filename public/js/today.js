// 오늘(흐름): 국면 · 신호 요약 · 오늘 바뀐 것 · 전일 미국 → 한국 · 크로스에셋 표
MU.page(async () => {
  MU.shell('today');
  const { num, chg, use, asof, esc } = MU;
  let T, M, S;
  try { [T, M, S] = await Promise.all([MU.get('today.json'), MU.get('monitor.json'), MU.get('status.json')]); } catch (e) { return MU.fail(e); }
  MU.built(T.built);

  // 늦은 지표 (수집 실패는 모든 화면 공통인 머리의 상태 표시·경고 띠가 알린다)
  document.getElementById('stale').innerHTML = S.stale.length ? `<div class="alert quiet">갱신이 늦은 지표 ${S.stale.length}개: ${S.stale.slice(0, 6).map(s => `${esc(s.name)} ${esc(s.asof)}`).join(', ')}${S.stale.length > 6 ? ' …' : ''}</div>` : '';

  // 분 단위 시세(P7): 30분 박자와 따로, 1분마다 스스로 바뀐다. 못 받아도 아래 칸은 그대로 나온다
  MU.live('live');

  // 브리핑: 세 층 알림의 L2 글(brief.py)을 첫 화면에 그대로 싣는다. 없으면 칸을 숨긴다(다른 칸은 그대로 나온다)
  MU.get('brief.json', { quiet: true }).then(B => {
    const lines = String(B?.preview?.l2 || '').split('\n').filter(x => x.trim() && !/화면에서 보기/.test(x));
    if (lines.length < 2) return;
    const row = x => { const i = x.indexOf(': '); return i > 0 && i < 14 ? `<li><b>${esc(x.slice(0, i))}</b><span>${esc(x.slice(i + 2))}</span></li>` : `<li><span>${esc(x)}</span></li>`; };
    const el = document.getElementById('brief');
    el.innerHTML = `<h2>${esc(lines[0])} <span class="small muted">지금 보낸다면 이렇게 나간다 · <a href="ledger.html">원장에서 긴급과 주간 보기</a></span></h2><ul class="brief">${lines.slice(1).map(row).join('')}</ul>`;
    el.hidden = false;
  }).catch(() => {});

  // 매크로 점수 — build.py regime() 의 두 축을 그대로 보인다(합친 점수는 없다). 옛 today.json 에는 _w1 이 없을 수 있다
  const R = T.regime;
  const diff = (now, old) => {
    if (now == null || old == null) return '<span class="muted">–</span>';
    const v = now - old;
    return `<span class="${MU.sgn(v)}">${v > 0 ? '▲ +' : v < 0 ? '▼ −' : '변화 없음 '}${num(Math.abs(v), 0)}</span>`;
  };
  const day = d => (d ? ` <span class="muted small">(${esc(MU.md(d))})</span>` : ' <span class="muted small">(기준일 없음)</span>');
  const axis = (name, k, words) => {
    const v = R[k], all = Object.entries(R[`${k}_parts`] || {}), has = all.filter(([, x]) => x != null), when = R[`${k}_asof`] || {};
    // 축 = 묶음 평균들의 평균(상관 높은 구성은 한 묶음). 구성 하나가 50에서 밀어낸 몫 = (점수 − 50) ÷ (그 묶음의 구성 수 × 묶음 수)
    const tag = (R.bundles || {})[k] || {}, size = {};
    has.forEach(([nm]) => { const b = tag[nm] || nm; size[b] = (size[b] || 0) + 1; });
    const nb = Object.keys(size).length || 1;
    const top = v == null ? [] : has.map(([nm, x]) => [nm, x, (x - 50) / ((size[tag[nm] || nm] || 1) * nb)]).sort((a, b) => Math.abs(b[2]) - Math.abs(a[2])).slice(0, 3);
    const flags = [R[`${k}_band`] ? `점수가 완충(${(R.band || [45, 55]).join('~')}) 안이다. 이 사이에서는 칸을 바꾸지 않는다` : '', R[`${k}_split`] ? `구성이 엇갈린다(묶음 사이 흩어짐 ${num(R[`${k}_sd`], 0)}). 평균 하나로 읽기 어렵다` : ''].filter(Boolean);
    return `<div><div class="muted small">${name}</div>
      <div class="big">${v == null ? '–' : num(v, 0)}<small> / 100 · ${v == null ? '자료 부족' : words[v >= 50 ? 0 : 1]}</small></div>
      ${v == null ? `<p class="small">값 있는 구성 ${has.length}개, 최소 ${R.min_parts ?? 4}개가 필요해 점수를 내지 않는다.</p>` : ''}
      <div class="kv"><div><span>전일 대비</span> <b>${diff(v, R[`${k}_d1`])}</b></div><div><span>전주 대비</span> <b>${diff(v, R[`${k}_w1`])}</b></div></div>
      ${flags.length ? `<p class="small warn-text">${flags.join('<br>')}</p>` : ''}
      <ul class="contrib">${top.map(([nm, x, c]) => `<li><span>${esc(nm)} <span class="muted small">${num(x, 0)}점</span></span><b class="${MU.sgn(c)}">약 ${c > 0 ? '+' : c < 0 ? '−' : '±'}${num(Math.abs(c), 1)}</b></li>`).join('')}</ul>
      <p class="small muted">구성 전부(각 0~100, 괄호는 기준일): ${all.map(([nm, x]) => `${esc(nm)} <b>${x == null ? '–' : num(x, 0)}</b>${day(when[nm])}`).join(', ')}</p></div>`;
  };
  const MEAN = { '순항': '위험선호 높음 · 유동성·크레딧 양호', '과열·균열': '위험선호 높음 · 유동성·크레딧 악화', '눌림': '위험선호 낮음 · 유동성·크레딧 양호', '위기': '위험선호 낮음 · 유동성·크레딧 악화' };
  document.getElementById('score').innerHTML = `<h2>매크로 점수 ${use('비중')}</h2>
    <p class="sub">위험선호와 유동성·크레딧 두 축(0~100, 50이 기준). 하나로 합친 점수는 없고, 종합 등급은 두 축이 놓인 국면 칸이다. 칸은 점수가 ${(R.band || [45, 55])[1]}를 넘거나 ${(R.band || [45, 55])[0]} 아래로 내려가야 바뀐다.</p>
    <div class="read">종합 등급 <b>${esc(R.cell || '자료 부족')}</b>${R.cell ? ` — ${MEAN[R.cell] || ''}` : ''}${R.cell_d1 && R.cell_d1 !== R.cell ? ` (전일 ${esc(R.cell_d1)})` : ''}${R.cell && R.since ? ` <span class="muted small">${esc(MU.md(R.since))}부터</span>` : ''}${R.cell && R.cell_raw && R.cell_raw !== R.cell ? ` <span class="muted small">· 50 한 줄로 자르면 ${esc(R.cell_raw)}</span>` : ''}</div>
    <div class="grid2" style="margin:10px 0 0">${axis('위험선호', 'risk', ['높음', '낮음'])}${axis('유동성·크레딧', 'liq', ['양호', '악화'])}</div>
    <p class="note">서로 상관이 높은 구성은 한 묶음으로 한 번만 센다(위험선호: 고베타÷저변동과 경기소비÷필수소비 / 유동성·크레딧: 스프레드 셋, 순유동성과 금융여건, 달러와 실질금리). 크게 기여한 3개 = (구성 점수 − 50) ÷ (묶음 안 구성 수 × 묶음 수)의 절댓값 순. 그 축 점수를 50에서 올린(+)·내린(−) 점수이며, 반올림한 구성 점수로 셈해 '약'이다.
      전일 = ${R.d1_date ? esc(MU.md(R.d1_date)) : '–'}, 전주 = 5거래일 전${R.w1_date ? `(${esc(MU.md(R.w1_date))})` : ''} 값과의 차이(S&P500 거래일 기준).</p>`;

  // 국면
  const cells = [['순항', '추세 따라가기, 섹터 선택이 중요', 1, 1], ['과열·균열', '신규 매수 자제, 크레딧 주시', 1, 0], ['눌림', '타이밍 신호의 무게가 가장 큼', 0, 1], ['위기', '과매도 신호가 일찍 켜진다 — 확인 뒤에', 0, 0]];
  const cell = ([n, d]) => `<div class="cell${R.cell === n ? ' now' : R.cell_prev === n ? ' was' : ''}"><b>${n}${R.cell === n ? ' ← 지금' : R.cell_prev === n ? ' (한 달 전)' : ''}</b><span>${d}</span></div>`;
  document.getElementById('regime').innerHTML = `<h2>국면 ${use('비중')}</h2>
    <p class="sub">위험선호와 유동성, 크레딧을 각각 백분위(0~100)로 본다. 일간 지표는 약 2년, 주간 지표는 약 5년 안에서의 위치. 50이 기준.</p>
    <div class="regime"><div></div><div class="ax">유동성·크레딧 양호</div><div class="ax">유동성·크레딧 악화</div>
      <div class="ax">위험선호 높음</div>${cell(cells[0])}${cell(cells[1])}
      <div class="ax">위험선호 낮음</div>${cell(cells[2])}${cell(cells[3])}</div>
    <div class="read">한 달 전과 비교 — 위험선호 <b>${R.risk_prev ?? '–'}</b> → <b>${R.risk ?? '–'}</b>, 유동성과 크레딧 <b>${R.liq_prev ?? '–'}</b> → <b>${R.liq ?? '–'}</b>, ${!R.cell || !R.cell_prev ? '<b>자료 부족</b>으로 칸 이동은 판단하지 않는다' : R.cell !== R.cell_prev ? `<b>${esc(R.cell_prev)}</b>에서 <b>${esc(R.cell)}</b> 칸으로 이동` : `같은 <b>${esc(R.cell)}</b> 칸`}.</div>
    <p class="note">네 칸에서 그 뒤 자산이 실제로 어땠는지, 성장 × 물가 평면은 <a class="lnk" href="regime.html">국면 탭</a>에 있다. 유동성·크레딧 축은 신용 스프레드·연준 순유동성·금융여건·달러·실질금리로 계산한다(<a class="lnk" href="weight.html">비중 탭</a>). 국면별 주식 비중은 사이트가 정하지 않는다 — 비중 탭의 '내 비중표'에 직접 적는다.</p>`;

  // 신호 요약
  const B = T.bottom, H = T.hot;
  document.getElementById('signals').innerHTML = `<h2>과매도·과열 신호 ${use('타이밍')}</h2><p class="sub">한국 시장 전체 기준. 자세한 내용과 과거 근거는 타이밍 탭.</p>
    <div class="grid2" style="margin:0"><div><div class="muted small">바닥 신호</div><div class="big">${B.count}<small> / ${B.max}</small></div><p class="small">${B.on.length ? B.on.map(esc).join('<br>') : '<span class="muted">켜진 조건 없음</span>'}</p></div>
    <div><div class="muted small">과열 신호</div><div class="big">${H.count}<small> / ${H.max}</small></div><p class="small">${H.on.length ? H.on.map(esc).join('<br>') : '<span class="muted">켜진 조건 없음</span>'}</p></div></div>
    ${T.fg ? `<div class="kv" style="margin-top:12px">${T.fg.kr ? `<div><span>한국판 공탐지수</span> <b>${num(T.fg.kr.last, 0)}</b></div>` : ''}${T.fg.cnn ? `<div><span>CNN 공탐지수</span> <b>${num(T.fg.cnn.last, 0)}</b></div>` : ''}${T.fg.stress ? `<div><span>AI 크레딧 스트레스</span> <b>${num(T.fg.stress.last, 0)}</b> <a class="lnk small" href="credit.html">보기</a></div>` : ''}</div>` : ''}
    ${T.ib ? `<div class="kv"><div><span>위험선호 지수(RAI식)</span> <b>${MU.pm(T.ib.rai.last, 2, '')}</b></div><div><span>200일선 위인 나라</span> <b>${num(T.ib.gb.last, 0)}%</b></div><div><span>패닉/유포리아식</span> <b>${num(T.ib.pe.last, 0)}</b></div><div><span>CTA 추정 주식 포지션</span> <b>${MU.pm(T.ib.cta.last, 0)}</b> <a class="lnk small" href="ib.html">IB 지표판</a></div></div>` : ''}
    <p class="note"><a href="timing.html" style="text-decoration:underline">타이밍 탭에서 조건별 값과 신호 뒤 수익률 보기 →</a></p>`;

  // 오늘 바뀐 것
  const mv = T.movers.map(m => `<li>${use('흐름')}<span><b>${esc(m.name)}</b> ${chg(m.d1, m.diff)} — 평소의 ${num(Math.abs(m.z), 1)}배 움직임 <span class="muted small">(${esc(MU.md(m.date))})</span></span></li>`).join('');
  const ch = T.changes.map(c => `<li>${use(c.use)}<span>${esc(c.text)} <span class="muted small">(${esc(MU.md(c.date))})</span></span></li>`).join('');
  document.getElementById('changes').innerHTML = `<h2>오늘 바뀐 것</h2><p class="sub">기준선을 넘은 지표와, 하루 변화가 최근 1년 평소(표준편차)의 2배를 넘은 지표.</p>
    <ul class="chg-list">${ch + mv || '<li class="muted">기준선을 넘거나 크게 움직인 지표가 없다.</li>'}</ul>`;

  // 전일 미국 → 한국
  const U = T.us2kr, k = U.kospi;
  const rows = ['px:ndx', 'px:spx', 'px:sox'].map(key => { const u = U[key]; return `<tr><td>${esc(u.name)}</td><td>${chg(u.us_chg)}</td><td>${num(u.beta)}</td><td>${num(u.corr)}</td><td>${chg(u.implied)}</td></tr>`; }).join('');
  const c = U['px:ndx'].corr;
  document.getElementById('us2kr').innerHTML = `<h2>전일 미국 → 한국 ${use('흐름')} ${asof(U['px:ndx'].us_date)}</h2>
    <p class="sub">최근 60일 동안 KOSPI가 직전 미국 장을 얼마나 따라갔나.</p>
    <table class="tbl"><thead><tr><th>미국 (직전 장)</th><th>등락</th><th>민감도</th><th>상관</th><th>민감도 × 등락</th></tr></thead><tbody>${rows}</tbody></table>
    <div class="read">지금 읽으면 — 나스닥과의 상관 <b>${num(c)}</b>: ${c >= 0.5 ? '한국장이 미국을 강하게 따라가는 구간(매크로가 끄는 장)' : c >= 0.3 ? '미국 영향이 보통인 구간' : '미국과 따로 움직이는 구간 — 국내 요인·업종 장세에 무게'}.
      ${k.after_us ? `KOSPI ${esc(MU.md(k.date))} 실제 등락 ${chg(k.chg)}.` : `KOSPI 최근 종가는 ${esc(MU.md(k.date))} (${chg(k.chg)}) — 미국 장 이전.`}</div>
    <p class="note">'민감도 × 등락'은 과거 60일의 평균 관계를 곱한 값일 뿐 예측이 아니다.</p>`;

  // 크로스에셋 표
  let body = '';
  for (const g of M.groups) {
    const rs = M.rows.filter(r => r.grp === g);
    if (!rs.length) continue;
    body += `<tr class="grp"><td colspan="10">${esc(g)}</td></tr>` + rs.map(r => `<tr class="click" data-k="${r.k.replace(':', '_')}"><td>${esc(r.name)}</td><td class="b">${num(r.last, r.dec)}</td><td>${chg(r.d1, r.diff)}</td><td>${chg(r.w1, r.diff)}</td><td>${chg(r.m1, r.diff)}</td><td>${chg(r.ytd, r.diff)}</td>
      <td class="${Math.abs(r.z ?? 0) >= 2 ? 'zbig ' + MU.sgn(r.z) : 'muted'}">${r.z == null ? '–' : (r.z > 0 ? '+' : '') + num(r.z, 1)}</td><td>${MU.pos(r.pos)}</td><td>${MU.spark(r.spark)}</td><td class="muted small">${esc(MU.md(r.date))}</td></tr>`).join('');
  }
  document.getElementById('monitor').innerHTML = `<h2>크로스에셋 모니터 ${use('흐름')}</h2>
    <p class="sub">금리·변동성은 차이(포인트), 나머지는 %. z = 오늘 변화 ÷ 최근 1년 평소 변화. 줄을 누르면 페어 화면에서 KOSPI와 겹쳐 본다.</p>
    <div class="scroll-x"><table class="tbl"><thead><tr><th>지표</th><th>현재</th><th>1일</th><th>1주</th><th>1개월</th><th>연초 대비</th><th>z</th><th>52주 위치</th><th>60일</th><th>기준일</th></tr></thead><tbody>${body}</tbody></table></div>`;
  document.querySelectorAll('#monitor tr.click').forEach(tr => tr.onclick = () => { location.href = `pair.html?a=kr_kospi&b=${tr.dataset.k}`; });

  document.getElementById('foot').innerHTML = `자료: Yahoo Finance · CBOE · KRX Open API · 한국투자증권 API · FRED · ECOS · 금융투자협회 · CFTC · FINRA · 종목 일봉(기존 DB). 계열 ${S.n_series}개, 약 30분마다 갱신. 이 화면은 정보 정리용이며 매수·매도 권유가 아니다.`;
});
