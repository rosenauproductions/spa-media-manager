// Shared by every TV look: pairing, asking the brain what to play, playing it from the source,
// reporting progress and obeying skip/pause/volume. A look supplies hooks:
//   ui.onNow(now) -> optional Promise: the music starts when it resolves (e.g. after the robot arm)
//   ui.onState(state), ui.onAlbums(albums), ui.onTick(position, duration, playing), ui.onClosed(bool)
(function () {
  const $ = (id) => document.getElementById(id);
  const TOKEN_KEY = 'jbScreenToken';
  const core = {
    token: localStorage.getItem(TOKEN_KEY) || '', now: null, state: null, albums: [], open: true,
    baseVolume: parseFloat(localStorage.getItem('jbVolume') || '1'), brainVolume: 100, audio: null, ui: {},
  };
  window.JukeboxTV = core;
  let busy = false, failures = 0, pairing = false;

  core.api = async function (path, opts = {}) {
    const r = await fetch(path, { ...opts, headers: { 'Content-Type': 'application/json', 'X-Screen-Token': core.token, ...(opts.headers || {}) } });
    if (r.status === 401 && path.startsWith('/api/screen/') && !path.startsWith('/api/screen/pair')) { core.token = ''; localStorage.removeItem(TOKEN_KEY); pair(); throw new Error('unpaired'); }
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
        a.pause(); a.src = core.now.url; a.load(); core.applyVolume();
        if (wait && wait.then) await Promise.race([wait, new Promise((res) => setTimeout(res, 15000))]);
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
      const r = await core.post('/api/screen/progress', { id: core.now ? core.now.song.id : '', position: a.currentTime || 0, state: a.paused ? 'pause' : 'play' });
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
    try { core.state = await core.api('/api/state'); hook('onState', core.state); } catch (e) { /* next time */ }
  };
  core.loadAlbums = async function () {
    try { core.albums = await core.api('/api/screen/albums'); hook('onAlbums', core.albums); } catch (e) { hook('onAlbums', [], e.message); }
  };
  core.pick = async function (id, playNow) {
    try { await core.post('/api/screen/pick', { id, now: playNow }); core.refresh(); return true; }
    catch (e) { core.toast(e.message); return false; }
  };
  core.flip = (delta) => core.post('/api/screen/flip', { delta }).then((s) => { core.refresh(); return s; }).catch((e) => core.toast(e.message));

  function begin() {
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
    if (core.token) begin(); else pair();
  };
})();
