// Jukebox TV: plays songs straight from the media source, shows the CD carousel,
// and lets you browse with the remote. The brain decides what plays next.
(function () {
  const $ = (id) => document.getElementById(id);
  const audio = $('audio');
  const TOKEN_KEY = 'jbScreenToken';
  let token = localStorage.getItem(TOKEN_KEY) || '';
  let albums = [], sel = 0, followNow = true, lastKey = 0;
  let now = null, state = null, open = true, baseVolume = 1, brainVolume = 100;
  let albumView = null, songSel = 0, busy = false, failures = 0;

  // ---------- talking to the brain ----------
  async function api(path, opts = {}) {
    const r = await fetch(path, { ...opts, headers: { 'Content-Type': 'application/json', 'X-Screen-Token': token, ...(opts.headers || {}) } });
    if (r.status === 401 && path.startsWith('/api/screen/') && !path.startsWith('/api/screen/pair')) { token = ''; localStorage.removeItem(TOKEN_KEY); pair(); throw new Error('unpaired'); }
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.detail || r.statusText);
    return body;
  }
  const post = (path, body) => api(path, { method: 'POST', body: JSON.stringify(body || {}) });
  const fmt = (s) => { s = Math.max(0, Math.floor(s || 0)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
  const art = (id, size) => id ? `/api/art/${encodeURIComponent(id)}?size=${size || 400}` : '';
  function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.remove('hidden'); clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.add('hidden'), 3000); }

  // ---------- pairing ----------
  let pairing = false;
  async function pair() {
    if (pairing) return; pairing = true;
    $('pair').classList.remove('hidden');
    try {
      const p = await post('/api/screen/pair', { name: (window.JukeboxApp && JukeboxApp.deviceName && JukeboxApp.deviceName()) || 'TV' });
      $('paircode').textContent = p.code;
      for (;;) {
        const c = await api('/api/screen/pair/' + p.pair_id);
        if (c.approved) { token = c.token; localStorage.setItem(TOKEN_KEY, token); break; }
        await new Promise((r) => setTimeout(r, 2000));
      }
      $('pair').classList.add('hidden');
      pairing = false;
      start();
    } catch (e) { $('pairmsg').textContent = e.message; pairing = false; setTimeout(pair, 5000); }
  }

  // ---------- carousel ----------
  const VISIBLE = 6;
  const nodes = new Map();
  function renderCarousel() {
    const box = $('carousel');
    const playingAlbum = now && now.song.album_id;
    const keep = new Set();
    for (let d = -VISIBLE; d <= VISIBLE; d++) {
      const i = sel + d;
      if (i < 0 || i >= albums.length) continue;
      const a = albums[i];
      keep.add(a.id);
      let el = nodes.get(a.id);
      if (!el) {
        el = document.createElement('div');
        el.className = 'cd';
        const url = a.has_art === false ? '' : `url("${art(a.id, 400)}")`;
        el.innerHTML = `<div class="badge"></div><div class="art" style='background-image:${url}'><span></span></div><div class="reflect" style='background-image:${url}'></div>`;
        el.querySelector('.badge').textContent = a.code;
        el.querySelector('.art span').textContent = a.title;
        box.appendChild(el);
        nodes.set(a.id, el);
      }
      const ad = Math.abs(d), s = Math.sign(d);
      const vh = innerHeight / 100;
      const x = d === 0 ? 0 : s * (21 * vh + (ad - 1) * 12.8 * vh);
      el.style.transform = d === 0 ? 'translateZ(19vh)' : `translateX(${x}px) translateZ(${-ad * 5.5 * vh}px) rotateY(${-s * 58}deg)`;
      el.style.zIndex = 50 - ad;
      el.style.opacity = ad >= VISIBLE ? 0 : 1;
      el.classList.toggle('playing', a.id === playingAlbum);
      el.classList.toggle('sel', d === 0 && !followNow && a.id !== playingAlbum);
    }
    for (const [id, el] of nodes) if (!keep.has(id)) { el.remove(); nodes.delete(id); }
  }
  function centerOnPlaying() {
    if (!now) return;
    const i = albums.findIndex((a) => a.id === now.song.album_id);
    if (i >= 0) { sel = i; renderCarousel(); }
  }
  async function loadAlbums() {
    try { albums = await api('/api/screen/albums'); $('count').textContent = albums.length + ' albums'; sel = Math.min(sel, Math.max(0, albums.length - 1)); centerOnPlaying(); renderCarousel(); }
    catch (e) { $('count').textContent = 'Library: ' + e.message; }
  }

  // ---------- album panel ----------
  async function openAlbum() {
    const a = albums[sel];
    if (!a) return;
    albumView = await api('/api/albums/' + encodeURIComponent(a.id));
    songSel = 0;
    $('album-art').src = art(a.id, 400);
    $('album-code').textContent = a.code;
    $('album-title').textContent = a.title;
    $('album-sub').textContent = [a.artist, a.year, albumView.songs.length + ' songs'].filter(Boolean).join(' · ');
    renderSongs();
    $('album').classList.remove('hidden');
  }
  function closeAlbum() { albumView = null; $('album').classList.add('hidden'); }
  function renderSongs() {
    const ol = $('songs'); ol.innerHTML = '';
    const start = Math.max(0, Math.min(songSel - 4, albumView.songs.length - 10));
    albumView.songs.slice(start, start + 10).forEach((s, k) => {
      const li = document.createElement('li');
      if (start + k === songSel) li.className = 'sel';
      li.innerHTML = '<b></b><span></span><i></i>';
      li.children[0].textContent = s.code; li.children[1].textContent = s.title; li.children[2].textContent = fmt(s.duration);
      ol.appendChild(li);
    });
  }
  async function pickSong() {
    const s = albumView.songs[songSel];
    try { await post('/api/screen/pick', { id: s.id, now: !now }); toast(`${s.code} plays next`); closeAlbum(); refresh(); }
    catch (e) { toast(e.message); }
  }

  // ---------- remote ----------
  function back() {
    if (albumView) { closeAlbum(); return true; }
    if (!followNow) { followNow = true; centerOnPlaying(); return true; }
    return false;
  }
  window.jukeboxBack = back; // the Android app asks this before leaving
  addEventListener('keydown', (e) => {
    lastKey = Date.now();
    const k = e.key;
    if (!$('tap').classList.contains('hidden') && (k === 'Enter' || k === ' ')) { $('tapbtn').click(); e.preventDefault(); return; }
    if (albumView) {
      if (k === 'ArrowDown') { songSel = Math.min(albumView.songs.length - 1, songSel + 1); renderSongs(); }
      else if (k === 'ArrowUp') { songSel = Math.max(0, songSel - 1); renderSongs(); }
      else if (k === 'Enter') pickSong();
      else if (k === 'Escape' || k === 'Backspace' || k === 'GoBack' || k === 'BrowserBack') back();
      else return;
      e.preventDefault(); return;
    }
    if (k === 'ArrowLeft' || k === 'ArrowRight') { followNow = false; sel = Math.max(0, Math.min(albums.length - 1, sel + (k === 'ArrowLeft' ? -1 : 1))); renderCarousel(); }
    else if (k === 'Enter') openAlbum();
    else if (k === 'Escape' || k === 'Backspace' || k === 'GoBack' || k === 'BrowserBack') back();
    else if (k === 'MediaPlayPause' || k === 'MediaPlay' || k === 'MediaPause') { audio.paused ? audio.play() : audio.pause(); }
    else if (k === 'MediaTrackNext' || k === 'MediaFastForward') playNext();
    else return;
    e.preventDefault();
  });

  // ---------- playing ----------
  function applyVolume() { audio.volume = Math.max(0, Math.min(1, baseVolume * brainVolume / 100)); }
  function tintFrom(img) {
    try {
      const c = document.createElement('canvas'); c.width = c.height = 8;
      const x = c.getContext('2d'); x.drawImage(img, 0, 0, 8, 8);
      const d = x.getImageData(0, 0, 8, 8).data; let r = 0, g = 0, b = 0;
      for (let i = 0; i < d.length; i += 4) { r += d[i]; g += d[i + 1]; b += d[i + 2]; }
      const n = d.length / 4, m = Math.max(r, g, b) / n || 1, boost = 230 / m;
      window.JukeboxBG && JukeboxBG.setTint([r / n * boost, g / n * boost, b / n * boost]);
    } catch (e) { /* picture not readable: keep the tint */ }
  }
  function showNow() {
    if (!now) { $('title').textContent = 'Nothing to play yet'; $('sub').textContent = 'Pick a song from your phone'; return; }
    const s = now.song;
    $('title').textContent = s.title;
    $('sub').textContent = [s.artist, s.album].filter(Boolean).join(' · ');
    $('why').textContent = now.why === 'picked' ? ('NOW PLAYING' + (now.by ? ' · PICKED BY ' + now.by.toUpperCase() : '')) : 'NOW PLAYING · SHUFFLE';
    $('dur').textContent = fmt(s.duration);
    const img = new Image(); img.onload = () => tintFrom(img); img.src = art(s.album_id || s.id, 64);
    if (followNow) centerOnPlaying(); else renderCarousel();
  }
  async function playNext() {
    if (busy) return; busy = true;
    try {
      const r = await post('/api/screen/next');
      open = r.open; brainVolume = r.volume;
      now = r.now;
      showNow();
      if (now) {
        audio.src = now.url; applyVolume();
        await audio.play().catch(() => { $('tap').classList.remove('hidden'); });
      } else {
        audio.removeAttribute('src');
        setTimeout(playNext, 10000);
      }
    } catch (e) {
      if (e.message !== 'unpaired') { toast(e.message); setTimeout(playNext, 5000); }
    }
    busy = false;
  }
  $('tapbtn').onclick = () => { $('tap').classList.add('hidden'); audio.play().catch(() => {}); };
  audio.addEventListener('ended', () => playNext());
  audio.addEventListener('error', () => {
    if (!now) return;
    failures++;
    toast(`Couldn't play ${now.song.title}`);
    setTimeout(playNext, Math.min(30000, 1500 * failures));
  });
  audio.addEventListener('playing', () => { failures = 0; if (window.JukeboxBG) JukeboxBG.pulse = 1; });

  async function report() {
    if (!token) return;
    try {
      const r = await post('/api/screen/progress', { id: now ? now.song.id : '', position: audio.currentTime || 0, state: audio.paused ? 'pause' : 'play' });
      brainVolume = r.volume; applyVolume();
      for (const c of r.commands) {
        if (c === 'skip') playNext();
        else if (c === 'pause') audio.pause();
        else if (c === 'play') { if (!now) playNext(); else audio.play().catch(() => {}); }
      }
      if (open && !r.open) { audio.pause(); }
      if (!open && r.open) { if (now) audio.play().catch(() => {}); else playNext(); }
      open = r.open;
      $('closed').classList.toggle('hidden', open);
    } catch (e) { /* brain unreachable: keep playing what we have */ }
    const d = (now && now.song.duration) || audio.duration || 0;
    $('pos').textContent = fmt(audio.currentTime);
    if (audio.duration && isFinite(audio.duration)) $('dur').textContent = fmt(audio.duration);
    $('fill').style.width = d ? Math.min(100, 100 * audio.currentTime / (audio.duration || d)) + '%' : '0';
  }

  async function refresh() {
    try {
      state = await api('/api/state');
      $('name').textContent = (state.name || 'Jukebox').toUpperCase();
      const box = $('upnext'); box.innerHTML = '';
      (state.line || []).slice(0, 3).forEach((r) => {
        const c = document.createElement('div'); c.className = 'card';
        c.innerHTML = '<img alt=""><div><div class="t"></div><div class="b"></div></div>';
        c.querySelector('img').src = art(r.song.album_id || r.song.id, 120);
        c.querySelector('.t').textContent = (r.song.code ? r.song.code + ' · ' : '') + r.song.title;
        c.querySelector('.b').textContent = r.name ? 'Picked by ' + r.name + (r.votes > 1 ? ` · ▲ ${r.votes}` : '') : 'Picked';
        box.appendChild(c);
      });
      if (!box.children.length) box.innerHTML = '<div class="card"><div><div class="t">Shuffle</div><div class="b">Pick something from your phone</div></div></div>';
      const se = state.session;
      $('session').textContent = se && se.active ? `Session · ${Math.ceil(se.left / 60)} min left` : '';
    } catch (e) { /* try again next time */ }
    if (followNow === false && Date.now() - lastKey > 20000 && !albumView) { followNow = true; centerOnPlaying(); }
  }

  function clock() { const d = new Date(); $('clock').textContent = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }); }

  function start() {
    baseVolume = parseFloat(localStorage.getItem('jbVolume') || '1');
    $('joinurl').textContent = location.host;
    $('qr').src = '/api/qr?text=' + encodeURIComponent(location.origin + '/');
    loadAlbums(); refresh(); playNext();
    setInterval(report, 1000); setInterval(refresh, 3000); setInterval(loadAlbums, 10 * 60 * 1000);
  }
  clock(); setInterval(clock, 15000);
  addEventListener('resize', renderCarousel);
  if (token) start(); else pair();
})();
