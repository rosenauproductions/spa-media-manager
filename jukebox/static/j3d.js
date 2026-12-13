// The 3D jukebox: you look through the cabinet's glass into a real box. Inside, every album is a
// caseless CD standing in a circular tray. When a song comes up, a robot arm puts the last CD
// back, the tray turns to the next album, and the arm lays that CD on the turntable.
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
    book: { x0: -0.13, x1: 0.51, y0: -0.095, y1: 0.205, z: 0.955 },   // in front of the coin slot
    view: { x: 0.19, y: 0.2, z: 0.8, halfH: 0.4 },     // window + selection cards
    close: { x: 0.19, y: 0.4, z: 0.77, halfH: 0.17 },       // while the arm works
    nocards: { x: 0.19, y: 0.37, z: 0.8, halfH: 0.25 },     // card mode off: just the window
    nameplate: { x: 0.19, y: 0.521, z: 0.781, w: 0.2, h: 0.042 },
  },
};
const cab = CABINETS.w412;
const B = cab.box;

// ---------- renderer, scene, camera ----------
const canvas = $('gl');
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'high-performance' });
} catch (e) { location.replace('/tv?look=classic'); throw e; }
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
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
scene.add(key, new THREE.AmbientLight(0x403028, 0.6));

function resize() {
  const w = innerWidth, h = innerHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
addEventListener('resize', resize);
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
const backTex = canvasTex(1024, 512, (g, w, h) => {
  const gr = g.createRadialGradient(w * 0.5, h * 0.35, 20, w * 0.5, h * 0.5, w * 0.7);
  gr.addColorStop(0, '#2d5d8c'); gr.addColorStop(0.55, '#14273f'); gr.addColorStop(1, '#070b12');
  g.fillStyle = gr; g.fillRect(0, 0, w, h);
  g.globalAlpha = 0.12; g.strokeStyle = '#9fd0ff'; g.lineWidth = 2;
  for (let i = 0; i < 24; i++) { g.beginPath(); g.arc(w / 2, h * 1.15, 120 + i * 34, Math.PI * 1.05, Math.PI * 1.95); g.stroke(); }
  g.globalAlpha = 1;
});
const wallMat = new THREE.MeshStandardMaterial({ color: 0x2a1d17, roughness: 0.85, metalness: 0.05 });
const floorMat = new THREE.MeshStandardMaterial({ color: 0x3b3f46, roughness: 0.35, metalness: 0.8 });
function plane(w, h, mat, pos, rot) {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
  m.position.copy(pos); if (rot) m.rotation.set(rot[0], rot[1], rot[2]);
  m.receiveShadow = true; inside.add(m); return m;
}
const mid = new THREE.Vector3((B.x0 + B.x1) / 2, (B.y0 + B.y1) / 2, (B.zf + B.zb) / 2);
plane(W, H, new THREE.MeshBasicMaterial({ map: backTex }), new THREE.Vector3(mid.x, mid.y, B.zb));
plane(W, D, floorMat, new THREE.Vector3(mid.x, B.y0, mid.z), [-Math.PI / 2, 0, 0]);
plane(W, D, wallMat, new THREE.Vector3(mid.x, B.y1, mid.z), [Math.PI / 2, 0, 0]);
plane(D, H, wallMat, new THREE.Vector3(B.x0, mid.y, mid.z), [0, Math.PI / 2, 0]);
plane(D, H, wallMat, new THREE.Vector3(B.x1, mid.y, mid.z), [0, -Math.PI / 2, 0]);
// a warm light strip along the top front edge
const strip = new THREE.Mesh(new THREE.BoxGeometry(W * 0.92, 0.006, 0.01), new THREE.MeshBasicMaterial({ color: 0xffd08a }));
strip.position.set(mid.x, B.y1 - 0.01, B.zf - 0.03); inside.add(strip);
const lamp = new THREE.SpotLight(0xffd9a8, 4.5, 1.4, 1.0, 0.6, 1.0);
lamp.position.set(mid.x + 0.05, B.y1 - 0.015, B.zf - 0.05);
lamp.target.position.set(mid.x, B.y0, mid.z - 0.02);
lamp.castShadow = true; lamp.shadow.mapSize.set(1024, 1024); lamp.shadow.bias = -0.0004;
lamp.shadow.camera.near = 0.02; lamp.shadow.camera.far = 1.2;
inside.add(lamp, lamp.target);
const fill = new THREE.PointLight(0x9cc8ff, 0.6, 0.9);
fill.position.set(mid.x, mid.y, B.zb + 0.06); inside.add(fill);

// ---------- the circular tray of CDs ----------
const RD = 0.048;                      // CD radius (window is ~0.65 wide, so the scale feels right)
const THICK = 0.0024;
const LOAD = Math.PI / 2;              // slot angle (in the world) where the arm takes a disc: right side, facing us
const tray = new THREE.Group();
inside.add(tray);
let ringR = 0.15, N = 0, discs = null, cx = 0, cz = 0, discY = 0;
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
  const m = new THREE.MeshStandardMaterial({ map, metalness: 0.35, roughness: 0.3 });
  m.onBeforeCompile = (sh) => {
    sh.uniforms.gridN = { value: grid };
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nattribute vec2 cell;\nuniform float gridN;')
      .replace('#include <uv_vertex>', '#include <uv_vertex>\n#ifdef USE_MAP\nvMapUv = (vec2(uv.x, 1.0 - uv.y) + cell) / gridN;\n#endif');
  };
  return m;
}
function buildTray(albums) {
  if (discs) { tray.remove(discs); discs.geometry.dispose(); discs.material.dispose(); }
  tray.clear();
  N = albums.length;
  if (!N) return;
  ringR = THREE.MathUtils.clamp((N * 0.0062) / (2 * Math.PI), 0.09, 0.16);
  cx = B.x0 + 0.04 + ringR + RD; cz = B.zb + 0.05 + ringR + RD * 0.2;
  cz = Math.min(cz, B.zf - ringR - RD - 0.02);
  tray.position.set(cx, B.y0, cz);
  // the tray itself: a base plate with a slotted rim
  const base = new THREE.Mesh(new THREE.CylinderGeometry(ringR + RD * 0.6, ringR + RD * 0.7, 0.012, 64), darkSteel);
  base.position.y = 0.006; base.receiveShadow = true; base.castShadow = true; tray.add(base);
  const rim = new THREE.Mesh(new THREE.TorusGeometry(ringR, 0.004, 8, 96), steel);
  rim.rotation.x = Math.PI / 2; rim.position.y = 0.016; tray.add(rim);
  const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.018, 0.022, 0.07, 24), steel);
  hub.position.y = 0.04; hub.castShadow = true; tray.add(hub);
  // discs
  const cell = makeAtlas(N);
  const geo = new THREE.CylinderGeometry(RD, RD, THICK, 40, 1);
  const cells = new Float32Array(N * 2);
  for (let i = 0; i < N; i++) { cells[i * 2] = i % grid; cells[i * 2 + 1] = Math.floor(i / grid); }
  geo.setAttribute('cell', new THREE.InstancedBufferAttribute(cells, 2));
  discs = new THREE.InstancedMesh(geo, discMaterial(atlasTex), N);
  discs.castShadow = true;
  discY = 0.014 + RD;
  for (let i = 0; i < N; i++) setSlot(i, true);
  tray.add(discs);
  placeArmBase(); grip.copy(REST);
  // paint album pictures into the atlas, a few at a time
  let next = 0;
  const pump = () => {
    for (let k = 0; k < 4 && next < N; k++, next++) {
      const i = next, a = albums[i];
      if (a.has_art === false) continue;
      const img = new Image();
      img.onload = () => { atlasCtx.drawImage(img, (i % grid) * cell, Math.floor(i / grid) * cell, cell, cell); atlasTex.needsUpdate = true; };
      img.src = core.art(a.id, 64);
    }
    if (next < N) setTimeout(pump, 120);
  };
  pump();
}
const _m = new THREE.Matrix4(), _q = new THREE.Quaternion(), _p = new THREE.Vector3(), _s = new THREE.Vector3(1, 1, 1);
const slotAngle = (i) => (i / N) * Math.PI * 2;
function slotQuat(theta, out) {
  // disc axis (cylinder Y) along the tray's tangent, so the faces look sideways round the ring
  return out.setFromEuler(new THREE.Euler(Math.PI / 2, theta + Math.PI / 2, 0, 'YXZ'));
}
function setSlot(i, visible) {
  const th = slotAngle(i);
  _p.set(ringR * Math.sin(th), discY, ringR * Math.cos(th));
  slotQuat(th, _q);
  _s.setScalar(visible ? 1 : 0.0001);
  discs.setMatrixAt(i, _m.compose(_p, _q, _s));
  discs.instanceMatrix.needsUpdate = true;
}
// the tray turns so slot i sits at the loading point
const trayAngleFor = (i) => LOAD - slotAngle(i);
function loadPoint(out) {   // world position of a disc sitting in the loading slot
  return out.set(cx + ringR * Math.sin(LOAD), B.y0 + discY, cz + ringR * Math.cos(LOAD));
}

