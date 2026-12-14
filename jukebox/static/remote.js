// Jukebox phone page: jukebox buttons (letter + number codes), the line with upvotes,
// albums, song votes and the owner's settings. Phones never play music.
(function () {
  const $ = (id) => document.getElementById(id);
  let st = null, letters = '', digits = '', codeSong = null, lookupT = 0, settings = null;

  async function api(path, opts = {}) {
    const r = await fetch(path, { credentials: 'same-origin', ...opts, headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) } });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.detail || r.statusText);
    return body;
  }
  const post = (p, b) => api(p, { method: 'POST', body: JSON.stringify(b || {}) });
  const art = (id, s) => `/api/art/${encodeURIComponent(id)}?size=${s || 160}`;
  function toast(m) { const t = $('toast'); t.textContent = m; t.classList.remove('hidden'); clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.add('hidden'), 2600); }
  const safe = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message); } };
  function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  // ---------- tabs ----------
  document.querySelectorAll('.tabs button').forEach((b) => b.onclick = () => {
    document.querySelectorAll('.tabs button').forEach((x) => x.classList.toggle('on', x === b));
    document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('hidden', t.id !== 'tab-' + b.dataset.tab));
    if (b.dataset.tab === 'albums') loadAlbums();
    if (b.dataset.tab === 'owner') loadOwner();
  });

  // ---------- state ----------
  async function refresh() {
    try { st = await api('/api/state'); } catch (e) { return; }
    const n = st.now;
    $('np-title').textContent = n ? n.song.title : 'Nothing playing';
    $('np-sub').textContent = n ? [n.song.artist, n.song.album].filter(Boolean).join(' · ') : (st.open ? '' : 'Closed for now');
    $('np-why').textContent = n && n.by ? 'NOW PLAYING · ' + n.by.toUpperCase() : 'NOW PLAYING';
    $('np-art').style.visibility = n ? 'visible' : 'hidden';
    if (n) $('np-art').src = art(n.song.album_id || n.song.id, 120);
    $('love').setAttribute('aria-pressed', String(!!(n && n.rating === 'favorite')));
    $('less').setAttribute('aria-pressed', String(!!(n && n.rating === 'less')));
    const need = st.guests.skip_votes;
    $('skip').textContent = !need ? 'Skip off' : `Vote skip ${n ? n.skip_votes : 0}/${need}`;
    $('skip').disabled = !need && !st.admin;
    const left = st.me && st.me.picks_left;
    $('picks').textContent = !st.guests.enabled && !st.admin ? 'Picks are off right now' : left == null ? '' : `${left} pick${left === 1 ? '' : 's'} left this hour`;
    renderLine();
    modeChanged();
    if (st.display && st.display.v !== selV) { selV = st.display.v; loadSelection(); }
    if (!st.me.name && !sessionStorage.getItem('jbSkipJoin')) showJoin();
  }

  function showJoin() {
    $('join').classList.remove('hidden');
    $('j-code-field').classList.toggle('hidden', !st.guests.join_code_needed);
  }
  $('j-go').onclick = safe(async () => {
    const body = { name: $('j-name').value.trim() || 'Guest' };
    if (st.guests.join_code_needed) body.join_code = $('j-code').value.trim();
    await post('/api/me', body);
    $('join').classList.add('hidden'); sessionStorage.setItem('jbSkipJoin', '1'); refresh();
  });

  // ---------- song votes ----------
  async function rate(v) {
    if (!st || !st.now) return;
    const cur = st.now.rating;
    await post('/api/vote', { id: st.now.song.id, rating: cur === v ? null : v });
    toast(cur === v ? 'Vote cleared' : v === 'favorite' ? 'Added to favorites' : 'Plays less often now');
    refresh();
  }
  $('love').onclick = safe(() => rate('favorite'));
  $('less').onclick = safe(() => rate('less'));
  $('skip').onclick = safe(async () => { const r = await post('/api/skipvote'); toast(r.skipping ? 'Skipping…' : `${r.votes} of ${r.needed} votes to skip`); refresh(); });

  // ---------- jukebox buttons ----------
  // Card mode: page ◀ ▶ turns the cards on the jukebox, a number picks a card on that page.
  // Card mode off: album letters + song number (B7).
  const L = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
  let sel = null, num = 0, selV = -1;
  function keyBtn(box, label, fn) { const b = el('button', 'key', label); b.onclick = fn; box.appendChild(b); return b; }
  function keys() {
    const nb = $('numbers'); nb.innerHTML = '';
    for (let n = 1; n <= 10; n++) keyBtn(nb, String(n), () => { num = n; showPick(); });
    const lb = $('letters'); lb.innerHTML = '';
    for (const ch of L) keyBtn(lb, ch, () => { letters = (letters.length >= 2 ? '' : letters) + ch; if (letters.length === 1) digits = ''; showCode(); });
    const nb2 = $('numbers2'); nb2.innerHTML = '';
    for (const ch of '1234567890') keyBtn(nb2, ch, () => { digits = (digits.length >= 2 ? '' : digits) + ch; showCode(); });
  }
  const cardMode = () => !st || !st.display || st.display.cards !== false;
  async function loadSelection() {
    try { sel = await api('/api/selection'); } catch (e) { return; }
    $('pg-cat').textContent = sel.name.toUpperCase();
    $('pg-num').textContent = `Page ${sel.page + 1} of ${sel.pages}`;
    const ol = $('cardlist'); ol.innerHTML = '';
    sel.cards.forEach((c) => {
      const li = el('li', c.n === num ? 'on' : '');
      const d = el('div'); d.append(el('div', 't', c.song.title), el('div', 'a', [c.song.artist, c.song.album].filter(Boolean).join(' · ')));
      li.append(el('b', '', String(c.n)), d); li.onclick = () => { num = c.n; showPick(); };
      ol.appendChild(li);
    });
    showPick();
  }
  function showPick() {
    if (!cardMode()) return;
    document.querySelectorAll('#numbers .key').forEach((b) => b.classList.toggle('on', +b.textContent === num));
    document.querySelectorAll('#cardlist li').forEach((li, i) => li.classList.toggle('on', i + 1 === num));
    const c = sel && sel.cards.find((x) => x.n === num);
    $('code').textContent = num ? String(num) : '–';
    $('code-song').textContent = c ? c.song.title + (c.song.artist ? ' · ' + c.song.artist : '') : num ? 'No card ' + num + ' on this page' : 'Pick a number';
    codeSong = c ? { page: sel.page, n: num, title: c.song.title } : null;
    $('add').disabled = !codeSong;
  }
  const turn = (delta) => safe(async () => { num = 0; sel = await post('/api/selection/flip', { delta }); selV = -1; await loadSelection(); });
  $('pg-prev').onclick = turn(-1); $('pg-next').onclick = turn(1);
  function showCode() {
    $('code2').textContent = (letters || '–') + (digits || '–');
    document.querySelectorAll('#letters .key').forEach((b) => b.classList.toggle('on', letters.includes(b.textContent)));
    document.querySelectorAll('#numbers2 .key').forEach((b) => b.classList.toggle('on', digits.includes(b.textContent)));
    codeSong = null; $('add').disabled = true;
    $('code2-song').textContent = letters && digits ? 'Looking…' : 'Pick a letter and a number';
    clearTimeout(lookupT);
    if (letters && digits) lookupT = setTimeout(async () => {
      try { const s2 = await api('/api/code/' + letters + digits); codeSong = { code: s2.code, title: s2.title }; $('code2-song').textContent = s2.title + (s2.artist ? ' · ' + s2.artist : ''); $('add').disabled = false; }
      catch (e) { $('code2-song').textContent = e.message; }
    }, 250);
  }
  function modeChanged() {
    $('cards-mode').classList.toggle('hidden', !cardMode());
    $('codes-mode').classList.toggle('hidden', cardMode());
    $('cardlist').classList.toggle('hidden', !cardMode());
  }
  $('clear').onclick = () => { letters = digits = ''; num = 0; showCode(); showPick(); };
  $('add').onclick = safe(async () => {
    if (!codeSong) return;
    const body = codeSong.code ? { code: codeSong.code } : { page: codeSong.page, n: codeSong.n };
    await post('/api/pick', body);
    toast(codeSong.title + ' is in the line');
    letters = digits = ''; num = 0; showCode(); showPick(); refresh();
  });

  // ---------- line + search ----------
  function songRow(s, label, onClick, on) {
    const d = el('div', 'item');
    if (s.code) d.appendChild(el('span', 'code', s.code));
    const img = el('img'); img.alt = ''; img.src = art(s.album_id || s.id, 100); d.appendChild(img);
    const t = el('div', 'txt'); t.appendChild(el('div', 't', s.title)); t.appendChild(el('div', 'small dim', s.artist || s.album || '')); d.appendChild(t);
    if (label) { const b = el('button', on ? 'on' : '', label); b.onclick = safe(onClick); d.appendChild(b); }
    return d;
  }
  function renderLine() {
    const box = $('line'); box.innerHTML = '';
    if (!st.line.length) { box.appendChild(el('p', 'dim', 'Nothing picked yet: shuffle is on. Pick something!')); return; }
    st.line.forEach((r) => {
      const row = songRow({ ...r.song, artist: (r.name ? 'Picked by ' + r.name : 'Picked') }, '▲ ' + r.votes, async () => { await post(`/api/line/${r.rid}/vote`); refresh(); }, r.voted);
      if (r.mine || st.admin) { const x = el('button', '', '✕'); x.setAttribute('aria-label', 'Remove'); x.onclick = safe(async () => { await api('/api/line/' + r.rid, { method: 'DELETE' }); refresh(); }); row.appendChild(x); }
      box.appendChild(row);
    });
  }
  let searchT = 0;
  $('search').oninput = () => {
    clearTimeout(searchT);
    searchT = setTimeout(safe(async () => {
      const q = $('search').value.trim(), box = $('results'); box.innerHTML = '';
      if (q.length < 2) return;
      const r = await api('/api/search?q=' + encodeURIComponent(q));
      r.albums.slice(0, 4).forEach((a) => box.appendChild(songRow({ id: a.id, album_id: a.id, title: a.title, artist: a.artist, code: a.code }, 'Open', () => openAlbum(a.id))));
      r.songs.forEach((s) => box.appendChild(songRow(s, 'Add', async () => { await post('/api/pick', { id: s.id }); toast('Added to the line'); refresh(); })));
      if (!box.children.length) box.appendChild(el('p', 'dim', 'Nothing found'));
    }), 300);
  };

  // ---------- albums ----------
  let albumsLoaded = false;
  async function loadAlbums() {
    $('album-detail').classList.add('hidden'); $('albums').classList.remove('hidden');
    if (albumsLoaded) return;
    try {
      const list = await api('/api/albums'), g = $('albums');
      list.forEach((a) => { const b = el('button', 'alb'); const img = el('img'); img.alt = ''; img.loading = 'lazy'; img.src = art(a.id, 200); b.append(img, el('b', '', a.code), el('span', '', a.title)); b.onclick = () => openAlbum(a.id); g.appendChild(b); });
      albumsLoaded = true;
    } catch (e) { $('albums').textContent = e.message; }
  }
  const openAlbum = safe(async (id) => {
    document.querySelector('.tabs [data-tab=albums]').click();
    const a = await api('/api/albums/' + encodeURIComponent(id)), box = $('album-detail');
    box.innerHTML = '';
    const pic = el('img', 'albumart'); pic.alt = ''; pic.src = art(a.id, 400) + '&v=' + Date.now(); pic.onerror = () => pic.remove();
    const back = el('button', 'linkish', '‹ All albums'); back.onclick = () => { box.classList.add('hidden'); $('albums').classList.remove('hidden'); };
    box.append(back, pic, el('h2', '', `${a.code} · ${a.title}`), el('p', 'small dim', a.artist || ''));
    a.songs.forEach((s) => box.appendChild(songRow(s, 'Add', async () => { await post('/api/pick', { id: s.id }); toast(s.code + ' is in the line'); refresh(); })));
    if (st && st.admin) {   // owner: fix the album's picture
      const row = el('div', 'row'), find = el('button', 'ghost', 'Find cover'), local = el('button', 'ghost', 'Use local artwork'), opts = el('div', 'covers');
      find.onclick = safe(async () => {
        find.textContent = 'Looking…'; const r = await api('/api/admin/art/' + encodeURIComponent(a.id)); find.textContent = 'Find cover'; opts.innerHTML = '';
        if (!r.candidates.length) opts.textContent = 'Nothing found online.';
        r.candidates.forEach((c) => { const b = el('button', 'cover'); const im = el('img'); im.src = c.thumb; im.alt = c.album; b.append(im, el('span', 'small dim', `${c.source} · ${Math.round(c.score * 100)}%`));
          b.onclick = safe(async () => { await post('/api/admin/art/' + encodeURIComponent(a.id), { url: c.url }); toast('Cover saved'); albumsLoaded = false; openAlbum(a.id); }); opts.appendChild(b); });
      });
      local.onclick = safe(async () => { await api('/api/admin/art/' + encodeURIComponent(a.id), { method: 'DELETE' }); toast('Using the album\'s own artwork'); albumsLoaded = false; openAlbum(a.id); });
      row.append(find, local); box.append(el('h3', '', 'Album picture'), row, opts);
    }
    $('albums').classList.add('hidden'); box.classList.remove('hidden'); scrollTo(0, 0);
  });

  // ---------- owner ----------
  async function loadOwner() {
    await refresh();
    $('owner-login').classList.toggle('hidden', !!(st && st.admin));
    $('owner').classList.toggle('hidden', !(st && st.admin));
    $('pin-title').textContent = st.admin_pin_set ? 'Owner' : 'Choose an owner PIN';
    $('pin-label').textContent = st.admin_pin_set ? 'PIN' : 'New PIN (4 or more numbers)';
    $('pin-go').textContent = st.admin_pin_set ? 'Unlock' : 'Save PIN';
    if (!st.admin) return;
    settings = await api('/api/admin/settings');
    const s = settings;
    $('s-kind').value = s.source.kind;
    Object.entries(SRC_FIELDS).forEach(([id, k]) => { $(id).value = s.source[k] || ''; });
    kindFields();
    $('g-on').checked = s.guests.enabled; $('g-picks').value = s.guests.picks_per_hour; $('g-skip').value = s.guests.skip_votes;
    $('g-code').value = s.guests.join_code; $('g-order').value = s.guests.order; $('filler').value = s.filler; $('cards-every').value = s.cards_every || 0; radioFields(s.radio || {});
    $('cards-on').checked = s.cards !== false;
    const lk = s.look || {};
    $('lk-lights').value = lk.lights || 'bubbler'; $('lk-tilt').value = lk.tilt ?? 10; $('lk-side').value = lk.side ?? 0;
    $('lk-zoom').value = lk.zoom ?? 1; $('lk-lift').value = lk.lift ?? 0; $('lk-follow').checked = !!lk.follow; $('lk-quality').value = lk.quality || 'auto'; $('lk-changer').value = lk.changer || 'v2'; $('lk-stream').checked = !!lk.stream; $('lk-fast').checked = !!lk.stream_fast; $('lk-size').value = lk.stream_size || '1280x720'; streamState(s.stream); $('lk-snow').checked = !!lk.snow; $('lk-body').checked = lk.body !== false; $('lk-portal').checked = lk.portal !== false; place = lk.place || {}; placeFields(); tubeFields(lk.tube || {}); lightFields(lk.light || {}); rigFields(lk.rig || {}); bezelFields(lk.bezel || {}); titleFields(lk.title || {}); offFields(lk.off || {}); const ov = lk.ov || {}; $('ov-on').checked = !!ov.on; $('ov-flat').checked = !!ov.flat; $('ov-tilt').value = ov.tilt ?? 25; $('ov-turn').value = ov.turn ?? 0; $('ov-depth').value = ov.depth ?? 900; lookLabels();
    const cats = await api('/api/categories'), cs = $('cat'); cs.innerHTML = '';
    cats.forEach((c) => { const o = el('option', '', (c.kind === 'genre' ? 'Genre: ' : c.kind === 'playlist' ? 'Playlist: ' : '') + c.name); o.value = c.id; cs.appendChild(o); });
    cs.value = s.category;
    clearInterval(streamPoll);
    if (s.stream && s.stream.on) streamPoll = setInterval(() => api('/api/admin/settings').then((x) => streamState(x.stream)).catch(() => clearInterval(streamPoll)), 4000);
    const tvs = $('screens'); tvs.innerHTML = '';
    if (!s.screens.length) tvs.textContent = 'No TVs yet. The first TV pairs by itself.';
    s.screens.forEach((x) => {
      const d = x.diag, line = el('div', '', x.name);
      if (d) line.appendChild(el('span', 'dim', ` · ${d.fps} frames/s · ${d.quality} quality${d.pick === 'auto' ? ' (auto)' : ''} · ${d.size}${d.gpu ? ' · ' + d.gpu : ''}${d.stream ? ' · 3D from media server: ' + d.stream : ''}`));
      tvs.appendChild(line);
    });
    const se = st.session; $('sess-state').textContent = se.active ? `Running: ${Math.ceil(se.left / 60)} min left (${se.phase})` : 'No session running';
  }
  function kindFields() {
    const k = $('s-kind').value;
    [['jf-fields', 'jellyfin'], ['folder-field', 'folder'], ['smb-fields', 'smb'], ['gd-fields', 'gdrive'], ['kodi-fields', 'kodi']]
      .forEach(([id, kind]) => $(id).classList.toggle('hidden', k !== kind));
  }
  const SRC_FIELDS = { 's-url': 'jellyfin_url', 's-key': 'jellyfin_api_key', 's-user': 'jellyfin_user', 's-folder': 'folder',
    's-host': 'share_host', 's-path': 'share_path', 's-suser': 'share_user', 's-spass': 'share_pass',
    's-gfolder': 'drive_folder', 's-gtoken': 'drive_token', 's-kurl': 'kodi_url', 's-kuser': 'kodi_user', 's-kpass': 'kodi_pass' };
  $('s-kind').onchange = kindFields;
  $('cards-save').onclick = safe(async () => {
    await post('/api/admin/settings', { cards: $('cards-on').checked });
    await post('/api/admin/category', { category: $('cat').value });
    toast('Saved'); refresh();
  });
  // TV look: changes go to the TV as you move the sliders
  function radioFields(r) {
    const list = r.stations || [];
    $('r-list').value = list.map((x) => (x.name ? x.name + ' | ' : '') + x.url).join('\n');
    const sel = $('r-station'); sel.innerHTML = '';
    list.forEach((x) => { const o = el('option', '', x.name || x.url); o.value = x.url; sel.appendChild(o); });
    sel.value = r.station || (list[0] && list[0].url) || '';
  }
  $('r-save').onclick = safe(async () => {
    const stations = $('r-list').value.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
      const i = l.lastIndexOf('|');
      return i >= 0 ? { name: l.slice(0, i).trim(), url: l.slice(i + 1).trim() } : { name: '', url: l };
    });
    const station = stations.some((x) => x.url === $('r-station').value) ? $('r-station').value : (stations[0] ? stations[0].url : '');
    const r = await post('/api/admin/settings', { radio: { stations, station } });
    radioFields(r.radio || {});
  });
  let streamPoll = null;
  function streamState(st) {
    const e = $('stream-state'); if (!st || !st.on) { e.textContent = ''; return; }
    const d = st.diag;
    e.textContent = st.error ? 'Media server: ' + st.error
      : d ? `Media server drawing: ${d.fps} frames/s · ${d.size} · ${d.viewers} TV${d.viewers === 1 ? '' : 's'} watching${d.detail ? ' · ' + d.detail : ''}${d.gpu ? ' · ' + d.gpu : ''} · way in: ${st.angle || ''}${st.note ? ' · ' + st.note : ''}`
      : st.running ? `Media server is starting its 3D browser… (trying ${st.angle || ''})` : 'Media server: starting…';
  }
  function lookLabels() {
    $('lk-tilt-v').textContent = $('lk-tilt').value + '°'; $('lk-side-v').textContent = $('lk-side').value + '°';
    $('lk-zoom-v').textContent = Math.round($('lk-zoom').value * 100) + '%';
    $('ov-tilt-v').textContent = $('ov-tilt').value + '°'; $('ov-turn-v').textContent = $('ov-turn').value + '°'; $('ov-depth-v').textContent = $('ov-depth').value;
    const lf = +$('lk-lift').value; $('lk-lift-v').textContent = lf ? (lf > 0 ? 'up ' : 'down ') + Math.round(Math.abs(lf) * 500) : 'middle';
  }
  // owner settings in tabs: Play, Music, Scene, Screen, TV & server
  function showOtab(k) {
    document.querySelectorAll('.otabs button').forEach((b) => b.classList.toggle('on', b.dataset.o === k));
    document.querySelectorAll('.otab').forEach((t) => t.classList.toggle('on', t.dataset.otab === k));
    try { localStorage.setItem('jbOtab', k); } catch (e) { /* private */ }
    if (k === 'view') drawScreen();
  }
  document.querySelectorAll('.otabs button').forEach((b) => { b.onclick = () => showOtab(b.dataset.o); });
  setTimeout(() => showOtab((() => { try { return localStorage.getItem('jbOtab') || 'play'; } catch (e) { return 'play'; } })()), 0);
  // the whole changer's size and place
  const rigInputs = () => [...document.querySelectorAll('input.rg')];
  function rigFields(r) { rigInputs().forEach((i) => { i.value = r[i.dataset.k] ?? i.dataset.d; }); rigLabels(); }
  function rigValues() { const r = {}; rigInputs().forEach((i) => { r[i.dataset.k] = +i.value; }); return r; }
  function rigLabels() { rigInputs().forEach((i) => { const v = +i.value; $('rg-' + i.dataset.k + '-v').textContent = i.dataset.k === 's' || i.dataset.k === 'w' ? Math.round(v * 100) + '%' : i.dataset.k === 'sink' || i.dataset.k === 'back' ? Math.round(v * 1000) + ' mm' : (v > 0 ? '+' : '') + Math.round(v * 100); }); }
  rigInputs().forEach((i) => { i.oninput = () => { rigLabels(); sendLook(); }; });
  $('rg-reset').onclick = () => { rigFields({}); sendLook(); };
  // lighting: every slider is a multiplier, 1 = as made
  const lightInputs = () => [...document.querySelectorAll('input.li')];
  function lightFields(l) { lightInputs().forEach((i) => { i.value = l[i.dataset.k] ?? 1; }); lightLabels(); }
  function lightValues() { const l = {}; lightInputs().forEach((i) => { l[i.dataset.k] = +i.value; }); return l; }
  function lightLabels() { lightInputs().forEach((i) => { $('li-' + i.dataset.k + '-v').textContent = Math.round(+i.value * 100) + '%'; }); }
  lightInputs().forEach((i) => { i.oninput = () => { lightLabels(); sendLook(); }; });
  $('li-reset').onclick = () => { lightFields({}); sendLook(); };
  // bubble tubes: shape and bubbles
  const tubeInputs = () => [...document.querySelectorAll('input.tb')];
  function tubeFields(t) { tubeInputs().forEach((i) => { i.value = t[i.dataset.k] ?? i.dataset.d; }); tubeLabels(); }
  function tubeValues() { const t = {}; tubeInputs().forEach((i) => { t[i.dataset.k] = +i.value; }); return t; }
  function tubeLabels() { tubeInputs().forEach((i) => { $('tb-' + i.dataset.k + '-v').textContent = (+i.value).toFixed(i.step < 0.01 ? 3 : i.step < 1 ? 2 : 0); }); }
  tubeInputs().forEach((i) => { i.oninput = () => { tubeLabels(); sendLook(); }; });
  $('tb-reset').onclick = () => { tubeFields({}); sendLook(); };
  // nudges for what the TV draws itself: x, y in % of the screen, s = size
  let place = {};
  function placeFields() {
    const p = place[$('pl-item').value] || {};
    $('pl-x').value = p.x || 0; $('pl-y').value = p.y || 0; $('pl-s').value = p.s || 1;
    placeLabels(); drawScreen();
  }
  // where each thing sits on the TV as made (centre x, y and size, in % of the screen)
  const HOME = { front: [50, 50, 150, 150, 'Cabinet front'], window: [50, 33, 75, 66, '3D window'], cards: [50, 77, 56, 13, 'Cards'],
    next: [12, 8, 21, 9, 'Up next'], now: [13, 86, 23, 15, 'Now playing'], join: [87, 86, 23, 13, 'Pick from phone'] };
  function drawScreen() {
    const scr = $('pl-screen'); scr.innerHTML = '';
    for (const [item, [cx, cy, w, h, name]] of Object.entries(HOME)) {
      const p = place[item] || {}, sc = p.s || 1, b = el('div', 'pl-box' + (w >= 75 ? ' big' : '') + (item === $('pl-item').value ? ' sel' : ''), name);
      Object.assign(b.style, { left: (cx + (p.x || 0) - w * sc / 2) + '%', top: (cy + (p.y || 0) - h * sc / 2) + '%', width: w * sc + '%', height: h * sc + '%' });
      b.onpointerdown = (e) => {
        e.preventDefault(); $('pl-item').value = item; placeFields();
        const r = scr.getBoundingClientRect(), x0 = e.clientX, y0 = e.clientY, px = p.x || 0, py = p.y || 0;
        const move = (m) => {
          $('pl-x').value = Math.max(-100, Math.min(100, Math.round((px + (m.clientX - x0) / r.width * 100) * 2) / 2));
          $('pl-y').value = Math.max(-100, Math.min(100, Math.round((py + (m.clientY - y0) / r.height * 100) * 2) / 2));
          movePlace();
        };
        const up = () => { removeEventListener('pointermove', move); removeEventListener('pointerup', up); };
        addEventListener('pointermove', move); addEventListener('pointerup', up);
      };
      scr.appendChild(b);
    }
  }
  function placeLabels() {
    const x = +$('pl-x').value, y = +$('pl-y').value;
    $('pl-x-v').textContent = x ? (x > 0 ? 'right ' : 'left ') + Math.abs(x) : 'as made';
    $('pl-y-v').textContent = y ? (y > 0 ? 'down ' : 'up ') + Math.abs(y) : 'as made';
    $('pl-s-v').textContent = Math.round(+$('pl-s').value * 100) + '%';
  }
  function movePlace() {
    place[$('pl-item').value] = { x: +$('pl-x').value, y: +$('pl-y').value, s: +$('pl-s').value };
    placeLabels(); drawScreen(); sendLook();
  }
  $('pl-item').onchange = placeFields;
  ['pl-x', 'pl-y', 'pl-s'].forEach((id) => { $(id).oninput = movePlace; });
  $('pl-reset').onclick = () => { $('pl-x').value = 0; $('pl-y').value = 0; $('pl-s').value = 1; movePlace(); };
  let lookTimer = null;
  function sendLook() {
    lookLabels(); clearTimeout(lookTimer);
    lookTimer = setTimeout(safe(() => post('/api/admin/settings', { look: { lights: $('lk-lights').value, tilt: +$('lk-tilt').value,
      side: +$('lk-side').value, zoom: +$('lk-zoom').value, lift: +$('lk-lift').value, follow: $('lk-follow').checked, snow: $('lk-snow').checked, body: $('lk-body').checked, quality: $('lk-quality').value, changer: $('lk-changer').value, stream: $('lk-stream').checked, stream_fast: $('lk-fast').checked, stream_size: $('lk-size').value, portal: $('lk-portal').checked, place, tube: tubeValues(), light: lightValues(), rig: rigValues(), bezel: bezelValues(), title: titleValues(), off: offValues(), ov: { on: $('ov-on').checked, flat: $('ov-flat').checked, tilt: +$('ov-tilt').value, turn: +$('ov-turn').value, depth: +$('ov-depth').value } } }).then((r) => streamState(r && r.stream))), 250);
  }
  const bzInputs = () => [...document.querySelectorAll('input.bz')];
  function bezelLabels() { bzInputs().forEach((i) => { $('bz-' + i.dataset.k + '-v').textContent = i.dataset.k === 'line' ? (+i.value) + ' px' : (+i.value) + '%'; }); }
  function bezelFields(z) { $('bz-on').checked = !!z.on; $('bz-color').value = z.color || '#1a1a1e'; $('bz-edge').value = z.edge || '#c8c8d0'; bzInputs().forEach((i) => { i.value = z[i.dataset.k] ?? i.dataset.d; }); bezelLabels(); }
  function bezelValues() { const z = { on: $('bz-on').checked, color: $('bz-color').value, edge: $('bz-edge').value }; bzInputs().forEach((i) => { z[i.dataset.k] = +i.value; }); return z; }
  [...bzInputs(), $('bz-on'), $('bz-color'), $('bz-edge')].forEach((i) => { i.oninput = () => { bezelLabels(); sendLook(); }; i.onchange = i.oninput; });
  const tiInputs = () => [...document.querySelectorAll('input.ti')];
  function titleLabels() { tiInputs().forEach((i) => { $('ti-' + i.dataset.k + '-v').textContent = (+i.value).toFixed(2).replace(/\.?0+$/, ''); }); }
  function titleFields(t) { $('ti-on').checked = !!t.on; $('ti-text').value = t.text || ''; $('ti-color').value = t.color || '#f3e2b8'; tiInputs().forEach((i) => { i.value = t[i.dataset.k] ?? i.dataset.d; }); titleLabels(); }
  function titleValues() { const t = { on: $('ti-on').checked, text: $('ti-text').value, color: $('ti-color').value }; tiInputs().forEach((i) => { t[i.dataset.k] = +i.value; }); return t; }
  [...tiInputs(), $('ti-on'), $('ti-text'), $('ti-color')].forEach((i) => { i.oninput = () => { titleLabels(); sendLook(); }; i.onchange = i.oninput; });
  // ---------- playlist editor ----------
  let plId = '', plItems = [];
  async function plLoad() {
    const r = await api('/api/admin/playlists');
    const sel = $('pl-pick'), keep = plId;
    sel.innerHTML = '<option value="">Pick a playlist…</option>';
    r.playlists.forEach((p) => { const o = el('option', null, `${p.name}${p.count != null ? ` (${p.count})` : ''}`); o.value = p.id; sel.appendChild(o); });
    sel.value = keep; if (keep) await plOpen(keep);
  }
  async function plOpen(id) {
    plId = id; $('pl-edit').classList.toggle('hidden', !id);
    if (!id) return;
    const r = await api(`/api/admin/playlists/${encodeURIComponent(id)}?loose=${$('pl-loose').checked}`);
    plItems = r.items;
    const o = $('pl-pick').selectedOptions[0]; $('pl-name').value = o ? o.textContent.replace(/ \(\d+\)$/, '') : '';
    $('pl-sum').textContent = `${r.items.length} songs · ${r.dups ? r.dups + ' repeats (marked below)' : 'no repeats'}`;
    $('pl-dedupe').disabled = !r.dups; $('pl-dedupe').textContent = r.dups ? `Remove ${r.dups} repeats` : 'No repeats';
    const b = $('pl-backups'); b.innerHTML = '';
    if (!r.backups.length) b.appendChild(el('option', null, 'No saved copies yet'));
    r.backups.forEach((k) => { const op = el('option', null, `${new Date(k.at * 1000).toLocaleString()} · ${k.count} songs · ${k.why}`); op.value = k.stamp; b.appendChild(op); });
    $('pl-restore').disabled = !r.backups.length;
    const ol = $('pl-rows'); ol.innerHTML = '';
    plItems.forEach((it, i) => {
      const li = el('li', it.dup ? 'dup' : null);
      li.appendChild(el('span', 'pl-t', `${it.title} · ${it.artist}`));
      if (it.dup) li.appendChild(el('span', 'pl-tag', 'repeat'));
      for (const [t, fn] of [['▲', () => plMove(i, i - 1)], ['▼', () => plMove(i, i + 1)], ['✕', () => plEdit({ op: 'remove', entries: [it.entry] })]]) {
        const bt = el('button', 'ghost mini', t); bt.onclick = safe(fn); li.appendChild(bt);
      }
      ol.appendChild(li);
    });
  }
  async function plEdit(body) {
    const r = await post(`/api/admin/playlists/${encodeURIComponent(plId)}/edit`, body);
    if (r.id) plId = r.id;   // Jellyfin may have needed the playlist made again (new id, same name)
    await plLoad(); return r;
  }
  async function plMove(i, j) { if (j < 0 || j >= plItems.length) return; await plEdit({ op: 'move', entry: plItems[i].entry, index: j }); }
  $('pl-pick').onchange = safe(() => plOpen($('pl-pick').value));
  $('pl-loose').onchange = safe(() => plOpen(plId));
  $('pl-reload').onclick = safe(plLoad);
  $('pl-new').onclick = safe(async () => { const n = $('pl-newname').value.trim(); if (!n) return; const r = await post('/api/admin/playlists', { name: n }); $('pl-newname').value = ''; plId = r.id; await plLoad(); toast('Playlist made'); });
  $('pl-rename').onclick = safe(async () => { await plEdit({ op: 'rename', name: $('pl-name').value }); toast('Renamed'); });
  $('pl-dedupe').onclick = safe(async () => { const r = await plEdit({ op: 'dedupe', loose: $('pl-loose').checked }); toast(`Took out ${r.removed} repeats · ${r.left} songs left`); });
  $('pl-restore').onclick = safe(async () => { const r = await plEdit({ op: 'restore', stamp: $('pl-backups').value }); toast(`Put back ${r.restored} songs`); });
  let plT = 0;
  $('pl-q').oninput = () => { clearTimeout(plT); plT = setTimeout(safe(async () => {
    const q = $('pl-q').value.trim(), box = $('pl-found'); box.innerHTML = '';
    if (q.length < 2) return;
    const r = await api('/api/search?q=' + encodeURIComponent(q));
    r.songs.slice(0, 15).forEach((s) => {
      const row = el('div', 'pl-hit'); row.appendChild(el('span', 'pl-t', `${s.title} · ${s.artist}`));
      const bt = el('button', 'ghost mini', '+'); bt.onclick = safe(async () => { await plEdit({ op: 'add', ids: [s.id] }); toast('Added'); }); row.appendChild(bt);
      box.appendChild(row);
    });
  }), 350); };
  document.querySelector('.otabs button[data-o=music]').addEventListener('click', () => { if (!$('pl-pick').options.length) plLoad().catch((e) => { $('pl-pick').innerHTML = '<option value="">No playlists</option>'; $('pl-sum').textContent = ''; toast(e.message); }); });
  const offBoxes = () => [...document.querySelectorAll('#off-list input[data-off]')];
  // ticked = the effect is on; look.off lists the ones switched off
  function offFields(o) { offBoxes().forEach((b) => { b.checked = !o[b.dataset.off]; }); }
  function offValues() { const o = {}; offBoxes().forEach((b) => { o[b.dataset.off] = !b.checked; }); return o; }
  offBoxes().forEach((b) => { b.onchange = sendLook; });
  $('off-all').onclick = () => { offBoxes().forEach((b) => { b.checked = false; }); sendLook(); };
  $('off-none').onclick = () => { offBoxes().forEach((b) => { b.checked = true; }); sendLook(); };
  ['lk-lights', 'lk-tilt', 'lk-side', 'lk-zoom', 'lk-lift', 'lk-follow', 'lk-snow', 'lk-quality', 'lk-changer', 'lk-stream', 'lk-fast', 'lk-size', 'lk-portal', 'lk-body', 'ov-on', 'ov-flat', 'ov-tilt', 'ov-turn', 'ov-depth'].forEach((id) => { $(id).oninput = sendLook; $(id).onchange = sendLook; });
  $('lk-lights').addEventListener('change', () => { if ($('lk-lights').value === 'christmas') { $('lk-snow').checked = true; sendLook(); } });
  document.querySelectorAll('.lk-pre').forEach((b) => b.onclick = () => { $('lk-tilt').value = b.dataset.t; $('lk-side').value = b.dataset.s; $('lk-zoom').value = b.dataset.z; $('lk-lift').value = 0; sendLook(); });
  $('pin-go').onclick = safe(async () => { await post('/api/admin/login', { pin: $('pin').value }); $('pin').value = ''; loadOwner(); });
  $('logout').onclick = safe(async () => { await post('/api/admin/logout'); loadOwner(); });
  const cmd = (c) => safe(async () => { await post('/api/admin/command', { cmd: c }); toast('Sent to the TV'); });
  $('c-pause').onclick = cmd('pause'); $('c-play').onclick = cmd('play'); $('c-skip').onclick = cmd('skip');
  document.querySelectorAll('.sess').forEach((b) => b.onclick = safe(async () => { await post('/api/admin/session', { minutes: +b.dataset.m }); toast('Session started'); loadOwner(); }));
  $('sess-stop').onclick = safe(async () => { await api('/api/admin/session', { method: 'DELETE' }); loadOwner(); });
  $('pair-go').onclick = safe(async () => { const r = await post('/api/admin/pair', { code: $('pair-code').value.trim() }); toast(r.name + ' is paired'); $('pair-code').value = ''; loadOwner(); });
  $('s-save').onclick = safe(async () => {
    const source = { kind: $('s-kind').value };
    Object.entries(SRC_FIELDS).forEach(([id, k]) => { source[k] = $(id).value; });
    await post('/api/admin/settings', { source });
    albumsLoaded = false; $('albums').innerHTML = ''; toast('Saved'); $('s-test').click();
  });
  $('s-test').onclick = async () => { $('s-msg').textContent = 'Checking…'; try { const r = await api('/api/admin/source/test'); $('s-msg').textContent = `Connected${r.server ? ' to ' + r.server : ''}: ${r.albums} albums`; } catch (e) { $('s-msg').textContent = e.message; } };
  $('s-rescan').onclick = async () => { $('s-msg').textContent = 'Reading the whole library…'; try { const r = await post('/api/admin/source/rescan'); $('s-msg').textContent = `Found ${r.albums} albums`; albumsLoaded = false; } catch (e) { $('s-msg').textContent = e.message; } };
  $('g-save').onclick = safe(async () => {
    await post('/api/admin/settings', { guests: { enabled: $('g-on').checked, picks_per_hour: +$('g-picks').value, skip_votes: +$('g-skip').value, join_code: $('g-code').value, order: $('g-order').value }, filler: $('filler').value, cards_every: +$('cards-every').value });
    toast('Saved'); refresh();
  });

  keys(); showCode(); refresh(); setInterval(refresh, 3000);
})();
