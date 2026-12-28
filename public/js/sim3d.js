// 시뮬레이션 탭의 3D 그림. sim.js 가 필요할 때 불러온다(3D 를 못 쓰는 기기에서도 숫자 판은 보이게).
// 산 = 시뮬레이션 분포(높이는 경로 비율의 제곱근), 흰 선 = 실제 사례의 길, 주황 선 = 평소. 바탕은 밝은 화면에서도 어둡다.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const UP = new THREE.Color('#ff7a72'), DN = new THREE.Color('#6f9bff'), MID = new THREE.Color('#4a5160'), FLOOR = new THREE.Color('#0f1217');
const XW = 6, ZW = 3, HT = 3.0, MAX_EP_LINES = 80;
const CAMS = { front: [[5.2, 9.6, 11.6], [0.4, 0.4, 0.3], 8.6], top: [[0, 19, 0.5], [0, 0, 0.3], 7.8], side: [[17, 3.4, 0.01], [0, 0.9, 0], 4.8] };
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

class Mesher {
  constructor() { this.p = []; this.c = []; this.i = []; }
  grid(rows) {
    const base = this.p.length / 3, m = rows[0].length;
    for (const r of rows) for (const [x, y, z, col] of r) { this.p.push(x, y, z); this.c.push(col.r, col.g, col.b); }
    for (let a = 0; a < rows.length - 1; a++) for (let k = 0; k < m - 1; k++) {
      const i0 = base + a * m + k, i1 = i0 + 1, j0 = i0 + m, j1 = j0 + 1;
      this.i.push(i0, j0, i1, i1, j0, j1);
    }
  }
  mesh(mat) {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(this.p, 3));
    g.setAttribute('color', new THREE.Float32BufferAttribute(this.c, 3));
    g.setIndex(this.i);
    g.computeVertexNormals();
    return new THREE.Mesh(g, mat);
  }
}
const line = (pts, color, opacity = 1) => new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color, transparent: opacity < 1, opacity }));
function label(parent, text, cls, x, y, z, ax = 0.5, ay = 0.5, color) {
  const d = document.createElement('div');
  d.className = `lb ${cls || ''}`;
  d.textContent = text;
  if (color) d.style.color = color;
  const o = new CSS2DObject(d);
  o.position.set(x, y, z);
  o.center.set(ax, ay);
  parent.add(o);
}