// ---------- turntable ----------
const TT = new THREE.Vector3(B.x1 - 0.1, B.y0, B.zf - 0.17);
const tt = new THREE.Group(); tt.position.copy(TT); inside.add(tt);
const plinth = new THREE.Mesh(new THREE.BoxGeometry(0.13, 0.022, 0.13), new THREE.MeshStandardMaterial({ color: 0x1c1410, roughness: 0.5, metalness: 0.2 }));
plinth.position.y = 0.011; plinth.castShadow = plinth.receiveShadow = true; tt.add(plinth);
const platter = new THREE.Mesh(new THREE.CylinderGeometry(0.052, 0.052, 0.008, 48), steel);
platter.position.y = 0.026; platter.castShadow = true; tt.add(platter);
const mat = new THREE.Mesh(new THREE.CylinderGeometry(0.049, 0.049, 0.002, 48), new THREE.MeshStandardMaterial({ color: 0x111111, roughness: 0.9 }));
mat.position.y = 0.031; platter.add(mat); mat.position.y = 0.005;
const spindle = new THREE.Mesh(new THREE.CylinderGeometry(0.003, 0.003, 0.02, 12), steel);
spindle.position.y = 0.035; tt.add(spindle);
const ON_TT = new THREE.Vector3(TT.x, TT.y + 0.0335, TT.z);
// the laser reader: a small sled beside the platter
const reader = new THREE.Mesh(new THREE.BoxGeometry(0.018, 0.01, 0.06), darkSteel);
reader.position.set(0.075, 0.03, 0); tt.add(reader);
const readerLight = new THREE.Mesh(new THREE.SphereGeometry(0.003, 8, 8), new THREE.MeshBasicMaterial({ color: 0xff3b30 }));
readerLight.position.set(0.075, 0.037, 0.02); tt.add(readerLight);

