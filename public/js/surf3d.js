// 날짜 × 항목 × 수준의 면을 3D 로 그린다(수익률 곡선 면, 변동성 기간구조 면). 화면이 '3D 로 보기'를 누를 때만 불러온다.
// 가로 = 시간(왼쪽이 옛날), 깊이 = 항목(앞이 짧은 만기), 높이 = 수준. 색 = tint 가 + 인 날은 붉게(역전), − 인 날은 푸르게. 값은 옆의 2D 에서 읽는다.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';

const UP = new THREE.Color('#ff7a72'), DN = new THREE.Color('#6f9bff'), MID = new THREE.Color('#59616f');
const XW = 6, ZW = 3, HT = 3.2;
const CAMS = { front: [[6.5, 8.2, 12.5], [0.3, 1.0, 0], 6.4], top: [[0, 19, 0.5], [0, 0, 0.2], 7.2], side: [[17.5, 4.2, 0.01], [0, 1.3, 0], 4.6] };
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

function label(parent, text, cls, x, y, z, ax = 0.5, ay = 0.5) {
  const d = document.createElement('div');
  d.className = `lb ${cls || ''}`;
  d.textContent = text;
  const o = new CSS2DObject(d);
  o.position.set(x, y, z);
  o.center.set(ax, ay);
  parent.add(o);
  return o;
}