// view: 그림 자리, labels: 글자 딱지 자리, onDay(d): 마우스로 가리킨 날, onCam(name): 보는 자리가 바뀜
export function create({ view, labels, onDay, onCam, pct, num }) {
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const renderer = new THREE.WebGLRenderer({ antialias: true });       // 못 만들면 던진다 → sim.js 가 숫자 판만 보인다
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  view.prepend(renderer.domElement);
  const lab = new CSS2DRenderer({ element: labels });
  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#0b0d11');
  scene.fog = new THREE.Fog('#0b0d11', 34, 70);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.3;
  const key = new THREE.DirectionalLight(0xffffff, 1.3);
  key.position.set(5, 9, 7);
  scene.add(key, new THREE.HemisphereLight(0xdfe6ff, 0x0b0d11, 0.55));
  const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 160);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.enableZoom = false;                                          // 휠은 쪽을 넘기는 데 쓴다. 그림을 한 번 누르면 확대가 켜진다
  controls.maxPolarAngle = Math.PI / 2 - 0.03;
  controls.minDistance = 5;
  controls.maxDistance = 46;
  renderer.domElement.style.touchAction = 'pan-y';                      // 전화기에서 위아래로 밀면 쪽이 넘어가게
  let G = null, R = null, touched = false, camAnim = null, camName = 'front', runAnim = null, pend = null, dirty = true, sel = 0;
  controls.addEventListener('start', () => { touched = true; });
  renderer.domElement.addEventListener('pointerdown', () => { controls.enableZoom = true; });
  view.addEventListener('pointerleave', () => { controls.enableZoom = false; pend = null; });

  function setCam(name, jump) {
    camName = name;
    touched = false;
    const [p0, t, h0] = CAMS[name], half = h0 * (view.clientWidth < 600 ? 1.24 : 1), off = new THREE.Vector3(...p0).sub(new THREE.Vector3(...t));
    const k = Math.max(1, half / (off.length() * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * camera.aspect));
    const p = off.multiplyScalar(k).add(new THREE.Vector3(...t));
    onCam(name);
    dirty = true;
    if (jump || still) { camera.position.copy(p); controls.target.set(...t); camAnim = null; return; }
    camAnim = { t0: performance.now(), p0: camera.position.clone(), q0: controls.target.clone(), p1: p, q1: new THREE.Vector3(...t) };
  }

  // r: sim.js 의 실행 결과 { mc, an, base, pool, A, g, lo, hi, H, NB, dates }
  function build(r) {
    R = r;
    clear();
    const { H, NB, lo, hi, g, mc, base, an, pool, A, dates } = r, W = H + 1;
    const root = new THREE.Group(), grow = new THREE.Group();
    root.add(grow);
    const xOf = d => -XW + 2 * XW * d / H, zOf = v => ZW - (clamp(v, lo, hi) - lo) / (hi - lo) * 2 * ZW;
    const vOf = b => lo + (b + 0.5) / NB * (hi - lo), bOf = v => clamp(Math.floor((v - lo) / (hi - lo) * NB), 0, NB - 1);
    let gmax = 0;
    for (let d = Math.min(2, H); d <= H; d++) for (let b = 0; b < NB; b++) gmax = Math.max(gmax, g[d * NB + b]);
    const hOf = (d, b) => (d < 1 ? 0.02 : Math.min(Math.sqrt(g[d * NB + b] / gmax), 1.12) * HT + 0.02);
    const span = Math.max(-lo, hi) * 0.55;
    const cOf = (d, b) => {
      const v = vOf(b), t = 0.45 + 0.55 * clamp(Math.abs(v) / span, 0, 1), c = MID.clone().lerp(v >= 0 ? UP : DN, t);
      return FLOOR.clone().lerp(c, clamp(Math.sqrt(g[d * NB + b] / gmax) / 0.12, 0, 1));
    };
    const m = new Mesher(), rows = [];
    for (let d = 1; d <= H; d++) rows.push(Array.from({ length: NB }, (_, b) => [xOf(d), hOf(d, b), zOf(vOf(b)), cOf(d, b)]));
    m.grid(rows);
    for (const row of [rows[0], rows[H - 1]]) m.grid([row.map(p => [p[0], p[1], p[2], p[3].clone().multiplyScalar(0.6)]), row.map(p => [p[0], 0.02, p[2], p[3].clone().multiplyScalar(0.6)])]);
    const mesh = m.mesh(new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.7, metalness: 0.02, side: THREE.DoubleSide }));
    grow.add(mesh);
    const drape = (f, lift) => { const pts = []; for (let d = 1; d <= H; d++) { const v = f(d); pts.push(new THREE.Vector3(xOf(d), hOf(d, bOf(v)) + lift, zOf(v))); } return pts; };
    const zm = zOf(mc.q50[H]), zq = { q95: Math.min(zOf(mc.q95[H]), zm - 1.0), q50: zm, q05: Math.max(zOf(mc.q05[H]), zm + 1.0) }, lift = { q95: 1.0, q50: 0.55, q05: 0.15 };   // 딱지끼리 겹치지 않게 벌린다
    for (const [k, color, name] of [['q95', '#ffb0aa', '95%'], ['q50', '#ffffff', '중앙'], ['q05', '#9db8ff', '5%']]) {
      const pts = drape(d => mc[k][d], 0.04);
      grow.add(line(pts, color));
      label(grow, `${name} ${pct(mc[k][H])}`, 'q', XW + 0.12, pts[H - 1].y + lift[k] * (view.clientWidth < 600 ? 1.7 : 1), zq[k], 0, 1, color);
    }
    for (const k of ['q95', 'q50', 'q05']) grow.add(line(drape(d => base[k][d], 0.05), '#ff9d45', 0.9));
    if (an) {                                                          // 사례마다 첫날에서 출발한 길 하나
      const firstOf = new Map();
      an.days.forEach((t, i) => { const e = pool.epi[i]; if (!firstOf.has(e)) firstOf.set(e, i); });
      const paths = [...firstOf.values()].slice(-MAX_EP_LINES).map(i => ({ i, end: Math.expm1(an.cum[i * W + H]) * 100 }));
      for (const p of paths) grow.add(line(drape(d => Math.expm1(an.cum[p.i * W + d]) * 100, 0.07), '#ffffff', 0.38));
      const by = [...paths].sort((p, q) => p.end - q.end), tagged = new Set([by[0], by[1], by[by.length - 1], by[by.length - 2], paths[paths.length - 1]].filter(Boolean)), used = [];
      for (const p of tagged) {
        const z = zOf(p.end);
        if (used.some(u => Math.abs(u - z) < 0.45)) continue;          // 붙어 있는 딱지는 하나만
        used.push(z);
        label(grow, `${dates[an.days[p.i]].slice(0, 7)} ${pct(p.end, 0)}`, 'e', XW - 0.25, hOf(H, bOf(p.end)) + 0.12, z, 1, 1);
      }
    }
    const prof = line(Array.from({ length: NB }, () => new THREE.Vector3()), '#ffffff');
    prof.frustumCulled = false;
    grow.add(prof);
    root.add(line([new THREE.Vector3(-XW, 0.03, zOf(0)), new THREE.Vector3(XW, 0.03, zOf(0))], '#ffffff', 0.4));
    const o = new THREE.Mesh(new THREE.SphereGeometry(0.09, 20, 14), new THREE.MeshBasicMaterial({ color: 0xffffff }));
    o.position.set(-XW, 0.08, zOf(0));
    root.add(o);
    label(root, `지금 ${num(A.last)}`, 'now', -XW - 0.2, 0.1, zOf(0), 1, 0.5);
    const step = [1, 2, 5, 10, 20, 50, 100].find(s => (hi - lo) / s <= 8) || 100;
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) if (v !== 0) label(root, pct(v, 0), 's', XW + 0.35, 0.02, zOf(v), 0, 0.5, v > 0 ? '#c98a86' : '#8298c9');
    for (let k = 1; k <= 6; k++) { const d = Math.round(H * k / 6); label(root, `${d}일 뒤`, 's', xOf(d), 0.02, ZW + 0.5); }
    const cursor = line([new THREE.Vector3(0, 0.035, -ZW - 0.2), new THREE.Vector3(0, 0.035, ZW + 0.2)], '#e8eaed', 0.7);
    root.add(cursor);
    scene.add(root);
    G = { root, grow, mesh, prof, cursor, xOf, zOf, vOf, hOf };
    grow.scale.y = still ? 1 : 0.0001;
    runAnim = still ? null : { t0: performance.now() };
    dirty = true;
  }
  function clear() {
    if (!G) return;
    G.root.traverse(o => { if (o.isCSS2DObject) o.element.remove(); if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
    scene.remove(G.root);
    G = null;
    dirty = true;
  }
  function day(d) {
    sel = d;
    if (!G) return;
    G.cursor.position.x = G.xOf(d);
    const pos = G.prof.geometry.attributes.position;
    for (let b = 0; b < R.NB; b++) pos.setXYZ(b, G.xOf(d), G.hOf(d, b) + 0.03, G.zOf(G.vOf(b)));
    pos.needsUpdate = true;
    dirty = true;
  }

  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
  renderer.domElement.addEventListener('pointermove', e => { pend = e; });
  function hover(e) {
    if (!G || runAnim) return;
    const rect = renderer.domElement.getBoundingClientRect();
    ndc.set((e.clientX - rect.left) / rect.width * 2 - 1, -(e.clientY - rect.top) / rect.height * 2 + 1);
    ray.setFromCamera(ndc, camera);
    const x = ray.intersectObject(G.mesh, false)[0];
    if (!x) return;
    const d = clamp(Math.round((x.point.x + XW) / (2 * XW) * R.H), 1, R.H);
    if (d !== sel) onDay(d);
  }
  function resize() {
    const w = view.clientWidth, h = view.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h);
    lab.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    if (!touched) setCam(camName, true);
    draw(performance.now());                                           // 크기를 바꾸면 그림이 지워지므로 바로 다시 그린다
  }
  function draw(now) {
    if (camAnim) {
      const k = clamp((now - camAnim.t0) / 650, 0, 1), e = k * k * (3 - 2 * k);
      camera.position.lerpVectors(camAnim.p0, camAnim.p1, e);
      controls.target.lerpVectors(camAnim.q0, camAnim.q1, e);
      if (k === 1) camAnim = null;
      dirty = true;
    }
    if (runAnim && G) {
      const k = clamp((now - runAnim.t0) / 900, 0, 1);
      G.grow.scale.y = Math.max(0.0001, k * k * (3 - 2 * k));
      if (k === 1) runAnim = null;
      dirty = true;
    }
    if (pend) { const e = pend; pend = null; hover(e); }
    if (controls.update()) dirty = true;
    if (!dirty) return;                                                // 바뀐 것이 없으면 그리지 않는다(전기와 발열)
    dirty = false;
    renderer.render(scene, camera);
    lab.render(scene, camera);
  }
  (function frame(now) { requestAnimationFrame(frame); if (!document.hidden && now) draw(now); })();
  new GLTFLoader().load('img/stage.glb', g => {
    g.scene.traverse(o => { if (o.material && o.material.name === 'trim') o.material.emissiveIntensity = 0.75; });
    scene.add(g.scene);
    dirty = true;
  }, undefined, e => console.warn('무대 모형을 받지 못했다(그림은 그대로 나온다):', e));
  new ResizeObserver(resize).observe(view);
  resize();
  setCam('front', true);
  return { build, clear, day, setCam, draw: () => { runAnim = null; if (G) G.grow.scale.y = 1; dirty = true; draw(performance.now()); } };
}