// ---------- the CD the arm carries / the one on the turntable ----------
const heldGeo = new THREE.CylinderGeometry(RD, RD, THICK, 64, 1);
const heldMat = [steel.clone(), new THREE.MeshStandardMaterial({ color: 0xffffff, metalness: 0.25, roughness: 0.35 }), new THREE.MeshStandardMaterial({ color: 0xd8dde4, metalness: 1, roughness: 0.12 })];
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

// ---------- robot arm ----------
// between the loading slot and the turntable (moved when the tray is built)
const ARM_BASE = new THREE.Vector3(TT.x - 0.08, B.y0, B.zb + 0.09);
const L1 = 0.14, L2 = 0.14, SHOULDER_H = 0.09;
const arm = new THREE.Group(); inside.add(arm);
const armMat = new THREE.MeshStandardMaterial({ color: 0xf2a541, metalness: 0.4, roughness: 0.35 });
const jointMat = new THREE.MeshStandardMaterial({ color: 0x2b2b2e, metalness: 0.7, roughness: 0.35 });
const pedestal = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.032, SHOULDER_H, 24), jointMat);
pedestal.position.copy(ARM_BASE).add(new THREE.Vector3(0, SHOULDER_H / 2, 0)); pedestal.castShadow = true; arm.add(pedestal);
const unitY = new THREE.Vector3(0, 1, 0);
function link(r) { const m = new THREE.Mesh(new THREE.CylinderGeometry(r, r * 0.85, 1, 16), armMat); m.castShadow = true; arm.add(m); return m; }
function joint(r) { const m = new THREE.Mesh(new THREE.SphereGeometry(r, 16, 12), jointMat); m.castShadow = true; arm.add(m); return m; }
const upper = link(0.009), fore = link(0.007), jS = joint(0.014), jE = joint(0.011), jW = joint(0.008);
const claw = new THREE.Group(); arm.add(claw);
const fingerGeo = new THREE.BoxGeometry(0.004, 0.026, 0.01);
const f1 = new THREE.Mesh(fingerGeo, jointMat), f2 = new THREE.Mesh(fingerGeo, jointMat);
claw.add(f1, f2);
function place(mesh, a, b) {
  const d = new THREE.Vector3().subVectors(b, a);
  mesh.position.copy(a).addScaledVector(d, 0.5);
  mesh.scale.set(1, d.length(), 1);
  mesh.quaternion.setFromUnitVectors(unitY, d.normalize());
}
const shoulder = ARM_BASE.clone().add(new THREE.Vector3(0, SHOULDER_H, 0));
function placeArmBase() {
  const lx = cx + ringR;   // loading slot x
  ARM_BASE.set((lx + 0.06 + TT.x) / 2, B.y0, Math.min(cz, TT.z) - 0.1);
  pedestal.position.copy(ARM_BASE).add(new THREE.Vector3(0, SHOULDER_H / 2, 0));
  shoulder.copy(ARM_BASE).add(new THREE.Vector3(0, SHOULDER_H, 0));
  REST.set(ARM_BASE.x - 0.02, B.y0 + 0.14, ARM_BASE.z + 0.08);
}
const armTip = new THREE.Vector3();
let gripOpen = 1;
function solveArm(target) {
  armTip.copy(target);
  const dx = target.x - shoulder.x, dz = target.z - shoulder.z, dy = target.y - shoulder.y;
  const horiz = Math.hypot(dx, dz), dir = new THREE.Vector3(dx / (horiz || 1), 0, dz / (horiz || 1));
  let dist = Math.hypot(horiz, dy);
  dist = Math.min(dist, L1 + L2 - 1e-4);
  const a = Math.atan2(dy, horiz) + Math.acos(THREE.MathUtils.clamp((L1 * L1 + dist * dist - L2 * L2) / (2 * L1 * dist), -1, 1));
  const elbow = shoulder.clone().addScaledVector(dir, Math.cos(a) * L1).add(new THREE.Vector3(0, Math.sin(a) * L1, 0));
  const wrist = target.clone().add(new THREE.Vector3(0, 0.022, 0));
  place(upper, shoulder, elbow); place(fore, elbow, wrist);
  jS.position.copy(shoulder); jE.position.copy(elbow); jW.position.copy(wrist);
  claw.position.copy(target).add(new THREE.Vector3(0, 0.008, 0));
  claw.rotation.y = Math.atan2(dir.x, dir.z) + Math.PI / 2;
  const s = 0.008 + gripOpen * 0.012;
  f1.position.set(-s, 0, 0); f2.position.set(s, 0, 0);
}
const REST = new THREE.Vector3(ARM_BASE.x - 0.02, B.y0 + 0.14, ARM_BASE.z + 0.08);
const grip = REST.clone();
solveArm(grip);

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
const lerpV = (a, b, k) => a.clone().lerp(b, k);
function moveGrip(to, ms, lift = 0) {
  const from = grip.clone();
  return tween(ms, (k) => { grip.copy(lerpV(from, to, k)); grip.y += Math.sin(k * Math.PI) * lift; });
}
const VERT = new THREE.Quaternion(), FLAT = new THREE.Quaternion();
slotQuat(LOAD, VERT);            // a disc in the loading slot, in world terms (tray turned so it's there)
FLAT.identity();
let carrying = false, carryVertical = 1, spinning = false, spinAngle = 0;
let trayAngle = 0;               // tray.rotation.y
function heldFollow() {
  // vertical: hold the top edge; flat: hold the hub from above
  const q = new THREE.Quaternion().slerpQuaternions(FLAT, VERT, carryVertical);
  held.quaternion.copy(q);
  const off = new THREE.Vector3(0, -(RD * carryVertical + 0.004 * (1 - carryVertical)), 0);
  held.position.copy(grip).add(off);
}

