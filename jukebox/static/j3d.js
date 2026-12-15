// The 3D jukebox: you look through the cabinet's glass into a real box. Inside, every album is a
// caseless CD standing on edge in a track loop that runs out through the back. When a song comes up,
// a C-shaped grabber puts the last CD back, the track moves the next album to the front, and the
// grabber lifts that CD out, swings it forward and lays it flat on the turntable in front.
// Under the window, the selection cards flip page by page (phones pick by page + number).
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const core = window.JukeboxTV;
const $ = (id) => document.getElementById(id);

// ---------- cabinets: where each model's window and card area are (model units) ----------
const CABINETS = {
  w412: {
    url: '/static/models/wurlitzer-412.glb',
    credit: '“Wurlitzer Jukebox 412” by Osho (sketchfab.com/Crysis007-94), CC BY 4.0',
    clipZ: 0.762,                                           // cut the model's own interior behind the glass
    box: { x0: -0.135, x1: 0.515, y0: 0.252, y1: 0.556, zf: 0.762, zb: 0.29 },
    // the sloped title strip under the window: four card windows split by chrome posts
    strip: { x0: -0.03, x1: 0.443, y0: 0.174, y1: 0.217, post: 0.012, normal: [0, 0.69, 0.72], z: (y) => 0.813 - 0.933 * (y - 0.2) },
    view: { x: 0.19, y: 0.315, z: 0.78, halfH: 0.26, elev: 0 },     // window + title strip
    close: { x: 0.19, y: 0.34, z: 0.6, halfH: 0.2, elev: 0.3, yaw: 0 },   // while the arm works: look down into the box
    nocards: { x: 0.19, y: 0.38, z: 0.72, halfH: 0.18, elev: 0 },     // card mode off: just the window
    nameplate: { x: 0.19, y: 0.521, z: 0.781, w: 0.2, h: 0.042 },
  },
};
const cab = CABINETS.w412;
// v2: the vertical wheel changer (like the real one in Chris's photo); v1: the track loop. Switching reloads the page.
const V2 = (() => { try { return localStorage.getItem('jbLayout') !== 'v1'; } catch (e) { return true; } })();   // v2 is the default
// the owner sets these from a phone. A TV starts with the look it had last time, so it never flashes the old jukebox.
const LOOK_SAVED = /[?&](render|preview)=/.test(location.search) ? null : (() => { try { return JSON.parse(localStorage.getItem('jbLook') || 'null'); } catch (e) { return null; } })();
const look = { tilt: 10, side: 0, zoom: 1, lift: 0, follow: false, quality: 'auto', ...(LOOK_SAVED || {}) };
let lookArrived = !!LOOK_SAVED;
const B = cab.box;

// ---------- renderer, scene, camera ----------
const canvas = $('gl');
const IS_TV = /JukeboxTV|Android/.test(navigator.userAgent);
let renderer;
try {
  // TVs have weak graphics chips: no multisampling there (it costs more than it gives at TV distance)
  renderer = new THREE.WebGLRenderer({ canvas, antialias: !IS_TV, alpha: true, powerPreference: 'high-performance' });
} catch (e) { location.replace('/tv?look=classic'); throw e; }
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.05;
renderer.localClippingEnabled = true;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;

const scene = new THREE.Scene();
const pmrem = new THREE.PMREMGenerator(renderer);
scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = 0.55;

const camera = new THREE.PerspectiveCamera(30, 16 / 9, 0.01, 50);
const key = new THREE.DirectionalLight(0xffe2c0, 1.4);
key.position.set(1.5, 2.5, 3);
const ambient = new THREE.AmbientLight(0x403028, 0.6);
scene.add(key, ambient);

// ---------- quality: how hard the TV's graphics chip has to work ----------
// high: sharp, shadows, colored lights. medium: 720 lines. low: 540 lines, no shadows, no colored
// lights, 30 frames a second. "auto" starts at medium on a TV and steps down if it can't keep up.
const QUALITY = {
  high: { lines: 1080, shadows: true, lights: true, fps: 60 },
  medium: { lines: 720, shadows: true, lights: true, fps: 60 },
  low: { lines: 540, shadows: false, lights: false, fps: 30 },
  // for very weak chips: smaller picture, and while nothing moves (no arm, no card flip) it only
  // redraws 8 times a second for the spinning disc and lights
  // game mode: like TV games do it. Simple pre-lit materials instead of realistic ones (no
  // reflections), textures cut to 1024 px, no shadows; the look is close, the work far less.
  game: { lines: 720, shadows: false, lights: false, fps: 30, game: true },
  still: { lines: 432, shadows: false, lights: false, fps: 24, idle: 8, game: true },
  server: { lines: 1080, shadows: true, lights: true, fps: 30 },   // the media server drawing for a TV
};
let qualityPick = 'auto', quality = IS_TV ? 'medium' : 'high';
function startQuality() {   // old, weak graphics chips start at the lightest setting
  if (core.render) return 'server';
  return /SGX|Mali-[34]\d\d|Adreno \(TM\) [23]\d\d/i.test(gpuName()) ? 'game' : IS_TV ? 'medium' : 'high';
}
// ---------- game mode: swap every realistic material for a cheap one, once per mesh ----------
const gameDone = new WeakSet(), gameSwap = new Map();
function shrink(tex) {
  const im = tex && tex.image;
  if (!im || tex.userData.shrunk || !(im.width > 1024 || im.height > 1024)) return;
  const k = 1024 / Math.max(im.width, im.height), c = document.createElement('canvas');
  c.width = Math.round(im.width * k); c.height = Math.round(im.height * k);
  try { c.getContext('2d').drawImage(im, 0, 0, c.width, c.height); tex.image = c; tex.needsUpdate = true; tex.userData.shrunk = true; } catch (e) { /* keep it */ }
}
function cheap(m) {
  if (!m || !(m.isMeshStandardMaterial || m.isMeshPhysicalMaterial)) return m;
  let g = gameSwap.get(m);
  if (g) return g;
  if (m.userData.keep) {   // the disc labels: same printed-CD shader, cheap lighting
    g = new THREE.MeshLambertMaterial({ map: m.map });
    g.onBeforeCompile = m.onBeforeCompile; g.customProgramCacheKey = () => 'disc-lambert'; g.clippingPlanes = m.clippingPlanes;
    gameSwap.set(m, g); return g;
  }
  shrink(m.map); shrink(m.emissiveMap);
  // metal looks dark without reflections: lift it toward its own colour
  const col = m.color.clone().lerp(new THREE.Color(0xffffff), m.metalness > 0.5 ? 0.25 : 0);
  g = new THREE.MeshLambertMaterial({
    color: col, map: m.map || null, emissive: m.emissive, emissiveMap: m.emissiveMap || null, emissiveIntensity: m.emissiveIntensity,
    transparent: m.transparent, opacity: m.opacity, side: m.side, depthWrite: m.depthWrite, alphaTest: m.alphaTest,
    clippingPlanes: m.clippingPlanes, vertexColors: m.vertexColors, name: m.name,
  });
  gameSwap.set(m, g);
  return g;
}
function gameify(root) {
  root.traverse((o) => {
    if (!o.isMesh || gameDone.has(o)) return;
    gameDone.add(o);
    o.castShadow = false;
    o.material = Array.isArray(o.material) ? o.material.map(cheap) : cheap(o.material);
  });
}
let gameAt = 0;
function applyQuality() {
  const q = QUALITY[quality];
  if (q.game) {
    scene.environment = null; renderer.shadowMap.enabled = false;
    renderer.toneMappingExposure = 1.25;   // Lambert is a little darker than the realistic look
    gameify(scene);
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5, q.lines / Math.max(1, innerHeight)));
  try {   // lamp and fx are made further down; before then there's nothing to switch
    lamp.castShadow = q.shadows;
    fx.traverse((o) => { if (o.isPointLight) o.visible = q.lights; });
    applyOff();
  } catch (e) { /* not built yet */ }
  resize();
}
function setQualityPick(pick) {
  if (core.render) pick = 'server';
  pick = QUALITY[pick] || pick === 'auto' ? pick : 'auto';
  if (pick === qualityPick) return;
  const next = pick === 'auto' ? startQuality() : pick;
  try { localStorage.setItem('jbQuality', pick); } catch (e) { /* private mode */ }
  if (QUALITY[quality].game && !QUALITY[next].game) { location.reload(); return; }   // realistic materials need a fresh start
  qualityPick = pick;
  quality = pick === 'auto' ? startQuality() : pick;
  fpsWatch.since = performance.now();
  applyQuality();
}
const fpsWatch = { frames: 0, t0: 0, fps: 0, since: 0 };
function watchSpeed(now) {   // frames per second, and "auto" steps down when it's too slow
  fpsWatch.frames++;
  if (!fpsWatch.t0) fpsWatch.t0 = fpsWatch.since = now;
  if (now - fpsWatch.t0 < 2000) return;
  fpsWatch.fps = Math.round(fpsWatch.frames * 1000 / (now - fpsWatch.t0));
  fpsWatch.frames = 0; fpsWatch.t0 = now;
  const cap = QUALITY[quality].fps;
  if (qualityPick === 'auto' && !streamShown && now - fpsWatch.since > 6000 && fpsWatch.fps < cap * 0.6) {
    const down = { high: 'medium', medium: 'game', game: 'still', low: 'still' }[quality];
    if (down) { quality = down; fpsWatch.since = now; applyQuality(); }
  }
  core.diag = { fps: fpsWatch.fps, quality, pick: qualityPick, gpu: gpuName(), size: `${renderer.domElement.width}x${renderer.domElement.height}`,
    stream: streamWanted ? streamNote : '' };
}
let gpu = null;
function gpuName() {
  if (gpu !== null) return gpu;
  try { const gl = renderer.getContext(), ext = gl.getExtension('WEBGL_debug_renderer_info'); gpu = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER); }
  catch (e) { gpu = ''; }
  return gpu;
}

// the media server draws at a fixed video size, whatever its hidden window measures
const RENDER_SIZE = (new URLSearchParams(location.search).get('size') || '').match(/^(\d{3,4})x(\d{3,4})$/);
function outputSize() { return RENDER_SIZE ? [+RENDER_SIZE[1], +RENDER_SIZE[2]] : [1280, 720]; }
let serverSS = 1, hq = null;   // the media server draws bigger than it sends (smooth edges); see "server picture"
let serverRect = null;   // media server, window only: the part of the picture it actually draws
function resize() {
  let w = innerWidth, h = innerHeight, aspect = w / h;
  if (core.render) {
    [w, h] = outputSize(); aspect = w / h;
    if (serverRect) { w = serverRect.w; h = serverRect.h; }   // just the window's pixels
    renderer.setPixelRatio(serverSS);
  }
  renderer.setSize(w, h, false);
  if (hq) { hq.composer.setPixelRatio(serverSS); hq.composer.setSize(w, h); }
  camera.aspect = aspect;
  camera.updateProjectionMatrix();
}
function serverView() {   // aim the media server's drawing at the window alone (or the whole picture)
  const [w, h] = outputSize(), r = portalOn() ? portalRect(w, h) : null;
  const same = r && serverRect ? ['x', 'y', 'w', 'h'].every((k) => r[k] === serverRect[k]) : r === serverRect;
  if (same) return;
  serverRect = r;
  if (r) camera.setViewOffset(w, h, r.x, r.y, r.w, r.h); else camera.clearViewOffset();
  resize();
}
addEventListener('resize', () => applyQuality());
resize();

// ---------- the box behind the glass ----------
const inside = new THREE.Group();
scene.add(inside);
const W = B.x1 - B.x0, H = B.y1 - B.y0, D = B.zf - B.zb;

function canvasTex(w, h, draw) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  draw(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4;
  return t;
}
// a fluted chrome back panel, mirror-chrome sides, a steel deck plate: like the inside of a real machine
const backTex = canvasTex(1024, 512, (g, w, h) => {
  g.fillStyle = '#15171c'; g.fillRect(0, 0, w, h);
  for (let x = 0; x < w; x += 32) {        // vertical flutes
    const gr = g.createLinearGradient(x, 0, x + 32, 0);
    gr.addColorStop(0, '#0d0f13'); gr.addColorStop(0.35, '#5a616c'); gr.addColorStop(0.5, '#c9ced6'); gr.addColorStop(0.65, '#4a505a'); gr.addColorStop(1, '#0d0f13');
    g.fillStyle = gr; g.fillRect(x, 0, 32, h);
  }
  const v = g.createLinearGradient(0, 0, 0, h);   // darker toward the floor
  v.addColorStop(0, 'rgba(0,0,0,0.05)'); v.addColorStop(1, 'rgba(0,0,0,0.6)');
  g.fillStyle = v; g.fillRect(0, 0, w, h);
  g.fillStyle = '#2a2d33'; g.fillRect(0, h - 26, w, 26);   // kick plate
  g.fillStyle = '#8c929b'; g.fillRect(0, h - 28, w, 3);
});
const deckTex = canvasTex(512, 512, (g, w, h) => {
  g.fillStyle = '#5d636b'; g.fillRect(0, 0, w, h);
  g.strokeStyle = 'rgba(255,255,255,0.35)'; g.lineWidth = 3; g.lineCap = 'round';
  for (let y = 0; y < h; y += 32) for (let x = 0; x < w; x += 32) {   // diamond plate
    const o = ((y / 32) % 2) * 16, dir = ((x / 32 + y / 32) % 2) ? 1 : -1;
    g.beginPath(); g.moveTo(x + o + 6, y + 16 - dir * 6); g.lineTo(x + o + 20, y + 16 + dir * 6); g.stroke();
  }
});
deckTex.wrapS = deckTex.wrapT = THREE.RepeatWrapping; deckTex.repeat.set(3, 2);
const backMat = new THREE.MeshStandardMaterial({ map: backTex, metalness: 0.85, roughness: 0.3 });
const wallMat = new THREE.MeshStandardMaterial({ color: 0x9aa1aa, metalness: 1, roughness: 0.14 });   // mirror chrome
const ceilMat = new THREE.MeshStandardMaterial({ color: 0x14100d, roughness: 0.8, metalness: 0.1 });
const floorMat = new THREE.MeshStandardMaterial({ map: deckTex, metalness: 0.85, roughness: 0.42 });
function plane(w, h, mat, pos, rot) {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
  m.position.copy(pos); if (rot) m.rotation.set(rot[0], rot[1], rot[2]);
  m.receiveShadow = true; inside.add(m); return m;
}
const mid = new THREE.Vector3((B.x0 + B.x1) / 2, (B.y0 + B.y1) / 2, (B.zf + B.zb) / 2);
plane(W, H, backMat, new THREE.Vector3(mid.x, mid.y, B.zb));
plane(W, D, floorMat, new THREE.Vector3(mid.x, B.y0, mid.z), [-Math.PI / 2, 0, 0]);
plane(W, D, ceilMat, new THREE.Vector3(mid.x, B.y1, mid.z), [Math.PI / 2, 0, 0]);
plane(D, H, wallMat, new THREE.Vector3(B.x0, mid.y, mid.z), [0, Math.PI / 2, 0]);
plane(D, H, wallMat, new THREE.Vector3(B.x1, mid.y, mid.z), [0, -Math.PI / 2, 0]);
// chrome trim round the inside of the window
const trimMat = new THREE.MeshStandardMaterial({ color: 0xdfe3e8, metalness: 1, roughness: 0.18 });
for (const [w, h, x, y] of [[W, 0.008, mid.x, B.y1 - 0.004], [W, 0.012, mid.x, B.y0 + 0.006], [0.008, H, B.x0 + 0.004, mid.y], [0.008, H, B.x1 - 0.004, mid.y]]) {
  const t = new THREE.Mesh(new THREE.BoxGeometry(w, h, 0.01), trimMat); t.position.set(x, y, B.zf - 0.006); inside.add(t);
}
// a warm light strip along the top front edge (the "classic" lights)
const strip = new THREE.Mesh(new THREE.BoxGeometry(W * 0.92, 0.006, 0.01), new THREE.MeshBasicMaterial({ color: 0xffd08a }));
strip.position.set(mid.x, B.y1 - 0.012, B.zf - 0.03); inside.add(strip);
const lamp = new THREE.SpotLight(0xffd9a8, 4.5, 1.4, 1.0, 0.6, 1.0);
lamp.position.set(mid.x + 0.05, B.y1 - 0.015, B.zf - 0.05);
lamp.target.position.set(mid.x, B.y0, mid.z - 0.02);
lamp.castShadow = true; lamp.shadow.mapSize.set(1024, 1024); lamp.shadow.bias = -0.0004;
lamp.shadow.camera.near = 0.02; lamp.shadow.camera.far = 1.2;
inside.add(lamp, lamp.target);
const fill = new THREE.PointLight(0x9cc8ff, 0.6, 0.9);
fill.position.set(mid.x, mid.y, B.zb + 0.06); inside.add(fill);

