// 화면 상태 공통(Beom's Macro): 자리표시(skeleton), 머리의 데이터 상태(정상, 갱신 중, 주의, 오류)와 경고 띠, 알림(toast). 2026-12-12
// 모든 public/*.html 이 mu.js 보다 먼저 부른다. 데이터를 받고 다시 받는 일은 mu.js 가 하고, 여기서는 그 결과를 보이기만 한다.
// 자리표시는 카드에 data-sk="모양" 을 적으면 mu.js 가 넣는다. 모양은 ui.css 가 macro.css 의 색 변수로 그린다.
(() => {
  // 화면 데이터의 built(한국 시각) 나이로 본다. 클라우드는 밤과 주말 구분 없이 30분마다 수집하고 빌드한다
  // (daily.yml 매시 7분과 37분, tick.yml 05분과 35분, 20분 안에 올렸으면 건너뜀) → 평소 공백은 1시간 안쪽이다.
  // 90분이 넘으면 '주의'(두 번쯤 거름), 3시간이 넘으면 '오류'(갱신이 멈췄거나 배포 점검에 걸림).
  const WARN_MIN = 90, ERROR_MIN = 180;
  const LABEL = { ok: '정상', busy: '갱신 중', stale: '주의', error: '오류' };
  const when = at => { const m = String(at).match(/^\d{4}-(\d\d)-(\d\d) (\d\d:\d\d)/); return m ? `${+m[1]}/${+m[2]} ${m[3]}` : String(at); };
  const ageMin = at => (Date.now() - Date.parse(`${String(at).replace(' ', 'T')}+09:00`)) / 6e4;
  const level = at => (!at ? '' : ageMin(at) > ERROR_MIN ? 'error' : ageMin(at) > WARN_MIN ? 'stale' : '');

  // ---------- 자리표시: 카드 안에 들어갈 제목 · 표 · 차트 모양의 회색 블록 ----------
  const bar = (w, h) => `<i class="sk-b" style="width:${w};height:${h}px"></i>`;
  const many = (n, f) => Array.from({ length: n }, (_, i) => f(i)).join('');
  const head = () => bar('180px', 18) + bar('70%', 12);
  const SHAPES = {
    card: () => head() + many(4, i => bar(`${92 - (i % 3) * 14}%`, 13)),
    table: () => head() + `<div class="sk-tbl" style="--cols:5">${many(30, i => bar(i % 5 ? '62%' : '84%', 13))}</div>`,
    chart: () => head() + bar('100%', 200),
    kpi: () => head() + `<div class="sk-two">${many(2, () => `<span class="sk">${bar('35%', 12)}${bar('55%', 30)}${bar('80%', 12)}${bar('90%', 12)}${bar('75%', 12)}</span>`)}</div>`,
    block: () => bar('100%', 200),                                  // 제목이 이미 있는 카드 안의 그래프 자리
  };
  function skeleton(el, shape) {
    el.innerHTML = `<div class="sk" aria-hidden="true">${(SHAPES[shape] || SHAPES.card)()}</div>`;
    el.setAttribute('aria-busy', 'true');
  }
  // 받기가 끝난 뒤(성공이든 실패든): 그리지 않고 남은 자리표시를 치우고 aria-busy 를 뗀다
  function settle(root = document) {
    root.querySelectorAll('[aria-busy="true"]').forEach(el => {
      el.querySelectorAll(':scope > .sk').forEach(x => x.remove());
      el.removeAttribute('aria-busy');
    });
  }

  // ---------- 데이터 상태 표시 + 경고 띠 ----------
  // place(badge) 로 표시를 붙이고, bannerIn 맨 앞에 띠를 둔다. 띠는 주의와 오류일 때만 보인다.
  // update 의 인자: busy 받는 중 · at 데이터 기준 시각 · shown 지금 화면에 그려진 데이터의 시각 · loadError 받기 실패 까닭 · failed [[수집 작업, 시각, 오류로 볼지]]
  // 수집 실패는 두 등급이다. 한두 번 막힌 것(셋째 값이 false)은 주의, 잇따라 막혔거나 오래 못 받은 것은 오류. 셋째 값이 없으면 오류로 본다
  function health({ place, bannerIn, onRetry }) {
    const badge = document.createElement('span');
    badge.className = 'ui-status';
    badge.setAttribute('role', 'status');
    place(badge);
    const banner = document.createElement('div');
    banner.className = 'ui-banner';
    banner.setAttribute('role', 'alert');
    banner.hidden = true;
    bannerIn.prepend(banner);
    let painted = '', badged = '';

    function update({ busy = false, at = '', shown = '', loadError = '', failed = [] }) {
      const age = level(at);
      const hard = failed.filter(f => f[2] !== false), soft = failed.filter(f => f[2] === false);
      const bad = !!loadError || hard.length > 0;
      const state = busy ? 'busy' : bad || age === 'error' ? 'error' : age === 'stale' || soft.length ? 'stale' : 'ok';
      const span_ = age === 'error' ? `${ERROR_MIN / 60}시간` : `${WARN_MIN}분`;
      const note = busy ? '' : loadError ? '받기 실패' : hard.length ? '수집 실패' : soft.length ? '일시 실패' : age ? `${span_} 넘음` : '';
      const list = a => `${a.slice(0, 6).map(([k, t]) => `${k}(${when(t)})`).join(', ')}${a.length > 6 ? ' …' : ''}`;
      if (badged !== state + note) {          // 같으면 다시 쓰지 않는다 — 화면 낭독기가 되풀이해 읽지 않게
        badged = state + note;
        badge.dataset.state = state;
        badge.innerHTML = `<i aria-hidden="true"></i>${LABEL[state]}${note ? `<small>${note}</small>` : ''}`;
      }
      badge.title = at ? `데이터 ${when(at)} 기준, ${WARN_MIN}분 넘으면 주의, ${ERROR_MIN / 60}시간 넘으면 오류` : '';
      const btn = banner.querySelector('button');
      if (busy) { if (btn) btn.disabled = true; return; }
      if (state === 'ok') { banner.hidden = true; banner.textContent = ''; painted = ''; return; }
      const local = /^(127\.0\.0\.1|localhost)$/.test(location.hostname);
      const text = [
        loadError && (shown ? `새 데이터를 받지 못했다(${loadError}). 화면의 숫자는 ${when(shown)} 것이다.`
          : `데이터를 불러오지 못했다(${loadError}).${local ? ' 이 컴퓨터에서는 python3 run_daily.py 를 먼저 실행.' : ''}`),
        hard.length && `수집 실패 ${hard.length}건: ${list(hard)} — 잇따라 막혔거나 하루 넘게 못 받았다. 그 데이터는 앞서 받은 값이다.`,
        soft.length && `일시 수집 실패 ${soft.length}건: ${list(soft)} — 직전까지는 받았고, 그 데이터만 앞서 받은 값이다. 세 번 잇따르면 오류로 올린다.`,
        age && `데이터 기준 ${when(at)}, ${span_} 넘게 지났다(평소에는 30분마다 갱신).`,
      ].filter(Boolean).join(' ');
      if (painted !== state + text) {
        painted = state + text;
        banner.dataset.state = state;
        const span = document.createElement('span'), b = document.createElement('b'), retry = document.createElement('button');
        b.textContent = LABEL[state];
        span.append(b, ` ${text}`);
        retry.type = 'button';
        retry.textContent = '다시 받기';
        retry.onclick = () => onRetry();
        banner.textContent = '';
        banner.append(span, retry);
      }
      banner.querySelector('button').disabled = false;
      banner.hidden = false;
    }
    return { update };
  }

  // ---------- 알림 ----------
  // 같은 key 는 쌓지 않고 바꿔 쓴다. 성공은 3.5초 뒤 사라지고, 실패는 닫을 때까지 남는다. 초점은 옮기지 않는다
  const open = new Map();
  let box = null;
  const mountBox = () => {
    if (box) return;
    box = document.createElement('div');
    box.className = 'ui-toasts';
    box.setAttribute('aria-live', 'polite');
    document.body.appendChild(box);
  };
  function toast(msg, { kind = 'ok', key = msg, ms = kind === 'error' ? 0 : 3500 } = {}) {
    mountBox();
    let t = open.get(key);
    if (t) clearTimeout(t.timer);
    else { t = { el: document.createElement('div'), timer: 0 }; open.set(key, t); box.appendChild(t.el); }
    const close = () => { clearTimeout(t.timer); t.el.remove(); if (open.get(key) === t) open.delete(key); };
    const arm = () => { clearTimeout(t.timer); if (ms) t.timer = setTimeout(close, ms); };
    t.el.className = 'ui-toast';
    t.el.dataset.kind = kind;
    t.el.innerHTML = `<span><b>${kind === 'error' ? '실패' : '완료'}</b> </span><button type="button" aria-label="알림 닫기">×</button>`;
    t.el.firstChild.append(msg);
    t.el.querySelector('button').onclick = close;
    t.el.onmouseenter = t.el.onfocusin = () => clearTimeout(t.timer);      // 읽는 동안에는 남긴다
    t.el.onmouseleave = t.el.onfocusout = arm;
    arm();
    return close;
  }

  mountBox();                              // 알림 영역은 미리 있어야 화면 낭독기가 첫 알림을 읽는다
  window.UI = { skeleton, settle, health, toast, when, level, WARN_MIN, ERROR_MIN };
})();
