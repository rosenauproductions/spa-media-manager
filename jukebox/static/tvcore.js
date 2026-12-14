// Shared by every TV look: pairing, asking the brain what to play, playing it from the source,
// reporting progress and obeying skip/pause/volume. A look supplies hooks:
//   ui.onNow(now) -> optional Promise: the music starts when it resolves (e.g. after the robot arm)
//   ui.onState(state), ui.onAlbums(albums), ui.onTick(position, duration, playing), ui.onClosed(bool)
(function () {
  const $ = (id) => document.getElementById(id);
  const TOKEN_KEY = 'jbScreenToken';
  // ?render=KEY: the media server's hidden browser drawing the 3D for a TV. It follows what's
  // playing but plays nothing itself and never moves the queue.
  const RENDER = new URLSearchParams(location.search).get('render') || '';
  // ?preview=1: inside the owner's editor. Shows the jukebox like the TV, plays nothing, needs the owner's login.
  const PREVIEW = new URLSearchParams(location.search).get('preview') === '1';
  const core = {
    render: !!RENDER, preview: PREVIEW,
    token: RENDER || localStorage.getItem(TOKEN_KEY) || '', now: null, state: null, albums: [], open: true,
    baseVolume: parseFloat(localStorage.getItem('jbVolume') || '1'), brainVolume: 100, audio: null, ui: {},
  };
  window.JukeboxTV = core;
  let busy = false, failures = 0, pairing = false;

  core.api = async function (path, opts = {}) {
    const r = await fetch(path, { ...opts, headers: { 'Content-Type': 'application/json', 'X-Screen-Token': core.token, ...(opts.headers || {}) } });
    if (r.status === 401 && !core.preview && path.startsWith('/api/screen/') && !path.startsWith('/api/screen/pair')) { core.token = ''; localStorage.removeItem(TOKEN_KEY); pair(); throw new Error('unpaired'); }
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.detail || r.statusText);
    return body;
  };
  core.post = (path, body) => core.api(path, { method: 'POST', body: JSON.stringify(body || {}) });
  core.fmt = (s) => { s = Math.max(0, Math.floor(s || 0)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
  core.art = (id, size) => id ? `/api/art/${encodeURIComponent(id)}?size=${size || 400}` : '';
  core.toast = function (msg) {
    let t = $('toast'); if (!t) return;
    t.textContent = msg; t.classList.remove('hidden'); clearTimeout(core.toast.h); core.toast.h = setTimeout(() => t.classList.add('hidden'), 3000);
  };
  const hook = (name, ...a) => { try { return core.ui[name] && core.ui[name](...a); } catch (e) { console.error(name, e); } };

  async function pair() {
    if (pairing) return; pairing = true;
    $('pair').classList.remove('hidden');
    try {
      const p = await core.post('/api/screen/pair', { name: (window.JukeboxApp && JukeboxApp.deviceName && JukeboxApp.deviceName()) || 'TV' });
      $('paircode').textContent = p.code;
      for (;;) {
        const c = await core.api('/api/screen/pair/' + p.pair_id);
        if (c.approved) { core.token = c.token; localStorage.setItem(TOKEN_KEY, core.token); break; }
        await new Promise((r) => setTimeout(r, 2000));
      }
      $('pair').classList.add('hidden'); pairing = false; begin();
    } catch (e) { $('pairmsg').textContent = e.message; pairing = false; setTimeout(pair, 5000); }
  }

  core.applyVolume = () => { core.audio.volume = Math.max(0, Math.min(1, core.baseVolume * core.brainVolume / 100)); };

  core.playNext = async function () {
    if (busy) return; busy = true;
    try {
      const r = await core.post('/api/screen/next');
      core.open = r.open; core.brainVolume = r.volume;
      core.now = r.now;
      const wait = hook('onNow', core.now);
      if (core.now) {
        const a = core.audio;
        a.pause(); a.src = playable(core.now.url); a.load(); core.applyVolume();
        // the song starts once the disc is on the turntable (the arm can take a while on a big wheel)
        if (wait && wait.then) await Promise.race([wait, new Promise((res) => setTimeout(res, 45000))]);
        await a.play().catch(() => { $('tap').classList.remove('hidden'); });
      } else {
        core.audio.removeAttribute('src');
        setTimeout(core.playNext, 10000);
      }
    } catch (e) {
      if (e.message !== 'unpaired') { core.toast(e.message); setTimeout(core.playNext, 5000); }
    }
    busy = false;
  };

  async function report() {
    if (!core.token) return;
    const a = core.audio;
    try {
      const r = await core.post('/api/screen/progress', { id: core.now ? core.now.song.id : '', position: a.currentTime || 0, state: a.paused ? 'pause' : 'play', diag: core.diag });
      core.brainVolume = r.volume; core.applyVolume();
      for (const c of r.commands) {
        if (c === 'skip') core.playNext();
        else if (c === 'pause') a.pause();
        else if (c === 'play') { if (!core.now) core.playNext(); else a.play().catch(() => {}); }
      }
      if (core.open && !r.open) a.pause();
      if (!core.open && r.open) { if (core.now) a.play().catch(() => {}); else core.playNext(); }
      if (core.open !== r.open) hook('onClosed', !r.open);
      core.open = r.open;
      $('closed').classList.toggle('hidden', core.open);
    } catch (e) { /* brain unreachable: keep playing */ }
    const dur = (a.duration && isFinite(a.duration)) ? a.duration : (core.now && core.now.song.duration) || 0;
    hook('onTick', a.currentTime || 0, dur, !a.paused);
  }

  core.refresh = async function () {
    try {
      core.state = await core.api('/api/state'); hook('onState', core.state);
      radioTrack(core.state);
      if (core.state.source === 'tv' && Date.now() - local.synced > 30 * 60000) syncLocal();
    } catch (e) { /* next time */ }
  };

  // ---------- internet radio: the brain plays it ~20 s behind live and says when each song starts ----------
  let radioShown = null;
  function radioTrack(st) {
    const r = st && st.radio, now = st && st.now;
    if (!r || !now || now.song.id !== 'radio-live') { radioShown = null; return; }
    const skew = (st.time || Date.now() / 1000) - Date.now() / 1000;      // the brain's clock minus ours
    const soon = r.next && r.next.at - (Date.now() / 1000 + skew) < 6;    // start the arm a few seconds early
    const t = soon ? r.next : r.track;
    if (!t || t.id === radioShown) return;
    radioShown = t.id;
    hook('onNow', { ...now, song: t, why: 'radio', by: r.station });
  }

  // ---------- music on this TV itself (or a USB stick in it), through the TV app ----------
  const app = window.JukeboxApp;
  const local = { base: '', synced: 0, busy: false };
  function playable(url) {
    if (!url || !url.startsWith('local:')) return url;
    if (!local.base && app && app.localMusic) local.base = app.localMusic();
    if (!local.base) { core.toast('This song is on the jukebox TV\'s own storage'); return ''; }
    return local.base + '/song/' + encodeURIComponent(url.slice(6));
  }
  async function syncLocal() {
    if (local.busy || !app || !app.localMusic) return;
    local.busy = true; local.synced = Date.now();
    try {
      local.base = app.localMusic();
      if (!local.base) { core.toast('Allow the jukebox to read music on this TV'); local.synced = 0; return; }
      const songs = JSON.parse(app.localLibrary() || '[]');
      const r = await core.post('/api/screen/library', { songs });
      if (r.ignored) return;
      core.toast(`Found ${r.songs} songs on this TV`);
      core.loadAlbums();
      for (const id of r.need_art || []) {   // album pictures, a few at a time
        const b64 = app.localArt(id);
        if (!b64) continue;
        const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
        await fetch('/api/screen/art/' + encodeURIComponent(id), { method: 'POST', body: bin, headers: { 'X-Screen-Token': core.token } }).catch(() => {});
      }
      if ((r.need_art || []).length) core.loadAlbums();
    } catch (e) { core.toast('Reading this TV\'s music failed: ' + e.message); }
    finally { local.busy = false; }
  }
  window.jukeboxLocalReady = () => { local.synced = 0; syncLocal(); };
  core.loadAlbums = async function () {
    try { core.albums = await core.api('/api/screen/albums'); hook('onAlbums', core.albums); } catch (e) { hook('onAlbums', [], e.message); }
  };
  core.pick = async function (id, playNow) {
    try { await core.post('/api/screen/pick', { id, now: playNow }); core.refresh(); return true; }
    catch (e) { core.toast(e.message); return false; }
  };
  core.flip = (delta) => core.post('/api/screen/flip', { delta }).then((s) => { core.refresh(); return s; }).catch((e) => core.toast(e.message));

  function mirror() {   // render mode: follow the song the TV is playing
    hook('onReady');
    core.loadAlbums();
    let shown = null;
    const look = async () => {
      await core.refresh();
      const now = core.state && core.state.now;
      const id = now ? now.song.id : null;
      if (id !== shown) { shown = id; core.now = now; hook('onNow', now); }
      if (now) hook('onTick', now.position || 0, now.song.duration || 0, now.state !== 'pause');
    };
    look(); setInterval(look, 700); setInterval(core.loadAlbums, 10 * 60 * 1000);
  }

  function begin() {
    if (core.render || core.preview) return mirror();
    hook('onReady');
    core.loadAlbums(); core.refresh(); core.playNext();
    setInterval(report, 1000); setInterval(core.refresh, 2000); setInterval(core.loadAlbums, 10 * 60 * 1000);
  }

  core.start = function (ui) {
    core.ui = ui || {};
    core.audio = $('audio');
    core.audio.addEventListener('ended', () => core.playNext());
    core.audio.addEventListener('playing', () => { failures = 0; hook('onPlaying'); });
    core.audio.addEventListener('error', () => {
      if (!core.now) return;
      failures++; core.toast(`Couldn't play ${core.now.song.title}`);
      setTimeout(core.playNext, Math.min(30000, 1500 * failures));
    });
    $('tapbtn').onclick = () => { $('tap').classList.add('hidden'); core.audio.play().catch(() => {}); };
    addEventListener('keydown', (e) => {
      if (!$('tap').classList.contains('hidden') && (e.key === 'Enter' || e.key === ' ')) { $('tapbtn').click(); e.preventDefault(); return; }
      if (['MediaPlayPause', 'MediaPlay', 'MediaPause'].includes(e.key)) { core.audio.paused ? core.audio.play() : core.audio.pause(); e.preventDefault(); return; }
      if (e.key === 'MediaTrackNext' || e.key === 'MediaFastForward') { core.playNext(); e.preventDefault(); return; }
      hook('onKey', e);
    });
    if (core.token || core.preview) begin(); else pair();
  };
})();