// ---------- interior light shows: bubble tubes, Christmas lights, neon ----------
const glowTex = canvasTex(64, 64, (g, w) => {
  const gr = g.createRadialGradient(w / 2, w / 2, 0, w / 2, w / 2, w / 2);
  gr.addColorStop(0, 'rgba(255,255,255,1)'); gr.addColorStop(0.25, 'rgba(255,255,255,0.45)'); gr.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = gr; g.fillRect(0, 0, w, w);
});
function glow(color, size, opacity = 0.5) {
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, color, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, opacity }));
  sp.userData.glow = true; sp.scale.setScalar(size); return sp;
}
const fx = new THREE.Group(); inside.add(fx);
let fxStyle = null, fxTick = null;
const FX_Z = B.zf - 0.035;
// a path up the left side, across the top with round corners, down the right side
function archCurve(inset, yb, z, back, lean = 0) {
  const xl = B.x0 + inset, xr = B.x1 - inset, yt = B.y1 - inset, r = 0.04;
  const out = (y) => (yt - r - y) * Math.tan(lean * Math.PI / 180);   // lean: the legs splay out toward the bottom
  const pts = [];
  // back: the tube comes from the back of the case along the floor corner, bends up at the front
  if (back) for (let zz = back; zz < z - r; zz += 0.03) pts.push(new THREE.Vector3(xl - out(yb), yb, zz));
  for (let y = yb; y < yt - r; y += 0.02) pts.push(new THREE.Vector3(xl - out(y), y, z));
  for (let k = 0; k <= 6; k++) { const a = Math.PI - (k / 6) * Math.PI / 2; pts.push(new THREE.Vector3(xl + r + r * Math.cos(a), yt - r + r * Math.sin(a), z)); }
  for (let x = xl + r + 0.02; x < xr - r; x += 0.03) pts.push(new THREE.Vector3(x, yt, z));
  for (let k = 0; k <= 6; k++) { const a = Math.PI / 2 - (k / 6) * Math.PI / 2; pts.push(new THREE.Vector3(xr - r + r * Math.cos(a), yt - r + r * Math.sin(a), z)); }
  for (let y = yt - r - 0.02; y >= yb; y -= 0.02) pts.push(new THREE.Vector3(xr + out(y), y, z));
  if (back) for (let zz = z - r; zz >= back; zz -= 0.03) pts.push(new THREE.Vector3(xr + out(yb), yb, zz));
  return new THREE.CatmullRomCurve3(pts, false, 'centripetal');
}
function tubeColors(geo, segs, radial, colorAt) {
  const n = geo.attributes.position.count, col = new Float32Array(n * 3);
  geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
  const c = new THREE.Color();
  return (t) => {
    for (let i = 0; i <= segs; i++) {
      colorAt(i / segs, t, c);
      for (let j = 0; j <= radial; j++) { const v = (i * (radial + 1) + j) * 3; col[v] = c.r; col[v + 1] = c.g; col[v + 2] = c.b; }
    }
    geo.attributes.color.needsUpdate = true;
  };
}
function addLights(colors) {
  return colors.map((c, k) => {
    const l = new THREE.PointLight(c, 0.9, 0.7, 1.5);
    l.position.set(k % 2 ? B.x1 - 0.06 : B.x0 + 0.06, mid.y + 0.04, B.zf - 0.08); fx.add(l); return l;
  });
}
const LIGHT_SHOWS = {
  bubbler() {   // Wurlitzer-style bubble tubes: a color wheel turns behind them, bubbles rise
    // the owner shapes the tubes (look.tube): thickness, in from the sides, bottom height, how far back, lean
    const T = look.tube || {}, depth = T.back ?? 1;
    const back = depth > 0.02 ? FX_Z - (FX_Z - (B.zb + 0.02)) * depth : null;
    const curve = archCurve(T.inset ?? 0.04, B.y0 + 0.012 + (T.low || 0), FX_Z, back, T.lean || 0), segs = 320, radial = 10;
    const geo = new THREE.TubeGeometry(curve, segs, 0.014 * (T.size || 1), radial, false);
    const paint = tubeColors(geo, segs, radial, (u, h, c) => c.setHSL((u * 0.9 + h) % 1, 0.95, 0.56));
    let hue = 0;   // the colour wheel's turn; look.light.speed sets how fast
    const square = !(V2 && +T.arch > 0);   // the round arch over the wheel replaces the square tube
    if (square) fx.add(new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.92 })));
    const glows = [];
    for (let u = 0; square && u <= 1; u += 0.025) { const g = glow(0xffffff, 0.1, 0.4); g.position.copy(curve.getPointAt(u)); g.userData.u = u; fx.add(g); glows.push(g); }
    const bubbleMat = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.85 });
    const bubbles = [];
    // bubbles: how many, how big, how fast (look.tube.bubbles / bsize / bspeed)
    const nB = square ? Math.round(T.bubbles ?? 34) : 0, bs = T.bsize || 1, bv = T.bspeed || 1;
    for (let k = 0; k < nB; k++) {
      const b = new THREE.Mesh(new THREE.SphereGeometry((0.004 + Math.random() * 0.003) * bs, 8, 6), bubbleMat);
      b.userData = { u: Math.random() * 0.5, sp: (0.03 + Math.random() * 0.03) * bv, side: k % 2, ph: Math.random() * 6 };
      b.userData.bubble = true; fx.add(b); bubbles.push(b);
    }
    const lights = addLights([0xff4060, 0x40a0ff]);
    let frameN = 0;
    fxTick = (t, dt) => {
      hue = plateRec && plateRec.t0 ? plateClock(t, 0.04 * ((look.light && look.light.speed) ?? 1)) : (hue + dt * 0.04 * ((look.light && look.light.speed) ?? 1)) % 1;
      if (frameN++ % 2 === 0) paint(hue);
      for (const g of glows) g.material.color.setHSL((g.userData.u * 0.9 + hue) % 1, 0.9, 0.55);
      lights[0].color.setHSL((0.1 + hue) % 1, 0.9, 0.55); lights[1].color.setHSL((0.8 + hue) % 1, 0.9, 0.55);
      for (const b of bubbles) {   // bubbles rise from each bottom toward the top centre
        const d = b.userData; bubbleStep(d, t, dt);
        const p = curve.getPointAt(d.side ? 1 - d.u : d.u);
        b.position.set(p.x + Math.sin(wiggleT(t) * 7 + d.ph) * 0.002, p.y, p.z);
      }
    };
    paint(0);
  },
  christmas() {   // a string of bulbs looping across the top and down the sides, twinkling
    const xl = B.x0 + 0.025, xr = B.x1 - 0.025, yt = B.y1 - 0.02, z = FX_Z, pts = [];
    for (let y = B.y0 + 0.05; y < yt; y += 0.02) pts.push(new THREE.Vector3(xl + Math.sin(y * 60) * 0.004, y, z));
    const hooks = 6;
    for (let k = 0; k < hooks; k++) for (let j = 0; j < 8; j++) {
      const f = j / 8, x = xl + (xr - xl) * (k + f) / hooks;
      pts.push(new THREE.Vector3(x, yt - Math.sin(Math.PI * f) * 0.03, z));
    }
    for (let y = yt; y >= B.y0 + 0.05; y -= 0.02) pts.push(new THREE.Vector3(xr + Math.sin(y * 60) * 0.004, y, z));
    const curve = new THREE.CatmullRomCurve3(pts);
    fx.add(new THREE.Mesh(new THREE.TubeGeometry(curve, 300, 0.0014, 5, false), new THREE.MeshStandardMaterial({ color: 0x0f3d1c, roughness: 0.6 })));
    const PAL = [0xff2a2a, 0x22dd44, 0x2f6bff, 0xffc21a, 0xff7a1a, 0xff3ad0];
    const bulbs = [], geo = new THREE.SphereGeometry(0.0042, 10, 8);
    const L = curve.getLength(), n = Math.floor(L / 0.028);
    for (let k = 0; k < n; k++) {
      const u = (k + 0.5) / n, p = curve.getPointAt(u), base = new THREE.Color(PAL[k % PAL.length]);
      const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: base.clone() }));
      m.scale.set(1, 1.6, 1); m.position.copy(p).add(new THREE.Vector3(0, -0.007, 0.003));
      const g = glow(base, 0.05, 0.55); g.position.copy(m.position);
      m.userData = { base, g, ph: Math.random() * 6.3, sp: 1.2 + Math.random() * 2.5 };
      fx.add(m, g); bulbs.push(m);
    }
    const lights = addLights([0xff5533, 0x33ff77]);
    christmasScene();
    fxTick = (t, dt) => {
      if (trainTick) trainTick(t, dt);
      for (const b of bulbs) {
        const d = b.userData, k = 0.55 + 0.45 * Math.sin(t * d.sp + d.ph);
        b.material.color.copy(d.base).multiplyScalar(0.35 + 0.65 * k); d.g.material.opacity = 0.15 + 0.5 * k;
      }
      lights[0].intensity = 0.7 + 0.3 * Math.sin(t * 1.3); lights[1].intensity = 0.7 + 0.3 * Math.sin(t * 1.7 + 2);
    };
  },
  neon() {   // two neon tubes, pink and blue, gently breathing
    const tubes = [[0.026, 0xff2fa8], [0.048, 0x2fd8ff]].map(([inset, color]) => {
      const curve = archCurve(inset, B.y0 + 0.03, FX_Z + 0.004 - inset * 0.2);
      const m = new THREE.Mesh(new THREE.TubeGeometry(curve, 200, 0.0045, 8, false), new THREE.MeshBasicMaterial({ color }));
      fx.add(m);
      const gl = [];
      for (let u = 0; u <= 1; u += 0.025) { const g = glow(color, 0.06, 0.35); g.position.copy(curve.getPointAt(u)); fx.add(g); gl.push(g); }
      return { m, gl, color: new THREE.Color(color) };
    });
    const lights = addLights([0xff2fa8, 0x2fd8ff]);
    fxTick = (t) => tubes.forEach((tb, k) => {
      const v = 0.75 + 0.25 * Math.sin(t * 1.1 + k * Math.PI);
      tb.m.material.color.copy(tb.color).multiplyScalar(v); tb.gl.forEach((g) => { g.material.opacity = 0.35 * v; });
      lights[k].intensity = 0.9 * v;
    });
  },
  classic() {}, dim() {},
};
// ---------- Christmas: a train along the front, a tree, presents and friends ----------
const XMAS_CREDIT = '“Stylized Christmas Pack” by WillowBoxArt (sketchfab.com/willowboxart), CC BY 4.0';
let xmasPack = null, trainTick = null;
const loadXmas = () => (xmasPack ||= new Promise((res, rej) => new GLTFLoader().load('/static/models/christmas-pack.glb', (g) => res(g.scene), undefined, rej)));
function prop(root, name, h) {   // a copy of one model from the pack, standing on the floor, h tall
  const src = root.getObjectByName(name);
  if (!src) return null;
  root.updateMatrixWorld(true);
  const o = src.clone(true);
  src.matrixWorld.decompose(o.position, o.quaternion, o.scale);
  const inner = new THREE.Group(); inner.add(o);
  const box = new THREE.Box3().setFromObject(inner), size = box.getSize(new THREE.Vector3()), c = box.getCenter(new THREE.Vector3());
  const k = h / size.y;
  inner.scale.setScalar(k); inner.position.set(-c.x * k, -box.min.y * k, -c.z * k);
  const outer = new THREE.Group(); outer.add(inner);
  outer.traverse((m) => { if (m.isMesh) m.castShadow = true; });
  outer.userData.size = size.multiplyScalar(k);
  return outer;
}
async function christmasScene() {
  const group = fx;   // cleared when the lights change
  let root;
  try { root = await loadXmas(); } catch (e) { console.warn('christmas pack', e); return; }
  if (fxStyle !== 'christmas') return;
  $('credit').textContent = cab.credit + ' · ' + XMAS_CREDIT;
  const place = (name, h, x, z, rotY = 0) => {
    const o = prop(root, name, h); if (!o) return null;
    o.position.set(x, B.y0, z); o.rotation.y = rotY; group.add(o); return o;
  };
  const fz = B.zf - 0.085;
  place('WBA_Environment_ChristmasTree', 0.2, B.x0 + 0.07, fz - 0.02);
  place('WBA_Prop_GiftBox_01', 0.03, B.x0 + 0.13, fz + 0.03, 0.4);
  place('WBA_Prop_GiftBox_03', 0.026, B.x0 + 0.035, fz + 0.04, -0.3);
  place('WBA_Prop_GiftSack', 0.04, B.x0 + 0.14, fz - 0.05);
  place('WBA_Character_Snowman', 0.1, B.x1 - 0.06, fz - 0.01, -0.4);
  place('WBA_Prop_GiftBox_02', 0.028, B.x1 - 0.12, fz + 0.035, 0.2);
  place('WBA_Prop_CandyCane', 0.06, B.x1 - 0.13, fz - 0.04, 0.5);
  place('WBA_Character_Reindeer', 0.085, B.x0 + 0.05, B.zb + 0.1, 0.5);
  place('WBA_Character_Elf', 0.065, B.x0 + 0.085, B.zb + 0.2, 0.3);
  place('WBA_Character_Santa', 0.095, B.x1 - 0.06, B.zb + 0.12, -0.5);
  place('WBA_Character_Gingerbread', 0.05, B.x1 - 0.07, B.zb + 0.24, -0.3);
  // the train: a shelf along the back wall above the track holes, tunnels in both side walls
  const tz = B.zb + 0.024, ty = B.y0 + 0.17;
  const shelf = new THREE.Mesh(new THREE.BoxGeometry(W, 0.008, 0.044), new THREE.MeshStandardMaterial({ color: 0x5a3a22, roughness: 0.6 }));
  shelf.position.set(mid.x, ty - 0.004, tz); shelf.castShadow = shelf.receiveShadow = true; group.add(shelf);
  const snow = new THREE.Mesh(new THREE.BoxGeometry(W, 0.002, 0.044), new THREE.MeshStandardMaterial({ color: 0xf4f7fb, roughness: 0.9 }));
  snow.position.set(mid.x, ty + 0.001, tz); group.add(snow);
  for (const dz of [-0.008, 0.008]) {
    const rail = new THREE.Mesh(new THREE.BoxGeometry(W, 0.003, 0.002), steel); rail.position.set(mid.x, ty + 0.0045, tz + dz); group.add(rail);
  }
  const tieMat = new THREE.MeshStandardMaterial({ color: 0x4a2f1c, roughness: 0.9 });
  for (let x = B.x0 + 0.006; x < B.x1; x += 0.016) { const tie = new THREE.Mesh(new THREE.BoxGeometry(0.006, 0.003, 0.026), tieMat); tie.position.set(x, ty + 0.0025, tz); group.add(tie); }
  for (const sx of [B.x0 + 0.001, B.x1 - 0.001]) {
    const portal = new THREE.Group();
    const dark = new THREE.MeshBasicMaterial({ color: 0x020202 });
    const box = new THREE.Mesh(new THREE.PlaneGeometry(0.04, 0.035), dark); box.position.y = 0.0175;
    const arch = new THREE.Mesh(new THREE.CircleGeometry(0.02, 20, 0, Math.PI), dark); arch.position.y = 0.035;
    const stone = new THREE.Mesh(new THREE.TorusGeometry(0.024, 0.005, 6, 20, Math.PI), new THREE.MeshStandardMaterial({ color: 0x8a8580, roughness: 0.9 }));
    stone.position.y = 0.035;
    portal.add(box, arch, stone);
    portal.position.set(sx, ty, tz); portal.rotation.y = sx < mid.x ? Math.PI / 2 : -Math.PI / 2; group.add(portal);
  }
  const train = prop(root, 'WBA_Vehicle_Train', 0.042);
  if (!train) return;
  const sz = train.userData.size;
  train.rotation.y = sz.z > sz.x ? -Math.PI / 2 : Math.PI;   // engine first, heading right
  const len = Math.max(sz.x, sz.z);
  train.position.set(B.x0 - len, ty + 0.004, tz); group.add(train);
  const span = W + 2 * len + 0.25;   // a short wait out of sight between runs
  trainTick = (t) => { train.position.x = B.x0 - len / 2 - 0.02 + ((t * 0.06) % span); };
}

// ---------- falling snow (an option, made for the Christmas look) ----------
let snow = null;
function setSnow(on) {
  if (!!snow === !!on) return;
  if (!on) { inside.remove(snow); snow.geometry.dispose(); snow.material.dispose(); snow = null; return; }
  const n = 900, pos = new Float32Array(n * 3), sp = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    pos[i * 3] = B.x0 + Math.random() * W; pos[i * 3 + 1] = B.y0 + Math.random() * H; pos[i * 3 + 2] = B.zb + Math.random() * D;
    sp[i] = 0.012 + Math.random() * 0.02;
  }
  const geo = new THREE.BufferGeometry(); geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  snow = new THREE.Points(geo, new THREE.PointsMaterial({ map: glowTex, color: 0xffffff, size: 0.012, transparent: true, opacity: 0.95, depthWrite: false }));
  snow.userData.sp = sp; inside.add(snow);
}
function snowTick(t, dt) {
  if (!snow) return;
  const p = snow.geometry.attributes.position.array, sp = snow.userData.sp;
  for (let i = 0; i < sp.length; i++) {
    p[i * 3 + 1] -= sp[i] * dt;
    p[i * 3] += Math.sin(t * 0.9 + i) * 0.004 * dt;
    if (p[i * 3 + 1] < B.y0 + 0.002) { p[i * 3 + 1] = B.y1 - 0.005; p[i * 3] = B.x0 + Math.random() * W; }
  }
  snow.geometry.attributes.position.needsUpdate = true;
}

// the owner's lighting: overall brightness, room light, cabinet lamp, colour light, glow (look.light)
function applyLighting() {
  const L = look.light || {}, style = fxStyle || '';
  renderer.toneMappingExposure = ((QUALITY[quality] && QUALITY[quality].game) || shineOff ? 1.25 : 1.05) * (L.bright ?? 1);
  key.intensity = 1.4 * (L.room ?? 1); ambient.intensity = 0.6 * (L.room ?? 1);
  lamp.intensity = (style.startsWith('dim') ? 1.6 : style.startsWith('classic') ? 4.5 : 3.4) * (L.lamp ?? 1);
  fill.intensity = (style.startsWith('dim') ? 0.2 : 0.6) * (L.lamp ?? 1);
  fx.traverse((o) => { if (o.isPointLight) { o.userData.base ??= o.intensity; o.intensity = o.userData.base * (L.color ?? 1); } });
  if (hq) hq.bloom.strength = 0.15 * (L.glow ?? 1);
}
function setLights(style) {
  if (!LIGHT_SHOWS[style]) style = 'bubbler';
  const key = style + (style === 'bubbler' ? JSON.stringify(look.tube || {}) : '');
  if (key === fxStyle) return;
  fxStyle = key; fxTick = null; trainTick = null;
  $('credit').textContent = cab.credit;
  fx.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
  fx.clear();
  LIGHT_SHOWS[style]();
  fx.traverse((o) => { if (o.isPointLight) o.visible = QUALITY[quality].lights; });
  applyOff();
  strip.visible = style === 'classic';
  lamp.intensity = style === 'dim' ? 1.6 : style === 'classic' ? 4.5 : 3.4;
  fill.intensity = style === 'dim' ? 0.2 : 0.6;
}
// ---------- heavy effects the owner can switch off, to find what slows a TV down (look.off) ----------
// Only for a TV drawing the picture itself; the media server's picture keeps everything.
const offFx = (k) => !core.render && !!(look.off || {})[k];
let shineOff = false;
function applyOff() {
  const q = QUALITY[quality] || {};
  fx.visible = !offFx('show');   // the whole light show: tubes, colour wheel, bulbs
  try {   // test: only the arm, the turntable and the disc it carries (no carousel of discs)
    const noWheel = offFx('wheel');
    if (discs) discs.visible = !noWheel;
    wheelBody.visible = slotG.visible = !noWheel;
    if (!V2) tray.visible = !noWheel;
  } catch (e) { /* not built yet */ }
  try { archG.visible = !offFx('show'); archG.traverse((o) => { if (o.userData.bubble) o.visible = !offFx('bubbles'); }); } catch (e) { /* not built yet */ }
  fx.traverse((o) => {
    if (o.userData.glow) o.visible = !offFx('glow');
    if (o.userData.bubble) o.visible = !offFx('bubbles');
    if (o.isPointLight) o.visible = !!q.lights && !offFx('lights');
  });
  const sh = !!q.shadows && !q.game && !offFx('shadows');
  renderer.shadowMap.enabled = sh;
  try { lamp.castShadow = sh; } catch (e) { /* not built yet */ }
  if (offFx('shine') && !shineOff) { shineOff = true; scene.environment = null; gameify(scene); applyLighting(); }
  else if (!offFx('shine') && shineOff) location.reload();   // realistic materials need a fresh start
}
setLights('bubbler');
quality = (() => { const p = localStorage.getItem('jbQuality'); return p && QUALITY[p] && p !== 'server' ? p : startQuality(); })();
applyQuality();

// ---------- the disc track (a loop like a changer's carousel, stretched) ----------
// Caseless CDs stand on edge in a track. In the cabinet the track is a half circle in front of the
// mechanism; its two straight lines run out through holes in the back wall, round the back and in
// again, so the loop holds as many discs as the library has (hundreds). It moves to bring a disc
// to the pick-up point at the front.
const RD = 0.06;                       // CD radius
const THICK = 0.0015;   // a real CD is 1.2 mm
const GAP = 0.0062;                    // centre to centre along the track
const ARC_R = 0.17;                    // the half circle inside the cabinet
const tray = new THREE.Group();
inside.add(tray);
let N = 0, slots = 0, discs = null, cx = 0, cz = 0, discY = 0, legLen = 0.4, PATH = 1;
let trackPos = 0;                      // how far the track has moved (same units as GAP)
const lifted = new Set();              // discs out of the track (in the grabber / on the turntable)
const steel = new THREE.MeshStandardMaterial({ color: 0xb9c0c8, metalness: 0.9, roughness: 0.28 });
const darkSteel = new THREE.MeshStandardMaterial({ color: 0x55595f, metalness: 0.8, roughness: 0.4 });

