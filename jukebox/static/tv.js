// Classic look (/tv?look=classic): the flat CD carousel. Playback lives in tvcore.js.
(function () {
  const $ = (id) => document.getElementById(id);
  const core = window.JukeboxTV;
  const api = core.api, art = core.art, fmt = core.fmt, toast = core.toast;
  let albums = [], sel = 0, followNow = true, lastKey = 0;
  let albumView = null, songSel = 0;
  const nowOf = () => core.now;

  // ---------- carousel ----------
  const VISIBLE = 6;
  const nodes = new Map();
  function renderCarousel() {
    const box = $('carousel');
    const playingAlbum = nowOf() && nowOf().song.album_id;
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
    const now = nowOf(); if (!now) return;
    const i = albums.findIndex((a) => a.id === now.song.album_id);
    if (i >= 0) { sel = i; renderCarousel(); }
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
    if (await core.pick(s.id, !core.now)) { toast(`${s.code} plays next`); closeAlbum(); }
  }

  // ---------- remote ----------
  function back() {
    if (albumView) { closeAlbum(); return true; }
    if (!followNow) { followNow = true; centerOnPlaying(); return true; }
    return false;
  }
  window.jukeboxBack = back; // the Android app asks this before leaving
  function onKey(e) {
    lastKey = Date.now();
    const k = e.key;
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
    else return;
    e.preventDefault();
  }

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
  function showNow(now) {
    if (!now) { $('title').textContent = 'Nothing to play yet'; $('sub').textContent = 'Pick a song from your phone'; return; }
    const s = now.song;
    $('title').textContent = s.title;
    $('sub').textContent = [s.artist, s.album].filter(Boolean).join(' · ');
    $('why').textContent = now.why === 'picked' ? ('NOW PLAYING' + (now.by ? ' · PICKED BY ' + now.by.toUpperCase() : '')) : 'NOW PLAYING · SHUFFLE';
    $('dur').textContent = fmt(s.duration);
    const img = new Image(); img.onload = () => tintFrom(img); img.src = art(s.album_id || s.id, 64);
    if (followNow) centerOnPlaying(); else renderCarousel();
  }
  function showState(state) {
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
    if (followNow === false && Date.now() - lastKey > 20000 && !albumView) { followNow = true; centerOnPlaying(); }
  }
  function clock() { const d = new Date(); $('clock').textContent = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }); }
  clock(); setInterval(clock, 15000);
  addEventListener('resize', renderCarousel);
  core.start({
    onReady() { $('joinurl').textContent = location.host; $('qr').src = '/api/qr?text=' + encodeURIComponent(location.origin + '/'); },
    onAlbums(list, err) {
      if (err) { $('count').textContent = 'Library: ' + err; return; }
      albums = list; $('count').textContent = albums.length + ' albums';
      sel = Math.min(sel, Math.max(0, albums.length - 1)); centerOnPlaying(); renderCarousel();
    },
    onNow: showNow,
    onState: showState,
    onKey,
    onPlaying() { if (window.JukeboxBG) JukeboxBG.pulse = 1; },
    onTick(pos, dur) {
      $('pos').textContent = fmt(pos); $('dur').textContent = fmt(dur);
      $('fill').style.width = dur ? Math.min(100, 100 * pos / dur) + '%' : '0';
    },
  });
})();
