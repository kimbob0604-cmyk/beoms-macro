// Beom's Macro 공통: 머리(탭)·테마·숫자 포맷·용도 배지·작은 선 그림
const MU = (() => {
  const USE = { '흐름': 'flow', '타이밍': 'timing', '비중': 'weight', '섹터': 'sector' };
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // ── 받기 상태 · 다시 받기 (화면에 보이는 것은 ui.js) ──
  const failed = new Map();     // 파일 → 까닭 (받지 못함, 그리다 멈춤)
  const pages = [];             // 화면을 그리는 함수들 — '다시 받기'가 새로고침 없이 다시 부른다
  let running = 0, pending = 0, tries = 0, builtAt = '', status = null, health = null;
  let touched = 0, autoOn = true;            // 열어 둔 화면 스스로 바꾸기 (아래 autoCheck)
  const AUTO_MS = 180000, QUIET_MS = 45000;

  // 지금도 실패 상태인 수집만. run_daily.py 는 실패를 'vol' 처럼 묶음 이름으로, 수집기는 성공을 'vol.cboe' 처럼 하위 이름으로 적어
  // 묶음 이름의 옛 실패가 마지막 기록으로 남는다 → 그 뒤에 하위 이름의 성공이 있으면 풀린 것으로 본다
  const openFailures = jobs => Object.entries(jobs || {}).filter(([k, j]) => !j.ok
    && !Object.entries(jobs).some(([n, o]) => o.ok && n.startsWith(`${k}.`) && o.at > j.at));
  // 잇따라 세 번 실패했거나 마지막 성공이 하루 넘게 전이면 오류, 그 전까지는 주의(직전까지 정상이었고 앞서 받은 값을 쓴다). fails 가 없는 옛 자료는 오류로 본다
  const ms = t => Date.parse(String(t).replace(' ', 'T'));
  const grave = j => j.fails == null || j.fails >= 3 || !j.ok_at || ms(j.at) - ms(j.ok_at) > 864e5;
  function paint() {
    if (!health) return;
    const at = builtAt || (failed.size ? '' : status?.built || '');      // 페어 화면처럼 built 가 없는 곳은 status.json 의 것
    const el = document.getElementById('built');
    if (el && (el.dataset.at || '') !== at) { el.dataset.at = at; el.textContent = at ? `갱신 ${at}` : ''; }
    health.update({ busy: running > 0 || pending > 0, at, shown: builtAt, loadError: [...new Set(failed.values())].join(', '),
      failed: openFailures(status?.jobs).map(([k, j]) => [k, j.at, grave(j)]) });
  }
  const loadStatus = () => get('status.json').then(s => { status = s; }, () => { status = null; }).then(paint);
  function settle() {
    if (running) return;
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', settle, { once: true });   // 타이밍 화면은 스크립트가 둘
    else UI.settle();
  }
  async function run(fn) {
    running++;
    document.querySelectorAll('[data-sk]').forEach(el => { if (!el.firstElementChild) UI.skeleton(el, el.dataset.sk); });
    paint();
    try { await fn(); } catch (e) { fail(e); } finally { running--; settle(); paint(); }
  }
  // 화면 스크립트는 MU.page(async () => { … }) 로 감싼다
  const page = fn => { pages.push(fn); return run(fn); };
  async function retry() {
    if (running || pending) return;
    tries++;
    failed.clear();
    document.querySelectorAll('[data-sk]').forEach(el => { el.hidden = false; el.style.display = ''; });   // 자료가 없어 숨겼던 칸도 다시 그려 본다
    await Promise.all([loadStatus(), ...pages.map(run)]);
    if (failed.size) UI.toast('다시 받지 못했다. 연결을 확인하고 한 번 더 눌러 달라.', { kind: 'error', key: 'retry' });
    else UI.toast(`다시 받았다${builtAt ? ` — 데이터 ${UI.when(builtAt)} 기준` : ''}`, { key: 'retry' });
  }
  // 열어 둔 화면이 스스로 바뀌게: 3분마다 빌드 시각만 보고, 새 빌드가 올라왔으면 화면 함수를 다시 부른다.
  // 가려진 탭, 방금 만진 화면(45초), 글자를 넣는 중인 화면은 건드리지 않고 다음 차례에 다시 본다. 3D 처럼 다시 그리면 손해인 화면은 MU.auto(false) 로 끄고 알림만 띄운다.
  async function autoCheck() {
    if (document.hidden || running || pending || failed.size || !status?.built) return;
    let s;
    try { s = await get('status.json', { quiet: true }); } catch (e) { return; }
    if (!s?.built || s.built <= status.built) return;
    if (!autoOn) { status = s; paint(); return UI.toast(`새 데이터가 올라왔다(${UI.when(s.built)}). 다시 받기를 누르면 바뀐다.`, { key: 'auto' }); }
    if (Date.now() - touched < QUIET_MS || /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '')) return;
    const y = scrollY;
    status = s;
    await Promise.all(pages.map(run));
    scrollTo(0, y);
    paint();
    if (!failed.size) UI.toast(`새 데이터로 바꿨다 — ${UI.when(s.built)} 기준`, { key: 'auto' });
  }
  const auto = on => { autoOn = !!on; };
  // 표가 좁은 화면에서 쪽 전체를 밀지 않게, 감싸지 않은 표는 가로 스크롤 상자에 넣는다
  const wrapTables = root => {
    for (const t of root.matches?.('table.tbl') ? [root] : root.querySelectorAll('table.tbl')) {
      if (t.closest('.scroll-x')) continue;
      const box = document.createElement('div');
      box.className = 'scroll-x';
      t.replaceWith(box);
      box.appendChild(t);
    }
  };

  function shell(active) {
    if (document.querySelector('header.top')) return;      // '다시 받기'로 화면 함수를 다시 부를 때
    const h = document.createElement('header');
    h.className = 'top';
    h.innerHTML = `<a class="brand" href="index.html">Beom's Macro</a>${NAV.html('macro', active)}
      <div class="top-right"><span class="top-state"><span id="built"></span></span><button id="theme" class="icon-btn" aria-label="다크 모드 전환" title="다크 모드 전환">◐</button></div>`;
    document.body.prepend(h);
    document.getElementById('theme').onclick = () => {
      const cur = document.documentElement.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
      const next = cur === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem('theme', next); } catch (e) {}
      document.dispatchEvent(new Event('themechange'));
    };
    // 머리 높이를 재서 그 아래에 붙는 막대(.stick)가 쓰게 한다 — 좁은 화면에서는 탭이 둘째 줄로 내려간다
    const measure = () => {
      document.documentElement.style.setProperty('--top-h', `${h.offsetHeight}px`);
      NAV.reveal(h);
    };
    measure();
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(measure).observe(h);
    health = UI.health({ place: badge => h.querySelector('.top-state').appendChild(badge), bannerIn: document.querySelector('main'), onRetry: retry });
    loadStatus();
    setInterval(paint, 60000);      // 오래 열어 둔 화면도 '주의'나 '오류'로 바뀌게
    for (const ev of ['pointerdown', 'keydown', 'wheel', 'touchstart']) addEventListener(ev, () => { touched = Date.now(); }, { passive: true, capture: true });
    setInterval(autoCheck, AUTO_MS);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) autoCheck(); });      // 다른 탭에 있다 돌아오면 바로 본다
    paint();
  }
  const built = t => { if (t) builtAt = t; paint(); };
  // 데이터 받기. 배포본(data/lock.json 이 있음)은 파일이 암호로 잠겨 있어 브라우저 안에서 푼다. 이 컴퓨터의 로컬 화면은 잠겨 있지 않다.
  const b64 = t => Uint8Array.from(atob(t), c => c.charCodeAt(0));
  const stamp = () => `${Math.floor(Date.now() / 60000)}${tries ? `.${tries}` : ''}`;   // 다시 받을 때는 캐시를 비켜 간다
  const LOCKED = false;      // site_crypt.py 가 배포본에서 true 로 바꾼다
  let keyP = null;
  function unlock() {
    if (!LOCKED) return null;
    if (keyP) return keyP;
    keyP = (async () => {
      const r = await fetch(`data/lock.json?t=${stamp()}`).catch(() => null);
      if (!r || !r.ok) throw new Error('lock.json 을 받지 못했다');          // 배포본 — '다시 받기' 때 다시 묻는다
      const lock = await r.json(), salt = b64(lock.salt), chk = b64(lock.check);
      const ok = async k => { try { await crypto.subtle.decrypt({ name: 'AES-GCM', iv: chk.slice(0, 12) }, k, chk.slice(12)); return true; } catch (e) { return false; } };
      const id = 'macro.key.' + lock.salt.slice(0, 8);               // 암호가 바뀌면(=salt 가 바뀌면) 다시 묻는다
      try {
        const saved = localStorage.getItem(id);
        if (saved) { const k = await crypto.subtle.importKey('raw', b64(saved), 'AES-GCM', false, ['decrypt']); if (await ok(k)) return k; }
      } catch (e) {}
      return new Promise(resolve => {
        const box = document.createElement('div');
        box.className = 'lock';
        box.innerHTML = `<form class="card"><h2>Beom's Macro</h2><p class="sub">암호를 넣으면 이 기기에 기억한다.</p><input type="password" id="lock-pw" autocomplete="current-password" placeholder="암호" autofocus><button class="btn" type="submit">열기</button><p class="small down" id="lock-msg"></p></form>`;
        document.body.appendChild(box);
        box.querySelector('form').onsubmit = async ev => {
          ev.preventDefault();
          const msg = box.querySelector('#lock-msg');
          msg.textContent = '확인 중…';
          const base = await crypto.subtle.importKey('raw', new TextEncoder().encode(box.querySelector('#lock-pw').value), 'PBKDF2', false, ['deriveKey']);
          const k = await crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: lock.iter }, base, { name: 'AES-GCM', length: 256 }, true, ['decrypt']);
          if (!(await ok(k))) { msg.textContent = '암호가 맞지 않는다.'; return; }
          try { localStorage.setItem(id, btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.exportKey('raw', k))))); } catch (e) {}
          await NAV.shareKey('macro', box.querySelector('#lock-pw').value);
          box.remove();
          resolve(k);
        };
      });
    })().catch(e => { keyP = null; throw e; });
    return keyP;
  }
  // quiet: 실패해도 상태 표시에 올리지 않는다(수백 개를 훑는 '닮은 지표 찾기')
  const get = async (name, { quiet = false } = {}) => {
    if (!quiet) { pending++; paint(); }
    try {
      const k = await unlock();
      const r = await fetch(`data/${name}${k ? '.enc' : ''}?t=${stamp()}`);
      if (!r.ok) throw new Error(`${name} ${r.status}`);
      let data;
      if (!k) data = await r.json();
      else {
        const b = new Uint8Array(await r.arrayBuffer());
        data = JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: b.slice(0, 12) }, k, b.slice(12))));
      }
      failed.delete(name);
      return data;
    } catch (e) {
      if (!quiet) { failed.set(name, /\.json/.test(e.message) ? e.message : `${name}: ${e.message || e.name}`); e.shown = true; }   // 같은 까닭(lock.json)은 한 번만 보이게
      throw e;
    } finally {
      if (!quiet) { pending--; paint(); }
    }
  };

  const num = (v, d = 2) => v == null ? '–' : Number(v).toLocaleString('ko-KR', { minimumFractionDigits: d, maximumFractionDigits: d });
  const sgn = v => v > 0 ? 'up' : v < 0 ? 'down' : '';
  // 변화: diff 면 포인트 차이, 아니면 %
  const chg = (v, diff, d) => v == null ? '<span class="muted">–</span>' : `<span class="${sgn(v)}">${v > 0 ? '+' : ''}${num(v, d ?? 2)}${diff ? '' : '%'}</span>`;
  const use = s => String(s || '').split(',').filter(Boolean).map(u => `<span class="use ${USE[u] || ''}">${esc(u)}</span>`).join(' ');
  const days = d => Math.round((Date.now() - new Date(d + 'T00:00:00').getTime()) / 864e5);
  // late: 며칠 넘게 지나면 '늦음' (매일 5 · 주간 12 · 월간 100 · 분기 250)
  // 날짜 표기: 2026-11-23 → 11/23 (사용자 요청 2026-11-24)
  const THIS_YEAR = String(new Date().getFullYear());
  const md1 = (y, m, d) => y === THIS_YEAR ? `${+m}/${+d}` : `${y}/${+m}/${+d}`;   // 올해는 11/23, 다른 해는 2025/1/31
  const md = d => { const m = String(d ?? '').match(/^(\d{4})-(\d{2})-(\d{2})/); return m ? md1(m[1], m[2], m[3]) : String(d ?? ''); };
  // 화면에 남은 2026-11-23 꼴 글자(빌드가 만든 문장·표·툴팁)도 11/23 으로 바꾼다 — 입력칸·스크립트는 건드리지 않는다
  const DATE_RE = /\b(\d{4})-(\d{2})-(\d{2})\b/g;
  const fixDates = root => {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: n => /^(SCRIPT|STYLE|TEXTAREA|INPUT)$/.test(n.parentNode?.nodeName) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
    for (let n; (n = w.nextNode());) if (DATE_RE.test(n.nodeValue)) { DATE_RE.lastIndex = 0; n.nodeValue = n.nodeValue.replace(DATE_RE, (_, y, m, d) => md1(y, m, d)); } else DATE_RE.lastIndex = 0;
  };
  if (typeof MutationObserver !== 'undefined') document.addEventListener('DOMContentLoaded', () => {
    fixDates(document.body);
    wrapTables(document.body);
    new MutationObserver(ms => { for (const m of ms) for (const n of m.addedNodes) if (n.nodeType === 1) { wrapTables(n); fixDates(n); } else if (n.nodeType === 3 && n.parentNode) fixDates(n.parentNode); }).observe(document.body, { childList: true, subtree: true });
  });
  const asof = (d, late = 5) => d ? `<span class="asof${days(d) > late ? ' late' : ''}">${esc(md(d))} 기준${days(d) > late ? ' · 늦음' : ''}</span>` : '';
  const pm = (v, d = 1, u = '%') => v == null ? '–' : `${v > 0 ? '+' : ''}${num(v, d)}${u}`;
  // 0~100 점수 막대. bad='hi' 면 높을수록 경고색
  const gauge = (v, bad) => v == null ? '' : `<span class="gauge${bad === 'hi' && v >= 80 || bad === 'lo' && v <= 20 ? ' warn' : ''}"><i style="width:${Math.max(2, Math.min(100, v))}%"></i></span>`;
  // z-점수 막대: 가운데가 0, 오른쪽이 +. lim 은 막대 끝의 값
  const zbar = (z, lim = 3) => z == null ? '' : `<span class="zbar"><i class="${z >= 0 ? 'p' : 'n'}" style="${z >= 0 ? 'left:50%' : `right:50%`};width:${Math.min(50, Math.abs(z) / lim * 50)}%"></i></span>`;
  const parts = (o, bad) => `<div class="parts">${Object.entries(o).map(([k, v]) => `<div><span>${esc(k)}</span>${gauge(v, bad)}<b>${v ?? '–'}</b></div>`).join('')}</div>`;
  // 과거 근거 표: rows = [[이름, {n, dates, since, '1개월': {n, thin, mean, lo, hi, sig, base}, …}], …]. 세는 규칙은 evstat.py
  // 칸 하나: 평균(구간이 '아무 날' 평균을 벗어날 때만 색), 그 아래 90% 구간과 쓴 사건 수. 사건이 10번 미만이면 '표본 부족'만 적는다
  const evCell = (x, u = '%', flip = false) => {
    if (!x) return '<td class="muted">–</td>';
    if (x.thin || x.mean == null) return `<td class="muted small">표본 부족<br>n=${x.n ?? 0}</td>`;
    if (x.lo == null) return `<td class="${x.mean > x.base ? 'up' : 'down'}">${pm(x.mean, 1, u)}</td>`;      // 옛 자료(구간 없음)
    const good = flip ? x.mean < x.base : x.mean > x.base;
    return `<td><b class="${x.sig ? (good ? 'up' : 'down') : ''}">${pm(x.mean, 1, u)}</b><br><span class="small muted">${pm(x.lo, 1, '')}~${pm(x.hi, 1, '')} · n=${x.n}</span></td>`;
  };
  const evNote = (target, rule) => `신호가 <b>새로 켜진 날</b>만 사건으로 센다(켜져 있는 동안은 한 번, ${(rule || {}).gap ?? 20}거래일 안에 다시 켜진 것은 같은 사건). <b>다음 거래일 종가</b>에 들어가 그 기간 뒤 종가까지의 ${esc(target)}이고, 보유 기간이 겹치는 사건은 뺀다(그래서 긴 기간일수록 n 이 작다).
    아래 작은 글씨는 평균의 90% 구간과 쓴 사건 수. 구간이 '아무 날' 평균을 벗어날 때만 색을 칠한다(빨강 = 더 좋음, 파랑 = 더 나쁨). 사건이 10번 미만이면 숫자를 내지 않는다.
    '지금 읽으면'의 기간 수도 색이 칠해진 칸만 센다. 신호 수십 개와 기간 여럿을 같이 보므로 색이 칠해진 칸도 열에 하나쯤은 우연이다. 늦게 공표되는 자료는 알 수 있게 된 날부터 쓴다.`;
  function evidence(rows, target = 'KOSPI') {
    const HZ = ['1개월', '3개월', '6개월', '12개월'];
    const line = ([nm, e]) => `<tr><td>${esc(nm)}</td><td>${e.n}</td>${HZ.map(h => `${evCell(e[h])}<td class="muted">${e[h] ? pm(e[h].base) : '–'}</td>`).join('')}<td class="small muted" style="text-align:left">${(e.dates || []).slice(-3).join(', ')}</td></tr>`;
    return `<div class="scroll-x"><table class="tbl"><thead><tr><th>신호</th><th>사건</th>${HZ.map(h => `<th>${h} 뒤</th><th>아무 날</th>`).join('')}<th class="l">최근 발생</th></tr></thead><tbody>${rows.map(line).join('')}</tbody></table></div>
      <p class="note">${evNote(`${target} 평균 수익률`)}</p>`;
  }

  function spark(vals, w = 84, h = 22) {
    const v = (vals || []).filter(x => x != null);
    if (v.length < 2) return '';
    const lo = Math.min(...v), hi = Math.max(...v), sp = hi - lo || 1;
    const pts = v.map((x, i) => `${(i / (v.length - 1) * w).toFixed(1)},${(h - 2 - (x - lo) / sp * (h - 4)).toFixed(1)}`).join(' ');
    const col = v[v.length - 1] >= v[0] ? 'var(--up)' : 'var(--down)';
    return `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><polyline points="${pts}" fill="none" stroke="${col}" stroke-width="1.4"/></svg>`;
  }
  const pos = p => p == null ? '' : `<span class="pos" title="52주 위치 ${p}%"><i style="left:${p}%"></i></span>`;
  // 받기 실패는 get 이 이미 적어 둔다. 그 밖(그리다 멈춤)은 여기서 상태 표시·띠에 올린다
  const fail = e => { console.error(e); if (!e.shown) failed.set('화면', `화면을 그리다 멈췄다: ${e.message}`); paint(); };
  return { md, page, shell, built, auto, get, num, chg, sgn, use, asof, days, spark, pos, esc, fail, pm, gauge, parts, evidence, evCell, evNote, zbar };
})();