// album art atlas for the tray: one small picture per disc, painted as they arrive
let atlas = null, atlasCtx = null, atlasTex = null, grid = 1;
function makeAtlas(n) {
  grid = Math.max(1, Math.ceil(Math.sqrt(n)));
  const cell = Math.max(16, Math.min(64, Math.floor(2048 / grid)));
  atlas = document.createElement('canvas'); atlas.width = atlas.height = grid * cell;
  atlasCtx = atlas.getContext('2d');
  atlasCtx.fillStyle = '#c9ced6'; atlasCtx.fillRect(0, 0, atlas.width, atlas.height);
  atlasTex = new THREE.CanvasTexture(atlas); atlasTex.colorSpace = THREE.SRGBColorSpace;
  atlasTex.flipY = false;
  return cell;
}
function discMaterial(map) {
  const m = new THREE.MeshStandardMaterial({ map, metalness: 0.0, roughness: 0.75, envMapIntensity: 0.25 });
  m.userData.keep = true;
  m.onBeforeCompile = (sh) => {
    sh.uniforms.gridN = { value: grid };
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nattribute vec2 cell;\nuniform float gridN;')
      .replace('#include <common>', '#include <common>\nvarying vec2 vDiscUv;')
      .replace('#include <uv_vertex>', '#include <uv_vertex>\nvDiscUv = uv;\n#ifdef USE_MAP\nvMapUv = (vec2(uv.x, 1.0 - uv.y) + cell) / gridN;\n#endif');
    // a printed CD: the label, a clear ring and hole in the middle, a thin shiny edge
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', '#include <common>\nvarying vec2 vDiscUv;')
      .replace('#include <map_fragment>', `#include <map_fragment>
        float rr = length(vDiscUv - 0.5);
        if (rr < 0.075) diffuseColor.rgb = vec3(0.05);
        else if (rr < 0.15) diffuseColor.rgb = mix(vec3(0.78, 0.8, 0.84), diffuseColor.rgb, 0.25);
        else if (rr > 0.496) diffuseColor.rgb = vec3(0.82, 0.84, 0.88);`);
  };
  return m;
}
const discEdge = new THREE.MeshStandardMaterial({ color: 0x34373c, metalness: 0.3, roughness: 0.6, envMapIntensity: 0.3 });
// the underside of a CD (after Chris's photo): silver with rainbow streaks fanning out from the middle in
// opposite pairs, a clear plastic hub with a grey mirror band, a pale rim. Iridescence on top makes it shimmer.
function cdTexture() {
  const S = 512, c = document.createElement('canvas'); c.width = c.height = S;
  const g = c.getContext('2d'), m = S / 2;
  const fans = [[0.6, 1], [3.75, 1], [2.15, 0.55], [5.3, 0.55]];   // where the rainbows sit (radians) and how strong
  for (let i = 0; i < 720; i++) {
    const a0 = i / 720 * Math.PI * 2, a1 = (i + 1.6) / 720 * Math.PI * 2;
    // silver that goes light and dark around the disc, like brushed metal under a lamp
    const L = 168 + 40 * Math.cos(2 * a0 - 0.9) + 14 * Math.cos(6 * a0);
    let r = L, gg = L + 2, b = L + 6;
    for (const [at, k] of fans) {
      let d = Math.atan2(Math.sin(a0 - at), Math.cos(a0 - at));   // -π..π from the fan's middle
      const w = Math.exp(-(d * d) / (2 * 0.2 * 0.2)) * k;
      if (w < 0.01) continue;
      const hue = (d / 0.55 + 0.5) * 300;   // red → yellow → green → blue → violet across the fan
      const [hr, hg, hb] = hsl(hue, 0.95, 0.62);
      r = r * (1 - w) + hr * w; gg = gg * (1 - w) + hg * w; b = b * (1 - w) + hb * w;
    }
    g.fillStyle = `rgb(${r | 0},${gg | 0},${b | 0})`;
    g.beginPath(); g.moveTo(m, m); g.arc(m, m, m, a0, a1); g.closePath(); g.fill();
  }
  const ring = (r0, r1, col) => { g.fillStyle = col; g.beginPath(); g.arc(m, m, r1 * m, 0, Math.PI * 2); g.arc(m, m, r0 * m, 0, Math.PI * 2, true); g.fill(); };
  ring(0.985, 1, 'rgb(205,208,214)');          // the rim
  ring(0.34, 0.37, 'rgb(120,122,128)');         // edge of the data area
  ring(0.29, 0.34, 'rgb(95,97,102)');           // the grey mirror band
  ring(0.125, 0.29, 'rgb(225,227,232)');        // clear plastic hub
  ring(0.0, 0.125, 'rgb(20,20,22)');            // the hole
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4;
  return t;
  function hsl(h, sat, l) {
    const f = (n) => { const k = (n + h / 30) % 12, a = sat * Math.min(l, 1 - l); return 255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1))); };
    return [f(0), f(8), f(4)];
  }
}
const CD_MAP = cdTexture();
const discData = new THREE.MeshPhysicalMaterial({ color: 0xffffff, map: CD_MAP, metalness: 1, roughness: 0.22, iridescence: 0.5, iridescenceIOR: 1.8, iridescenceThicknessRange: [250, 900], envMapIntensity: 1.3 });
// ---------- turntable: in front of the track ----------
const TT = new THREE.Vector3(mid.x, B.y0, B.zf - 0.085);
const ON_TT = new THREE.Vector3(TT.x, TT.y + 0.0335, TT.z);
// the mechanism's pivot sits between the track and the turntable
const LT = RD + 0.02;                                   // pivot → disc centre when the disc is on the turntable
const PIV = new THREE.Vector3(TT.x, ON_TT.y + 0.004, TT.z - LT);
const SLOT_Z = PIV.z - RD - 0.006;                      // the pick-up point clears the pivot

function buildTray(albums) {
  if (V2) return buildWheel(albums);
  if (discs) { tray.remove(discs); discs.geometry.dispose(); discs.material[1].dispose(); }
  tray.clear(); lifted.clear();
  N = albums.length;
  if (!N) return;
  cx = TT.x; cz = SLOT_Z - ARC_R;
  // straight lines long enough for every disc (the back of the loop is out of sight)
  legLen = Math.max(cz - B.zb + 0.12, (N * GAP - 2 * Math.PI * ARC_R) / 2 + 0.02);
  PATH = 2 * Math.PI * ARC_R + 2 * legLen;
  trackPos = 0;
  tray.position.set(0, B.y0, 0);
  // the track: a channel under the discs and a guide rail near their tops, out to the back wall
  const pts = [], inner = [], outer = [];
  for (let k = 0; k <= 60; k++) {
    const u = -Math.PI * ARC_R / 2 - (cz - B.zb) + (k / 60) * (Math.PI * ARC_R + 2 * (cz - B.zb));
    const p = trackPoint(((u % PATH) + PATH) % PATH, new THREE.Vector3(), new THREE.Vector3());
    pts.push(p);
  }
  for (const [off, h, r] of [[-0.012, 0.008, 0.004], [0.012, 0.008, 0.004], [0, RD * 1.6 + 0.014, 0.003]]) {
    const curve = new THREE.CatmullRomCurve3(pts.map((p) => {
      const c = p.clone(); const radial = new THREE.Vector3(c.x - cx, 0, c.z < cz ? 0 : c.z - cz).normalize();
      return c.addScaledVector(radial, off).setY(h);
    }));
    const rail = new THREE.Mesh(new THREE.TubeGeometry(curve, 120, r, 6, false), steel);
    rail.castShadow = true; tray.add(rail);
  }
  const bed = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts.map((p) => p.clone().setY(0.003))), 120, 0.02, 4, false), darkSteel);
  bed.scale.y = 0.15; bed.receiveShadow = true; tray.add(bed);
  // the holes in the back wall where the track goes out
  for (const sx of [-1, 1]) {
    const hole = new THREE.Mesh(new THREE.PlaneGeometry(RD * 2 + 0.03, RD * 2 + 0.035), new THREE.MeshBasicMaterial({ color: 0x050506 }));
    hole.position.set(cx + sx * ARC_R, (RD * 2 + 0.035) / 2, B.zb + 0.002); tray.add(hole);
    const frame = new THREE.Mesh(new THREE.TorusGeometry(RD + 0.02, 0.004, 6, 4, Math.PI * 2), steel);
    frame.rotation.z = Math.PI / 4; frame.scale.set(1, 1.05, 1); frame.position.set(cx + sx * ARC_R, RD + 0.018, B.zb + 0.004); tray.add(frame);
  }
  // discs
  const cell = makeAtlas(N);
  // only the discs in sight are drawn (a big library has most of its loop behind the wall)
  const geo = new THREE.CylinderGeometry(RD, RD, THICK, 28, 1);
  slots = Math.min(N, Math.ceil((Math.PI * ARC_R + 2 * (cz - B.zb + RD)) / GAP) + 12);
  const cells = new Float32Array(slots * 2);
  geo.setAttribute('cell', new THREE.InstancedBufferAttribute(cells, 2).setUsage(THREE.DynamicDrawUsage));
  const cap = discMaterial(atlasTex);
  discs = new THREE.InstancedMesh(geo, [discEdge, cap, discData], slots);
  discs.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  discs.castShadow = true; discs.frustumCulled = false;
  discY = 0.014 + RD;
  layoutTrack();
  tray.add(discs);
  loadArt(albums, cell);
}
// album pictures: the brain makes one sheet of them all; until it's ready, fetch them a few at a time
function loadArt(albums, cell) {
  let next = 0, sheetDone = false;
  const sheet = async () => {
    if (sheetDone || atlasCtx !== myCtx) return;
    try {
      const r = await fetch('/api/screen/atlas', { headers: { 'X-Screen-Token': core.token } });
      if (r.status === 200) {
        const img = await createImageBitmap(await r.blob());
        if (atlasCtx !== myCtx) return;
        atlasCtx.drawImage(img, 0, 0, atlas.width, atlas.height);
        sheetDone = true; next = N; atlasDirty = true; atlasAt = 0;
        return;
      }
    } catch (e) { /* fall back to one at a time */ }
    setTimeout(sheet, 15000);
  };
  const myCtx = atlasCtx;
  sheet();
  const pump = () => {
    if (sheetDone) return;
    for (let k = 0; k < 4 && next < N; k++, next++) {
      const i = next, a = albums[i];
      if (a.has_art === false) continue;
      const img = new Image();
      img.onload = () => { atlasCtx.drawImage(img, (i % grid) * cell, Math.floor(i / grid) * cell, cell, cell); atlasDirty = true; };
      img.src = core.art(a.id, 64);
    }
    if (next < N) setTimeout(pump, 120);
  };
  setTimeout(pump, 1500);   // give the sheet a moment first
}
let atlasDirty = false, atlasAt = 0;   // the big picture sheet is sent to the graphics chip at most every 2 s
const _m = new THREE.Matrix4(), _q = new THREE.Quaternion(), _p = new THREE.Vector3(), _s = new THREE.Vector3(1, 1, 1);
const _t = new THREE.Vector3(), _tx = new THREE.Vector3(), UP = new THREE.Vector3(0, 1, 0), _mb = new THREE.Matrix4();
// a point on the loop, u from the pick-up point (front centre) going round toward +x; also its direction
function trackPoint(u, out, dir) {
  const qa = Math.PI * ARC_R / 2;            // a quarter circle
  if (u < qa) { const th = u / ARC_R; dir.set(Math.cos(th), 0, -Math.sin(th)); return out.set(cx + ARC_R * Math.sin(th), 0, cz + ARC_R * Math.cos(th)); }
  u -= qa;
  if (u < legLen) { dir.set(0, 0, -1); return out.set(cx + ARC_R, 0, cz - u); }
  u -= legLen;
  if (u < 2 * qa) { const th = Math.PI / 2 + u / ARC_R; dir.set(Math.cos(th), 0, -Math.sin(th)); return out.set(cx + ARC_R * Math.sin(th), 0, cz - legLen + ARC_R * Math.cos(th)); }
  u -= 2 * qa;
  if (u < legLen) { dir.set(0, 0, 1); return out.set(cx - ARC_R, 0, cz - legLen + u); }
  u -= legLen;
  const th = -Math.PI / 2 + u / ARC_R; dir.set(Math.cos(th), 0, -Math.sin(th)); return out.set(cx + ARC_R * Math.sin(th), 0, cz + ARC_R * Math.cos(th));
}
const uOf = (i) => ((((i * GAP - trackPos) % PATH) + PATH) % PATH);
function setSlot(i, visible) {
  if (visible) lifted.delete(i); else lifted.add(i);
  layoutTrack();
}
function layoutTrack() {
  if (V2) return layoutWheel();
  if (!discs) return;
  const cells = discs.geometry.attributes.cell, seen = Math.PI * ARC_R / 2 + (cz - B.zb) + RD;
  let k = 0;
  for (let i = 0; i < N && k < slots; i++) {
    const u = uOf(i);
    if ((u > seen && u < PATH - seen) || lifted.has(i)) continue;   // behind the back wall, or out of the track
    trackPoint(u, _p, _t);
    // the disc's axis runs along the track, so discs stand on edge like records in a rack
    _tx.crossVectors(_t, UP);
    _q.setFromRotationMatrix(_mb.makeBasis(_tx, _t, UP));
    _p.y = discY;
    discs.setMatrixAt(k, _m.compose(_p, _q, _s));
    cells.setXY(k, i % grid, Math.floor(i / grid));
    k++;
  }
  discs.count = k;
  discs.instanceMatrix.needsUpdate = true; cells.needsUpdate = true;
}
function loadPoint(i, out) {   // where disc i is picked up (the track, or the wheel, brings it there)
  if (V2) return out.copy(TOP);
  return out.set(cx, B.y0 + discY, cz + ARC_R);
}

const tt = new THREE.Group(); tt.position.copy(TT); inside.add(tt);
const plinth = new THREE.Mesh(new THREE.BoxGeometry(RD * 2 + 0.036, 0.022, RD * 2 + 0.036), new THREE.MeshStandardMaterial({ color: 0x1c1410, roughness: 0.5, metalness: 0.2 }));
plinth.position.y = 0.011; plinth.castShadow = plinth.receiveShadow = true; tt.add(plinth);
const platter = new THREE.Mesh(new THREE.CylinderGeometry(RD + 0.004, RD + 0.004, 0.008, 48), steel);
platter.position.y = 0.026; platter.castShadow = true; tt.add(platter);
const mat = new THREE.Mesh(new THREE.CylinderGeometry(RD + 0.001, RD + 0.001, 0.002, 48), new THREE.MeshStandardMaterial({ color: 0x111111, roughness: 0.9 }));
mat.position.y = 0.031; platter.add(mat); mat.position.y = 0.005;
const spindle = new THREE.Mesh(new THREE.CylinderGeometry(0.003, 0.003, 0.02, 12), steel);
spindle.position.y = 0.035; tt.add(spindle);
// the laser reader: a small sled beside the platter
const reader = new THREE.Mesh(new THREE.BoxGeometry(0.018, 0.01, 0.06), darkSteel);
reader.position.set(RD + 0.027, 0.03, 0); tt.add(reader);
const readerLight = new THREE.Mesh(new THREE.SphereGeometry(0.003, 8, 8), new THREE.MeshBasicMaterial({ color: 0xff3b30 }));
readerLight.position.set(RD + 0.027, 0.037, 0.02); tt.add(readerLight);

// ---------- the CD in the grabber / the one on the turntable ----------
const heldGeo = new THREE.CylinderGeometry(RD, RD, THICK, 64, 1);
const heldMat = [steel.clone(), new THREE.MeshStandardMaterial({ color: 0xffffff, metalness: 0.25, roughness: 0.35 }), null];
heldMat[2] = new THREE.MeshPhysicalMaterial({ color: 0xffffff, map: CD_MAP, metalness: 1, roughness: 0.2, iridescence: 0.5, iridescenceIOR: 1.8, iridescenceThicknessRange: [250, 900], envMapIntensity: 1.3 });
const held = new THREE.Mesh(heldGeo, heldMat);
held.castShadow = true; held.visible = false; inside.add(held);
const hubCap = new THREE.Mesh(new THREE.CylinderGeometry(0.009, 0.009, THICK * 1.4, 24), new THREE.MeshStandardMaterial({ color: 0xd0d6dc, metalness: 0.9, roughness: 0.2 }));
held.add(hubCap);
const texLoader = new THREE.TextureLoader();
function setHeldArt(albumId) {
  const m = heldMat[1];
  if (m.map) { m.map.dispose(); m.map = null; }
  m.color.set(0xdde2e8); m.needsUpdate = true;
  if (!albumId) return;
  texLoader.load(core.art(albumId, 256), (t) => { t.colorSpace = THREE.SRGBColorSpace; m.map = t; m.color.set(0xffffff); m.needsUpdate = true; });
}

// ---------- the transfer arm ----------
// Like the real changers: a C-shaped grabber closes on the disc's edge from both sides, lifts it
// out of its slot, swings it forward over the pivot, and rolls it flat onto the turntable.
// Two axes at the pivot: swing (round a left-right axle) and roll (round the arm itself);
// the arm slides in and out as it swings.
const CR = RD + 0.0045;              // the C's radius: just outside the disc's edge
const armMat = new THREE.MeshStandardMaterial({ color: 0xf2a541, metalness: 0.4, roughness: 0.35 });
const jointMat = new THREE.MeshStandardMaterial({ color: 0x2b2b2e, metalness: 0.7, roughness: 0.35 });
const padMat = new THREE.MeshStandardMaterial({ color: 0x1a1a1a, roughness: 0.9 });
const cast = (m) => { m.castShadow = true; return m; };
const mech = new THREE.Group(); inside.add(mech);
const pedH = PIV.y - B.y0;
const pedestal = cast(new THREE.Mesh(new THREE.BoxGeometry(0.05, pedH - 0.008, 0.026), jointMat));
pedestal.position.set(PIV.x, B.y0 + (pedH - 0.008) / 2, PIV.z); mech.add(pedestal);
for (const sx of [-1, 1]) {   // the yoke that carries the swing axle
  const cheek = cast(new THREE.Mesh(new THREE.BoxGeometry(0.006, 0.03, 0.026), armMat));
  cheek.position.set(PIV.x + sx * 0.022, PIV.y - 0.004, PIV.z); mech.add(cheek);
}
const swingAxle = cast(new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.008, 0.05, 20), jointMat));
swingAxle.rotation.z = Math.PI / 2; swingAxle.position.copy(PIV); mech.add(swingAxle);
const unitY = new THREE.Vector3(0, 1, 0);
const sleeve = cast(new THREE.Mesh(new THREE.CylinderGeometry(0.0085, 0.0085, 1, 16), armMat)); mech.add(sleeve);
const rod = cast(new THREE.Mesh(new THREE.CylinderGeometry(0.005, 0.005, 1, 12), steel)); mech.add(rod);
const roll = cast(new THREE.Mesh(new THREE.CylinderGeometry(0.0095, 0.0095, 0.012, 20), jointMat)); mech.add(roll);
roll.add(new THREE.Mesh(new THREE.BoxGeometry(0.003, 0.013, 0.0195), armMat));   // shows the roll turning
// the C, in its own frame: x sideways, y back toward the pivot, z the disc's axis
const claw = new THREE.Group(); mech.add(claw);
const bridge = cast(new THREE.Mesh(new THREE.BoxGeometry(0.022, 0.006, 0.008), jointMat));
bridge.position.y = CR + 0.002; claw.add(bridge);
const ARC = 2.05;                    // each jaw wraps ~117° of the edge, so the two reach past the middle
const jaws = [];
for (const s of [1, -1]) {
  const pivot = new THREE.Group(); pivot.position.y = CR; claw.add(pivot);
  const arc = cast(new THREE.Mesh(new THREE.TorusGeometry(CR, 0.0028, 8, 36, ARC), armMat));
  arc.position.y = -CR; arc.rotation.z = s > 0 ? Math.PI / 2 : Math.PI / 2 - ARC; pivot.add(arc);
  const tipA = Math.PI / 2 + s * ARC;
  const pad = new THREE.Mesh(new THREE.BoxGeometry(0.006, 0.006, 0.009), padMat);
  pad.position.set(CR * Math.cos(tipA) * 0.97, CR * Math.sin(tipA) * 0.97 - CR, 0); pad.rotation.z = tipA; pivot.add(pad);
  jaws.push({ pivot, s });
}
function place(mesh, a, b) {
  const d = new THREE.Vector3().subVectors(b, a);
  mesh.position.copy(a).addScaledVector(d, 0.5);
  mesh.scale.set(1, Math.max(1e-4, d.length()), 1);
  mesh.quaternion.setFromUnitVectors(unitY, d.normalize());
}
// the arm's state: swing angle from straight up (+ = toward the front), reach, roll (0 on edge … 1 flat), grip
const arm = { a: 1.0, L: LT, r: 1 };
let gripOpen = 1;
const grip = new THREE.Vector3();                     // centre of the disc the C holds (or would hold)
const _b = new THREE.Vector3(), _d = new THREE.Vector3(), _n = new THREE.Vector3(), _x = new THREE.Vector3(), _bm = new THREE.Matrix4();
const XAX = new THREE.Vector3(1, 0, 0);
const discQ = new THREE.Quaternion();
function poseArm() {
  _b.set(0, Math.cos(arm.a), Math.sin(arm.a));          // along the arm, pivot → disc
  grip.copy(PIV).addScaledVector(_b, arm.L);
  _n.copy(XAX).applyAxisAngle(_b, arm.r * Math.PI / 2); // the disc's axis: sideways on edge, up when flat
  _d.copy(_b).negate();
  _x.crossVectors(_d, _n);
  claw.position.copy(grip);
  claw.quaternion.setFromRotationMatrix(_bm.makeBasis(_x, _d, _n));
  for (const j of jaws) j.pivot.rotation.z = -j.s * gripOpen * 0.32;
  discQ.setFromRotationMatrix(_bm.makeBasis(_x, _n, _d.clone().negate()));
  const back = PIV.clone().addScaledVector(_b, Math.max(0.012, arm.L - CR - 0.008));
  const sl = PIV.clone().addScaledVector(_b, Math.min(0.03, arm.L - CR - 0.008));
  place(sleeve, PIV, sl.distanceTo(PIV) > 0.012 ? sl : PIV.clone().addScaledVector(_b, 0.012));
  place(rod, PIV, back);
  roll.position.copy(back); roll.quaternion.setFromUnitVectors(unitY, _b); roll.rotateY(arm.r * Math.PI / 2);
}
function slotPose(i) {
  const v = loadPoint(i, new THREE.Vector3()).sub(PIV);
  return { a: Math.atan2(v.z, v.y), L: v.length(), r: 0 };
}
const TT_POSE = { a: Math.PI / 2, L: LT, r: 1 };
const REST_POSE = { a: 0.95, L: LT, r: 1 };           // up and forward, clear of the carousel and the disc
const waitPose = (i) => ({ a: 0.95, L: slotPose(i).L, r: 0 });  // over the slot while the carousel turns
const pulledPose = (i) => { const p = slotPose(i); return { ...p, L: p.L + RD * 1.1 }; };   // v2: the disc lifted clear of the wheel