let onTable = null;   // album index whose CD is on the turntable
let busy = Promise.resolve();
const albumIndex = (id) => core.albums.findIndex((a) => a.id === id);

function turnTrayTo(i) {
  const target = trayAngleFor(i);
  let delta = ((target - trayAngle) % (Math.PI * 2) + Math.PI * 3) % (Math.PI * 2) - Math.PI;
  const from = trayAngle, ms = 500 + Math.abs(delta) * 700;
  return tween(ms, (k) => { trayAngle = from + delta * k; tray.rotation.y = trayAngle; });
}
const loadIn = () => loadPoint(new THREE.Vector3()).add(new THREE.Vector3(0, RD, 0));
const loadOut = () => loadIn().add(new THREE.Vector3(0.075, 0.02, 0.0));
const aboveTT = () => ON_TT.clone().add(new THREE.Vector3(0, 0.09, 0));
const onTT = () => ON_TT.clone().add(new THREE.Vector3(0, 0.004, 0));

async function putBack() {
  const i = onTable;
  if (i == null) return;
  spinning = false;
  await moveGrip(aboveTT(), 700);
  gripOpen = 1; await moveGrip(onTT(), 380);
  gripOpen = 0; carrying = true; carryVertical = 0;
  await moveGrip(aboveTT(), 350);
  await Promise.all([
    turnTrayTo(i),
    tween(1100, (k) => { carryVertical = k; }),
    moveGrip(loadOut(), 1100, 0.04),
  ]);
  await moveGrip(loadIn(), 450);
  gripOpen = 1; carrying = false; held.visible = false; setSlot(i, true); onTable = null;
  await moveGrip(loadOut(), 350);
}
async function fetchDisc(i, albumId) {
  await turnTrayTo(i);
  await moveGrip(loadIn(), 400);
  setSlot(i, false); setHeldArt(albumId);
  gripOpen = 0; carrying = true; carryVertical = 1; held.visible = true;
  await moveGrip(loadOut(), 450);
  await Promise.all([moveGrip(aboveTT(), 1100, 0.05), tween(1100, (k) => { carryVertical = 1 - k; })]);
  await moveGrip(onTT(), 420);
  gripOpen = 1; carrying = false; onTable = i; spinning = true;
  held.position.copy(ON_TT); held.quaternion.identity();
}
function swapTo(albumId) {
  const i = albumIndex(albumId);
  const job = busy.then(async () => {
    if (i < 0 || !discs) return;
    if (onTable === i) { spinning = true; return; }
    focus(true);
    await putBack();
    await fetchDisc(i, albumId);
    focus(false);
    moveGrip(REST, 700);
  });
  busy = job.catch((e) => console.error('swap', e));
  return job;
}

