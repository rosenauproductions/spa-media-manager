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
      C('bezel.on', 'Show the bezel', false), { type: 'shape' }, { type: 'bzimage' }, R('bezel.tint', 'Picture darkened toward the frame colour', 0, 100, 1, 0, (n) => n + '%'),
      K('bezel.color', 'Frame colour', '#1a1a1e'), K('bezel.edge', 'Edge line colour', '#c8c8d0'),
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
    if (sel !== 'bezel' && shapeEdit) { shapeEdit = false; shapePick = -1; drawHandles(); }
    const it = ITEMS[sel];
    $('p-title').textContent = it.name; $('p-note').textContent = it.note || '';
    document.querySelectorAll('#chips button').forEach((b) => b.classList.toggle('on', b.dataset.i === sel));
    const box = $('p-fields'); box.innerHTML = '';
    for (const f of it.fields) box.appendChild(field(f));
    if (pvReady) $('pv').contentWindow.postMessage({ type: 'select', item: sel }, location.origin);
  }
  function field(f) {
    if (f.type === 'plate') return platePanel();
    if (f.type === 'shape') return shapePanel();
    if (f.type === 'bzimage') return imagePanel();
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
  // ---------- the frame's own shape: corner points dragged on the picture ----------
  // Points live in a 1920x1080 picture (the frame's own drawing), each with its own corner rounding.
  let shapeEdit = false, shapePick = -1;
  function simpleShape() {   // the frame as the sliders make it, as points to start from
    const z = look.bezel || {}, W = 1920, H = 1080, f = (v, d) => (v ?? d) / 100;
    const L = W * f(z.side, 3), R = W - L, T = H * f(z.top, 12), B = H - H * f(z.bottom, 17);
    const tw = W * f(z.tabw, 38), td = H * f(z.tabd, 8), cx = W / 2, rc = Math.min(H * f(z.round, 2), (B - T) / 3), r = Math.min(td, H * 0.05, tw / 4);
    const pts = [{ x: L, y: T, r: rc }];
    if (tw > 1 && td > 1) pts.push({ x: cx - tw / 2, y: T, r }, { x: cx - tw / 2, y: T + td, r: 0 }, { x: cx + tw / 2, y: T + td, r: 0 }, { x: cx + tw / 2, y: T, r });
    pts.push({ x: R, y: T, r: rc }, { x: R, y: B, r: rc }, { x: L, y: B, r: rc });
    return pts.map((q) => ({ x: Math.round(q.x), y: Math.round(q.y), r: Math.round(q.r) }));
  }
  const shapePts = () => (Array.isArray(get('bezel.shape')) && get('bezel.shape').length >= 3 ? get('bezel.shape') : null);
  function shapePanel() {
    const box = document.createElement('div'); box.className = 'platebox';
    const p = document.createElement('p'); p.className = 'small dim';
    p.textContent = 'Draw your own window: drag the dots on the picture. Tap a line to add a dot; tap a dot to pick it, then set its rounding or remove it.';
    const go = document.createElement('button'); go.className = 'ghost';
    const reset = document.createElement('button'); reset.className = 'ghost'; reset.textContent = 'Back to the simple frame';
    const rr = document.createElement('label'); rr.className = 'f';
    const rIn = document.createElement('input'); rIn.type = 'range'; rIn.min = 0; rIn.max = 300; rIn.step = 1;
    const rLab = document.createElement('div'); rLab.className = 'lab'; rLab.innerHTML = '<span>Rounding of the picked corner</span><span class="val"></span>';
    const del = document.createElement('button'); del.className = 'ghost'; del.textContent = 'Remove the picked dot';
    rr.append(rLab, rIn);
    const sync = () => {
      const pts = shapePts();
      go.textContent = shapeEdit ? 'Done drawing' : (pts ? 'Edit the shape' : 'Draw my own shape');
      p.textContent = shapeEdit ? 'Drag the dots on the picture. Tap a line to add a dot; tap a dot to pick it, then set its rounding or remove it.'
        : pts ? 'Your own shape is on (the Sides, Top, Bottom and tab sliders below don\'t change it).' : 'Draw your own window shape instead of the simple frame.';
      reset.style.display = pts ? '' : 'none';
      const q = pts && pts[shapePick];
      rr.style.display = del.style.display = shapeEdit && q ? '' : 'none';
      if (q) { rIn.value = q.r; rLab.querySelector('.val').textContent = Math.round(q.r) + ' px'; }
      del.disabled = !pts || pts.length <= 3;
    };
    go.onclick = () => {
      if (!shapeEdit && !shapePts()) { set('bezel.shape', simpleShape()); set('bezel.on', true); changed(); }
      shapeEdit = !shapeEdit; shapePick = -1; showItem('bezel'); drawHandles();
    };
    reset.onclick = () => { set('bezel.shape', []); shapeEdit = false; shapePick = -1; changed(); drawHandles(); sync(); };
    rIn.oninput = () => { const pts = shapePts(); if (pts && pts[shapePick]) { pts[shapePick].r = +rIn.value; changed(); drawHandles(); sync(); } };
    del.onclick = () => { const pts = shapePts(); if (pts && pts.length > 3 && shapePick >= 0) { pts.splice(shapePick, 1); shapePick = -1; changed(); drawHandles(); sync(); } };
    shapePanel.sync = sync;
    const row = document.createElement('div'); row.className = 'row'; row.append(go, reset);
    box.append(p, row, rr, del); sync();
    return box;
  }
  // the dots, drawn over the preview in the frame's own 1920x1080 space
  const NS = 'http://www.w3.org/2000/svg';
  let hsvg = null;
  function drawHandles() {
    if (!hsvg) {
      hsvg = document.createElementNS(NS, 'svg'); hsvg.id = 'shape-ed'; hsvg.setAttribute('viewBox', '0 0 1920 1080'); hsvg.setAttribute('preserveAspectRatio', 'none');
      document.querySelector('.stage').appendChild(hsvg);
      hsvg.addEventListener('pointerdown', handleDown);
    }
    const pts = shapePts();
    hsvg.style.display = shapeEdit && pts ? '' : 'none';
    hsvg.innerHTML = '';
    if (!shapeEdit || !pts) return;
    const line = document.createElementNS(NS, 'polygon');
    line.setAttribute('points', pts.map((q) => q.x + ',' + q.y).join(' ')); line.setAttribute('class', 'sh-line');
    hsvg.appendChild(line);
    pts.forEach((q, i) => {
      const c = document.createElementNS(NS, 'circle');
      c.setAttribute('cx', q.x); c.setAttribute('cy', q.y); c.setAttribute('r', i === shapePick ? 26 : 20);
      c.setAttribute('class', 'sh-dot' + (i === shapePick ? ' on' : '')); c.dataset.i = i;
      hsvg.appendChild(c);
    });
  }
  function toShape(e) {
    const r = hsvg.getBoundingClientRect();
    return { x: Math.max(0, Math.min(1920, (e.clientX - r.left) / r.width * 1920)), y: Math.max(0, Math.min(1080, (e.clientY - r.top) / r.height * 1080)) };
  }
  function handleDown(e) {
    const pts = shapePts(); if (!pts) return;
    e.preventDefault();
    let i = e.target.dataset && e.target.dataset.i !== undefined ? +e.target.dataset.i : -1;
    const at = toShape(e);
    if (i < 0) {   // on (or near) a line: add a dot there
      let best = -1, bd = 1e9;
      pts.forEach((a, k) => {
        const b = pts[(k + 1) % pts.length], dx = b.x - a.x, dy = b.y - a.y, L2 = dx * dx + dy * dy || 1;
        const t = Math.max(0, Math.min(1, ((at.x - a.x) * dx + (at.y - a.y) * dy) / L2));
        const d = Math.hypot(a.x + t * dx - at.x, a.y + t * dy - at.y);
        if (d < bd) { bd = d; best = k; }
      });
      if (bd > 60) { shapePick = -1; drawHandles(); shapePanel.sync && shapePanel.sync(); return; }
      pts.splice(best + 1, 0, { x: Math.round(at.x), y: Math.round(at.y), r: 0 }); i = best + 1; changed();
    }
    shapePick = i; drawHandles(); shapePanel.sync && shapePanel.sync();
    const move = (ev) => { const p = toShape(ev); pts[i].x = Math.round(p.x); pts[i].y = Math.round(p.y); drawHandles(); toPreview(); };
    const up = () => { removeEventListener('pointermove', move); removeEventListener('pointerup', up); changed(); };
    addEventListener('pointermove', move); addEventListener('pointerup', up);
  }
  // a picture to fill the frame with
  function imagePanel() {
    const box = document.createElement('div'); box.className = 'platebox';
    const p = document.createElement('p'); p.className = 'small dim';
    const file = document.createElement('input'); file.type = 'file'; file.accept = 'image/png,image/jpeg,image/webp'; file.style.display = 'none';
    const pick = document.createElement('button'); pick.className = 'ghost'; pick.textContent = 'Fill with a picture…';
    const off = document.createElement('button'); off.className = 'ghost'; off.textContent = 'Plain colour instead';
    const sync = () => { const has = !!get('bezel.image'); p.textContent = has ? 'The frame shows your picture (covering the screen, cropped to fit).' : 'Fill the frame with a picture: wood, chrome, a poster…'; off.style.display = has ? '' : 'none'; };
    pick.onclick = () => file.click();
    file.onchange = async () => {
      const f = file.files[0]; if (!f) return;
      p.textContent = 'Sending the picture…';
      try {
        const r = await fetch('/api/admin/bezel/image', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': f.type || 'application/octet-stream' }, body: f });
        const b = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(b.detail || r.statusText);
        set('bezel.image', b.url); set('bezel.on', true); changed(); toast('Picture set'); showItem('bezel'); return;
      } catch (e) { toast(e.message); }
      file.value = ''; sync();
    };
    off.onclick = () => { set('bezel.image', ''); changed(); sync(); };
    const row = document.createElement('div'); row.className = 'row'; row.append(pick, off);
    box.append(p, row, file); sync();
    return box;
  }

  // the recorded carousel: the media server films the wheel once in top quality; the TV plays that film and
  // draws only the arm, turntable and disc live
  function platePanel() {
    const box = document.createElement('div'); box.className = 'platebox';
    const msg = document.createElement('p'); msg.className = 'small dim';
    const go = document.createElement('button'); go.className = 'ghost'; go.textContent = 'Record it again';
    go.onclick = async () => { try { await api('/api/admin/plate/make', { method: 'POST', body: '{}' }); toast('Recording started on the media server'); poll(); } catch (e) { toast(e.message); } };
    const stop = document.createElement('button'); stop.className = 'ghost'; stop.textContent = 'Stop recording';
    stop.onclick = async () => { try { await api('/api/admin/plate/stop', { method: 'POST', body: '{}' }); toast('Recording stopped'); poll(); } catch (e) { toast(e.message); } };
    box.append(msg, go, stop);
    async function poll() {
      if (!box.isConnected) return;
      let i; try { i = await api('/api/plate'); } catch (e) { msg.textContent = 'Can\'t reach the jukebox: ' + e.message; setTimeout(poll, 8000); return; }
      const when = i.at ? new Date(i.at * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '';
      msg.textContent = i.making ? 'Recording on the media server' + (i.progress ? ': ' + i.progress : '…') + ' It takes a few minutes (on the NVIDIA card); the TV keeps the old one until then.'
        : i.error && !i.files.idle ? 'Recording failed: ' + i.error
        : i.files.idle ? `Recorded ${when}${i.stale ? '. The look has changed since; it records again by itself while this is on.' : '.'}` + (i.error ? ' Last try failed: ' + i.error : '')
        : 'Not recorded yet. Switch it on (or tap Record) and the media server makes it; the media server drawing must be able to start.';
      go.disabled = !!i.making; stop.style.display = i.making ? '' : 'none';
      setTimeout(poll, i.making ? 3000 : 8000);   // keeps watching while this panel is open
    }
    setTimeout(poll, 0);   // once the panel is on the page
    return box;
  }
  $('p-reset').onclick = () => {
    for (const f of ITEMS[sel].fields) if (f.k) set(f.k, f.d);
    if (sel === 'bezel') { set('bezel.shape', []); set('bezel.image', ''); shapeEdit = false; drawHandles(); }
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
