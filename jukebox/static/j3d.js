// The 3D jukebox: you look through the cabinet's glass into a real box. Inside, every album is a
// caseless CD standing on edge in a carousel at the back. When a song comes up, a C-shaped
// grabber puts the last CD back, the carousel turns to the next album, and the grabber lifts that
// CD out, swings it forward and lays it flat on the turntable in front.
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
    view: { x: 0.19, y: 0.2, z: 0.8, halfH: 0.4, elev: 0 },     // window + selection cards
    close: { x: 0.19, y: 0.35, z: 0.6, halfH: 0.19, elev: 0.32, yaw: 0.42 },   // while the arm works: look down into the box
    nocards: { x: 0.19, y: 0.36, z: 0.72, halfH: 0.22, elev: 0.16 },     // card mode off: just the window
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

// ---------- the carousel of CDs (at the back, like the real machines) ----------
// Caseless CDs stand on edge round a ring that turns on a vertical post. Big collections get a
// second ring stacked on the first (~200 discs a ring), so 300+ albums all have a place.
const RD = 0.048;                      // CD radius (window is ~0.65 wide, so the scale feels right)
const THICK = 0.0024;
const LOAD = 0;                        // the pick-up slot: front of the ring, facing the turntable
const TIER_H = RD * 2 + 0.03;          // height of one ring, shelf included
const RING_MAX = 0.107;                // what fits between the back wall and the mechanism
const PER_TIER = Math.floor((2 * Math.PI * RING_MAX) / 0.0034);
const tray = new THREE.Group();
inside.add(tray);
let ringR = 0.1, N = 0, per = 1, tiers = 1, discs = null, cx = 0, cz = 0, discY = 0;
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
  const m = new THREE.MeshStandardMaterial({ map, metalness: 0.05, roughness: 0.5 });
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
const discEdge = new THREE.MeshStandardMaterial({ color: 0x7d838b, metalness: 0.6, roughness: 0.4 });
// ---------- turntable: in front of the carousel ----------
const TT = new THREE.Vector3(mid.x, B.y0, B.zf - 0.075);
const ON_TT = new THREE.Vector3(TT.x, TT.y + 0.0335, TT.z);
// the mechanism's pivot sits between the carousel and the turntable
const LT = 0.065;                                       // pivot → disc centre when the disc is on the turntable
const PIV = new THREE.Vector3(TT.x, ON_TT.y + 0.004, TT.z - LT);
const SLOT_Z = PIV.z - RD - 0.006;                      // the front edge of the ring clears the pivot