// ---------- camera: slow sway so the box feels deep; moves closer while the arm works ----------
let camFocus = 0, camFocusTarget = 0, cardsOn = true;
function focus(on) { camFocusTarget = on ? 1 : 0; }
const t0 = performance.now();
let intro = 0;
function placeCamera(now, dt) {
  camFocus += (camFocusTarget - camFocus) * Math.min(1, dt * 1.6);
  intro = Math.min(1, intro + dt / 3.5);
  const a = cardsOn ? cab.view : cab.nocards, b = cab.close, k = ease(camFocus);
  const tx = a.x + (b.x - a.x) * k, ty = a.y + (b.y - a.y) * k, tz = a.z + (b.z - a.z) * k;
  const halfH = a.halfH + (b.halfH - a.halfH) * k;
  const dist = halfH / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * (1 + (1 - ease(intro)) * 1.6);
  const t = (now - t0) / 1000;
  const sway = 1 - k * 0.6;
  camera.position.set(tx + Math.sin(t * 0.11) * 0.07 * sway, ty + Math.sin(t * 0.07) * 0.035 * sway, tz + dist);
  camera.lookAt(tx, ty, tz - 0.1);
}

// ---------- the selection book (title cards that flip) ----------
const BK = cab.book;
const PW = (BK.x1 - BK.x0) / 2, PH = BK.y1 - BK.y0;
const book = new THREE.Group(); scene.add(book);
const bezel = new THREE.Mesh(new THREE.BoxGeometry(PW * 2 + 0.03, PH + 0.03, 0.016), new THREE.MeshStandardMaterial({ color: 0xc9ced4, metalness: 0.95, roughness: 0.18 }));
bezel.position.set((BK.x0 + BK.x1) / 2, (BK.y0 + BK.y1) / 2, BK.z - 0.006); book.add(bezel);
const PAGE_W = 1024, PAGE_H = Math.round(1024 * PH / PW);
let selection = null, cardSel = -1;
function drawPage(g, cards, side, sel) {
  g.fillStyle = '#efe4c8'; g.fillRect(0, 0, PAGE_W, PAGE_H);
  const head = 70;
  g.fillStyle = '#7a1c14'; g.fillRect(0, 0, PAGE_W, head);
  g.fillStyle = '#f7e9c6'; g.font = '600 38px "Space Grotesk", Roboto, sans-serif'; g.textBaseline = 'middle';
  if (sel) {
    const text = side === 0 ? sel.name.toUpperCase() : `PAGE ${sel.page + 1} OF ${sel.pages}`;
    g.textAlign = side === 0 ? 'left' : 'right';
    g.fillText(text, side === 0 ? 28 : PAGE_W - 28, head / 2 + 2);
  }
  const rows = 5, rh = (PAGE_H - head - 16) / rows;
  for (let r = 0; r < rows; r++) {
    const idx = side * 5 + r, c = cards[idx], y = head + 8 + r * rh;
    g.fillStyle = idx === cardSel ? '#ffd27a' : '#fbf5e6';
    g.fillRect(14, y + 6, PAGE_W - 28, rh - 12);
    g.fillStyle = '#b3241a'; g.fillRect(14, y + 6, PAGE_W - 28, 5); g.fillRect(14, y + rh - 11, PAGE_W - 28, 5);
    g.fillStyle = '#1b1b1b'; g.beginPath(); g.arc(70, y + rh / 2, 36, 0, Math.PI * 2); g.fill();
    g.fillStyle = '#f2a541'; g.textAlign = 'center'; g.font = '700 40px "Space Grotesk", Roboto, sans-serif';
    g.fillText(String(idx + 1), 70, y + rh / 2 + 2);
    if (!c) continue;
    g.textAlign = 'left'; g.fillStyle = '#1b1b1b';
    g.font = '700 40px "Space Grotesk", Roboto, sans-serif';
    g.fillText(clip(g, c.song.title, PAGE_W - 160), 128, y + rh / 2 - 18);
    g.fillStyle = '#5d4a3a'; g.font = '500 30px "Space Grotesk", Roboto, sans-serif';
    g.fillText(clip(g, [c.song.artist, c.song.album].filter(Boolean).join(' · '), PAGE_W - 160), 128, y + rh / 2 + 24);
  }
}
function clip(g, text, w) {
  text = text || '';
  if (g.measureText(text).width <= w) return text;
  while (text.length > 1 && g.measureText(text + '…').width > w) text = text.slice(0, -1);
  return text + '…';
}
function pageCanvas() { const c = document.createElement('canvas'); c.width = PAGE_W; c.height = PAGE_H; return c; }
function pageMesh(tex) {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(PW, PH), new THREE.MeshBasicMaterial({ map: tex }));
  return m;
}
const pages = [0, 1].map(() => { const c = pageCanvas(); const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return { c, t }; });
const left = pageMesh(pages[0].t), right = pageMesh(pages[1].t);
left.position.set(BK.x0 + PW / 2, BK.y0 + PH / 2, BK.z + 0.003);
right.position.set(BK.x0 + PW * 1.5, BK.y0 + PH / 2, BK.z + 0.003);
book.add(left, right);
const spineLine = new THREE.Mesh(new THREE.BoxGeometry(0.006, PH, 0.006), steel);
spineLine.position.set(BK.x0 + PW, BK.y0 + PH / 2, BK.z + 0.006); book.add(spineLine);
// the turning leaf: pivots on the spine, front = old page, back = new page
const leafPivot = new THREE.Group(); leafPivot.position.set(BK.x0 + PW, BK.y0 + PH / 2, BK.z + 0.008); book.add(leafPivot);
const leafA = { c: pageCanvas() }, leafB = { c: pageCanvas() };
leafA.t = new THREE.CanvasTexture(leafA.c); leafB.t = new THREE.CanvasTexture(leafB.c);
leafA.t.colorSpace = leafB.t.colorSpace = THREE.SRGBColorSpace;
const leafFront = pageMesh(leafA.t), leafBack = pageMesh(leafB.t);
leafFront.position.x = PW / 2; leafBack.position.x = PW / 2; leafBack.rotation.y = Math.PI; leafBack.position.z = -0.0005;
const leaf = new THREE.Group(); leaf.add(leafFront, leafBack); leafPivot.add(leaf); leaf.visible = false;
// a glass sheet over the cards
const bookGlass = new THREE.Mesh(new THREE.PlaneGeometry(PW * 2, PH), new THREE.MeshPhysicalMaterial({ color: 0xffffff, transparent: true, opacity: 0.08, roughness: 0.05, metalness: 0, clearcoat: 1 }));
bookGlass.position.set(BK.x0 + PW, BK.y0 + PH / 2, BK.z + 0.03); book.add(bookGlass);