// ---------- animation helpers ----------
const tweens = new Set();
const ease = (t) => t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
const TIME_SCALE = parseFloat(new URLSearchParams(location.search).get('timescale') || '1') || 1;  // for testing
function tween(ms, step) {
  ms /= TIME_SCALE;
  return new Promise((res) => tweens.add({ t0: performance.now(), ms, step, res }));
}
function runTweens(now) {
  for (const tw of tweens) {
    const k = Math.min(1, (now - tw.t0) / tw.ms);
    tw.step(ease(k), k);
    if (k >= 1) { tweens.delete(tw); tw.res(); }
  }
}
const smooth = (e0, e1, x) => { const t = THREE.MathUtils.clamp((x - e0) / (e1 - e0), 0, 1); return t * t * (3 - 2 * t); };
function moveArm(to, ms) {
  const from = { ...arm };
  // roll flat only once the disc is out of the carousel; roll back on edge before it goes in
  const rk = to.r > from.r ? (k) => smooth(0.3, 0.85, k) : (k) => smooth(0.1, 0.6, k);
  return tween(ms, (k) => {
    arm.a = from.a + (to.a - from.a) * k; arm.L = from.L + (to.L - from.L) * k; arm.r = from.r + (to.r - from.r) * rk(k);
  });
}
const setGrip = (v) => { const f = gripOpen; return tween(220, (k) => { gripOpen = f + (v - f) * k; }); };
let carrying = false, spinning = false, spinAngle = 0;
function heldFollow() { held.quaternion.copy(discQ); held.position.copy(grip); }

let onTable = null;   // album index whose CD is on the turntable
let busy = Promise.resolve();
const albumIndex = (id) => core.albums.findIndex((a) => a.id === id);

function turnTrayTo(i) {
  if (V2) return turnWheelTo(i);
  // move the track the short way round until disc i is at the pick-up point
  let delta = (((i * GAP - trackPos) % PATH) + PATH * 1.5) % PATH - PATH / 2;
  const from = trackPos, ms = 500 + Math.min(2600, Math.abs(delta) * 2600);
  return tween(ms, (k) => { trackPos = from + delta * k; layoutTrack(); });
}

async function putBack() {
  const i = onTable;
  if (i == null) return;
  spinning = false;
  held.rotation.set(0, 0, 0);
  await moveArm(TT_POSE, 600);
  await setGrip(0); carrying = true;
  if (V2) {   // over the wheel, then straight down into its slot
    await Promise.all([turnTrayTo(i), moveArm(pulledPose(i), 1300)]);
    await moveArm(slotPose(i), 500);
  } else await Promise.all([turnTrayTo(i), moveArm(slotPose(i), 1500)]);
  await setGrip(1); carrying = false; held.visible = false; setSlot(i, true); onTable = null;
}
async function fetchDisc(i, albumId) {
  if (arm.r > 0.01 || Math.abs(arm.a - waitPose(i).a) > 0.01) await moveArm(waitPose(i), 600);
  await turnTrayTo(i);
  await moveArm(slotPose(i), 450);
  await setGrip(0);
  setSlot(i, false); setHeldArt(albumId); carrying = true; held.visible = true; heldFollow();
  if (V2) await moveArm(pulledPose(i), 600);   // pull it straight up out of the wheel first
  await moveArm(TT_POSE, 1600);
  await setGrip(1); carrying = false; onTable = i; spinning = true;
  held.position.copy(ON_TT); held.quaternion.identity();
  await moveArm(REST_POSE, 500);
}
function swapTo(albumId) {
  let i = albumIndex(albumId);
  if (i < 0 && String(albumId).startsWith('radio-') && N) {   // a radio song: any disc, wearing that song's cover
    let h = 0; for (const ch of String(albumId)) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
    i = h % N; if (i === onTable) i = (i + 1) % N;
  }
  const job = busy.then(async () => {
    if (i < 0 || !discs) return;
    if (onTable === i) { spinning = true; return; }
    focus(true);
    if (onTable != null) { await putBack(); await moveArm({ ...waitPose(i), L: arm.L }, 500); }
    await fetchDisc(i, albumId);
    focus(false);
  });
  busy = job.catch((e) => console.error('swap', e));
  return job;
}

// ---------- version 2: the vertical wheel ----------
// Like a real changer: the discs stand on edge round a wheel that turns on a front-to-back axle.
// The wheel sinks halfway through the floor, so only its top half shows. The grabber lifts the
// disc at the top straight up out of the wheel, turns it to face you, and sets it on an upright
// turntable in front. The wheel can hold any number of albums: the part under the floor isn't drawn,
// so its loop is as long as the library needs.
// The owner can make the wheel smaller than the discs need (look.rig.w) and sink it deeper (look.rig.sink),
// so bigger CDs still fit in the cabinet: WR, DTH, WC.y and TOP change at run time (shapeWheel).
const WR0 = 0.17, WC0Y = B.y0 - 0.015, WC0Z = PIV.z - 0.012;
let WR = WR0;                                      // wheel radius to the disc centres
const WC = new THREE.Vector3(mid.x, WC0Y, WC0Z);   // the axle, just under the floor, behind the arm's pivot
let DTH = 0.0065 / WR;                             // angle between neighbouring discs (a little air between them)
const TT2 = new THREE.Vector3(mid.x, B.y0 + RD + 0.03, B.zf - 0.06);           // upright turntable, in front
const TOP = new THREE.Vector3(WC.x, WC.y + WR, WC.z);                         // pick-up point
const LIFT = 0.082;                                // how high the disc is lifted out of the wheel
let wheelPos = 0, wheelLoop = 1;
const wheel = new THREE.Group(); inside.add(wheel);
const wheelBody = new THREE.Group(), slotG = new THREE.Group(), archG = new THREE.Group(); wheel.add(wheelBody, slotG, archG);
const SLOT_W0 = 2 * (WR0 + RD) + 0.02;
const tt2 = new THREE.Group(); inside.add(tt2);
const v2arm = new THREE.Group(); inside.add(v2arm);
const Q_WHEEL = new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(new THREE.Vector3(0, 1, 0), new THREE.Vector3(-1, 0, 0), new THREE.Vector3(0, 0, 1)));
const Q_FRONT = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1));   // the disc faces you
const v2 = { pos: new THREE.Vector3(), q: new THREE.Quaternion(), grip: 1 };
// nothing of the wheel shows under the floor, even with the cabinet hidden
const floorClip = [new THREE.Plane(new THREE.Vector3(0, 1, 0), -B.y0 + 0.0005)];
if (V2) for (const m of [discEdge, discData, steel, darkSteel]) m.clippingPlanes = floorClip;
if (V2) {
  tray.visible = false; tt2.visible = false; v2arm.visible = false;   // the same flat turntable and arm as version 1
  // the slot in the floor the wheel turns through
  const slotW = 2 * (WR + RD) + 0.02, slot = new THREE.Mesh(new THREE.PlaneGeometry(slotW, 2 * RD + 0.03), new THREE.MeshBasicMaterial({ color: 0x050506 }));
  slot.rotation.x = -Math.PI / 2; slot.position.set(WC.x, B.y0 + 0.0008, WC.z); slotG.add(slot);
  for (const [w, d, x, z] of [[slotW, 0.006, 0, RD + 0.018], [slotW, 0.006, 0, -RD - 0.018], [0.006, 2 * RD + 0.036, slotW / 2, 0], [0.006, 2 * RD + 0.036, -slotW / 2, 0]]) {
    const edge = new THREE.Mesh(new THREE.BoxGeometry(w, 0.004, d), steel);   // a chrome rim round the slot
    edge.position.set(WC.x + x, B.y0 + 0.002, WC.z + z); slotG.add(edge);
  }
  // the wheel's chrome rims either side of the discs, and the hub
  for (const dz of [-RD - 0.006, RD + 0.006]) {
    const rim = new THREE.Mesh(new THREE.TorusGeometry(WR - RD * 0.55, 0.004, 8, 96, Math.PI + 0.3), steel);
    rim.rotation.z = -0.15; rim.position.set(WC.x, WC.y, WC.z + dz); rim.castShadow = true; wheelBody.add(rim);
  }
  const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 2 * RD + 0.02, 32), darkSteel);
  hub.rotation.x = Math.PI / 2; hub.position.copy(WC); wheelBody.add(hub);
  // upright turntable: a black plinth behind, a steel platter, the spindle pointing at you
  const back = new THREE.Mesh(new THREE.CylinderGeometry(RD + 0.016, RD + 0.016, 0.02, 48), new THREE.MeshStandardMaterial({ color: 0x1c1410, roughness: 0.5, metalness: 0.2 }));
  back.rotation.x = Math.PI / 2; back.position.z = -0.016; back.castShadow = true; tt2.add(back);
  const leg = new THREE.Mesh(new THREE.BoxGeometry(0.05, TT2.y - B.y0, 0.03), jointMat);
  leg.position.set(0, -(TT2.y - B.y0) / 2, -0.016); tt2.add(leg);
  const pl = new THREE.Mesh(new THREE.CylinderGeometry(RD + 0.004, RD + 0.004, 0.006, 48), new THREE.MeshStandardMaterial({ color: 0x151515, roughness: 0.85 }));   // a black rubber mat
  pl.rotation.x = Math.PI / 2; pl.position.z = -0.004; tt2.add(pl); tt2.userData.platter = pl;
  const sp = new THREE.Mesh(new THREE.CylinderGeometry(0.003, 0.003, 0.016, 12), steel);
  sp.rotation.x = Math.PI / 2; sp.position.z = 0.004; tt2.add(sp);
  tt2.position.copy(TT2);
  // the grabber: a telescoping arm from a pivot under the turntable, and a C that closes on the disc's edge
  const pivot = new THREE.Mesh(new THREE.SphereGeometry(0.012, 16, 12), jointMat); v2arm.add(pivot);
  const rodM = new THREE.Mesh(new THREE.CylinderGeometry(0.006, 0.006, 1, 12), armMat); rodM.castShadow = true; v2arm.add(rodM);
  const cl = new THREE.Group(); v2arm.add(cl);
  const cArc = new THREE.Mesh(new THREE.TorusGeometry(RD + 0.004, 0.0035, 8, 32, 2.4), armMat); cArc.castShadow = true;
  cArc.rotation.z = -Math.PI / 2 - 1.2; cl.add(cArc);
  v2arm.userData = { pivot, rodM, cl, cArc, at: new THREE.Vector3(WC.x, B.y0 + 0.02, TT2.z - 0.035) };
  pivot.position.copy(v2arm.userData.at);
  v2.pos.copy(TOP).y += LIFT + 0.03; v2.q.copy(Q_FRONT);
}
// the whole changer (track or wheel, turntable, arm, the disc in hand) as one piece the owner can size
// and move inside the cabinet (look.rig: s = size, x/y/z = move), scaled about the middle of the floor
const rig = new THREE.Group(); inside.add(rig);
for (const o of [tray, tt, mech, held, wheel, tt2, v2arm]) rig.add(o);
const RIG_AT = new THREE.Vector3(mid.x, B.y0, (B.zf + B.zb) / 2);
function placeRig() {
  const r = look.rig || {};
  let sc = r.s || 1, ox = r.x || 0, oy = r.y || 0, oz = r.z || 0;
  if (V2) {   // CD size: the wheel, turntable and arm grow with the discs, but everything stays inside the box
    shapeWheel();
    const hx = Math.sqrt(Math.max(0, (WR + RD) ** 2 - (B.y0 - WC.y) ** 2)) + 0.01;   // the wheel's width at the floor
    const M = 0.006, ext = { x0: WC.x - hx, x1: WC.x + hx, y1: TOP.y + RD * 2.1 + 0.004, z0: WC.z - RD - 0.01, z1: TT.z + RD + 0.02 };
    const at = new THREE.Vector3((ext.x0 + ext.x1) / 2, B.y0, (ext.z0 + ext.z1) / 2);
    const fit = Math.min((B.x1 - B.x0 - 2 * M) / (ext.x1 - ext.x0), (B.y1 - B.y0 - M) / (ext.y1 - B.y0), (B.zf - B.zb - 2 * M) / (ext.z1 - ext.z0));
    sc = Math.min(sc, fit);
    const hw = (ext.x1 - ext.x0) / 2 * sc, hd = (ext.z1 - ext.z0) / 2 * sc, h = (ext.y1 - B.y0) * sc;
    ox = THREE.MathUtils.clamp(at.x + ox, B.x0 + M + hw, B.x1 - M - hw) - at.x;
    oz = THREE.MathUtils.clamp(at.z + oz, B.zb + M + hd, B.zf - M - hd) - at.z;
    oy = THREE.MathUtils.clamp(oy, 0, B.y1 - M - h - B.y0);   // never below the floor (the wheel's own half already is)
    rig.scale.setScalar(sc);
    rig.position.copy(at).multiplyScalar(1 - sc).add(_tmp.set(ox, oy, oz));
    buildArch();
    return;
  }
  rig.scale.setScalar(sc);
  rig.position.copy(RIG_AT).multiplyScalar(1 - sc).add(_tmp.set(ox, oy, oz));
}
function shapeWheel() {   // wheel size and how deep it sits under the floor (look.rig.w / sink)
  const r = look.rig || {}, w = THREE.MathUtils.clamp(r.w ?? 1, 0.6, 1.2); let sink = THREE.MathUtils.clamp(r.sink ?? 0, 0, 0.12);
  const oldD = DTH;
  WR = WR0 * w;
  const back = THREE.MathUtils.clamp(r.back ?? 0, 0, 0.15);   // pushed back from the turntable and arm
  WC.z = WC0Z - back; wheelBody.position.z = -back; slotG.position.z = -back;
  sink = Math.min(sink, WR - 0.015 - RD * 0.6);   // the top disc must still stand well above the floor
  DTH = 0.0065 / WR; WC.y = WC0Y - sink; TOP.set(WC.x, WC.y + WR, WC.z);
  wheelPos *= DTH / oldD; wheelLoop = Math.max(N * DTH, 2 * Math.PI);
  wheelBody.scale.set(w, w, 1); wheelBody.position.set(WC.x * (1 - w), WC0Y * (1 - w) - sink, 0);
  const k = (2 * Math.sqrt(Math.max(0, (WR + RD) ** 2 - (B.y0 - WC.y) ** 2)) + 0.02) / SLOT_W0;
  slotG.scale.x = k; slotG.position.x = WC.x * (1 - k);
  layoutWheel();
}
// ---------- a big round bubble tube arching over the CD wheel (look.tube.arch, athick) ----------
let archKey = '', archTick = null, archHue = 0;
function buildArch() {
  const T = look.tube || {}, a = +T.arch || 0, sc = rig.scale.x;
  const key = [V2, a, T.athick, T.bubbles, T.bsize, T.bspeed, WR, WC.y, WC.z, sc, rig.position.x, rig.position.y].join();
  if (key === archKey) return;
  archKey = key; archTick = null;
  archG.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
  archG.clear();
  if (!V2 || !a) return;   // with any light show
  const th = 0.012 * (T.athick || 1), M = 0.006;
  // keep it in the cabinet: the box as the rig sees it (the rig is scaled and moved)
  const y1 = (B.y1 - M - rig.position.y) / sc, x0 = (B.x0 + M - rig.position.x) / sc, x1 = (B.x1 - M - rig.position.x) / sc;
  const R = Math.max(WR + RD + th + 0.004, Math.min(WR + RD + th + 0.004 + a / 100 * 0.15, y1 - WC.y - th, WC.x - x0 - th, x1 - WC.x - th));
  const z = WC.z - RD - 0.008 - th;   // just behind the discs
  const floorY = (B.y0 - 0.004 - rig.position.y) / sc, s0 = Math.asin(THREE.MathUtils.clamp((floorY - WC.y) / R, -1, 1));
  const pts = [];
  for (let k = 0; k <= 64; k++) { const t = s0 + (Math.PI - 2 * s0) * k / 64; pts.push(new THREE.Vector3(WC.x + Math.cos(Math.PI - t) * R, WC.y + Math.sin(t) * R, z)); }
  const curve = new THREE.CatmullRomCurve3(pts), segs = 200, radial = 10;
  const geo = new THREE.TubeGeometry(curve, segs, th, radial, false);
  const paint = tubeColors(geo, segs, radial, (u, h, c) => c.setHSL((u * 0.9 + h + 0.5) % 1, 0.95, 0.56));
  archG.add(new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.92 })));
  const bubbleMat = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.85 }), bubbles = [];
  const nB = Math.round((T.bubbles ?? 34) * 0.6), bs = (T.bsize || 1) * (T.athick || 1), bv = T.bspeed || 1;
  for (let k = 0; k < nB; k++) {
    const b = new THREE.Mesh(new THREE.SphereGeometry((0.003 + Math.random() * 0.003) * bs, 8, 6), bubbleMat);
    b.userData = { u: Math.random() * 0.5, sp: (0.03 + Math.random() * 0.03) * bv, side: k % 2, ph: Math.random() * 6, bubble: true };
    archG.add(b); bubbles.push(b);
  }
  let n = 0;
  archTick = (t, dt, hue) => {
    if (n++ % 2 === 0) paint(hue);
    for (const b of bubbles) {   // rising from both ends to the top
      const d = b.userData; bubbleStep(d, t, dt);
      const p = curve.getPointAt(d.side ? 1 - d.u : d.u);
      b.position.set(p.x + Math.sin(wiggleT(t) * 7 + d.ph) * 0.002 * (T.athick || 1), p.y, p.z);
    }
  };
  paint(0); applyOff();
}
function buildWheel(albums) {
  if (discs) { wheel.remove(discs); discs.geometry.dispose(); discs.material[1].dispose(); }
  lifted.clear();
  N = albums.length;
  if (!N) return;
  wheelLoop = Math.max(N * DTH, 2 * Math.PI);
  wheelPos = 0;
  const cell = makeAtlas(N);
  const geo = new THREE.CylinderGeometry(RD, RD, THICK, 28, 1);
  slots = Math.min(N, Math.ceil((Math.PI + 0.6) * WR0 * 1.2 / 0.0065) + 4);   // enough for the biggest wheel
  geo.setAttribute('cell', new THREE.InstancedBufferAttribute(new Float32Array(slots * 2), 2).setUsage(THREE.DynamicDrawUsage));
  const cap = discMaterial(atlasTex);
  discs = new THREE.InstancedMesh(geo, [discEdge, cap, discData], slots);
  discs.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  discs.castShadow = true; discs.frustumCulled = false;
  discs.material[1].clippingPlanes = floorClip;
  wheel.add(discs);
  layoutWheel(); applyOff();
  loadArt(albums, cell);
}
const thetaOf = (i) => { let d = (i * DTH - wheelPos) % wheelLoop; d = ((d % wheelLoop) + wheelLoop * 1.5) % wheelLoop - wheelLoop / 2; return Math.PI / 2 + d; };
const _rq = new THREE.Quaternion(), ZAX = new THREE.Vector3(0, 0, 1);
function layoutWheel() {
  if (!discs) return;
  const cells = discs.geometry.attributes.cell;
  let k = 0;
  for (let i = 0; i < N && k < slots; i++) {
    const th = thetaOf(i);
    if (th < -0.3 || th > Math.PI + 0.3 || (lifted.has(i) && !plateRec)) continue;   // (recording: every slot full)   // under the floor, or out of the wheel
    _p.set(WC.x + Math.cos(th) * WR, WC.y + Math.sin(th) * WR, WC.z);
    _q.copy(_rq.setFromAxisAngle(ZAX, th - Math.PI / 2)).multiply(Q_WHEEL);   // on edge, facing along the wheel
    discs.setMatrixAt(k, _m.compose(_p, _q, _s));
    let c = i;
    if (plateRec) { const j = Math.round((th - Math.PI / 2 + wheelPos) / DTH); c = ((j % plateRec.P) + plateRec.P) % plateRec.P; }   // recording: covers repeat, so the turning loop joins up
    cells.setXY(k, c % grid, Math.floor(c / grid));
    k++;
  }
  discs.count = k;
  discs.instanceMatrix.needsUpdate = true; cells.needsUpdate = true;
}
function turnWheelTo(i) {
  let d = (i * DTH - wheelPos) % wheelLoop; d = ((d % wheelLoop) + wheelLoop * 1.5) % wheelLoop - wheelLoop / 2;
  const from = wheelPos, ms = 500 + Math.min(2800, Math.abs(d) / DTH * 25);
  plateTurning = true;   // a TV playing the recorded carousel shows the turning clip meanwhile
  return tween(ms, (k) => { wheelPos = from + d * k; layoutWheel(); }).finally(() => { plateTurning = false; });
}
// the disc's path: in the wheel → lifted out → turned to face you and brought forward → on the turntable
function discAt(k, out, q) {   // k: 0 in the wheel … 1 on the turntable
  const up = TOP.clone().setY(TOP.y + LIFT), front = new THREE.Vector3(TT2.x, up.y, TT2.z + 0.004);
  if (k < 0.3) { const t = ease(k / 0.3); out.lerpVectors(TOP, up, t); q.copy(Q_WHEEL); return; }
  if (k < 0.7) { const t = ease((k - 0.3) / 0.4); out.lerpVectors(up, front, t); out.y += Math.sin(Math.PI * t) * 0.012; q.slerpQuaternions(Q_WHEEL, Q_FRONT, t); return; }
  const t = ease((k - 0.7) / 0.3); out.lerpVectors(front, new THREE.Vector3(TT2.x, TT2.y, TT2.z + 0.004), t); q.copy(Q_FRONT);
}
function moveDisc(k0, k1, ms) { return tween(ms, (k) => { discAt(k0 + (k1 - k0) * k, v2.pos, v2.q); }); }
const v2grip = (v) => { const f = v2.grip; return tween(200, (k) => { v2.grip = f + (v - f) * k; }); };
async function wheelFetch(i, albumId) {
  spinning = false;
  await Promise.all([turnWheelTo(i), tween(500, (k) => { v2.pos.lerp(TOP.clone().setY(TOP.y + 0.0001), k); v2.q.slerp(Q_WHEEL, k); })]);
  discAt(0, v2.pos, v2.q);
  await v2grip(0);
  lifted.add(i); layoutWheel(); setHeldArt(albumId); held.visible = true; carrying = true;
  await moveDisc(0, 1, 2200);
  carrying = false; onTable = i; spinning = true;
  await v2grip(1);
}
async function wheelPutBack() {
  const i = onTable;
  if (i == null) return;
  spinning = false; carrying = true;
  await v2grip(0);
  await moveDisc(1, 0, 1800);
  await v2grip(1);
  carrying = false; held.visible = false; lifted.delete(i); layoutWheel(); onTable = null;
}
const _sq = new THREE.Quaternion(), _e = new THREE.Vector3(), _tmp = new THREE.Vector3();
function wheelTick(dt) {
  if (spinning && held.visible) spinAngle += dt * 8;
  const pl = tt2.userData.platter;
  if (pl) pl.rotation.y = spinning ? spinAngle : pl.rotation.y;
  if (held.visible) {
    held.position.copy(v2.pos);
    held.quaternion.copy(v2.q);
    if (spinning) held.quaternion.multiply(_sq.setFromAxisAngle(UP, spinAngle));
  }
  // the arm reaches from its pivot to the disc's nearest edge; the C wraps that edge
  const u = v2arm.userData; if (!u.rodM) return;
  _e.copy(u.at).sub(v2.pos);
  const n = new THREE.Vector3(0, 1, 0).applyQuaternion(v2.q);   // disc axis
  _e.addScaledVector(n, -_e.dot(n)).normalize();                // toward the pivot, in the disc's plane
  const edge = _tmp.copy(v2.pos).addScaledVector(_e, RD + 0.004);
  place(u.rodM, u.at, edge);
  u.cl.position.copy(v2.pos);
  const xa = _e.clone().negate(), za = n, ya = new THREE.Vector3().crossVectors(za, xa);
  u.cl.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(xa, ya, za));
  u.cArc.rotation.z = Math.PI - 1.2 + (1 - v2.grip) * 0;   // the arc centred on the pivot side
  u.cArc.scale.setScalar(1 + v2.grip * 0.06);              // open a little wider when not holding
}

