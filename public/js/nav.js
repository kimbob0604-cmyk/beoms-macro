// Beom's Macro 메뉴: 매크로(beoms-macro)와 중국(beoms-china) 화면을 한 사이트처럼 잇는다.
// 두 저장소의 public/js/nav.js 는 같은 파일이다. 화면을 더하거나 옮기면 양쪽을 같이 고친다.
// 화면과 데이터는 각 저장소가 따로 갱신·배포한다. 여기서는 주소만 이어 준다.
const NAV = (() => {
  const M = 'macro', C = 'china';
  // 묶음은 질문 순서다: 지금 무엇이 중요한가 → 어디에 있나 → 돈값과 배관 → 누가 어디에 몰렸나 → 무엇에 약한가 → 한국에서 살 자리
  const GROUPS = [
    ['브리핑', [[M, 'today', 'index.html', '오늘']]],
    ['국면', [[M, 'regime', 'regime.html', '국면'], [M, 'weight', 'weight.html', '비중'], [M, 'ib', 'ib.html', 'IB 지표판']]],
    ['금리·크레딧', [[M, 'rates', 'rates.html', '금리 데스크'], [M, 'bond', 'bond.html', '채권·유동성'], [M, 'credit', 'credit.html', 'AI 크레딧']]],
    ['포지셔닝', [[M, 'flow', 'flow.html', '수급'], [M, 'deriv', 'deriv.html', '파생·평단'], [M, 'short', 'short.html', '숏커버·펀딩숏']]],
    ['위험', [[M, 'vol', 'vol.html', '변동성·자금흐름'], [M, 'sim', 'sim.html', '시뮬레이션']]],
    ['한국 전술', [[M, 'timing', 'timing.html', '타이밍'], [M, 'trend', 'trend.html', '추세추종'], [M, 'alert', 'alert.html', '시장경보'], [M, 'sector', 'sector.html', '섹터']]],
    ['중국', [[C, 'today', 'index.html', '중국 오늘'], [C, 'growth', 'growth.html', '성장'], [C, 'price', 'price.html', '물가·디플레'], [C, 'hog', 'hog.html', '돼지 사이클'], [C, 'credit', 'credit.html', '신용·정책'],
      [C, 'property', 'property.html', '부동산'], [C, 'external', 'external.html', '대외·원자재'], [C, 'market', 'market.html', '시장'], [C, 'pairs', 'pairs.html', '페어·상관'], [C, 'close', 'close.html', '중화권 마감']]],
    ['도구', [[M, 'pair', 'pair.html', '페어·상관'], [M, 'ref', 'ref.html', '참고 차트'], [M, 'glossary', 'glossary.html', '지표 사전'], [M, 'ledger', 'ledger.html', '원장']]],
  ];
  const PORT = { macro: 8770, china: 8780 };          // 이 컴퓨터에서 볼 때 (각 serve.py 기본 포트)
  // 다른 저장소 화면의 앞주소. 배포본은 같은 도메인의 옆 폴더, 로컬은 다른 포트
  function base(site, own) {
    if (site === own) return '';
    if (location.pathname.includes(`/beoms-${own}/`)) return `../beoms-${site}/`;
    return /^(127\.0\.0\.1|localhost)$/.test(location.hostname) ? `http://${location.hostname}:${PORT[site]}/` : `https://kimbob0604-cmyk.github.io/beoms-${site}/`;
  }
  function html(own, active) {
    const mine = it => it[0] === own && it[1] === active;
    const cur = GROUPS.find(([, items]) => items.some(mine)) || GROUPS[0];
    const url = it => base(it[0], own) + it[2];
    const top = GROUPS.map(([n, items]) => `<a class="tab tab-top${items === cur[1] ? ' on' : ''}" href="${url(items[0])}">${n}</a>`).join('');
    const sub = cur[1].length < 2 ? '' : `<div class="tabs-sub">${cur[1].map(it => `<a class="tab tab-sub${mine(it) ? ' on" aria-current="page' : ''}" href="${url(it)}">${it[3]}</a>`).join('')}</div>`;
    return `<nav class="tabs" aria-label="화면"><div class="tabs-top">${top}</div>${sub}</nav>`;
  }
  // 좁은 화면: 지금 탭이 옆으로 밀려 안 보이지 않게
  function reveal(root) {
    for (const row of root.querySelectorAll('.tabs-top, .tabs-sub')) {
      const on = row.querySelector('.tab.on');
      const over = on ? on.getBoundingClientRect().right - row.getBoundingClientRect().right : 0;
      if (over > 0) row.scrollLeft += over + 4;
    }
  }
  // 방금 맞게 넣은 암호가 다른 쪽에도 맞으면 그 열쇠도 이 기기에 기억한다 (두 번 묻지 않게). 암호가 다르면 그쪽에서 따로 묻는다.
  // 같은 도메인의 옆 폴더일 때만 한다 — 암호는 이 브라우저 밖으로 나가지 않는다.
  async function shareKey(own, pw) {
    const site = own === M ? C : M, dir = base(site, own);
    if (!dir.startsWith('../')) return false;
    try {
      const r = await fetch(`${dir}data/lock.json?t=${Math.floor(Date.now() / 60000)}`);
      if (!r.ok) throw new Error(`lock.json ${r.status}`);
      const lock = await r.json(), b64 = t => Uint8Array.from(atob(t), c => c.charCodeAt(0)), chk = b64(lock.check);
      const raw = await crypto.subtle.importKey('raw', new TextEncoder().encode(pw), 'PBKDF2', false, ['deriveKey']);
      const k = await crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt: b64(lock.salt), iterations: lock.iter }, raw, { name: 'AES-GCM', length: 256 }, true, ['decrypt']);
      try { await crypto.subtle.decrypt({ name: 'AES-GCM', iv: chk.slice(0, 12) }, k, chk.slice(12)); } catch (e) { return false; }      // 암호가 다르다
      localStorage.setItem(`${site}.key.${lock.salt.slice(0, 8)}`, btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.exportKey('raw', k)))));
      return true;
    } catch (e) { console.warn(`${site} 잠금 열쇠를 미리 만들지 못했다:`, e); return false; }
  }
  const home = own => `${base(M, own)}index.html`;      // 머리의 이름을 누르면 첫 화면
  return { html, home, reveal, shareKey };
})();