function paint(target, cards, side, sel) { drawPage(target.c.getContext('2d'), cards, side, sel); target.t.needsUpdate = true; }
let flipping = false;
async function showSelection(sel, dir) {
  const old = selection;
  selection = sel;
  const cards = sel.cards;
  if (!old || flipping) {
    paint(pages[0], cards, 0, sel); paint(pages[1], cards, 1, sel); return;
  }
  flipping = true;
  const fwd = dir >= 0;
  if (fwd) {
    // the right page lifts and turns left: its front is the old right page, its back the new left page
    paint(leafA, old.cards, 1, old); paint(leafB, cards, 0, sel); paint(pages[1], cards, 1, sel);
    leafFront.position.x = PW / 2; leafBack.position.x = PW / 2; leaf.rotation.y = 0;
  } else {
    paint(leafA, old.cards, 0, old); paint(leafB, cards, 1, sel); paint(pages[0], cards, 0, sel);
    leafFront.position.x = -PW / 2; leafBack.position.x = -PW / 2; leaf.rotation.y = 0;
  }
  leaf.visible = true;
  await tween(650, (k) => { leaf.rotation.y = (fwd ? -1 : 1) * Math.PI * k; leaf.position.z = Math.sin(k * Math.PI) * 0.02; });
  leaf.visible = false;
  if (fwd) paint(pages[0], cards, 0, sel); else paint(pages[1], cards, 1, sel);
  flipping = false;
}
async function loadSelection(dir) {
  try { const s = await core.api('/api/selection'); await showSelection(s, dir); } catch (e) { /* later */ }
}
function repaintCards() { if (selection) { paint(pages[0], selection.cards, 0, selection); paint(pages[1], selection.cards, 1, selection); } }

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
  $('why').textContent = now.why === 'picked' ? 'NOW PLAYING' + (now.by ? ' · PICKED BY ' + now.by.toUpperCase() : '') : 'NOW PLAYING · SHUFFLE';
}
let lastV = null;
let shownName = null;
function showState(st) {
  if (st.name !== shownName) { shownName = st.name; setName(st.name); }
  const ol = $('upnext'); ol.innerHTML = '';
  (st.line || []).slice(0, 4).forEach((r) => {
    const li = document.createElement('li');
    const b = document.createElement('b'); b.textContent = r.song.title;
    const sp = document.createElement('span'); sp.textContent = r.name ? ' · ' + r.name : '';
    li.append(b, sp); ol.appendChild(li);
  });
  if (!ol.children.length) { const li = document.createElement('li'); li.textContent = 'Shuffle. Pick something!'; ol.appendChild(li); }
  const d = st.display || {};
  cardsOn = d.cards !== false; book.visible = cardsOn;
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
function frame(now) {
  requestAnimationFrame(frame);
  if (document.hidden) return;
  runTweens(now);
  const dt = Math.min(0.05, (now - (lastFrame || now)) / 1000); lastFrame = now;
  if (carrying) heldFollow();
  if (spinning && held.visible) { spinAngle += dt * 8; held.rotation.set(0, spinAngle, 0); platter.rotation.y = spinAngle; }
  readerLight.material.color.set(spinning && !core.audio.paused ? 0xff3b30 : 0x441010);
  solveArm(grip);
  placeCamera(now, dt);
  renderer.render(scene, camera);
}

// ---------- go ----------
window.J3D = { get onTable() { return onTable; }, get N() { return N; }, get tweens() { return tweens.size; }, grip, held, swapTo, get carrying() { return carrying; } };
$('credit').textContent = cab.credit;
(async function () {
  try { await loadCabinet(); } catch (e) { location.replace('/tv?look=classic'); return; }
  window.J3D_OK = true;
  $('loading').classList.add('hidden');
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
      const id = now.song.album_id || now.song.id;
      return discs ? swapTo(id) : null;
    },
    onState: showState,
    onKey,
    onTick(pos, dur) {
      $('pos').textContent = core.fmt(pos); $('dur').textContent = core.fmt(dur);
      $('fill').style.width = dur ? Math.min(100, 100 * pos / dur) + '%' : '0';
    },
  });
})();