// ---------- camera: stays put; moves closer while the arm works only if the owner turns that on ----------
let camFocus = 0, camFocusTarget = 0, cardsOn = true;
function focus(on) { camFocusTarget = on && look.follow ? 1 : 0; }
let cabinet = null;
function applyLook(l) {
  if (!l) return;
  Object.assign(look, l);
  if (cabinet) cabinet.visible = showCabinet();   // the owner can hide the wooden cabinet (speed test, or the flat bezel)
  if (!look.follow) camFocusTarget = 0;
  setLights(l.lights);
  applyLighting();
  setSnow(!!l.snow && !offFx('snow'));
  applyOff();
  placeRig();
  setQualityPick(l.quality || 'auto');
  const want = l.changer !== 'v1';   // a different changer: start over with it
  if (want !== V2) { try { localStorage.setItem('jbLayout', want ? 'v2' : 'v1'); } catch (e) { /* private */ } location.reload(); return; }
  placePlates();
  applyBare();
}
// test: no 3D at all but the arm, the turntable and the one disc it carries (look.off.scene)
function applyBare() {
  const on = offFx('scene') || plateVid.ok, keep = new Set([inside, rig, tt, mech, held]);
  if (plateVid.ok) keep.add(book);   // over the recorded carousel the cards on the cabinet are still drawn live
  for (const o of [...scene.children, ...inside.children, ...rig.children]) {
    if (o.isLight || keep.has(o)) continue;
    if (on) { if (o.userData.bare === undefined) o.userData.bare = o.visible; o.visible = false; }
    else if (o.userData.bare !== undefined) { o.visible = o.userData.bare; delete o.userData.bare; }
  }
}
const t0 = performance.now();
let intro = 1;   // no fly-in at start
function placeCamera(now, dt) {
  camFocus += (camFocusTarget - camFocus) * Math.min(1, dt * 1.6);
  intro = Math.min(1, intro + dt / 3.5);
  const base = cardsOn ? cab.view : cab.nocards, k = ease(camFocus), D2R = Math.PI / 180;
  const a = { ...base, y: base.y + (look.lift || 0), elev: base.elev + look.tilt * D2R, yaw: (base.yaw || 0) + look.side * D2R, halfH: base.halfH / look.zoom };
  const b = { ...cab.close, elev: cab.close.elev + look.tilt * 0.5 * D2R, yaw: (cab.close.yaw || 0) + look.side * D2R, halfH: cab.close.halfH / look.zoom };
  const tx = a.x + (b.x - a.x) * k, ty = a.y + (b.y - a.y) * k, tz = a.z + (b.z - a.z) * k;
  const halfH = a.halfH + (b.halfH - a.halfH) * k;
  const dist = halfH / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * (1 + (1 - ease(intro)) * 1.6);
  const t = (now - t0) / 1000;
  const sway = 1 - k * 0.6;
  const e = a.elev + (b.elev - a.elev) * k, yw = (a.yaw || 0) + ((b.yaw || 0) - (a.yaw || 0)) * k;
  const sw = look.sway ? 1 : 0;   // the camera stays still unless the owner asks for a slow drift
  camera.position.set(tx + Math.sin(yw) * Math.cos(e) * dist + Math.sin(t * 0.11) * 0.07 * sway * sw,
    ty + Math.sin(e) * dist + Math.sin(t * 0.07) * 0.035 * sway * sw, tz + Math.cos(yw) * Math.cos(e) * dist);
  camera.lookAt(tx, ty, tz - 0.1 * (1 - k));
}

// ---------- the title strip: the cabinet's own flip cards under the window ----------
// Four windows on the sloped strip. A page of 10 songs is spread 2 + 3 + 3 + 2; the outer windows
// also carry the category and the page number. Turning a page flips each card over, one after another.
const ST = cab.strip;
const SLOPE = Math.atan2(ST.normal[1], ST.normal[2]);          // the strip leans back this much
const SLANT = (ST.y1 - ST.y0) / Math.cos(SLOPE);               // card height along the slope
const WIN_W = (ST.x1 - ST.x0 - ST.post * 3) / 4;
const CARD_W = 512, CARD_H = Math.round(512 * SLANT / WIN_W);
const GROUPS = [[0, 2], [2, 5], [5, 8], [8, 10]];               // which of the 10 cards each window shows
const book = new THREE.Group(); scene.add(book);
let selection = null, cardSel = -1;
function cardCanvas() { const c = document.createElement('canvas'); c.width = CARD_W; c.height = CARD_H; return c; }
function cardTex(c) { const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4; return t; }
const wins = GROUPS.map((range, w) => {
  const cy = (ST.y0 + ST.y1) / 2, n = ST.normal;
  const pivot = new THREE.Group();
  pivot.position.set(ST.x0 + WIN_W / 2 + w * (WIN_W + ST.post), cy, ST.z(cy));
  pivot.position.addScaledVector(new THREE.Vector3(0, n[1], n[2]), 0.003);
  pivot.rotation.x = -SLOPE;
  const flip = new THREE.Group(); pivot.add(flip);
  const front = { c: cardCanvas() }, back = { c: cardCanvas() };
  front.t = cardTex(front.c); back.t = cardTex(back.c);
  const geo = new THREE.PlaneGeometry(WIN_W, SLANT);
  const fm = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: front.t }));
  const bm = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: back.t }));
  bm.rotation.x = Math.PI; bm.position.z = -0.0004;
  fm.userData.mat = fm.material; bm.userData.mat = bm.material;
  flip.add(fm, bm); book.add(pivot);
  return { range, w, flip, front, back };
});
function drawCard(g, win, sel) {
  const [a, b] = win.range, rows = b - a, W = CARD_W, H = CARD_H;
  g.fillStyle = '#f3ead2'; g.fillRect(0, 0, W, H);
  g.fillStyle = '#b3241a'; g.fillRect(0, 0, W, 6); g.fillRect(0, H - 6, W, 6);
  let top = 10;
  if (rows === 2) {   // the outer windows: category name or page number on a red band
    const band = Math.round(H / 4);
    g.fillStyle = '#7a1c14'; g.fillRect(0, 6, W, band);
    g.fillStyle = '#f7e9c6'; g.font = `700 ${Math.round(band * 0.56)}px "Space Grotesk", Roboto, sans-serif`;
    g.textBaseline = 'middle'; g.textAlign = 'center';
    const text = !sel ? '' : win.w === 0 ? sel.name.toUpperCase() : `PAGE ${sel.page + 1} / ${sel.pages}`;
    g.fillText(clip(g, text, W - 24), W / 2, 6 + band / 2 + 1);
    top = 6 + band + 4;
  }
  const rh = (H - top - 10) / Math.max(rows, 3) * (rows === 2 ? 1.5 : 1);
  for (let r = 0; r < rows; r++) {
    const idx = a + r, c = sel && sel.cards[idx], y = top + r * rh;
    if (idx === cardSel) { g.fillStyle = '#ffd27a'; g.fillRect(4, y + 2, W - 8, rh - 4); }
    if (r) { g.fillStyle = '#d9b9a0'; g.fillRect(16, y, W - 32, 2); }
    const cx = 34, cyy = y + rh / 2, rad = Math.min(26, rh * 0.36);
    g.fillStyle = '#1b1b1b'; g.beginPath(); g.arc(cx, cyy, rad, 0, Math.PI * 2); g.fill();
    g.fillStyle = '#f2a541'; g.textAlign = 'center'; g.textBaseline = 'middle';
    g.font = `700 ${Math.round(rad * 1.15)}px "Space Grotesk", Roboto, sans-serif`;
    g.fillText(String(idx + 1), cx, cyy + 1);
    if (!c) continue;
    g.textAlign = 'left'; g.fillStyle = '#1b1b1b';
    const tf = Math.round(Math.min(44, rh * 0.42));
    g.font = `700 ${tf}px "Space Grotesk", Roboto, sans-serif`;
    g.fillText(clip(g, c.song.title, W - 82), 70, cyy - tf * 0.45);
    g.fillStyle = '#6a4a3a'; g.font = `500 ${Math.round(tf * 0.72)}px "Space Grotesk", Roboto, sans-serif`;
    g.fillText(clip(g, c.song.artist || '', W - 82), 70, cyy + tf * 0.55);
  }
}
function clip(g, text, w) {
  text = text || '';
  if (g.measureText(text).width <= w) return text;
  while (text.length > 1 && g.measureText(text + '…').width > w) text = text.slice(0, -1);
  return text + '…';
}
let cardsDirty = true, cardsAt = 0;
const BLACK = new THREE.MeshBasicMaterial({ color: 0x000000 });
function blackCards(on) {
  for (const w of wins) for (const m of w.flip.children) m.material = on ? BLACK : m.userData.mat;
  for (const w of wins) { if (on) w.flip.rotation.x = 0; w.flip.scale.set(on ? 1.1 : 1, on ? 1.3 : 1, 1); }   // flat black windows, a little oversize so none of the model's own card shows
}
function paint(target, win, sel) { drawCard(target.c.getContext('2d'), win, sel); target.t.needsUpdate = true; cardsDirty = true; }
// the owner can nudge the cards (look.place.cards: x, y in % of the screen, s = size), here in 3D so it works everywhere
const STRIP_MID = new THREE.Vector3((ST.x0 + ST.x1) / 2, (ST.y0 + ST.y1) / 2, ST.z((ST.y0 + ST.y1) / 2));
const _r = new THREE.Vector3(), _u = new THREE.Vector3();
function placeCards() {
  camera.updateMatrixWorld();
  const p = (look.place && look.place.cards) || {}, sc = p.s || 1;
  const dist = camera.position.distanceTo(STRIP_MID), viewH = 2 * dist * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
  _r.setFromMatrixColumn(camera.matrixWorld, 0); _u.setFromMatrixColumn(camera.matrixWorld, 1);
  book.scale.setScalar(sc);
  book.position.copy(STRIP_MID).multiplyScalar(1 - sc)
    .addScaledVector(_r, (p.x || 0) / 100 * viewH * camera.aspect).addScaledVector(_u, -(p.y || 0) / 100 * viewH);
}
let flipping = false;
async function showSelection(sel, dir) {
  const old = selection;
  selection = sel;
  if (!old || flipping || !dir) { wins.forEach((w) => paint(w.front, w, sel)); return; }
  flipping = true;
  const sign = dir >= 0 ? 1 : -1;
  await Promise.all(wins.map(async (w, i) => {
    paint(w.back, w, sel);
    await new Promise((r) => setTimeout(r, i * 90));
    await tween(520, (k) => { w.flip.rotation.x = sign * Math.PI * k; cssFlip(w); });
    paint(w.front, w, sel); w.flip.rotation.x = 0; cssFlip(w);
  }));
  flipping = false;
}
wins.forEach((w) => paint(w.front, w, { name: 'Loading songs…', page: 0, pages: 1, cards: [] }));
let selRetry = null;
async function loadSelection(dir) {
  clearTimeout(selRetry);
  try { const s = await core.api('/api/selection'); await showSelection(s, dir); }
  catch (e) { selRetry = setTimeout(() => loadSelection(0), 5000); }   // the music source was slow: try again
}
function repaintCards() { if (selection) wins.forEach((w) => paint(w.front, w, selection)); }

// ---------- the cabinet model ----------
function loadCabinet() {
  return new Promise((resolve, reject) => {
    new GLTFLoader().load(cab.url, (g) => {
      const clip = [new THREE.Plane(new THREE.Vector3(0, 0, 1), -cab.clipZ)];
      g.scene.traverse((o) => {
        if (!o.isMesh) return;
        const ms = Array.isArray(o.material) ? o.material : [o.material];
        ms.forEach((m) => {
          m.clippingPlanes = clip;
          if (m.name === 'Glass') { m.opacity = Math.min(m.opacity ?? 1, 0.35); m.transparent = true; m.depthWrite = false; }
        });
        o.receiveShadow = true;
      });
      scene.add(g.scene);
      resolve(g.scene);
    }, (p) => { if (p.total) $('loadmsg').textContent = Math.round(100 * p.loaded / p.total) + '%'; }, reject);
  });
}

// ---------- name plate (over the maker's logo) ----------
const NP = cab.nameplate;
const npTex = canvasTex(1024, Math.round(1024 * NP.h / NP.w), (g, w, h) => {
  const gr = g.createLinearGradient(0, 0, 0, h);
  gr.addColorStop(0, '#f4f6f8'); gr.addColorStop(0.5, '#9aa3ad'); gr.addColorStop(1, '#e6e9ec');
  g.fillStyle = gr; g.fillRect(0, 0, w, h);
});
const nameplate = new THREE.Mesh(new THREE.BoxGeometry(NP.w, NP.h, 0.004), new THREE.MeshStandardMaterial({ map: npTex, metalness: 0.85, roughness: 0.25 }));
nameplate.position.set(NP.x, NP.y, NP.z); scene.add(nameplate);
function setName(name) {
  const c = npTex.image, g = c.getContext('2d');
  const gr = g.createLinearGradient(0, 0, 0, c.height);
  gr.addColorStop(0, '#f4f6f8'); gr.addColorStop(0.5, '#9aa3ad'); gr.addColorStop(1, '#e6e9ec');
  g.fillStyle = gr; g.fillRect(0, 0, c.width, c.height);
  g.fillStyle = '#7a1c14'; g.font = `700 ${Math.round(c.height * 0.62)}px "Space Grotesk", Roboto, sans-serif`;
  g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillText((name || 'Jukebox').toUpperCase().split('').join(' '), c.width / 2, c.height / 2 + 2);
  npTex.needsUpdate = true;
}
setName('Jukebox');

