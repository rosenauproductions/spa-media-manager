// The owner's look editor: a live preview of the TV (the real 3D page in preview mode), tap an item to
// see only its settings, drag / pinch on the preview to move / size it. Saves by itself.
(function () {
  const $ = (id) => document.getElementById(id);
  async function api(path, opts = {}) {
    const r = await fetch(path, { credentials: 'same-origin', ...opts, headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) } });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(body.detail || r.statusText); e.status = r.status; throw e; }
    return body;
  }
  const post = (p, b) => api(p, { method: 'POST', body: JSON.stringify(b || {}) });
  function toast(m) { const t = $('toast'); t.textContent = m; t.classList.remove('hidden'); clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.add('hidden'), 2600); }

  // ---------- every setting, grouped by the item it changes ----------
  const R = (k, label, min, max, step, d, fmt) => ({ k, label, type: 'range', min, max, step, d, fmt });
  const C = (k, label, d) => ({ k, label, type: 'check', d });
  const S = (k, label, opts, d) => ({ k, label, type: 'select', opts, d });
  const K = (k, label, d) => ({ k, label, type: 'color', d });
  const T = (k, label, d) => ({ k, label, type: 'text', d });
  const pct = (v) => Math.round(v * 100) + '%', mm = (v) => Math.round(v * 1000) + ' mm', deg = (v) => Math.round(v) + '°';
  const place = (item) => [R(`place.${item}.x`, 'Left / right', -100, 100, 0.5, 0), R(`place.${item}.y`, 'Up / down', -100, 100, 0.5, 0), R(`place.${item}.s`, 'Size', 0.4, 2.5, 0.05, 1, pct)];
  const ITEMS = {
    view: { name: 'Camera and room', note: 'Where you look from, the lights and the cabinet.', fields: [
      R('tilt', 'Look down from above', 0, 40, 1, 10, deg), R('side', 'Look from the side', -35, 35, 1, 0, deg), R('zoom', 'Zoom', 0.6, 1.6, 0.01, 1, pct), R('lift', 'Move the view up / down', -0.2, 0.2, 0.005, 0),
      S('lights', 'Light show', [['bubbler', 'Bubble tubes'], ['christmas', 'Christmas'], ['neon', 'Neon'], ['classic', 'Classic warm'], ['dim', 'Dim']], 'bubbler'),
      C('snow', 'Falling snow', false), C('body', 'Show the 3D jukebox cabinet', true),
      S('changer', 'Disc changer', [['v2', 'Upright wheel (version 2)'], ['v1', 'Track loop (version 1)']], 'v2'),
      R('light.bright', 'Overall brightness', 0.3, 2.5, 0.05, 1, pct), R('light.room', 'Room light', 0, 3, 0.05, 1, pct), R('light.lamp', 'Lamp inside', 0, 3, 0.05, 1, pct),
      R('light.color', 'Coloured light from the tubes', 0, 3, 0.05, 1, pct), R('light.glow', 'Glow (media server picture)', 0, 4, 0.1, 1, pct), R('light.speed', 'Colour change speed', 0, 5, 0.1, 1, pct)] },
    bezel: { name: 'Flat bezel', note: 'A flat frame round the 3D. With it on, the cabinet is hidden and the cards lie flat.', fields: [
      C('bezel.on', 'Show the bezel', false), K('bezel.color', 'Frame colour', '#1a1a1e'), K('bezel.edge', 'Edge line colour', '#c8c8d0'),
      R('bezel.side', 'Sides', 0, 20, 0.25, 3), R('bezel.top', 'Top', 0, 30, 0.25, 12), R('bezel.bottom', 'Bottom', 0, 40, 0.25, 17),
      R('bezel.tabw', 'Top tab width (0 = none)', 0, 80, 0.5, 38), R('bezel.tabd', 'Top tab depth', 0, 25, 0.25, 8), R('bezel.round', 'Round corners', 0, 10, 0.25, 2), R('bezel.line', 'Edge line thickness', 0, 20, 0.5, 4)] },
    title: { name: 'Title', note: 'Drag it on the picture to move it.', fields: [
      C('title.on', 'Show the title', false), T('title.text', 'Text (blank = the jukebox name)', ''), K('title.color', 'Colour', '#f3e2b8'),
      R('title.size', 'Size', 2, 20, 0.25, 6), R('title.x', 'Left / right', -50, 50, 0.25, 0), R('title.y', 'Up / down', -20, 100, 0.25, 0)] },
    changer: { name: 'Disc changer', note: 'Drag it to move it; pinch or scroll for CD size. It stays inside the cabinet.', fields: [
      C('vplate', 'Recorded carousel (best picture, smooth on any TV)', false), { type: 'plate' },
      R('rig.s', 'CD size', 0.4, 1.6, 0.01, 1, pct), R('rig.w', 'Wheel size', 0.6, 1.2, 0.01, 1, pct), R('rig.back', 'Push the wheel back from the turntable', 0, 0.15, 0.002, 0, mm),
      R('rig.sink', 'Sink the wheel under the floor', 0, 0.12, 0.002, 0, mm), R('rig.x', 'Left / right', -0.3, 0.3, 0.005, 0, mm), R('rig.y', 'Up / down', -0.3, 0.3, 0.005, 0, mm), R('rig.z', 'Forward / back', -0.3, 0.3, 0.005, 0, mm)] },
    arch: { name: 'Arch tube', note: 'A round bubble tube over the wheel. With it on, the square tube is gone.', fields: [
      R('tube.arch', 'Arch size (0 = none)', 0, 100, 1, 0), R('tube.athick', 'Arch thickness', 0.3, 3, 0.05, 1, pct),
      R('tube.bubbles', 'Number of bubbles', 0, 150, 1, 34), R('tube.bsize', 'Bubble size', 0.3, 3, 0.05, 1, pct), R('tube.bspeed', 'Bubble speed', 0.2, 4, 0.05, 1, pct)] },
    tubes: { name: 'Bubble tubes', note: 'The square tube round the window (hidden while the arch is on).', fields: [
      R('tube.size', 'Tube thickness', 0.3, 3, 0.05, 1, pct), R('tube.inset', 'In from the sides', 0, 0.12, 0.002, 0.04), R('tube.low', 'Bottom height', -0.1, 0.15, 0.005, 0),
      R('tube.back', 'How far back through the case', 0, 1, 0.05, 1, pct), R('tube.lean', 'Lean of the sides', -20, 20, 1, 0, deg),
      R('tube.bubbles', 'Number of bubbles', 0, 150, 1, 34), R('tube.bsize', 'Bubble size', 0.3, 3, 0.05, 1, pct), R('tube.bspeed', 'Bubble speed', 0.2, 4, 0.05, 1, pct)] },
    cards: { name: 'Selection cards', note: 'Drag to move, pinch or scroll to size.', fields: [
      C('ov.on', 'Flat cards the TV tilts (sharper, faster)', false), C('ov.flat', 'Straight on (no 3D angle)', false),
      R('ov.tilt', 'Tilt back', -60, 60, 1, 25, deg), R('ov.turn', 'Turn sideways', -60, 60, 1, 0, deg), R('ov.depth', '3D depth (smaller = stronger)', 200, 3000, 50, 900), ...place('cards')] },
    now: { name: 'Now playing', fields: place('now') },
    next: { name: 'Up next', fields: place('next') },
    join: { name: 'Pick from your phone', fields: place('join') },
    window: { name: 'Streamed window', note: 'Only when the media server sends just the window: the video and the cabinet picture round it.', fields: [
      ...place('window').map((f) => ({ ...f, label: 'Window ' + f.label.toLowerCase() })), ...place('front').map((f) => ({ ...f, label: 'Cabinet picture ' + f.label.toLowerCase() }))] },
    effects: { name: 'Heavy effects', note: 'Untick to switch off on a TV that draws the 3D itself, to see what slows it down. Only works with "Draw the 3D on the media server" off (Owner → TV & server); the media server keeps them all.', fields: [
      ['scene', 'Everything else in 3D (untick to test only the arm, the turntable and one disc)'], ['wheel', 'The carousel of discs (untick to test just the arm, turntable and one disc)'], ['show', 'Light show'], ['bubbles', 'Bubbles'], ['glow', 'Glow spots'], ['lights', 'Coloured lights'], ['shadows', 'Shadows'], ['shine', 'Shiny metal and rainbow reflections'], ['spin', 'Spinning record'], ['snow', 'Snow']]
      .map(([k, label]) => ({ k: 'off.' + k, label, type: 'check', d: false, invert: true })) },
  };

  // ---------- the look being edited ----------
  let look = {}, sel = 'view', saveT = 0, pvReady = false;
  const get = (path) => path.split('.').reduce((o, k) => (o == null ? undefined : o[k]), look);
  function set(path, v) {
    const ks = path.split('.'); let o = look;
    for (const k of ks.slice(0, -1)) { if (typeof o[k] !== 'object' || o[k] == null) o[k] = {}; o = o[k]; }
    o[ks[ks.length - 1]] = v;
  }
  function toPreview() { if (pvReady) $('pv').contentWindow.postMessage({ type: 'look', look }, location.origin); }
  function changed() {
    toPreview();
    $('saved').textContent = 'Saving…';
    clearTimeout(saveT);
    saveT = setTimeout(async () => {
      try { const s = await post('/api/admin/settings', { look }); $('saved').textContent = 'Saved'; if (s && s.look && s.look.changer !== look.changer) look.changer = s.look.changer; }
      catch (e) { $('saved').textContent = 'Not saved: ' + e.message; }
    }, 450);
  }

  // ---------- the panel: only the picked item's settings ----------
  function showItem(item) {
    sel = ITEMS[item] ? item : 'view';
    const it = ITEMS[sel];
    $('p-title').textContent = it.name; $('p-note').textContent = it.note || '';
    document.querySelectorAll('#chips button').forEach((b) => b.classList.toggle('on', b.dataset.i === sel));
    const box = $('p-fields'); box.innerHTML = '';
    for (const f of it.fields) box.appendChild(field(f));
    if (pvReady) $('pv').contentWindow.postMessage({ type: 'select', item: sel }, location.origin);
  }
  function field(f) {
    if (f.type === 'plate') return platePanel();
    const cur = get(f.k), v = cur === undefined ? f.d : cur;
    if (f.type === 'check') {
      const l = document.createElement('label'); l.className = 'chk';
      const i = document.createElement('input'); i.type = 'checkbox'; i.checked = f.invert ? !v : !!v;
      i.onchange = () => { set(f.k, f.invert ? !i.checked : i.checked); changed(); };
      l.append(i, document.createTextNode(' ' + f.label)); return l;
    }
    const l = document.createElement('label'); l.className = 'f';
    const lab = document.createElement('div'); lab.className = 'lab';
    const name = document.createElement('span'); name.textContent = f.label;
    const val = document.createElement('span'); val.className = 'val';
    lab.append(name, val); l.appendChild(lab);
    let i;
    if (f.type === 'select') {
      i = document.createElement('select');
      for (const [k, t] of f.opts) { const o = document.createElement('option'); o.value = k; o.textContent = t; i.appendChild(o); }
      i.value = v; i.onchange = () => { set(f.k, i.value); changed(); };
    } else if (f.type === 'color') {
      i = document.createElement('input'); i.type = 'color'; i.value = v || f.d; i.oninput = () => { set(f.k, i.value); changed(); };
    } else if (f.type === 'text') {
      i = document.createElement('input'); i.type = 'text'; i.maxLength = 40; i.value = v || ''; i.oninput = () => { set(f.k, i.value); changed(); };
    } else {
      i = document.createElement('input'); i.type = 'range'; i.min = f.min; i.max = f.max; i.step = f.step; i.value = v;
      const show = () => { const n = +i.value; val.textContent = f.fmt ? f.fmt(n) : String(+n.toFixed(3)); };
      i.oninput = () => { set(f.k, +i.value); show(); changed(); }; show();
      i.dataset.k = f.k;
    }
    l.appendChild(i); return l;
  }
  // the recorded carousel: the media server films the wheel once in top quality; the TV plays that film and
  // draws only the arm, turntable and disc live
  function platePanel() {
    const box = document.createElement('div'); box.className = 'platebox';
    const msg = document.createElement('p'); msg.className = 'small dim';
    const go = document.createElement('button'); go.className = 'ghost'; go.textContent = 'Record it again';
    go.onclick = async () => { try { await api('/api/admin/plate/make', { method: 'POST', body: '{}' }); toast('Recording started on the media server'); poll(); } catch (e) { toast(e.message); } };
    box.append(msg, go);
    async function poll() {
      if (!box.isConnected) return;
      let i; try { i = await api('/api/plate'); } catch (e) { msg.textContent = 'Can\'t reach the jukebox: ' + e.message; setTimeout(poll, 8000); return; }
      const when = i.at ? new Date(i.at * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '';
      msg.textContent = i.making ? 'Recording on the media server' + (i.progress ? ': ' + i.progress : '…') + ' It takes a few minutes; the TV keeps the old one until then.'
        : i.error && !i.files.idle ? 'Recording failed: ' + i.error
        : i.files.idle ? `Recorded ${when}${i.stale ? '. The look has changed since; it records again by itself while this is on.' : '.'}` + (i.error ? ' Last try failed: ' + i.error : '')
        : 'Not recorded yet. Switch it on (or tap Record) and the media server makes it; the media server drawing must be able to start.';
      go.disabled = !!i.making;
      setTimeout(poll, i.making ? 3000 : 8000);   // keeps watching while this panel is open
    }
    setTimeout(poll, 0);   // once the panel is on the page
    return box;
  }
  $('p-reset').onclick = () => {
    for (const f of ITEMS[sel].fields) if (f.k) set(f.k, f.d);
    changed(); showItem(sel);
  };

  // ---------- the preview ----------
  function fitStage() {
    const st = document.querySelector('.stage'), w = st.clientWidth;
    $('pv').style.transform = `scale(${w / 1280})`;
  }
  addEventListener('resize', fitStage);
  addEventListener('message', (e) => {
    if (e.origin !== location.origin) return;
    const d = e.data || {};
    if (d.type === 'ready') { pvReady = true; toPreview(); $('pv').contentWindow.postMessage({ type: 'select', item: sel }, location.origin); }
    if (d.type === 'select') showItem(d.item);
    if (d.type === 'look' && d.look) {   // dragged or pinched on the preview
      look = d.look; changed();
      clearTimeout(showItem.t); showItem.t = setTimeout(() => showItem(sel), 120);   // the sliders follow
    }
  });

  async function start() {
    let s;
    try { s = await api('/api/admin/settings'); }
    catch (e) { if (e.status === 401) { $('login').classList.remove('hidden'); $('saved').textContent = ''; return; } throw e; }
    $('login').classList.add('hidden'); $('ed').classList.remove('hidden');
    look = s.look || {};
    const chips = $('chips');
    chips.innerHTML = '';
    for (const [k, it] of Object.entries(ITEMS)) { const b = document.createElement('button'); b.textContent = it.name; b.dataset.i = k; b.onclick = () => showItem(k); chips.appendChild(b); }
    $('saved').textContent = 'Saved';
    $('pv').src = '/tv?preview=1';
    fitStage(); showItem(sel);
  }
  $('pin-go').onclick = async () => {
    try { await post('/api/admin/login', { pin: $('pin').value }); $('pin').value = ''; start(); }
    catch (e) { $('login-msg').textContent = e.message; }
  };
  start().catch((e) => toast(e.message));
})();