// view: 그림 자리, labels: 글자 딱지 자리, onPick(i): 가리킨 날짜의 순번
export function create({ view, labels, onPick, onCam }) {
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const renderer = new THREE.WebGLRenderer({ antialias: true });        // 못 만들면 던진다 → 부른 쪽이 2D 만 남긴다
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  view.prepend(renderer.domElement);
  const lab = new CSS2DRenderer({ element: labels });
  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#0b0d11');
  scene.fog = new THREE.Fog('#0b0d11', 36, 72);
  const key = new THREE.DirectionalLight(0xffffff, 1.5);
  key.position.set(4, 10, 8);
  scene.add(key, new THREE.HemisphereLight(0xdfe6ff, 0x0b0d11, 0.9));
  const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 160);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.enableZoom = false;                                           // 휠은 쪽을 넘기는 데 쓴다. 그림을 한 번 누르면 확대가 켜진다
  controls.maxPolarAngle = Math.PI / 2 - 0.03;
  controls.minDistance = 5;
  controls.maxDistance = 46;
  renderer.domElement.style.touchAction = 'pan-y';
  let G = null, S = null, touched = false, camName = 'front', camAnim = null, pend = null, dirty = true, sel = -1;
  controls.addEventListener('start', () => { touched = true; });
  renderer.domElement.addEventListener('pointerdown', () => { controls.enableZoom = true; });
  view.addEventListener('pointerleave', () => { controls.enableZoom = false; pend = null; });

  function setCam(name, jump) {
    camName = name;
    touched = false;
    const [p0, t, h0] = CAMS[name], half = h0 * (view.clientWidth < 600 ? 1.24 : 1), off = new THREE.Vector3(...p0).sub(new THREE.Vector3(...t));
    const k = Math.max(1, half / (off.length() * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * camera.aspect));
    const p = off.multiplyScalar(k).add(new THREE.Vector3(...t));
    if (onCam) onCam(name);
    dirty = true;
    if (jump || still) { camera.position.copy(p); controls.target.set(...t); camAnim = null; return; }
    camAnim = { t0: performance.now(), p0: camera.position.clone(), q0: controls.target.clone(), p1: p, q1: new THREE.Vector3(...t) };
  }

  // s: { d: [날짜], cats: [항목 이름], v: [[수준]], tint: [색 값], lvl: 수준의 단위 }
  function build(s) {
    clear();
    S = s;
    const n = s.d.length, m = s.cats.length, flat = s.v.flat();
    const lo = Math.min(0, ...flat), hi = Math.max(...flat), tmax = Math.max(0.01, ...s.tint.map(t => Math.abs(t || 0))) * 0.6;
    const xOf = i => -XW + 2 * XW * i / (n - 1), zOf = j => ZW - 2 * ZW * j / (m - 1), yOf = v => 0.03 + (v - lo) / (hi - lo || 1) * HT;
    const root = new THREE.Group(), pos = [], col = [], idx = [];
    for (let i = 0; i < n; i++) {
      const t = s.tint[i], k = t == null ? 0 : clamp(Math.abs(t) / tmax, 0, 1), base = MID.clone().lerp(t > 0 ? UP : DN, t == null ? 0 : 0.25 + 0.75 * k);
      for (let j = 0; j < m; j++) {
        const v = s.v[i][j], c = base.clone().multiplyScalar(0.55 + 0.45 * (v - lo) / (hi - lo || 1));
        pos.push(xOf(i), yOf(v), zOf(j));
        col.push(c.r, c.g, c.b);
        if (i < n - 1 && j < m - 1) { const a = i * m + j, b = a + m; idx.push(a, a + 1, b, a + 1, b + 1, b); }
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
    g.setIndex(idx);
    g.computeVertexNormals();
    const mesh = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.72, metalness: 0.02, side: THREE.DoubleSide }));
    root.add(mesh);
    const line = (pts, color, opacity = 1) => new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color, transparent: opacity < 1, opacity }));
    // 마지막 날의 곡선(지금)을 굵게, 항목마다 시간 방향 능선을 옅게
    root.add(line(s.cats.map((_, j) => new THREE.Vector3(xOf(n - 1) + 0.02, yOf(s.v[n - 1][j]) + 0.03, zOf(j))), '#ffffff'));
    for (let j = 0; j < m; j += Math.max(1, Math.round(m / 6))) root.add(line(s.d.map((_, i) => new THREE.Vector3(xOf(i), yOf(s.v[i][j]) + 0.015, zOf(j))), '#ffffff', 0.22));
    // 글자: 해, 항목, 수준
    let lastY = '';
    const stepY = Math.max(1, Math.round((+s.d[n - 1].slice(0, 4) - +s.d[0].slice(0, 4)) / 8));
    s.d.forEach((d, i) => { const y = d.slice(0, 4); if (y !== lastY && (+y) % stepY === 0) label(root, y, 's', xOf(i), 0.02, ZW + 0.45); lastY = y; });
    for (let j = 0; j < m; j += m > 6 ? 2 : 1) label(root, s.cats[j], 's', XW + 0.3, 0.02, zOf(j), 0, 0.5);
    const step = [0.5, 1, 2, 5, 10, 20, 50].find(x => (hi - lo) / x <= 6) || 50;
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) label(root, `${v}${s.lvl || ''}`, 's', -XW - 0.25, yOf(v), -ZW, 1, 0.5);
    const now = label(root, `지금 ${s.d[n - 1].slice(5).replace('-', '/')}`, 'now', XW + 0.25, yOf(s.v[n - 1][m - 1]) + 0.25, -ZW, 0, 0.5);
    const cursor = line(s.cats.map(() => new THREE.Vector3()), '#ffd166');
    cursor.frustumCulled = false;
    cursor.visible = false;
    root.add(cursor);
    scene.add(root);
    G = { root, mesh, cursor, xOf, yOf, zOf, now };
    dirty = true;
  }
  function clear() {
    if (!G) return;
    G.root.traverse(o => { if (o.isCSS2DObject) o.element.remove(); if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
    scene.remove(G.root);
    G = null;
    sel = -1;
    dirty = true;
  }
  function pick(i) {
    if (!G || i === sel) return;
    sel = i;
    const p = G.cursor.geometry.attributes.position;
    S.cats.forEach((_, j) => p.setXYZ(j, G.xOf(i), G.yOf(S.v[i][j]) + 0.04, G.zOf(j)));
    p.needsUpdate = true;
    G.cursor.visible = true;
    dirty = true;
  }
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
  renderer.domElement.addEventListener('pointermove', e => { pend = e; });
  function hover(e) {
    if (!G) return;
    const rect = renderer.domElement.getBoundingClientRect();
    ndc.set((e.clientX - rect.left) / rect.width * 2 - 1, -(e.clientY - rect.top) / rect.height * 2 + 1);
    ray.setFromCamera(ndc, camera);
    const x = ray.intersectObject(G.mesh, false)[0];
    if (!x) return;
    const i = clamp(Math.round((x.point.x + XW) / (2 * XW) * (S.d.length - 1)), 0, S.d.length - 1);
    if (i !== sel) { pick(i); onPick(i); }
  }
  function resize() {
    const w = view.clientWidth, h = view.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h);
    lab.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    if (!touched) setCam(camName, true);
    draw(performance.now());
  }
  function draw(now) {
    if (camAnim) {
      const k = clamp((now - camAnim.t0) / 650, 0, 1), e = k * k * (3 - 2 * k);
      camera.position.lerpVectors(camAnim.p0, camAnim.p1, e);
      controls.target.lerpVectors(camAnim.q0, camAnim.q1, e);
      if (k === 1) camAnim = null;
      dirty = true;
    }
    if (pend) { const e = pend; pend = null; hover(e); }
    if (controls.update()) dirty = true;
    if (!dirty) return;                                                 // 바뀐 것이 없으면 그리지 않는다
    dirty = false;
    renderer.render(scene, camera);
    lab.render(scene, camera);
  }
  (function frame(now) { requestAnimationFrame(frame); if (!document.hidden && now) draw(now); })();
  new GLTFLoader().load('img/stage.glb', g => {                         // 시뮬레이션 탭과 같은 무대(블렌더). 못 받아도 면은 나온다
    g.scene.traverse(o => { if (o.material && o.material.name === 'trim') o.material.emissiveIntensity = 0.75; });
    scene.add(g.scene);
    dirty = true;
  }, undefined, e => console.warn('무대 모형을 받지 못했다(그림은 그대로 나온다):', e));
  new ResizeObserver(resize).observe(view);
  resize();
  setCam('front', true);
  return { build, clear, pick, setCam };
}