// ---------- overlay text ----------
function showNowText(now) {
  if (!now) { $('title').textContent = 'Nothing to play yet'; $('sub').textContent = 'Pick a song from your phone'; return; }
  const s = now.song;
  $('title').textContent = s.title;
  $('sub').textContent = [s.artist, s.album].filter(Boolean).join(' · ');
  $('why').textContent = now.why === 'picked' ? 'NOW PLAYING' + (now.by ? ' · PICKED BY ' + now.by.toUpperCase() : '')
    : now.why === 'radio' ? 'ON THE RADIO' + (now.by ? ' · ' + String(now.by).toUpperCase() : '') : 'NOW PLAYING · SHUFFLE';
}
let lastV = null;
let shownName = null;
function showState(st) {
  if (st.name !== shownName) { shownName = st.name; setName(st.name); placeTitle(); }
  const ol = $('upnext'); ol.innerHTML = '';
  (st.line || []).slice(0, 4).forEach((r) => {
    const li = document.createElement('li');
    const b = document.createElement('b'); b.textContent = r.song.title;
    const sp = document.createElement('span'); sp.textContent = r.name ? ' · ' + r.name : '';
    li.append(b, sp); ol.appendChild(li);
  });
  if (!ol.children.length) { const li = document.createElement('li'); li.textContent = 'Shuffle. Pick something!'; ol.appendChild(li); }
  const d = st.display || {};
  cardsOn = d.cards !== false; book.visible = cardsOn && !overlayCards(); showOverlayCards();
  applyLook(editLook || st.look);
  plateCheck();
  if (!core.render && !core.preview && st.look) { try { localStorage.setItem('jbLook', JSON.stringify(st.look)); } catch (e) { /* full */ } }
  if (!lookArrived) { lookArrived = true; if (window.J3D_OK) $('loading').classList.add('hidden'); }
  if (!core.render && !core.preview) {
    wantStream(!!(st.look && st.look.stream));
    // the media server restarts its drawing when its size or card changes: connect again soon, not after the slow retries
    const sk = st.look ? [st.look.stream_size, st.look.stream_fast, st.look.portal].join() : '';
    if (streamWanted && streamKey && sk !== streamKey) { streamFails = 0; clearTimeout(streamTry); streamNote = 'media server restarting…'; dropStream(); streamTry = setTimeout(connectStream, 5000); }
    streamKey = sk;
  }
  if (lastV !== null && d.v !== lastV) loadSelection(d.dir || 1);
  lastV = d.v;
}

// ---------- remote ----------
function onKey(e) {
  const k = e.key;
  if (k === 'ArrowRight') { core.flip(1).then(() => loadSelection(1)); cardSel = -1; }
  else if (k === 'ArrowLeft') { core.flip(-1).then(() => loadSelection(-1)); cardSel = -1; }
  else if (k === 'ArrowDown') { cardSel = Math.min((selection ? selection.cards.length : 10) - 1, cardSel + 1); repaintCards(); }
  else if (k === 'ArrowUp') { cardSel = Math.max(0, cardSel - 1); repaintCards(); }
  else if (k === 'Enter' && selection && cardSel >= 0) {
    const c = selection.cards[cardSel];
    if (c) core.pick(c.song.id, !core.now).then((ok) => ok && core.toast(`${c.song.title} plays next`));
    cardSel = -1; repaintCards();
  } else if (k === 'Escape' || k === 'Backspace' || k === 'GoBack' || k === 'BrowserBack') {
    if (cardSel >= 0) { cardSel = -1; repaintCards(); } else return;
  } else return;
  e.preventDefault();
}
window.jukeboxBack = () => { if (cardSel >= 0) { cardSel = -1; repaintCards(); return true; } return false; };

// ---------- frame loop ----------
let lastFrame = 0;
let lastDraw = 0;
async function seatedThere(sid) {
  const until = Date.now() + 40000;
  while (Date.now() < until && streamShown) {
    try { const r = await core.api('/api/stream/seated'); if (r.id === sid) break; } catch (e) { break; }
    await new Promise((res) => setTimeout(res, 300));
  }
  await new Promise((res) => setTimeout(res, 500));   // the video runs about half a second behind
}
function frame(now) {
  requestAnimationFrame(frame);
  if (document.hidden || (plateRec && plateRec.offline)) return;   // recording the carousel frame by frame instead
  if (streamShown) {   // the media server draws; this TV keeps time and, around its window, draws the cards itself
    runTweens(now);
    if (now - lastDraw > 1000) { lastDraw = now; watchSpeed(now); pollBackdrop(); }
    if (portalShown()) {
      const dt = Math.min(0.2, (now - (lastFrame || now)) / 1000); lastFrame = now;
      placeVideo();
      // only when something changed (a flip, a new page, a highlight), and only as big as the card strip
      if (!overlayCards() && (flipping || cardsDirty)) { cardsDirty = false; cardsAt = now; placeCamera(now, dt); placeCards(); cardsOnly(); renderer.render(book, camera); }
    }
    return;
  }
  const q = QUALITY[quality], busy = tweens.size > 0 || flipping || Math.abs(camFocusTarget - camFocus) > 0.002;
  let cap = q.idle && !busy ? q.idle : q.fps;
  if (streamWanted && !core.render) cap = Math.min(cap, 5);   // waiting for the media server's video: leave the chip free to start it
  if (cap < 60 && now - lastDraw < 1000 / cap - 4) return;
  lastDraw = now;
  watchSpeed(now);
  if ((QUALITY[quality].game || shineOff) && now - gameAt > 2000) { gameAt = now; gameify(scene); }
  if (atlasDirty && now - atlasAt > 2000 && atlasTex) { atlasTex.needsUpdate = true; atlasDirty = false; atlasAt = now; }
  const dt = Math.min(0.2, (now - (lastFrame || now)) / 1000); lastFrame = now;
  step(now, dt);
  if (core.render) { copyOut(); serverLevel(now); }
}
function step(now, dt, draw) {   // move everything on by dt seconds and draw (draw: the recording's own picture)
  runTweens(now);
  if (spinning && held.visible && !offFx('spin')) { spinAngle += dt * 8; held.rotation.set(0, spinAngle, 0); platter.rotation.y = spinAngle; }
  if (fxTick && !offFx('show')) fxTick(now / 1000, dt);
  if (archTick && !offFx('show')) { archHue = plateRec && plateRec.t0 ? plateClock(now / 1000, 0.04 * ((look.light && look.light.speed) ?? 1)) : (archHue + dt * 0.04 * ((look.light && look.light.speed) ?? 1)) % 1; archTick(now / 1000, dt, archHue); }
  snowTick(now / 1000, dt);
  readerLight.material.color.set(spinning && !core.audio.paused ? 0xff3b30 : 0x441010);
  poseArm();
  if (carrying) heldFollow();
  placeCamera(now, dt);
  placeCards();
  if (core.render) { blackCards(portalOn() || overlayCards() || !!plateRec); book.visible = cardsOn && !plateRec; serverView(); }   // a TV getting only the window draws its own cards: leave black windows for them
  if (!core.render) plateTick();
  const armSeen = plateRec ? [tt.visible, mech.visible, held.visible, cabinet ? cabinet.visible : false, nameplate.visible] : null;
  if (plateRec) {   // recording the carousel: no arm, turntable or carried disc (the TV draws those), and never the cabinet
    tt.visible = mech.visible = held.visible = nameplate.visible = false;
    if (cabinet) cabinet.visible = false;
    if (plateRec.t0) { wheelPos = plateRec.kind === 'turn' ? ((now / 1000 - plateRec.t0) * plateRec.v * DTH) % (plateRec.P * DTH) : 0; layoutWheel(); }
  }
  if (draw) draw(); else if (hq && LEVELS[hqLevel].bloom) hq.render(); else renderer.render(scene, camera);   // without glow, straight to the screen (cheaper)
  if (armSeen) { [tt.visible, mech.visible, held.visible] = armSeen; if (cabinet) cabinet.visible = armSeen[3]; nameplate.visible = armSeen[4]; }
}

// ---------- 3D drawn on the media server, sent here as video (jukebox/stream.py) ----------
let streamKey = '', streamShown = false, streamWanted = false, streamPc = null, streamTry = null, streamFails = 0, streamNote = '';
const video = document.createElement('video');
video.id = 'stream'; video.muted = true; video.playsInline = true; video.autoplay = true;
document.body.insertBefore(video, canvas.nextSibling);
function iceDone(pc) {   // the home network needs no outside servers: wait for local addresses, max 3 s
  if (pc.iceGatheringState === 'complete') return Promise.resolve();
  return new Promise((res) => {
    const t = setTimeout(res, 3000);
    pc.addEventListener('icegatheringstatechange', () => { if (pc.iceGatheringState === 'complete') { clearTimeout(t); res(); } });
  });
}
function showStream(on) {
  streamShown = on;
  if (on) streamNote = 'showing the media server\'s video';
  document.body.classList.toggle('streaming', on);
  if (!on) lastDraw = 0;
}
function wantStream(on) {
  if (on === streamWanted) return;
  streamWanted = on; streamFails = 0;
  if (on) connectStream(); else { clearTimeout(streamTry); dropStream(); }
}
function dropStream() {
  if (streamPc) { try { streamPc.close(); } catch (e) { /* gone */ } streamPc = null; }
  video.srcObject = null; showStream(false);
}
async function connectStream() {
  clearTimeout(streamTry);
  if (!streamWanted) return;
  if (!window.RTCPeerConnection) { streamNote = 'this TV\'s app can\'t receive video calls (no WebRTC)'; return; }
  streamNote = 'connecting…';
  dropStream();
  const pc = streamPc = new RTCPeerConnection({ iceServers: [] });
  const tr = pc.addTransceiver('video', { direction: 'recvonly' });
  try {   // H.264 first: every TV can play it in hardware
    const caps = RTCRtpReceiver.getCapabilities && RTCRtpReceiver.getCapabilities('video');
    if (caps && tr.setCodecPreferences) tr.setCodecPreferences([...caps.codecs].sort((a, b) => (b.mimeType === 'video/H264') - (a.mimeType === 'video/H264')));
  } catch (e) { /* keep the default order */ }
  // a little buffer smooths out wifi hiccups; the music plays here on the TV, so a short video delay can't be heard
  try { tr.receiver.jitterBufferTarget = 400; } catch (e) { /* older WebView */ }
  try { tr.receiver.playoutDelayHint = 0.4; } catch (e) { /* older WebView */ }
  pc.ontrack = (e) => { video.srcObject = e.streams[0] || new MediaStream([e.track]); video.play().catch(() => {}); };
  video.onplaying = () => { if (streamPc === pc) { streamFails = 0; showStream(true); watchStream(pc); } };
  pc.onconnectionstatechange = () => {
    if (streamPc !== pc) return;
    if (['failed', 'closed', 'disconnected'].includes(pc.connectionState)) { streamNote = 'video connection ' + pc.connectionState; retryStream(); }
  };
  try {
    await pc.setLocalDescription(await pc.createOffer());
    await iceDone(pc);
    const r = await core.post('/api/stream/offer', { sdp: pc.localDescription.sdp });
    if (streamPc !== pc) return;
    await pc.setRemoteDescription({ type: 'answer', sdp: r.sdp });
    streamTry = setTimeout(() => {
      if (!streamShown && streamPc === pc) { streamNote = 'no picture arrived (network: ' + pc.iceConnectionState + ')'; retryStream(); }
    }, 12000);
  } catch (e) { streamNote = 'failed: ' + e.message; if (streamPc === pc) retryStream(); }
}
// what the TV actually receives, shown on the phone's TVs line: frames/s, packets lost, freezes
function watchStream(pc) {
  let last = null;
  const tick = async () => {
    if (streamPc !== pc) return;
    try {
      const st = await pc.getStats();
      st.forEach((r) => {
        if (r.type !== 'inbound-rtp' || r.kind !== 'video') return;
        const now = { got: r.packetsReceived || 0, lost: r.packetsLost || 0, freezes: r.freezeCount || 0, dropped: r.framesDropped || 0 };
        if (last) {
          const got = now.got - last.got, lost = now.lost - last.lost;
          const pct = got + lost > 0 ? Math.round(1000 * lost / (got + lost)) / 10 : 0;
          streamNote = `video ${Math.round(r.framesPerSecond || 0)} frames/s · ${pct}% lost · ${now.freezes} freezes · ${now.dropped} dropped` +
            ` · ${Math.round((r.bytesReceived - (last.bytes || 0)) * 8 / 5e6 * 10) / 10} Mbps`;
        }
        last = { ...now, bytes: r.bytesReceived || 0 };
      });
    } catch (e) { /* stats are only a help */ }
    setTimeout(tick, 5000);
  };
  tick();
}
function retryStream() {   // draw here meanwhile, and try again
  dropStream(); streamFails++;
  if (streamWanted) streamTry = setTimeout(connectStream, Math.min(30000, 3000 * streamFails));
}

// the media server's side: answer each TV that wants to watch, with this canvas as the video
const viewers = new Set();
async function serveStream() {
  for (;;) {
    try {
      const r = await core.api('/api/stream/wait');
      for (const o of r.offers) answerViewer(o).catch((e) => console.error('viewer', e));
    } catch (e) { await new Promise((res) => setTimeout(res, 3000)); }
  }
}
async function answerViewer(o) {
  const pc = new RTCPeerConnection({ iceServers: [] });
  await pc.setRemoteDescription({ type: 'offer', sdp: o.sdp });
  const ms = out.c.captureStream(30);
  ms.getVideoTracks().forEach((t) => { t.contentHint = 'motion'; pc.addTrack(t, ms); });   // keep it moving smoothly
  await pc.setLocalDescription(await pc.createAnswer());
  await iceDone(pc);
  await core.post('/api/stream/answer', { id: o.id, sdp: pc.localDescription.sdp });
  pc.onconnectionstatechange = async () => {
    if (pc.connectionState === 'connected') {
      viewers.add(pc);
      for (const snd of pc.getSenders()) {
        const p = snd.getParameters(); p.encodings = p.encodings && p.encodings.length ? p.encodings : [{}];
        p.encodings[0].maxBitrate = RENDER_SIZE && +RENDER_SIZE[2] > 720 ? 10000000 : 6000000; p.encodings[0].maxFramerate = 30;
        p.degradationPreference = 'maintain-framerate';   // on a busy network, soften the picture rather than skip frames
        snd.setParameters(p).catch(() => {});
      }
    }
    if (['failed', 'closed', 'disconnected'].includes(pc.connectionState)) { viewers.delete(pc); pc.close(); ms.getTracks().forEach((t) => t.stop()); }
  };
}
let lastError = '';
function serverDiag() {
  addEventListener('error', (e) => { lastError = String(e.message || e.error || 'error').slice(0, 200); });
  addEventListener('unhandledrejection', (e) => { lastError = String((e.reason && e.reason.message) || e.reason).slice(0, 200); });
  const ce = console.error.bind(console);   // three.js reports shader trouble here
  console.error = (...a) => { lastError = a.map(String).join(' ').slice(0, 200); ce(...a); };
  setInterval(() => {
    const d = core.diag || {};
    core.post('/api/stream/diag', { diag: { fps: d.fps, gpu: d.gpu, size: `${out.c.width}x${out.c.height}` + (portalOn() ? ' (window only)' : ''), viewers: viewers.size, detail: LEVELS[hqLevel].name + (hq ? '' : ' (no glow: add-on failed)') + ` · ${N || 0} discs` + (lastError ? ' · problem: ' + lastError : '') } }).catch(() => {});
  }, 3000);
}

// ---------- the media server's picture: drawn bigger and shrunk (smooth edges), sharper textures and shadows,
// a soft glow on the lights. If it can't keep 30 frames a second it steps down a level by itself.
const LEVELS = [{ ss: 2, bloom: true, shadow: 4096, name: 'ultra: 4x supersampled, glow' }, { ss: 1.5, bloom: true, shadow: 2048, name: 'extra sharp, glow' }, { ss: 1.25, bloom: true, shadow: 2048, name: 'sharp, glow' },
  { ss: 1.25, bloom: false, shadow: 1024, name: 'sharp' }, { ss: 1, bloom: false, shadow: 1024, name: 'plain' }];
let hqLevel = 0, hqSince = 0;
async function setupServerPicture() {
  try {
    const [{ EffectComposer }, { RenderPass }, { UnrealBloomPass }, { OutputPass }] = await Promise.all([
      import('three/addons/postprocessing/EffectComposer.js'), import('three/addons/postprocessing/RenderPass.js'),
      import('three/addons/postprocessing/UnrealBloomPass.js'), import('three/addons/postprocessing/OutputPass.js')]);
    const rt = new THREE.WebGLRenderTarget(16, 16, { type: THREE.HalfFloatType, samples: 4 });   // 4x smoothing on edges too
    const composer = new EffectComposer(renderer, rt);
    const bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.15, 0.35, 1.0);
    composer.addPass(new RenderPass(scene, camera)); composer.addPass(bloom); composer.addPass(new OutputPass());
    hq = { composer, bloom, render() { composer.render(); } };
  } catch (e) { console.error('server picture', e); }
  sharpenTextures();
  setLevel(/SwiftShader|llvmpipe|Software/i.test(gpuName()) ? LEVELS.length - 1 : 0);   // no graphics card: start plain
}
function sharpenTextures() {
  const max = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  scene.traverse((o) => {
    if (!o.isMesh) return;
    (Array.isArray(o.material) ? o.material : [o.material]).forEach((m) => ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'emissiveMap'].forEach((k) => {
      const t = m && m[k];
      if (t && t.anisotropy < max) { t.anisotropy = max; t.needsUpdate = true; }
    }));
  });
}
function setLevel(n) {
  hqLevel = n; hqSince = performance.now();
  const L = LEVELS[n];
  serverSS = L.ss;
  if (hq) hq.bloom.enabled = L.bloom;
  if (lamp.shadow.mapSize.x !== L.shadow) { lamp.shadow.mapSize.set(L.shadow, L.shadow); if (lamp.shadow.map) { lamp.shadow.map.dispose(); lamp.shadow.map = null; } }
  resize();
}
function serverLevel(now) {
  if (plateRec) return;   // recording: keep the best picture
  if (now - hqSince > 10000 && fpsWatch.fps && fpsWatch.fps < 26 && hqLevel < LEVELS.length - 1) setLevel(hqLevel + 1);
  if (now - hqSince > 60000 && hqLevel && fpsWatch.fps >= 30 && now - lastStepUp > 300000) { lastStepUp = now; setLevel(hqLevel - 1); }  // try better again now and then
}
let lastStepUp = 0;