function buildTray(albums) {
  if (discs) { tray.remove(discs); discs.geometry.dispose(); discs.material[1].dispose(); }
  tray.clear();
  N = albums.length;
  if (!N) return;
  tiers = N > PER_TIER ? 2 : 1;
  per = Math.ceil(N / tiers);
  ringR = THREE.MathUtils.clamp((per * 0.0062) / (2 * Math.PI), 0.07, RING_MAX);
  cx = TT.x; cz = SLOT_Z - ringR;
  tray.position.set(cx, B.y0, cz);
  // the post, and a slotted shelf for each ring
  const post = new THREE.Mesh(new THREE.CylinderGeometry(0.016, 0.02, TIER_H * tiers + 0.02, 24), steel);
  post.position.y = (TIER_H * tiers + 0.02) / 2; post.castShadow = true; tray.add(post);
  for (let t = 0; t < tiers; t++) {
    const y = t * TIER_H;
    const base = new THREE.Mesh(new THREE.CylinderGeometry(ringR + RD * 0.6, ringR + RD * 0.7, 0.012, 64), darkSteel);
    base.position.y = y + 0.006; base.receiveShadow = true; base.castShadow = true; tray.add(base);
    const rim = new THREE.Mesh(new THREE.TorusGeometry(ringR, 0.004, 8, 96), steel);
    rim.rotation.x = Math.PI / 2; rim.position.y = y + 0.016; tray.add(rim);
    const comb = new THREE.Mesh(new THREE.TorusGeometry(ringR - RD * 0.55, 0.003, 6, 96), steel);  // keeps the tops apart
    comb.rotation.x = Math.PI / 2; comb.position.y = y + 0.014 + RD * 1.55; tray.add(comb);
  }
  // discs
  const cell = makeAtlas(N);
  const geo = new THREE.CylinderGeometry(RD, RD, THICK, 40, 1);
  const cells = new Float32Array(N * 2);
  for (let i = 0; i < N; i++) { cells[i * 2] = i % grid; cells[i * 2 + 1] = Math.floor(i / grid); }
  geo.setAttribute('cell', new THREE.InstancedBufferAttribute(cells, 2));
  const cap = discMaterial(atlasTex);
  discs = new THREE.InstancedMesh(geo, [discEdge, cap, cap], N);
  discs.castShadow = true;
  discY = 0.014 + RD;
  for (let i = 0; i < N; i++) setSlot(i, true);
  tray.add(discs);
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
const tierOf = (i) => Math.floor(i / per);
const slotAngle = (i) => ((i % per) + tierOf(i) * 0.5) / per * Math.PI * 2;
function slotQuat(theta, out) {
  // disc axis (cylinder Y) along the ring's tangent: discs stand on edge, like spokes
  return out.setFromEuler(new THREE.Euler(Math.PI / 2, theta + Math.PI / 2, 0, 'YXZ'));
}
function setSlot(i, visible) {
  const th = slotAngle(i);
  _p.set(ringR * Math.sin(th), tierOf(i) * TIER_H + discY, ringR * Math.cos(th));
  slotQuat(th, _q);
  _s.setScalar(visible ? 1 : 0.0001);
  discs.setMatrixAt(i, _m.compose(_p, _q, _s));
  discs.instanceMatrix.needsUpdate = true;
}
// the tray turns so slot i sits at the pick-up point
const trayAngleFor = (i) => LOAD - slotAngle(i);
function loadPoint(i, out) {   // world position of disc i once its slot is at the front
  return out.set(cx + ringR * Math.sin(LOAD), B.y0 + tierOf(i) * TIER_H + discY, cz + ringR * Math.cos(LOAD));
}

const tt = new THREE.Group(); tt.position.copy(TT); inside.add(tt);
const plinth = new THREE.Mesh(new THREE.BoxGeometry(0.13, 0.022, 0.13), new THREE.MeshStandardMaterial({ color: 0x1c1410, roughness: 0.5, metalness: 0.2 }));
plinth.position.y = 0.011; plinth.castShadow = plinth.receiveShadow = true; tt.add(plinth);
const platter = new THREE.Mesh(new THREE.CylinderGeometry(0.052, 0.052, 0.008, 48), steel);
platter.position.y = 0.026; platter.castShadow = true; tt.add(platter);
const mat = new THREE.Mesh(new THREE.CylinderGeometry(0.049, 0.049, 0.002, 48), new THREE.MeshStandardMaterial({ color: 0x111111, roughness: 0.9 }));
mat.position.y = 0.031; platter.add(mat); mat.position.y = 0.005;
const spindle = new THREE.Mesh(new THREE.CylinderGeometry(0.003, 0.003, 0.02, 12), steel);
spindle.position.y = 0.035; tt.add(spindle);
// the laser reader: a small sled beside the platter
const reader = new THREE.Mesh(new THREE.BoxGeometry(0.018, 0.01, 0.06), darkSteel);
reader.position.set(0.075, 0.03, 0); tt.add(reader);
const readerLight = new THREE.Mesh(new THREE.SphereGeometry(0.003, 8, 8), new THREE.MeshBasicMaterial({ color: 0xff3b30 }));
readerLight.position.set(0.075, 0.037, 0.02); tt.add(readerLight);

// ---------- the CD in the grabber / the one on the turntable ----------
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

// ---------- the transfer arm ----------
// Like the real changers: a C-shaped grabber closes on the disc's edge from both sides, lifts it
// out of its slot, swings it forward over the pivot, and rolls it flat onto the turntable.
// Two axes at the pivot: swing (round a left-right axle) and roll (round the arm itself);
// the arm slides in and out to reach the upper ring.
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
let trayAngle = 0;               // tray.rotation.y
function heldFollow() { held.quaternion.copy(discQ); held.position.copy(grip); }

let onTable = null;   // album index whose CD is on the turntable
let busy = Promise.resolve();
const albumIndex = (id) => core.albums.findIndex((a) => a.id === id);

function turnTrayTo(i) {
  const target = trayAngleFor(i);
  let delta = ((target - trayAngle) % (Math.PI * 2) + Math.PI * 3) % (Math.PI * 2) - Math.PI;
  const from = trayAngle, ms = 500 + Math.abs(delta) * 700;
  return tween(ms, (k) => { trayAngle = from + delta * k; tray.rotation.y = trayAngle; });
}

async function putBack() {
  const i = onTable;
  if (i == null) return;
  spinning = false;
  held.rotation.set(0, 0, 0);
  await moveArm(TT_POSE, 600);
  await setGrip(0); carrying = true;
  await Promise.all([turnTrayTo(i), moveArm(slotPose(i), 1500)]);
  await setGrip(1); carrying = false; held.visible = false; setSlot(i, true); onTable = null;
}
async function fetchDisc(i, albumId) {
  if (arm.r > 0.01 || Math.abs(arm.a - waitPose(i).a) > 0.01) await moveArm(waitPose(i), 600);
  await turnTrayTo(i);
  await moveArm(slotPose(i), 450);
  await setGrip(0);
  setSlot(i, false); setHeldArt(albumId); carrying = true; held.visible = true; heldFollow();
  await moveArm(TT_POSE, 1600);
  await setGrip(1); carrying = false; onTable = i; spinning = true;
  held.position.copy(ON_TT); held.quaternion.identity();
  await moveArm(REST_POSE, 500);
}
function swapTo(albumId) {
  const i = albumIndex(albumId);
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
  const e = a.elev + (b.elev - a.elev) * k, yw = (a.yaw || 0) + ((b.yaw || 0) - (a.yaw || 0)) * k;
  camera.position.set(tx + Math.sin(yw) * Math.cos(e) * dist + Math.sin(t * 0.11) * 0.07 * sway,
    ty + Math.sin(e) * dist + Math.sin(t * 0.07) * 0.035 * sway, tz + Math.cos(yw) * Math.cos(e) * dist);
  camera.lookAt(tx, ty, tz - 0.1 * (1 - k));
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
  if (spinning && held.visible) { spinAngle += dt * 8; held.rotation.set(0, spinAngle, 0); platter.rotation.y = spinAngle; }
  readerLight.material.color.set(spinning && !core.audio.paused ? 0xff3b30 : 0x441010);
  poseArm();
  if (carrying) heldFollow();
  placeCamera(now, dt);
  renderer.render(scene, camera);
}

// ---------- go ----------
window.J3D = { get onTable() { return onTable; }, get N() { return N; }, get tweens() { return tweens.size; }, grip, held, swapTo, arm, get carrying() { return carrying; } };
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
