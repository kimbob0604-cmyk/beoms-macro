// 시뮬레이션 탭의 계산. 화면(sim.js)과 나눠 두어 node 로도 돌린다(tests/test_sim.py).
// 엔진: 조건에 맞은 날에서 출발해 실제 5거래일 묶음을 붙이고, 묶음이 끝난 날과 상태가 비슷했던 날로 옮겨 다음 묶음을 붙인다. 분포를 가정하지 않는다.
const SimEngine = (() => {
  const EP_GAP = 20;            // 조건에 맞은 날이 이만큼(거래일) 넘게 떨어지면 다른 사례로 센다
  const pc = x => Math.expm1(x) * 100;

  function rng(a) {             // mulberry32: 씨앗이 같으면 같은 수열
    return () => {
      a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  // sim_knn.json 의 base64 → Uint16Array (작은 쪽 먼저)
  function decodeKnn(b64) {
    const s = atob(b64), o = new Uint16Array(s.length / 2);
    for (let i = 0; i < o.length; i++) o[i] = s.charCodeAt(2 * i) | (s.charCodeAt(2 * i + 1) << 8);
    return o;
  }

  function stats(o, H) {
    const N = o.N;
    if (!N) return null;
    const W = H + 1, col = new Float32Array(N), s = { cum: o.cum, N, days: o.days };
    for (const k of ['q005', 'q05', 'q25', 'q50', 'q75', 'q95', 'q995', 'es', 'up', 'mean']) s[k] = new Float32Array(W);
    const at = (a, f) => a[Math.min(N - 1, Math.floor(f * (N - 1)))];
    for (let d = 1; d <= H; d++) {
      let sum = 0;
      for (let p = 0; p < N; p++) { col[p] = o.cum[p * W + d]; sum += Math.expm1(col[p]); }
      col.sort();
      s.q005[d] = pc(at(col, 0.005)); s.q05[d] = pc(at(col, 0.05)); s.q25[d] = pc(at(col, 0.25)); s.q50[d] = pc(at(col, 0.5));
      s.q75[d] = pc(at(col, 0.75)); s.q95[d] = pc(at(col, 0.95)); s.q995[d] = pc(at(col, 0.995));
      s.mean[d] = sum / N * 100;
      const k5 = Math.max(1, Math.floor(N * 0.05));
      let t = 0;
      for (let i = 0; i < k5; i++) t += Math.expm1(col[i]);
      s.es[d] = t / k5 * 100;
      let lo = 0, hi = N;
      while (lo < hi) { const m = (lo + hi) >> 1; if (col[m] <= 0) lo = m + 1; else hi = m; }
      s.up[d] = (N - lo) / N * 100;
    }
    const md = Float32Array.from(o.mdd).sort();
    s.mddMed = pc(at(md, 0.5)); s.mdd05 = pc(at(md, 0.05));
    return s;
  }
  // 사례(붙어 있는 날 묶음) 단위로 다시 뽑아 중앙값, 나쁜 5% 경계, 오를 확률의 90% 구간을 잰다. 날짜가 겹쳐 생기는 착시를 막는다
  function clusterCI(vals, epi, reps, seed) {
    const groups = new Map();
    for (let i = 0; i < vals.length; i++) { if (!groups.has(epi[i])) groups.set(epi[i], []); groups.get(epi[i]).push(vals[i]); }
    const G = [...groups.values()], E = G.length;
    if (E < 3) return null;
    const rnd = rng(seed), out = { med: [], q05: [], up: [] };
    for (let r = 0; r < reps; r++) {
      const pick = [];
      let tot = 0;
      for (let k = 0; k < E; k++) { const g = G[(rnd() * E) | 0]; pick.push(g); tot += g.length; }
      const a = new Float32Array(tot);
      let o = 0, up = 0;
      for (const g of pick) for (const v of g) { a[o++] = v; if (v > 0) up++; }
      a.sort();
      out.med.push(a[Math.floor(0.5 * (tot - 1))]); out.q05.push(a[Math.floor(0.05 * (tot - 1))]); out.up.push(up / tot * 100);
    }
    const ci = x => { x.sort((p, q) => p - q); return [x[Math.floor(0.05 * (reps - 1))], x[Math.floor(0.95 * (reps - 1))]]; };
    return { med: ci(out.med), q05: ci(out.q05), up: ci(out.up), E };
  }
  function density(cum, H, N, lo, hi, NB) {
    const W = H + 1, g = new Float32Array(W * NB), k = NB / (hi - lo), w = 1 / N;
    for (let p = 0; p < N; p++) for (let d = 1; d <= H; d++) {
      const b = Math.floor((pc(cum[p * W + d]) - lo) * k);
      if (b >= 0 && b < NB) g[d * NB + b] += w;
    }
    const o = new Float32Array(W * NB);
    for (let d = 1; d <= H; d++) for (let b = 0; b < NB; b++) {
      const i = d * NB + b;
      o[i] = (g[i] * 2 + (b ? g[i - 1] : 0) + (b < NB - 1 ? g[i + 1] : 0)) / 4;
    }
    return o;
  }

  // D: sim.json, knn: Uint16Array(날 × K)
  function create(D, knn) {
    const n = D.dates.length, { first, B, K } = D, last = n - 2 - B;
    if (knn.length !== n * K) throw new Error('이웃 목록과 날짜 수가 맞지 않는다');
    // 이웃은 가까울수록 자주 뽑는다(1/순위). 맨 앞은 자기 자신이라 4번에 1번은 실제 역사를 그대로 잇는다
    const PICK = new Uint8Array(1024);
    {
      const w = Array.from({ length: K }, (_, j) => 1 / (j + 1)), tot = w.reduce((a, b) => a + b, 0);
      let acc = 0, i = 0;
      for (let j = 0; j < K; j++) { acc += w[j] / tot; const end = j === K - 1 ? 1024 : Math.round(acc * 1024); while (i < end) PICK[i++] = j; }
    }
    const allDays = Int32Array.from({ length: last - first + 1 }, (_, i) => first + i);
    const assets = D.assets.map(a => {
      const rf = Float32Array.from(a.r, x => x / 1e5), P = new Float64Array(n);
      let s = 0, q = 0;
      for (let i = 0; i < n; i++) { s += rf[i]; P[i] = s; if (i >= first) q += rf[i] * rf[i]; }
      return { ...a, r: null, rf, P, x: Float32Array.from(rf, v => Math.expm1(v)), vol: Math.sqrt(q / (n - first) * 252) };
    });
    const VAR = {};
    const vars = D.vars.map(o => {
      const v = { ...o, v: null, f: Float32Array.from(o.v, x => (x == null ? NaN : x)) };
      v.sorted = Float32Array.from(Array.from(v.f.subarray(first)).filter(x => x === x)).sort();
      const m = v.sorted.length, ub = x => { let lo = 0, hi = m; while (lo < hi) { const k = (lo + hi) >> 1; if (v.sorted[k] <= x) lo = k + 1; else hi = k; } return lo; };
      v.pct = Float32Array.from(v.f, x => (x !== x ? NaN : ub(x) / m));
      let i = n - 1;
      while (i > 0 && v.f[i] !== v.f[i]) i--;
      v.now = v.f[i]; v.nowP = v.pct[i]; v.nowDate = D.dates[i];
      return (VAR[v.k] = v);
    });

    function simulate(A, pool, H, N, seed) {
      const rnd = rng(seed), r = A.rf, lag = A.lag, W = H + 1, cum = new Float32Array(N * W), mdd = new Float32Array(N), nb = Math.ceil(H / B), starts = new Int32Array(N * nb);
      for (let p = 0; p < N; p++) {
        let c = 0, peak = 0, dd = 0, d = 0, s = pool[(rnd() * pool.length) | 0];
        while (d < H) {
          starts[p * nb + ((d / B) | 0)] = s;
          for (let k = 1; k <= B && d < H; k++) {
            c += r[s + lag + k];
            cum[p * W + ++d] = c;
            if (c > peak) peak = c; else if (c - peak < dd) dd = c - peak;
          }
          s = knn[(s + B) * K + PICK[(rnd() * 1024) | 0]];
        }
        mdd[p] = dd;
      }
      return { cum, mdd, N, starts, nb };
    }
    // 실제 사례: 조건에 맞은 날 뒤에 실제로 이어진 H 일
    function analog(A, days, H) {
      const lag = A.lag, P = A.P, W = H + 1, e = days.filter(t => t + lag + H <= n - 1), m = e.length, cum = new Float32Array(m * W), mdd = new Float32Array(m);
      for (let i = 0; i < m; i++) {
        const b = e[i] + lag, base = P[b];
        let peak = 0, dd = 0;
        for (let d = 1; d <= H; d++) {
          const c = P[b + d] - base;
          cum[i * W + d] = c;
          if (c > peak) peak = c; else if (c - peak < dd) dd = c - peak;
        }
        mdd[i] = dd;
      }
      return { cum, mdd, N: m, days: e };
    }
    // '지금 근처' = 지금 값의 백분위에서 위아래 12.5%p (끝에 닿으면 안쪽으로 민다)
    function nearBand(v) {
      let lo = v.nowP - 0.125, hi = v.nowP + 0.125;
      if (lo < 0) { hi -= lo; lo = 0; }
      if (hi > 1) { lo -= hi - 1; hi = 1; }
      return [lo, hi];
    }
    function buildPool(conds) {
      const tests = conds.map(c => {
        const v = VAR[c.k];
        if (c.op === 'near') { const [lo, hi] = nearBand(v); return i => v.pct[i] >= lo && v.pct[i] <= hi; }
        return c.op === 'ge' ? i => v.f[i] >= c.x : i => v.f[i] <= c.x;
      });
      const days = [], epi = [], eps = [];
      for (let i = first; i <= last; i++) {
        if (!tests.every(f => f(i))) continue;
        if (!eps.length || i - eps[eps.length - 1].b > EP_GAP) eps.push({ a: i, b: i, n: 0 });
        const e = eps[eps.length - 1];
        e.b = i; e.n++;
        days.push(i); epi.push(eps.length - 1);
      }
      return { days: Int32Array.from(days), epi: Int32Array.from(epi), eps };
    }

    // 비중대로 묶은 가상의 자산 하나. 매일 비중을 다시 맞춘다고 보고 그날 수익률 = Σ 비중 × 자산 수익률. 그러면 위의 엔진을 그대로 쓴다.
    // 하루 늦게 출발하는 자산(lag 1)이 섞이면 묶음 전체가 하루 늦게 출발하고, 나머지는 그만큼 당겨 같은 날짜끼리 짝이 되게 한다
    function portfolio(weights) {
      const parts = [];
      for (const a of assets) { const w = (weights[a.k] || 0) / 100; if (w) parts.push({ a, w }); }
      const L = parts.some(q => q.a.lag) ? 1 : 0, rf = new Float32Array(n), P = new Float64Array(n);
      for (const q of parts) q.sh = L - q.a.lag;
      let s = 0;
      for (let t = 0; t < n; t++) {
        if (t >= L) { let x = 0; for (const q of parts) x += q.w * q.a.x[t - q.sh]; rf[t] = Math.log(Math.max(1 + x, 1e-6)); }
        s += rf[t]; P[t] = s;
      }
      return { k: 'pf', name: '포트폴리오', lag: L, last: 100, dropped: 0, parts, rf, P };
    }
    // 묶음의 손익을 자리별로 쪼갠다. 경로마다 d 일까지 다시 걸으며 자리 i 의 기여 = Σ (전날 묶음 가치 × 비중 × 그날 수익률). 다 더하면 묶음 손익과 같다
    function decompose(pf, sim, d) {
      const parts = pf.parts, m = parts.length, N = sim.N, L = pf.lag, nb = sim.nb, end = new Float32Array(N), con = new Float32Array(N * m), solo = new Float32Array(N * m);
      for (let p = 0; p < N; p++) {
        let V = 1;
        for (let j = 0; j < d; j++) {
          const t = sim.starts[p * nb + ((j / B) | 0)] + L + (j % B) + 1;
          let x = 0;
          for (let i = 0; i < m; i++) { const q = parts[i], xi = q.a.x[t - q.sh]; con[p * m + i] += V * q.w * xi; solo[p * m + i] += q.a.rf[t - q.sh]; x += q.w * xi; }
          V *= Math.max(1 + x, 1e-6);
        }
        end[p] = V - 1;
      }
      const k5 = Math.max(1, Math.floor(N * 0.05)), order = Uint32Array.from({ length: N }, (_, i) => i).sort((a, b) => end[a] - end[b]), out = { es: 0, c: new Array(m).fill(0), solo: [], sumSolo: 0 };
      for (let j = 0; j < k5; j++) { const p = order[j]; out.es += end[p] / k5 * 100; for (let i = 0; i < m; i++) out.c[i] += con[p * m + i] / k5 * 100; }
      const col = new Float32Array(N);
      for (let i = 0; i < m; i++) {
        for (let p = 0; p < N; p++) col[p] = parts[i].w * Math.expm1(solo[p * m + i]);
        col.sort();
        let t = 0;
        for (let j = 0; j < k5; j++) t += col[j];
        out.solo.push(t / k5 * 100); out.sumSolo += t / k5 * 100;
      }
      out.div = out.sumSolo < 0 ? 1 - out.es / out.sumSolo : NaN;
      return out;
    }
    return { D, n, first, B, K, allDays, assets, vars, VAR, simulate, analog, nearBand, buildPool, portfolio, decompose, years: Math.round((n - first) / 252) };
  }
  return { create, decodeKnn, stats, clusterCI, density };
})();
if (typeof module !== 'undefined') module.exports = SimEngine;