// ---------- only the window travels as video; the cabinet front is a still picture with a hole for it ----------
const PAD = { x: 0.01, top: 0.03, bottom: 0.012 };   // the lit arches around the glass belong to the window
function portalOn() { return !look.follow && !look.sway && look.portal !== false && !plateRec; }   // a still camera, or it can't line up
const _pv = new THREE.Vector3();
function fullView(fn) {   // project with the whole screen's camera, even while the TV draws only the card strip
  const v = camera.view && camera.view.enabled ? { ...camera.view } : null;
  if (v) camera.clearViewOffset();
  try { return fn(); } finally { if (v) camera.setViewOffset(v.fullWidth, v.fullHeight, v.offsetX, v.offsetY, v.width, v.height); }
}
function portalRect(w, h) { return fullView(() => portalRect0(w, h)); }
function portalRect0(w, h) {   // where the window lands in a w x h picture, in whole pixels (multiples of 8)
  camera.updateMatrixWorld();
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of [[B.x0 - PAD.x, B.y0 - PAD.bottom], [B.x1 + PAD.x, B.y0 - PAD.bottom], [B.x0 - PAD.x, B.y1 + PAD.top], [B.x1 + PAD.x, B.y1 + PAD.top]]) {
    _pv.set(x, y, B.zf).project(camera);
    const px = (_pv.x + 1) / 2 * w, py = (1 - _pv.y) / 2 * h;
    x0 = Math.min(x0, px); x1 = Math.max(x1, px); y0 = Math.min(y0, py); y1 = Math.max(y1, py);
  }
  x0 = Math.max(0, Math.floor(x0 / 8) * 8); y0 = Math.max(0, Math.floor(y0 / 8) * 8);
  x1 = Math.min(w, Math.ceil(x1 / 8) * 8); y1 = Math.min(h, Math.ceil(y1 / 8) * 8);
  return { x: x0, y: y0, w: Math.max(16, x1 - x0), h: Math.max(16, y1 - y0) };
}
const FEATHER = 10;   // the hole's edge fades over this many pixels, so the seam doesn't show
// media server side: the picture that's sent (the window only, or everything) and the cabinet still
const out = { c: document.createElement('canvas'), rect: null };
out.c.width = 16; out.c.height = 16;
out.g = out.c.getContext('2d', { alpha: false });
let backdropDue = 0;
function copyOut() {
  const [w, h] = outputSize(), r = serverRect || { x: 0, y: 0, w, h };
  if (out.c.width !== r.w || out.c.height !== r.h) { out.c.width = r.w; out.c.height = r.h; }
  out.g.imageSmoothingEnabled = true; out.g.imageSmoothingQuality = 'high';
  out.g.drawImage(canvas, 0, 0, canvas.width, canvas.height, 0, 0, r.w, r.h);   // shrink the supersampled drawing
  const now = performance.now();
  // a new still whenever the window moves on screen or the view changes (zoom, tilt, up/down)
  const viewKey = camera.matrixWorld.elements.map((n) => n.toFixed(4)).join() + camera.fov;
  if (!out.rect || out.view !== viewKey || ['x', 'y', 'w', 'h'].some((q) => out.rect[q] !== r[q])) { out.rect = r; out.view = viewKey; backdropDue = now + 800; }
  if (backdropDue && now > backdropDue && portalOn()) { backdropDue = now + 60000; sendBackdrop(w, h, r); }
}
const OVERSCAN = 1.5;   // the cabinet still reaches past the screen edges, so the owner can move it around
function sendBackdrop(w, h, r) {
  // one extra, zoomed-out drawing: the same scale, just more of the cabinet around the edges
  const W = Math.round(w * OVERSCAN), H = Math.round(h * OVERSCAN), ox = (W - w) / 2, oy = (H - h) / 2;
  const c = document.createElement('canvas'); c.width = W; c.height = H;
  const g = c.getContext('2d');
  fullView(() => {
    renderer.setPixelRatio(1); renderer.setSize(W, H, false);
    camera.zoom = 1 / OVERSCAN; camera.updateProjectionMatrix();
    renderer.render(scene, camera);
    g.drawImage(canvas, 0, 0);
    camera.zoom = 1; camera.updateProjectionMatrix();
  });
  resize();
  // cut the hole, its edges fading out so the window video blends in under them
  g.globalCompositeOperation = 'destination-out';
  // where the window reaches the screen edge, the hole runs right out to the picture's edge (no frame left there)
  const L = r.x <= 0, T = r.y <= 0, R = r.x + r.w >= w, D = r.y + r.h >= h;
  for (let i = 0; i < FEATHER; i++) {
    g.fillStyle = `rgba(0,0,0,${(i + 1) / FEATHER})`;
    const x0 = L ? 0 : ox + r.x + i + 2, y0 = T ? 0 : oy + r.y + i + 2;
    const x1 = R ? W : ox + r.x + r.w - i - 2, y1 = D ? H : oy + r.y + r.h - i - 2;
    g.fillRect(x0, y0, x1 - x0, y1 - y0);
  }
  c.toBlob((blob) => {
    if (!blob) return;
    fetch('/api/stream/backdrop', { method: 'POST', headers: { 'X-Screen-Token': RENDER_KEY, 'Content-Type': blob.type }, body: blob }).catch(() => {});
  }, 'image/webp', 0.92);
}
const RENDER_KEY = new URLSearchParams(location.search).get('render') || '';
// TV side: the still goes on top, the window video under its hole, the cards drawn here on top of both
const backdrop = document.createElement('img');
backdrop.id = 'backdrop'; backdrop.alt = '';
document.body.insertBefore(backdrop, canvas);
let backdropV = 0, backdropOK = false, backdropBusy = false;
async function pollBackdrop() {
  if (!streamShown || !portalOn() || backdropBusy) return;
  backdropBusy = true;
  try {
    const r = await core.api('/api/stream/backdrop.json');
    if (r.v && r.v !== backdropV) {
      const im = new Image(), src = '/api/stream/backdrop.jpg?v=' + r.v;
      await new Promise((res, rej) => { im.onload = res; im.onerror = rej; im.src = src; });
      backdrop.src = src; backdropV = r.v; backdropOK = true;
    }
  } catch (e) { /* the server hasn't drawn one yet */ }
  backdropBusy = false;
}
function portalShown() {
  const on = streamShown && portalOn() && backdropOK && video.videoWidth > 0;
  if (document.body.classList.contains('portal') !== on) {
    document.body.classList.toggle('portal', on); cardsDirty = true;
    if (!on) { video.removeAttribute('style'); video.dataset.at = ''; cardsRect = null; camera.clearViewOffset(); canvas.removeAttribute('style'); applyQuality(); }
  }
  return on;
}
// the TV's 3D canvas shrinks to just the card strip: a small layer over the video is far cheaper for old TV chips
let cardsRect = null;
const _box = new THREE.Box3();
function cardsOnly() {
  const W = innerWidth, H = innerHeight;
  camera.updateMatrixWorld();
  _box.setFromObject(book);
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  fullView(() => {
    for (let i = 0; i < 8; i++) {
      _pv.set(i & 1 ? _box.max.x : _box.min.x, i & 2 ? _box.max.y : _box.min.y, i & 4 ? _box.max.z : _box.min.z).project(camera);
      const px = (_pv.x + 1) / 2 * W, py = (1 - _pv.y) / 2 * H;
      x0 = Math.min(x0, px); x1 = Math.max(x1, px); y0 = Math.min(y0, py); y1 = Math.max(y1, py);
    }
  });
  const padY = (y1 - y0) * 0.6, padX = 8;   // room for the cards to swing out while flipping
  const r = { x: Math.max(0, Math.floor(x0 - padX)), y: Math.max(0, Math.floor(y0 - padY)) };
  r.w = Math.min(W, Math.ceil(x1 + padX)) - r.x; r.h = Math.min(H, Math.ceil(y1 + padY)) - r.y;
  if (r.w < 8 || r.h < 8) return;
  if (cardsRect && ['x', 'y', 'w', 'h'].every((k) => cardsRect[k] === r[k])) return;
  cardsRect = r;
  Object.assign(canvas.style, { left: r.x + 'px', top: r.y + 'px', width: r.w + 'px', height: r.h + 'px', right: 'auto', bottom: 'auto' });
  renderer.setSize(r.w, r.h, false);
  camera.setViewOffset(W, H, r.x, r.y, r.w, r.h);
}
function placeVideo() {   // the video goes exactly where the server cut it from
  const [w, h] = (look.stream_size || '1280x720').split('x').map(Number);
  const r = portalRect(w, h), st = video.style;
  const want = `${100 * r.x / w}%|${100 * r.y / h}%|${100 * r.w / w}%|${100 * r.h / h}%`;
  if (video.dataset.at === want) return;
  video.dataset.at = want;
  [st.left, st.top, st.width, st.height] = want.split('|');
  st.right = 'auto'; st.bottom = 'auto';
}
// the owner moves and resizes what the TV draws itself: Now playing, Up next, the phone box
function placePlates() {
  placeBezel(); placeTitle();
  const pl = look.place || {};
  for (const [item, sel] of [['now', '.now-plate'], ['next', '.next-plate'], ['join', '.join-plate']]) {
    const el = document.querySelector(sel), p = pl[item] || {};
    if (el) el.style.transform = p.x || p.y || (p.s && p.s !== 1) ? `translate(${p.x || 0}vw, ${p.y || 0}vh) scale(${p.s || 1})` : '';
  }
  showOverlayCards();
  for (const item of ['window', 'front']) {   // the streamed window and the cabinet still, when only the window is sent
    const p = pl[item] || {};
    document.body.style.setProperty('--' + item + '-t', `translate(${p.x || 0}vw, ${p.y || 0}vh) scale(${p.s || 1})`);
  }
  cardsDirty = true;
}

// ---------- the cards as a flat overlay, like Now playing, tilted in 3D by the browser (look.ov) ----------
// Cheap for old TVs (the browser turns a flat picture; no 3D drawing) and the text stays sharp.
const ovEl = document.createElement('div'); ovEl.id = 'cards-ov';
wins.forEach((w) => {
  const cell = document.createElement('div'); cell.className = 'ov-win';
  const flip = document.createElement('div'); flip.className = 'ov-flip';
  w.front.c.className = 'ov-face'; w.back.c.className = 'ov-face ov-back';
  flip.append(w.front.c, w.back.c); cell.appendChild(flip); ovEl.appendChild(cell);
  w.el = flip;
});
document.body.appendChild(ovEl);
function overlayCards() { return !!((look.ov && look.ov.on) || bezelOn()); }   // with the flat bezel the cards sit on it, flat too
// ---------- a flat bezel round the screen (look.bezel), like Chris's drawing: a frame with a tab hanging
// down in the middle of the top. One SVG path, so it costs the TV nothing to draw.
function bezelOn() { return !!(look.bezel && look.bezel.on); }
// ---------- the title as a flat overlay (look.title): sits on the bezel's top tab unless moved ----------
const titleEl = document.createElement('div'); titleEl.id = 'title-ov';
document.body.appendChild(titleEl);
function placeTitle() {
  const t = look.title || {}, on = !!t.on && !core.render;
  document.body.classList.toggle('titled', on);
  if (!on) return;
  const z = bezelOn() ? look.bezel : null;
  const y0 = z ? ((z.top ?? 12) + (z.tabd ?? 8)) / 2 : 8;   // the middle of the tab
  titleEl.textContent = (t.text || shownName || 'Jukebox').toUpperCase();
  titleEl.style.color = /^#[0-9a-f]{6}$/i.test(t.color || '') ? t.color : '#f3e2b8';
  titleEl.style.fontSize = (t.size || 6) + 'vh';
  titleEl.style.transform = `translate(calc(-50% + ${t.x || 0}vw), calc(-50% + ${y0 + (t.y || 0)}vh))`;
}
function showCabinet() { return look.body !== false && !bezelOn(); }   // the flat bezel replaces the 3D jukebox
const bezelEl = document.createElement('div'); bezelEl.id = 'bezel';
document.body.insertBefore(bezelEl, document.getElementById('gl').nextSibling);
function placeBezel() {
  const on = bezelOn() && !core.render;
  document.body.classList.toggle('bezel', on);
  try { nameplate.visible = showCabinet(); } catch (e) { /* not built yet */ }
  if (!on) { bezelEl.innerHTML = ''; return; }
  const z = look.bezel, W = 1920, H = 1080, f = (v, d) => (v ?? d) / 100;
  const L = W * f(z.side, 3), R = W - L, T = H * f(z.top, 12), Bm = H - H * f(z.bottom, 17);
  const tw = W * f(z.tabw, 38), td = H * f(z.tabd, 8), cx = W / 2, rc = Math.min(H * f(z.round, 2), (Bm - T) / 3);
  const r = Math.min(td, H * 0.05, tw / 4);   // the curve into the tab
  const hole = td > 1 && tw > 1
    ? `M${L + rc},${T} L${cx - tw / 2 - r},${T} Q${cx - tw / 2},${T} ${cx - tw / 2},${T + r} L${cx - tw / 2},${T + td} L${cx + tw / 2},${T + td} L${cx + tw / 2},${T + r} Q${cx + tw / 2},${T} ${cx + tw / 2 + r},${T} `
    : `M${L + rc},${T} `;
  const path = Array.isArray(z.shape) && z.shape.length >= 3 ? shapePath(z.shape)   // the owner's own drawn shape
    : `${hole}L${R - rc},${T} Q${R},${T} ${R},${T + rc} L${R},${Bm - rc} Q${R},${Bm} ${R - rc},${Bm} L${L + rc},${Bm} Q${L},${Bm} ${L},${Bm - rc} L${L},${T + rc} Q${L},${T} ${L + rc},${T} Z`;
  const col = /^#[0-9a-f]{6}$/i.test(z.color || '') ? z.color : '#1a1a1e', edge = /^#[0-9a-f]{6}$/i.test(z.edge || '') ? z.edge : '#c8c8d0';
  const frame = `M0,0 H${W} V${H} H0 Z ${path}`, img = /^\/bezel-image\/[0-9a-f]{12}\.(png|jpg|webp)$/.test(z.image || '') ? z.image : '';
  // a picture fill: it covers the screen (cropped, not stretched) and shows only on the frame
  const fill = img
    ? `<defs><pattern id="bz-img" patternUnits="userSpaceOnUse" width="${W}" height="${H}"><image href="${img}" width="${W}" height="${H}" preserveAspectRatio="xMidYMid slice"/></pattern></defs>`
      + `<path fill-rule="evenodd" fill="url(#bz-img)" d="${frame}"/>` + (z.tint ? `<path fill-rule="evenodd" fill="${col}" fill-opacity="${z.tint / 100}" d="${frame}"/>` : '')
    : `<path fill-rule="evenodd" fill="${col}" d="${frame}"/>`;
  bezelEl.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${fill}`
    + `<path fill="none" stroke="${edge}" stroke-width="${(z.line ?? 4)}" stroke-linejoin="round" d="${path}"/></svg>`;
}
// the window as corner points (1920x1080 picture), each corner rounded by its own r
function shapePath(pts) {
  const n = pts.length, d = [];
  for (let i = 0; i < n; i++) {
    const v = pts[i], a = pts[(i + n - 1) % n], b = pts[(i + 1) % n];
    const la = Math.hypot(a.x - v.x, a.y - v.y) || 1, lb = Math.hypot(b.x - v.x, b.y - v.y) || 1;
    const r = Math.min(+v.r || 0, la / 2, lb / 2);
    const p1 = [v.x + (a.x - v.x) / la * r, v.y + (a.y - v.y) / la * r], p2 = [v.x + (b.x - v.x) / lb * r, v.y + (b.y - v.y) / lb * r];
    d.push(`${i ? 'L' : 'M'}${p1[0].toFixed(1)},${p1[1].toFixed(1)}`, r > 0 ? `Q${v.x},${v.y} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}` : '');
  }
  return d.join(' ') + ' Z';
}
function cssFlip(w) { if (w.el && overlayCards()) w.el.style.transform = `rotateX(${-w.flip.rotation.x}rad)`; }
function showOverlayCards() {
  const on = overlayCards() && cardsOn && !core.render;
  document.body.classList.toggle('ovcards', on);
  if (!on) return;
  const o = look.ov || {}, p = (look.place && look.place.cards) || {};
  // flat: straight on, no perspective (page turns become a flat flip, the cheapest look)
  if (o.flat) { ovEl.style.transform = `translate(${p.x || 0}vw, ${p.y || 0}vh) scale(${p.s || 1})`; return; }
  ovEl.style.transform = `translate(${p.x || 0}vw, ${p.y || 0}vh) scale(${p.s || 1}) perspective(${o.depth || 900}px) rotateX(${o.tilt ?? 25}deg) rotateY(${o.turn || 0}deg)`;
}

// ---------- the recorded carousel (plate.py) ----------
// The media server records the jukebox without the arm, turntable and carried disc: once with the wheel still,
// once turning. Both loop seamlessly and last the same, so the TV plays them in step and shows the turning one
// while its own (unseen) wheel turns. The TV then draws only the arm, the turntable and the disc in 3D.
let plateRec = null, plateTurning = false;
const plateVid = { idle: null, turn: null, v: '', on: 'idle', ok: false, at: 0, info: null, dps: 6 };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
function plateClock(t, perSec) {   // whole turns per loop: see recordPlates
  const n = Math.max(1, Math.round(perSec * plateRec.L));
  return (((t - plateRec.t0) * n / plateRec.L) % 1 + 1) % 1;
}
function bubbleStep(d, t, dt) {
  if (plateRec && plateRec.t0) {   // recording: each bubble rises a whole number of times per loop
    if (d.u0 === undefined) d.u0 = d.u;
    const q = Math.max(1, Math.round(d.sp * plateRec.L / 0.5)) * 0.5 / plateRec.L;
    d.u = (d.u0 + q * (t - plateRec.t0)) % 0.5; return;
  }
  if (d.u0 !== undefined) delete d.u0;
  d.u += d.sp * dt; if (d.u > 0.5) d.u -= 0.5;
}
function wiggleT(t) {   // the bubbles' side-to-side wobble, a whole number of times per loop while recording
  if (!(plateRec && plateRec.t0)) return t;
  const n = Math.max(1, Math.round(7 * plateRec.L / (2 * Math.PI)));
  return (t - plateRec.t0) * n * 2 * Math.PI / (7 * plateRec.L);
}
async function plateWatch() {   // media server: wait for "record the carousel"
  for (;;) {
    await sleep(4000);
    if (plateRec) continue;
    try { const r = await core.api('/api/plate/job'); if (r.job) await recordPlates(r.job); } catch (e) { /* next time */ }
  }
}
// The recording isn't live, so it gets the best picture this machine can make, however long each frame takes:
// 2x supersampling, 4096 shadows, soft contact shadows (ambient occlusion), a finer glow, and motion blur on the
// turning wheel. Frames are made one at a time on an exact 30-a-second clock and packed straight into an mp4,
// so nothing is dropped and the end joins the start exactly.
let studio = null;
async function studioPicture() {
  if (studio) return studio;
  const [{ EffectComposer }, { RenderPass }, { GTAOPass }, { UnrealBloomPass }, { OutputPass }] = await Promise.all([
    import('three/addons/postprocessing/EffectComposer.js'), import('three/addons/postprocessing/RenderPass.js'),
    import('three/addons/postprocessing/GTAOPass.js'), import('three/addons/postprocessing/UnrealBloomPass.js'),
    import('three/addons/postprocessing/OutputPass.js')]);
  const rt = new THREE.WebGLRenderTarget(16, 16, { type: THREE.HalfFloatType, samples: 4 });
  const composer = new EffectComposer(renderer, rt);
  composer.addPass(new RenderPass(scene, camera));
  const ao = new GTAOPass(scene, camera, 16, 16);
  ao.updateGtaoMaterial({ radius: 0.035, distanceExponent: 1.5, thickness: 0.02, scale: 1, samples: 16, distanceFallOff: 1 });
  ao.updatePdMaterial({ lumaPhi: 10, depthPhi: 2, normalPhi: 3, radius: 6, rings: 2, samples: 16 });
  ao.blendIntensity = 0.85;
  composer.addPass(ao);
  const bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.15, 0.35, 1.0);   // the same glow as the live picture Chris liked
  composer.addPass(bloom);
  composer.addPass(new OutputPass());
  studio = { composer, ao, bloom };
  return studio;
}
function studioSize(on) {   // the recording draws at twice the video size; afterwards back to the live picture
  if (on) {
    const [w, h] = outputSize();
    renderer.setPixelRatio(2); renderer.setSize(w, h, false);
    studio.composer.setPixelRatio(2); studio.composer.setSize(w, h);
    if (lamp.shadow.mapSize.x !== 4096) { lamp.shadow.mapSize.set(4096, 4096); if (lamp.shadow.map) { lamp.shadow.map.dispose(); lamp.shadow.map = null; } }
  } else setLevel(hqLevel);
}
async function encoders(w, h) {   // H.264 if this browser can make it (every TV plays it), else VP9; software first
  const bitrate = Math.round(Math.min(20e6, Math.max(6e6, w * h * 30 * 0.2))), list = [];
  for (const hw of ['prefer-software', 'no-preference']) {   // a graphics-card encoder can hang in a background service
    for (const [codec, mux] of [['avc1.640028', 'avc'], ['avc1.4d0028', 'avc'], ['vp09.00.40.08', 'vp9']]) {
      const cfg = { codec, width: w, height: h, bitrate, framerate: 30, latencyMode: 'quality', hardwareAcceleration: hw };
      try { if ((await VideoEncoder.isConfigSupported(cfg)).supported) list.push({ cfg, mux }); } catch (e) { /* next */ }
    }
  }
  return list;
}
const plateSay = (job, text) => core.post('/api/plate/progress', { job: job.id, text })
  .then((r) => { if (r && r.current === false) job.replaced = true; }).catch(() => {});   // asked again meanwhile: stop this one
async function recordOffline(job, kind, L, P, v, frames) {
  const [ow, oh] = outputSize(), W = ow & ~1, H = oh & ~1;   // the whole picture (the TV lays it under its own); even sizes
  plateSay(job, 'getting the best picture ready');
  const { Muxer, ArrayBufferTarget } = await import('/static/vendor/mp4-muxer.mjs');
  await studioPicture();
  const list = await encoders(W, H);
  if (!list.length) { plateSay(job, 'no video maker here, filming live instead'); return false; }
  let lastErr = null;
  for (const enc of list) {
    try { await recordWith(job, kind, L, P, v, frames, W, H, enc, Muxer, ArrayBufferTarget); return true; }
    catch (e) { if (job.replaced) throw e; lastErr = e; console.error('carousel video', enc.cfg.codec, enc.cfg.hardwareAcceleration, e); plateSay(job, `${enc.cfg.codec} didn't work (${e.message || e}), trying another`); }
  }
  throw lastErr || new Error('no video maker worked');
}
async function recordWith(job, kind, L, P, v, frames, W, H, enc, Muxer, ArrayBufferTarget) {
  const label = `${kind === 'turn' ? 'turning' : 'still'} wheel`, how = enc.cfg.codec.startsWith('avc') ? 'H.264' : 'VP9';
  plateRec = { kind, L, P, v, t0: performance.now() / 1000 + 1, offline: true };
  serverView();   // no window-only drawing while recording
  const target = new ArrayBufferTarget();
  const muxer = new Muxer({ target, video: { codec: enc.mux, width: W, height: H, frameRate: 30 }, fastStart: 'in-memory' });
  let err = null, outAt = performance.now();
  const encoder = new VideoEncoder({ output: (chunk, meta) => { outAt = performance.now(); muxer.addVideoChunk(chunk, meta); }, error: (e) => { err = e; } });
  encoder.configure(enc.cfg);
  const c = document.createElement('canvas'); c.width = W; c.height = H;
  const g = c.getContext('2d', { alpha: false }); g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
  const blur = kind === 'turn' ? 6 : 1, shutter = 0.5;   // motion blur: 6 looks across half of each frame's time
  const stalled = () => { if (err) throw err; if (performance.now() - outAt > 20000) throw new Error('the video maker stopped answering'); };
  studioSize(true);
  try {
    plateSay(job, `${label}: starting (${how})`);
    for (let i = 0; i < frames; i++) {
      for (let k = 0; k < blur; k++) {
        const t = (plateRec.t0 + (i + (blur > 1 ? k / blur * shutter : 0)) / 30) * 1000;
        step(t, 1 / 30 / blur, () => studio.composer.render());
        g.globalAlpha = 1 / (k + 1);   // running average of the looks
        g.drawImage(canvas, 0, 0, canvas.width, canvas.height, 0, 0, W, H);
      }
      g.globalAlpha = 1;
      const vf = new VideoFrame(c, { timestamp: Math.round(i * 1e6 / 30), duration: Math.round(1e6 / 30) });
      encoder.encode(vf, { keyFrame: i % 30 === 0 });   // a fresh start every second, so the TV can jump around in it
      vf.close();
      if (i === 0) outAt = performance.now();
      while (encoder.encodeQueueSize > 3) { stalled(); await sleep(5); }
      stalled();
      if (i % 5 === 4) await sleep(0);   // let the page breathe
      if (i % 10 === 9) plateSay(job, `${label} ${Math.round(100 * (i + 1) / frames)}% (${how})`);
      if (job.replaced) throw new Error('replaced');
    }
    await Promise.race([encoder.flush(), sleep(60000).then(() => { throw new Error('the video maker didn\'t finish'); })]);
    muxer.finalize();
  } finally {
    studioSize(false);
    try { encoder.close(); } catch (e) { /* closed */ }
  }
  plateSay(job, `${label}: saving`);
  const blob = new Blob([target.buffer], { type: 'video/mp4' });
  const q = new URLSearchParams({ job: job.id, kind, length: L, v });
  const res = await fetch('/api/plate/upload?' + q, { method: 'POST', headers: { 'X-Screen-Token': RENDER_KEY, 'Content-Type': blob.type }, body: blob });
  if (!res.ok) throw new Error('saving the ' + kind + ' video: ' + res.status);
}
async function recordLive(job, kind, L, P, v) {   // older browsers: film the live picture in real time
  const mime = ['video/mp4;codecs=avc1.42E01F', 'video/mp4', 'video/webm;codecs=vp8', 'video/webm']
    .find((m) => window.MediaRecorder && MediaRecorder.isTypeSupported(m));
  if (!mime) throw new Error('this browser can\'t record video');
  plateRec = { kind, L, P, v, t0: 0 };
  setLevel(0);
  await sleep(1500);   // the whole picture (not just the window) settles first
  const st = out.c.captureStream(30);
  const rec = new MediaRecorder(st, { mimeType: mime, videoBitsPerSecond: 12e6 });
  const chunks = [];
  rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
  const stopped = new Promise((r) => { rec.onstop = r; });
  plateRec.t0 = performance.now() / 1000; rec.start(500);
  await sleep(L * 1000);
  rec.stop(); await stopped; st.getTracks().forEach((t) => t.stop());
  const blob = new Blob(chunks, { type: mime.split(';')[0] });
  const q = new URLSearchParams({ job: job.id, kind, length: L, v });
  const r = await fetch('/api/plate/upload?' + q, { method: 'POST', headers: { 'X-Screen-Token': RENDER_KEY, 'Content-Type': blob.type }, body: blob });
  if (!r.ok) throw new Error('saving the ' + kind + ' video: ' + r.status);
}
async function studioStill(kind = 'turn', studioOn = true) {   // one recording frame as a picture (for checking the look)
  if (plateRec) throw new Error('recording');
  const spd = (look.light && look.light.speed) ?? 1, L = Math.round((spd > 0.02 ? 25 / spd : 12) * 30) / 30, P = 50;
  if (studioOn) await studioPicture();
  plateRec = { kind, L, P, v: Math.max(1, Math.round(5 * L / P)) * P / L, t0: performance.now() / 1000 + 1, offline: true };
  serverView(); if (studioOn) studioSize(true);
  const blur = kind === 'turn' && studioOn ? 6 : 1, [w, h] = outputSize();
  const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d');
  for (let k = 0; k < blur; k++) {
    step((plateRec.t0 + 0.37 + (blur > 1 ? k / blur * 0.5 : 0) / 30) * 1000, 1 / 30 / blur, studioOn ? () => studio.composer.render() : null);
    g.globalAlpha = 1 / (k + 1); g.drawImage(canvas, 0, 0, canvas.width, canvas.height, 0, 0, w, h);
  }
  if (studioOn) studioSize(false);
  plateRec = null; layoutWheel();
  return c.toDataURL('image/jpeg', 0.9);
}
async function recordPlates(job) {
  const spd = (look.light && look.light.speed) ?? 1;
  const frames = Math.round((spd > 0.02 ? 25 / spd : 12) * 30), L = frames / 30;   // about one turn of the colour wheel
  const P = 50, v = Math.max(1, Math.round(5 * L / P)) * P / L;   // discs a second: whole runs of the 50 covers per loop
  const savedPos = wheelPos;
  try {
    if (!V2) throw new Error('the recorded carousel needs the version 2 wheel');
    const offline = window.VideoEncoder && window.VideoFrame;
    for (const kind of ['idle', 'turn']) {
      if (!(offline && await recordOffline(job, kind, L, P, v, frames))) await recordLive(job, kind, L, P, v);
      plateRec = null;
    }
  } catch (e) {
    if (job.replaced) return;   // a newer recording was asked for: the watcher picks it up next
    lastError = 'carousel video: ' + (e.message || e);
    core.post('/api/plate/fail', { job: job.id, why: String(e.message || e) }).catch(() => {});
  } finally {
    plateRec = null; wheelPos = savedPos; layoutWheel(); lastFrame = 0;
  }
}
// TV side
function plateWanted() { return V2 && !!look.vplate && !core.render && !streamShown; }
function plateVideo(cls) {
  const v = document.createElement('video');
  v.className = 'plate-vid ' + cls; v.muted = true; v.loop = true; v.playsInline = true; v.autoplay = true; v.preload = 'auto';
  document.body.insertBefore(v, document.body.firstChild); return v;
}
function plateOff() {
  for (const k of ['idle', 'turn']) if (plateVid[k]) { plateVid[k].remove(); plateVid[k] = null; }
  plateVid.ok = false; plateVid.v = ''; document.body.classList.remove('plated'); applyBare();
}
async function plateCheck() {
  if (!plateWanted()) { if (plateVid.idle) plateOff(); return; }
  const now = performance.now();
  if (now - plateVid.at < 10000 && plateVid.idle) return;
  plateVid.at = now;
  let r; try { r = await core.api('/api/plate'); } catch (e) { return; }
  plateVid.info = r;
  if (!r.files || !r.files.idle || !r.files.turn || r.v === plateVid.v) return;
  plateOff();
  plateVid.v = r.v; plateVid.dps = r.discs_per_s || 6;
  plateVid.idle = plateVideo('idle'); plateVid.turn = plateVideo('turn');
  plateVid.idle.onplaying = () => {
    if (plateVid.ok) return;
    plateVid.ok = true; plateVid.on = 'idle'; plateVid.idle.classList.add('on');
    document.body.classList.add('plated'); applyBare();
  };
  plateVid.idle.onerror = () => { streamNote = 'the carousel video won\'t play on this TV'; plateOff(); plateVid.v = r.v; };
  plateVid.idle.src = r.files.idle; plateVid.turn.src = r.files.turn;
  plateVid.idle.play().catch(() => {}); plateVid.turn.play().catch(() => {});
}
function plateTick() {
  if (!plateVid.ok) return;
  const a = plateVid.idle, b = plateVid.turn;
  if (Math.abs(b.currentTime - a.currentTime) > 0.12 && Math.abs(b.currentTime - a.currentTime) < (a.duration || 99) - 0.3) b.currentTime = a.currentTime;   // keep them in step
  const want = plateTurning ? 'turn' : 'idle';
  if (want === plateVid.on) return;
  const f = ((b.currentTime * plateVid.dps) % 1 + 1) % 1;   // switch when the turning discs line up with the still ones
  if (f > 0.12 && f < 0.88) return;
  plateVid.on = want;
  a.classList.toggle('on', want === 'idle'); b.classList.toggle('on', want === 'turn');
}

