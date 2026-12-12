// 참고 차트: 메모리 현물가 · KOSPI 쏠림 · 한국 vs 대만 낙폭 · 대만 외국인 수급 · AI 토큰 사용량 (하루 두 번 07·19시)
MU.page(async () => {
  MU.shell('ref');
  const { num, use, asof, esc, pm } = MU;
  let D;
  try { D = await MU.get('ref.json'); } catch (e) { return MU.fail(e); }
  MU.built(D.built);
  const $ = id => document.getElementById(id);
  const ser = (o, name, x = {}) => ({ name, d: o.d, v: o.v, ...x });
  const hide = id => { $(id).style.display = 'none'; };
  const growing = (n, unit = '일') => n < 20 ? `<span class="small muted">— 2026-11-30부터 쌓는 중(${n}${unit}치)</span>` : '';

  // ① 메모리 현물가
  (function mem() {
    const M = D.mem;
    if (!M || !M.items.length) return hide('mem');
    const I = Object.fromEntries(M.items.map(x => [x.k, x]));
    const rows = M.items.map(x => `<tr><td><b>${esc(x.name)}</b></td><td class="b">$${num(x.last, x.last < 100 ? 3 : 1)}</td><td>${MU.chg(x.chg, false, 2)}</td><td>${MU.chg(x.w1, false, 1)}</td><td>${MU.chg(x.m1, false, 1)}</td><td>${esc(MU.md(x.date))}</td></tr>`).join('');
    const dn = M.items.filter(x => x.chg != null && x.chg < 0).length, up = M.items.filter(x => x.chg != null && x.chg > 0).length;
    const n = Math.max(...M.items.map(x => x.n));
    $('mem').innerHTML = `<h2>메모리 현물가 ${use('섹터')} ${asof(I.ddr5_16g?.date)}</h2>
      <p class="sub">현물가는 계약가보다 먼저 움직인다 — 삼성전자·SK하이닉스 이익 추정이 바뀌기 전에 보이는 신호. 칩(DDR5·DDR4)은 매일, 모듈·웨이퍼는 주 1회 갱신된다.</p>
      <div class="stat"><div><span>DXI 메모리 지수</span><b>${M.dxi ? num(M.dxi.last, 0) : '–'}</b> <span>${M.dxi ? esc(MU.md(M.dxi.date)) : ''}</span></div>
        <div><span>DDR5 16Gb 칩</span><b>$${num(I.ddr5_16g?.last, 2)}</b> <span>전 세션 ${pm(I.ddr5_16g?.chg, 2)}</span></div>
        <div><span>서버 RDIMM 32GB</span><b>$${num(I.rdimm32?.last, 0)}</b> <span>직전 ${pm(I.rdimm32?.chg, 2)}</span></div></div>
      <div class="ch"></div>
      <div class="read">지금 읽으면 — ${M.items.length}개 품목 중 직전 대비 <b>내린 것 ${dn}개</b>, 오른 것 ${up}개.
        ${dn > up ? '현물가가 꺾이는 쪽 — 계약가 상승 폭이 줄어들 수 있다는 신호(메모리 주식에 먼저 반영되는 경우가 많다)' : up > dn ? '현물가가 오르는 쪽 — 계약가 협상에 힘이 실린다' : '방향이 갈린다'}. ${growing(n)}</div>
      <div class="scroll-x"><table class="tbl"><thead><tr><th>품목</th><th>현물가</th><th>직전 대비</th><th>1주</th><th>1달</th><th>갱신</th></tr></thead><tbody>${rows}</tbody></table></div>
      <p class="note">DRAMeXchange 첫 화면에 공개된 세션 평균가. '직전 대비'는 그 표에 나온 전 세션 대비 등락이다. 과거 이력은 유료라 2026-11-30부터 하루 두 번 쌓는다 — 1주·1달 변화는 이력이 찬 뒤에 나온다.</p>`;
    const S = [I.ddr5_16g && ser(I.ddr5_16g.series, 'DDR5 16Gb'), I.ddr4_16g && ser(I.ddr4_16g.series, 'DDR4 16Gb', { color: 'var(--c2)' }), I.rdimm32 && ser(I.rdimm32.series, 'RDIMM 32GB (오른쪽)', { axis: 'r', color: 'var(--c6)' })].filter(Boolean);
    if (n < 3) $('mem').querySelector('.ch').outerHTML = `<p class="note">그래프는 점이 3개 이상 쌓이면 그린다(하루 두 번 쌓는 중, 지금 ${n}개).</p>`;
    else MChart.line($('mem').querySelector('.ch'), { series: S, dec: 2, decR: 0, height: 230 });
  })();

  // ② KOSPI 쏠림
  (function conc() {
    const C = D.conc;
    if (!C) return hide('conc');
    $('conc').innerHTML = `<h2>KOSPI 쏠림 — 반도체 5종목 뺀 지수 ${use('비중,섹터')} ${asof(C.date)}</h2>
      <p class="sub">삼성전자·삼성전자우·SK하이닉스·SK스퀘어·삼성전기를 빼고 시총가중으로 다시 계산한 KOSPI(2023-09-12 = 100). 지수가 오르는데 이 선이 못 따라가면 '몇 종목만 오르는 장'이다.</p>
      <div class="stat"><div><span>올해 KOSPI (다시 계산)</span><b>${pm(C.ytd.all, 1)}</b> <span>1달 ${pm(C.m1.all, 1)}</span></div>
        <div><span>올해 5종목 뺀 KOSPI</span><b>${pm(C.ytd.ex5, 1)}</b> <span>1달 ${pm(C.m1.ex5, 1)}</span></div>
        <div><span>5종목 시총 비중</span><b>${num(C.share_last, 1)}%</b> <span>연초 ${num(C.share_y, 1)}%</span></div></div>
      <div class="ch"></div>
      <div class="read">지금 읽으면 — 1년 고점 대비 KOSPI ${pm(C.dd.all, 1)}, 5종목 뺀 KOSPI ${pm(C.dd.ex5, 1)}, 반도체 5종목 ${pm(C.dd.semi5, 1)}.
        ${C.ytd.ex5 != null && C.ytd.all != null ? (C.ytd.ex5 < 0 && C.ytd.all > 0 ? '<b>5종목을 빼면 올해 마이너스</b> — 지수 수익률이 소수 종목에서만 나온다. 지수만 보고 시장이 좋다고 읽으면 안 되는 구간' : C.ytd.ex5 > C.ytd.all ? '<b>나머지 종목이 지수보다 잘 버틴다</b> — 반도체 밖으로 확산' : '반도체가 지수를 끌고 나머지는 뒤따르는 중') : ''}.</div><div class="ch c2"></div>
      <p class="note">KRX 시총으로 날마다 전날 시총을 가중치로 쓴 수익률을 이어 붙였다(상장·폐지에 흔들리지 않게). 공식 KOSPI 와 조금 다를 수 있다(유동비율 미반영). 이 사이트의 종목 시세는 2023-09-12 부터 KOSPI 시총의 대부분(약 250종목, 2025-07 부터 전 종목)을 덮어 그날부터 그린다.</p>`;
    MChart.line($('conc').querySelector('.ch'), { series: [ser(C.all, 'KOSPI (다시 계산)'), ser(C.ex5, '5종목 뺀 KOSPI', { color: 'var(--c3)' }), ser(C.semi5, '반도체 5종목 (오른쪽)', { axis: 'r', color: 'var(--c6)', width: 1.2 })], dec: 0, decR: 0, height: 250 });
    MChart.line($('conc').querySelector('.c2'), { series: [ser(C.share, '반도체 5종목 시총 비중 (%)', { color: 'var(--c4)' })], dec: 1, height: 160 });
  })();

  // ③ 한국 vs 대만 낙폭
  (function krtw() {
    const K = D.krtw;
    if (!K) return hide('krtw');
    const L = K.last, S = K.series;
    $('krtw').innerHTML = `<h2>한국 vs 대만 — 1년 고점 대비 ${use('흐름')} ${asof(K.date)}</h2>
      <p class="sub">같은 반도체 시장인데 얼마나 다르게 빠졌나. 달러 기준은 외국인이 실제로 본 손실 — 환율 변화가 얹힌다.</p>
      <table class="tbl"><thead><tr><th></th><th>현지 통화</th><th>달러</th></tr></thead><tbody>
        <tr><td><b>KOSPI</b></td><td class="${MU.sgn(L.kospi)}">${pm(L.kospi, 1)}</td><td class="${MU.sgn(L.kospi_usd)}">${pm(L.kospi_usd, 1)}</td></tr>
        <tr><td><b>대만 가권</b></td><td class="${MU.sgn(L.twii)}">${pm(L.twii, 1)}</td><td class="${MU.sgn(L.twii_usd)}">${pm(L.twii_usd, 1)}</td></tr></tbody></table>
      <div class="ch"></div>
      <div class="read">지금 읽으면 — 현지 통화로 KOSPI 가 대만보다 <b>${num(Math.abs((L.kospi ?? 0) - (L.twii ?? 0)), 1)}%p ${(L.kospi ?? 0) < (L.twii ?? 0) ? '더 빠졌다' : '덜 빠졌다'}</b>.
        ${L.kospi_usd != null && L.twii_usd != null ? `달러 기준 차이는 ${num(Math.abs(L.kospi_usd - L.twii_usd), 1)}%p — ${Math.abs(L.kospi_usd - L.twii_usd) < Math.abs(L.kospi - L.twii) ? '환율이 차이를 줄여 준다' : '환율이 차이를 더 벌린다'}.` : ''}</div>`;
    MChart.line($('krtw').querySelector('.ch'), { series: [ser(S.kospi, 'KOSPI'), ser(S.twii, '대만 가권', { color: 'var(--c3)' }), S.kospi_usd && ser(S.kospi_usd, 'KOSPI (달러)', { dash: true }), S.twii_usd && ser(S.twii_usd, '대만 (달러)', { color: 'var(--c3)', dash: true })].filter(Boolean), dec: 1, zero: true, height: 230 });
  })();

  // ④ 대만 외국인 수급
  (function twflow() {
    const T = D.twflow;
    if (!T) return hide('twflow');
    const eok = v => v == null ? '–' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${num(Math.abs(v), 0)}억`;
    $('twflow').innerHTML = `<h2>대만 외국인 순매수 ${use('흐름')} ${asof(T.date)}</h2>
      <p class="sub">대만 증권거래소 집계, 단위 억 대만달러(1억 대만달러 ≈ 45억 원). 한국 외국인 수급과 같은 방향인지 보면 '아시아 반도체 전체에서 빼는 중'인지 '한국만'인지 갈린다.</p>
      <div class="stat"><div><span>최근 하루</span><b>${eok(T.last)}</b></div><div><span>최근 20일 합계</span><b>${eok(T.d20)}</b> <span>투신 ${eok(T.trust20)}</span></div><div><span>최근 12개월</span><b>${eok(T.m12)}</b></div></div>
      <div class="ch"></div>
      <div class="read">지금 읽으면 — 외국인은 최근 20일 <b>${eok(T.d20)}</b>${T.d20 < 0 ? ' 팔았다' : ' 샀다'}. ${T.trust20 != null ? `같은 기간 대만 국내 펀드(투신)는 ${eok(T.trust20)} — ${T.d20 < 0 && T.trust20 > 0 ? '<b>외국인이 판 것을 국내 펀드가 받는 중</b>' : '외국인과 같은 방향'}.` : ''}
        ${T.n < 200 ? `<span class="small muted">일별 이력은 하루 두 번 20일씩 채우는 중(${T.n}일치).</span>` : ''}</div>`;
    MChart.line($('twflow').querySelector('.ch'), { series: [ser(T.sum20, '외국인 20일 합계 (억 대만달러)', { bars: true, color: 'var(--c2)' }), T.twii && ser(T.twii, '대만 가권 (오른쪽)', { axis: 'r', color: 'var(--c5)', width: 1.2 })].filter(Boolean), dec: 0, decR: 0, zero: true, height: 230 });
  })();

  // ⑤ AI 토큰 사용량
  (function ai() {
    const A = D.ai;
    if (!A) return hide('ai');
    const NM = { anthropic: '앤트로픽', google: '구글', openai: '오픈AI', 'x-ai': 'xAI', cn: '중국 모델', etc: '그 밖' };
    const sh = Object.entries(A.share).sort((a, b) => b[1] - a[1]);
    $('ai').innerHTML = `<h2>AI 토큰 사용량 — OpenRouter ${use('섹터')} ${asof(A.date)}</h2>
      <p class="sub">여러 회사 모델을 한 API 로 쓰는 중개 서비스 OpenRouter 의 주간 토큰(상위 20개 모델 합계). 전체 시장의 일부지만 매주 공개되는 몇 안 되는 'AI 실제 사용량' 숫자다. GPU 임대가격은 AI 크레딧 탭.</p>
      <div class="stat"><div><span>주간 토큰</span><b>${num(A.last, 1)}조</b> <span>${A.prev != null ? `전주 ${pm((A.last / A.prev - 1) * 100, 1)}` : '전주 값은 다음 주부터'}</span></div>
        ${sh.slice(0, 2).map(([g, v]) => `<div><span>${esc(NM[g] || g)} 비중</span><b>${num(v, 1)}%</b></div>`).join('')}</div>
      <div class="ch"></div>
      <div class="read">지금 읽으면 — 비중: ${sh.map(([g, v]) => `${esc(NM[g] || g)} ${num(v, 1)}%`).join(' · ')}. ${growing(A.n, '주')}</div>
      <p class="note">토큰 '수' 기준이라 값싼(무료·flash) 모델 비중이 크게 나온다 — 회사별 매출 비중이 아니다. 볼 것은 주간 총량의 추세(AI 실제 사용이 계속 늘고 있나)와 비중의 이동이다.</p>`;
    if (A.n < 3) $('ai').querySelector('.ch').outerHTML = `<p class="note">그래프는 3주치가 쌓이면 그린다(지금 ${A.n}주).</p>`;
    else MChart.line($('ai').querySelector('.ch'), { series: [ser(A.series, '주간 토큰 (조)', { bars: true }), ...sh.slice(0, 3).map(([g]) => [g, A.share_s[g]]).map(([g, o], i) => ser(o, `${NM[g] || g} 비중 (오른쪽, %)`, { axis: 'r', color: ['var(--c6)', 'var(--c3)', 'var(--c4)'][i] }))], dec: 1, decR: 1, height: 200 });
  })();
});