// ---------- preview inside the owner's editor (/tv?preview=1 in /editor) ----------
// Tap an item to pick it (the editor then shows only its settings), drag to move it, pinch or
// scroll to size it. The editor sends the look it's editing; it wins over the saved one here.
let editLook = null, selItem = null;
const EDIT_DOM = { title: '#title-ov', cards: '#cards-ov', now: '.now-plate', next: '.next-plate', join: '.join-plate' };
function hitItem(x, y) {
  for (const [item, sel] of Object.entries(EDIT_DOM)) {   // flat things on top first
    const e = document.querySelector(sel);
    if (!e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden') continue;
    const r = e.getBoundingClientRect();
    if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) return item;
  }
  if (bezelOn() && bezelEl.querySelector('path')) {   // on the frame itself (outside its hole)?
    const path = bezelEl.querySelector('path'), svg = bezelEl.querySelector('svg'), pt = svg.createSVGPoint();
    pt.x = x / innerWidth * 1920; pt.y = y / innerHeight * 1080;
    try { if (path.isPointInFill(pt)) return 'bezel'; } catch (e) { /* old browser */ }
  }
  const ray = new THREE.Raycaster();
  ray.setFromCamera(new THREE.Vector2(x / innerWidth * 2 - 1, -(y / innerHeight) * 2 + 1), camera);
  // the cabinet's glass and frame are in front of everything: look for the things inside first
  let hits = ray.intersectObjects([book, archG, fx, rig].filter((o) => o.visible), true);
  if (!hits.length && cabinet && cabinet.visible) hits = ray.intersectObjects([cabinet], true);
  for (const h of hits) {
    if (!h.object.visible) continue;
    for (let o = h.object; o; o = o.parent) {
      if (o === archG) return 'arch';
      if (o === book) return 'cards';
      if (o === fx) return 'tubes';
      if (o === rig) return 'changer';
      if (o === cabinet) return 'view';
    }
  }
  return 'view';
}
function itemRect(item) {
  if (EDIT_DOM[item]) { const e = document.querySelector(EDIT_DOM[item]); if (e && getComputedStyle(e).display !== 'none') return e.getBoundingClientRect(); }
  if (item === 'cards' && book.visible) return objRect(book);
  const obj = { arch: archG, tubes: fx, changer: rig }[item];
  if (obj) return objRect(obj);
  if (item === 'bezel') return { left: 2, top: 2, right: innerWidth - 2, bottom: innerHeight - 2 };
  return null;
}
function objRect(obj) {
  const b = new THREE.Box3(), mb = new THREE.Box3();   // only what can be seen
  obj.updateMatrixWorld(true);
  obj.traverseVisible((o) => {
    if (!o.isMesh) return;
    if (o.isInstancedMesh) { o.computeBoundingBox(); mb.copy(o.boundingBox); }
    else { if (!o.geometry.boundingBox) o.geometry.computeBoundingBox(); mb.copy(o.geometry.boundingBox); }
    b.union(mb.applyMatrix4(o.matrixWorld));
  });
  if (b.isEmpty()) return null;
  b.min.y = Math.max(b.min.y, B.y0);   // the floor hides what's under it
  let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
  for (let k = 0; k < 8; k++) {
    _tmp.set(k & 1 ? b.max.x : b.min.x, k & 2 ? b.max.y : b.min.y, k & 4 ? b.max.z : b.min.z).project(camera);
    const sx = (_tmp.x + 1) / 2 * innerWidth, sy = (1 - _tmp.y) / 2 * innerHeight;
    x0 = Math.min(x0, sx); x1 = Math.max(x1, sx); y0 = Math.min(y0, sy); y1 = Math.max(y1, sy);
  }
  return { left: Math.max(0, x0), top: Math.max(0, y0), right: Math.min(innerWidth, x1), bottom: Math.min(innerHeight, y1) };
}
// what dragging moves, in the look: [object, x key, y key, size key, units]
function dragTarget(item) {
  const L = editLook || look;
  if (['cards', 'now', 'next', 'join'].includes(item)) { L.place = L.place || {}; return { o: (L.place[item] = L.place[item] || {}), x: 'x', y: 'y', s: 's', lim: 100, smin: 0.4, smax: 2.5 }; }
  if (item === 'title') { L.title = L.title || {}; return { o: L.title, x: 'x', y: 'y', s: 'size', lim: 50, ylo: -20, yhi: 100, smin: 2, smax: 20 }; }
  if (item === 'changer') { L.rig = L.rig || {}; return { o: L.rig, x: 'x', y: 'y', s: 's', lim: 0.3, world: true, smin: 0.4, smax: 1.6 }; }
  return null;
}
function sendEdit() { try { parent.postMessage({ type: 'look', look: JSON.parse(JSON.stringify(editLook || look)), from: 'preview' }, location.origin); } catch (e) { /* no editor */ } }
if (core.preview) {
  document.body.classList.add('preview');
  const box = document.createElement('div'); box.id = 'sel-box'; document.body.appendChild(box);
  const showBox = () => {
    const r = selItem && itemRect(selItem);
    box.style.display = r ? 'block' : 'none';
    if (r) Object.assign(box.style, { left: r.left + 'px', top: r.top + 'px', width: (r.right - r.left) + 'px', height: (r.bottom - r.top) + 'px' });
  };
  setInterval(showBox, 150);
  addEventListener('message', (e) => {
    if (e.origin !== location.origin) return;
    const d = e.data || {};
    if (d.type === 'look' && d.look) { editLook = d.look; applyLook(editLook); placePlates(); }
    if (d.type === 'select') { selItem = d.item; showBox(); }
  });
  const pts = new Map();
  let drag = null;
  const tell = () => parent.postMessage({ type: 'select', item: selItem }, location.origin);
  addEventListener('pointerdown', (e) => {
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pts.size === 1) {
      selItem = hitItem(e.clientX, e.clientY); tell(); showBox();
      const t = dragTarget(selItem);
      drag = t && { t, x: e.clientX, y: e.clientY, ox: +t.o[t.x] || 0, oy: +t.o[t.y] || 0, os: +t.o[t.s] || (t.s === 'size' ? 6 : 1), d0: 0 };
      if (drag && t.world) {   // screen pixels to metres at the changer's distance
        const dist = camera.position.distanceTo(new THREE.Box3().setFromObject(rig).getCenter(new THREE.Vector3()));
        drag.k = 2 * dist * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) / innerHeight;
      }
    } else if (pts.size === 2 && drag) { const [a, b] = [...pts.values()]; drag.d0 = Math.hypot(a.x - b.x, a.y - b.y); drag.os = +drag.t.o[drag.t.s] || drag.os; }
  });
  addEventListener('pointermove', (e) => {
    if (!pts.has(e.pointerId) || !drag) return;
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const t = drag.t, clamp = THREE.MathUtils.clamp;
    if (pts.size >= 2 && drag.d0) {   // pinch: size
      const [a, b] = [...pts.values()];
      t.o[t.s] = +clamp(drag.os * Math.hypot(a.x - b.x, a.y - b.y) / drag.d0, t.smin, t.smax).toFixed(3);
    } else {
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (t.world) { t.o[t.x] = +clamp(drag.ox + dx * drag.k, -t.lim, t.lim).toFixed(3); t.o[t.y] = +clamp(drag.oy - dy * drag.k, -t.lim, t.lim).toFixed(3); }
      else {
        t.o[t.x] = +clamp(drag.ox + dx / innerWidth * 100, -t.lim, t.lim).toFixed(2);
        t.o[t.y] = +clamp(drag.oy + dy / innerHeight * 100, t.ylo ?? -t.lim, t.yhi ?? t.lim).toFixed(2);
      }
    }
    applyLook(editLook || look); placePlates(); showBox(); sendEdit();
  });
  const up = (e) => { pts.delete(e.pointerId); if (!pts.size) drag = null; };
  addEventListener('pointerup', up); addEventListener('pointercancel', up);
  addEventListener('wheel', (e) => {   // scroll: size
    const t = dragTarget(selItem); if (!t) return;
    e.preventDefault();
    const cur = +t.o[t.s] || (t.s === 'size' ? 6 : 1);
    t.o[t.s] = +THREE.MathUtils.clamp(cur * (1 - e.deltaY * 0.001), t.smin, t.smax).toFixed(3);
    applyLook(editLook || look); placePlates(); showBox(); sendEdit();
  }, { passive: false });
  try { parent.postMessage({ type: 'ready' }, location.origin); } catch (e) { /* alone */ }
}

// ---------- go ----------
window.J3D = { scene, v2arm, wheel, tt2, inside, studioStill, CD_MAP, get studio() { return studio; }, get onTable() { return onTable; }, get N() { return N; }, get tweens() { return tweens.size; }, grip, held, swapTo, arm, get carrying() { return carrying; } };
$('credit').textContent = cab.credit;
(async function () {
  try { cabinet = await loadCabinet(); cabinet.visible = showCabinet(); } catch (e) { location.replace('/tv?look=classic'); return; }
  window.J3D_OK = true;
  if (LOOK_SAVED && !editLook) applyLook(LOOK_SAVED);   // bezel, title, places as last time, before the brain answers
  if (lookArrived) $('loading').classList.add('hidden');   // else when the brain's look comes (showState)
  setTimeout(() => $('loading').classList.add('hidden'), 10000);
  if (core.render) { document.body.classList.add('render'); setQualityPick('server'); await setupServerPicture(); serveStream(); serverDiag(); plateWatch(); }
  requestAnimationFrame(frame);
  core.start({
    onReady() {
      $('joinurl').textContent = location.host;
      $('qr').src = '/api/qr?text=' + encodeURIComponent(location.origin + '/');
      loadSelection(0);
    },
    onAlbums(list) {
      if (!list.length || list.length === N) return;
      onTable = null; held.visible = false; spinning = false; buildTray(list);
      if (core.now) swapTo(core.now.song.album_id || core.now.song.id);   // the song that's already playing
    },
    onNow(now) {
      showNowText(now);
      if (!now) return null;
      const id = now.song.album_id || now.song.id, sid = now.song.id;
      if (!discs) return null;
      const job = swapTo(id);
      // the media server drawing for a TV: say when this disc is on the turntable
      if (core.render) { job.then(() => core.post('/api/stream/seated', { id: sid })).catch(() => {}); return job; }
      // a TV watching the media server's picture: the music waits for the disc there too (the picture is a bit behind)
      if (streamShown) return Promise.all([job, seatedThere(sid)]);
      return job;
    },
    onState: showState,
    onKey,
    onTick(pos, dur) {
      $('pos').textContent = core.fmt(pos); $('dur').textContent = core.fmt(dur);
      $('fill').style.transform = `scaleX(${dur ? Math.min(1, pos / dur) : 0})`;   // slid by the graphics chip, no repaint
    },
  });
})();
