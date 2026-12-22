/* SpaCast Music and Video – web app (no build step, no inline handlers: CSP friendly). */
"use strict";

// ---------- tiny helpers ----------
const $ = (s, r = document) => r.querySelector(s);
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "style") el.setAttribute("style", v);
    else if (k === "html") el.innerHTML = v;
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const btn = (label, onclick, cls = "") => h("button", { class: "btn " + cls, onclick }, label);
const fmtTime = (s) => { s = Math.max(0, Math.floor(s || 0)); const m = Math.floor(s / 60);
  return s >= 3600 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}` : `${m}:${String(s % 60).padStart(2, "0")}`; };
const fmtSize = (b) => b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.round((b || 0) / 1e3) + " KB";
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function toast(msg, err = false) {
  const t = $("#toast"); t.textContent = msg; t.className = "show" + (err ? " err" : "");
  clearTimeout(t._t); t._t = setTimeout(() => (t.className = ""), 3500);
}

// Long text scrolls sideways (pause, glide to the end, pause, back) instead of being cut off.
function setMarquee(el, text) {
  if (el.dataset.text === text) return;
  el.dataset.text = text;
  el.classList.remove("marquee");
  el.innerHTML = "";
  const inner = h("span", {}, text);
  el.append(inner);
  requestAnimationFrame(() => {
    const over = inner.scrollWidth - el.clientWidth;
    if (over > 4) {
      el.classList.add("marquee");
      el.style.setProperty("--over", `-${over + 8}px`);
      el.style.setProperty("--dur", `${Math.max(6, 4 + over / 30)}s`);
    }
  });
}
async function api(path, opts = {}) {
  const o = { method: opts.method || (opts.body !== undefined ? "POST" : "GET"), headers: { "X-Spa": "1" } };
  if (opts.body instanceof FormData) o.body = opts.body;
  else if (opts.body !== undefined) { o.body = JSON.stringify(opts.body); o.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, o);
  if (r.status === 401) { state.me = null; showLogin(); throw new Error("Please log in"); }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.detail) || r.statusText);
  return data;
}
async function act(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg); return r; }
  catch (e) { toast(e.message, true); throw e; }
}
function upload(path, files, field, onProgress) {
  return new Promise((resolve, reject) => {
    const fd = new FormData(); for (const f of files) fd.append(field, f);
    const x = new XMLHttpRequest(); x.open("POST", path); x.setRequestHeader("X-Spa", "1");
    x.upload.onprogress = (e) => e.lengthComputable && onProgress && onProgress(e.loaded / e.total);
    x.onload = () => { let d = {}; try { d = JSON.parse(x.responseText); } catch (_) {}
      x.status < 300 ? resolve(d) : reject(new Error(d.detail || x.statusText)); };
    x.onerror = () => reject(new Error("Upload failed")); x.send(fd);
  });
}
function modal(build) {
  const m = $("#modal"), s = $("#sheet"); s.innerHTML = "";
  const close = () => { m.hidden = true; s.innerHTML = ""; };
  s.append(...[].concat(build(close))); m.hidden = false;
  m.onclick = (e) => { if (e.target === m) close(); };
  return close;
}
function confirmBox(text, yesLabel = "Delete") {
  return new Promise((res) => modal((close) => [h("p", {}, text),
    h("div", { class: "row end" }, btn("Cancel", () => { close(); res(false); }),
      btn(yesLabel, () => { close(); res(true); }, "primary"))]));
}
// Weekly automatic backups kept on the Pi (the newest 4).
function autoBackups(reload) {
  const box = h("div", { style: "margin-top:12px" });
  async function load() {
    const r = await api("/api/backups").catch(() => null);
    if (!r) return;
    box.innerHTML = "";
    box.append(h("h3", {}, "Automatic backups on the Pi"),
      h("p", { class: "small muted" }, `Saved by itself once a week; the newest ${r.keep} are kept. Every setup file also keeps a last-good copy that comes back by itself if a power cut ever damages it.`),
      h("ul", { class: "list" }, ...(r.items.length ? r.items.map((b) => h("li", {},
        h("div", { class: "t" }, h("b", {}, new Date(b.at * 1000).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric", year: "numeric" })),
          h("div", { class: "small muted" }, fmtSize(b.size))),
        h("a", { class: "btn sm", href: "/api/backups/" + encodeURIComponent(b.name), download: "" }, "Download"),
        btn("Restore", async () => { if (await confirmBox("Put back the settings, schedules, playlists and streams from this backup?", "Restore")) {
          await act(() => api(`/api/backups/${encodeURIComponent(b.name)}/restore`, { body: {} }), "Restored"); reload(); } }, "sm")))
        : [h("li", { class: "muted" }, "None yet: the first one is saved a few minutes after start-up.")])),
      h("div", { class: "row end" }, btn("Save one now", async () => { await act(() => api("/api/backups", { body: {} }), "Backup saved"); load(); }, "sm")));
  }
  load();
  return box;
}

// Safe unplug: shut down, then say when it's safe (the page can no longer reach the Pi + a few seconds).
async function safeUnplug() {
  if (!(await confirmBox("Shut SpaCast down so it can be unplugged safely? Music and the TV stop. Plug it back in to start again.", "Shut down"))) return;
  try { await api("/api/system/shutdown", { body: {} }); } catch (e) { return toast(e.message, true); }
  const msg = h("p", {}, "Shutting down… Don't unplug yet.");
  const bar = progressBar(); bar.set(0.05);
  const close = modal(() => [h("h2", {}, "⏻ Shutting down"), msg, bar,
    h("p", { class: "small muted" }, "It's safe when this says so, the TV shows “Safe to unplug”, or the Pi's green light stops flashing.")]);
  const t0 = Date.now();
  let goneAt = 0;
  const step = async () => {
    const secs = (Date.now() - t0) / 1000;
    const up = await fetch("/api/me", { cache: "no-store", signal: AbortSignal.timeout(2000) }).then(() => true).catch(() => false);
    if (!up && !goneAt) goneAt = Date.now();
    const done = goneAt && Date.now() - goneAt > 8000;
    bar.set(done ? 1 : Math.min(0.9, 0.05 + secs * 0.03));
    if (done) { msg.innerHTML = ""; msg.append(h("b", { class: "ok" }, "✅ Safe to unplug now.")); return; }
    if (secs > 90) { msg.textContent = "It's taking a while. Wait until the green light on the Pi stops flashing, then unplug."; return; }
    setTimeout(step, 1500);
  };
  setTimeout(step, 3000);
  return close;
}
// Update progress: the same live data as the TV's update screen, until the Pi stops answering
// (the web app restarts near the end, or a reboot), then waits for it to come back and says how it went.
async function updateProgress(started) {
  const t0 = started || Date.now() / 1000;
  const head = h("p", {}, "Starting the update…");
  const bar = progressBar(); bar.set(0.03);
  const steps = h("div", { class: "small", style: "display:grid;grid-template-columns:1fr 1fr;gap:2px 16px;margin:8px 0" });
  const commits = h("ul", { class: "small muted", style: "margin:4px 0 8px 18px;padding:0" });
  const log = h("pre", { class: "small", style: "max-height:220px;overflow:auto;white-space:pre-wrap;background:var(--bg);padding:8px;border-radius:8px;margin:0" });
  let stop = false;
  const close = modal((c) => [h("h2", {}, "⟳ Updating SpaCast"), head, bar, steps, commits,
    h("details", {}, h("summary", { class: "small muted" }, "Details (what the update is printing)"), log),
    h("div", { class: "row end" }, btn("Close", () => { stop = true; c(); }))]);
  const mark = { ok: "✓", wait: "○", warn: "!", off: "–", info: "•" };
  let lost = 0, sawRunning = false;
  const step = async () => {
    if (stop) return;
    let r = null;
    try { r = await fetch("/api/system/update-status", { cache: "no-store", headers: { "X-Spa": "1" }, signal: AbortSignal.timeout(4000) }).then((x) => x.ok ? x.json() : null); }
    catch (e) { r = null; }
    if (!r) {
      lost = lost || Date.now();
      const secs = Math.round((Date.now() - lost) / 1000);
      head.innerHTML = ""; head.append(h("b", {}, "SpaCast is restarting… "), h("span", { class: "muted" }, `waiting for it to come back (${secs}s)`));
      if (secs > 240) { head.textContent = "It's taking longer than usual. Check the TV, or reload this page in a minute."; return; }
      return setTimeout(step, 2000);
    }
    lost = 0;
    if (r.running) {
      sawRunning = true;
      const st = r.status || {};
      head.innerHTML = ""; head.append(h("b", {}, st.step || "Working…"), st.n ? h("span", { class: "muted" }, ` · step ${st.n} of ${st.total}`) : "");
      bar.set(r.progress || 0.03);
      steps.innerHTML = ""; (r.steps || []).forEach(([s, t]) => steps.append(h("div", { class: s === "warn" ? "warn" : s === "wait" ? "muted" : "" }, `${mark[s] || "•"} ${t}`)));
      if ((st.commits || []).length && !commits.childElementCount) st.commits.forEach((c) => commits.append(h("li", {}, c)));
      const atEnd = log.scrollTop + log.clientHeight >= log.scrollHeight - 4;
      log.textContent = r.log || ""; if (atEnd) log.scrollTop = log.scrollHeight;
      return setTimeout(step, 2000);
    }
    const last = r.last;
    if (last && last.finished >= t0 - 5) {
      bar.set(1); steps.innerHTML = "";
      head.innerHTML = "";
      if (last.ok) head.append(h("b", { class: "ok" }, last.changes === 0 ? "✅ Already up to date." : `✅ Updated: version ${last.from} → ${last.to}`),
        h("span", { class: "muted" }, ` (${Math.max(1, Math.round((last.finished - last.started) / 60))} min)`));
      else head.append(h("b", { class: "bad" }, `Update stopped at “${last.step || "?"}”. Nothing is lost; the details below say why.`));
      if (!last.ok && r.log) log.textContent = r.log;
      head.append(h("div", { class: "small muted" }, "Reload the page to see the new version's changes.", " ", btn("Reload", () => location.reload())));
      return;
    }
    if (!sawRunning && Date.now() / 1000 - t0 < 30) return setTimeout(step, 1500);  // not started yet
    head.textContent = "The update finished."; bar.set(1);
  };
  setTimeout(step, 1000);
  return close;
}
// Reboot: say what's happening until SpaCast answers again.
async function rebootWatch() {
  const msg = h("p", {}, "Rebooting… the TV shows the SpaCast logo while it starts.");
  const bar = progressBar(); bar.set(0.03);
  modal(() => [h("h2", {}, "⟳ Rebooting"), msg, bar]);
  const t0 = Date.now(); let wentDown = false;
  const step = async () => {
    const secs = (Date.now() - t0) / 1000;
    const up = await fetch("/api/me", { cache: "no-store", signal: AbortSignal.timeout(2000) }).then((x) => x.ok).catch(() => false);
    if (!up) wentDown = true;
    bar.set(Math.min(0.95, secs / 90));
    if (up && wentDown) { msg.innerHTML = ""; msg.append(h("b", { class: "ok" }, `✅ SpaCast is back (${Math.round(secs)} s).`)); bar.set(1); setTimeout(() => location.reload(), 2500); return; }
    msg.textContent = wentDown ? `Starting up… ${Math.round(secs)} s` : "Shutting down the old session…";
    if (secs > 300) { msg.textContent = "It's taking a while. Check the TV, then reload this page."; return; }
    setTimeout(step, 2000);
  };
  setTimeout(step, 3000);
}
function fmtUptime(s) {
  const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600), mm = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${hh}h` : hh ? `${hh}h ${mm}m` : `${mm} min`;
}
function field(label, input) { return h("label", { class: "field" }, h("span", {}, label), input); }
function dropZone(text, accept, onFiles) {
  const input = h("input", { type: "file", multiple: true, accept, style: "display:none",
    onchange: () => { onFiles([...input.files]); input.value = ""; } });
  const z = h("div", { class: "drop", onclick: () => input.click() }, text, input);
  z.addEventListener("dragover", (e) => { e.preventDefault(); z.classList.add("over"); });
  z.addEventListener("dragleave", () => z.classList.remove("over"));
  z.addEventListener("drop", (e) => { e.preventDefault(); z.classList.remove("over"); onFiles([...e.dataTransfer.files]); });
  return z;
}
function progressBar() { const inner = h("div"); const el = h("div", { class: "progress" }, inner);
  el.set = (f) => (inner.style.width = Math.round(f * 100) + "%"); return el; }

// ---------- state & routing ----------
const state = { me: null, tab: "music", status: null, timer: null };
const TABS = [
  { id: "music", icon: "♫", label: "Music" },
  { id: "library", icon: "≣", label: "Library" },
  { id: "playlists", icon: "☰", label: "Playlists" },
  { id: "radio", icon: "📻", label: "Radio" },
  { id: "screen", icon: "▣", label: "Screen" },
  { id: "speakers", icon: "🔊", label: "Speakers" },
  { id: "jukebox", icon: "◎", label: "Jukebox", jukebox: true },
  { id: "admin", icon: "⚙", label: "Admin", admin: true },
];
const jukeboxOn = () => !!(state.me && state.me.jukebox && state.me.jukebox.enabled);
const isAdmin = () => state.me && state.me.user && state.me.user.role === "admin";

function renderNav() {
  const nav = $("#tabs"); nav.innerHTML = "";
  for (const t of TABS) {
    if (t.admin && !isAdmin()) continue;
    if (t.jukebox && !jukeboxOn()) continue;
    nav.append(h("button", { class: state.tab === t.id ? "on" : "", onclick: () => go(t.id) },
      h("span", { class: "ic" }, t.icon), h("span", {}, t.label)));
  }
  const u = state.me && state.me.user;
  $("#who").innerHTML = "";
  if (u && !["local", "setup"].includes(u.username)) {
    $("#who").append(h("span", {}, `${u.username} (${u.role})`),
      btn("Log out", async () => { await api("/api/logout", { body: {} }); location.reload(); }, "sm"));
  }
}
function go(tab) {
  state.tab = tab; location.hash = tab; renderNav();
  const t = TABS.find((x) => x.id === tab) || TABS[0];
  $("#title").textContent = t.label;
  $("#view").innerHTML = "";
  (VIEWS[tab] || VIEWS.music)($("#view"));
}

// ---------- login / first-run setup ----------
function showLogin() {
  $("#nav").style.display = "none"; $("#mini").innerHTML = "";
  const setup = state.me && state.me.needs_setup;
  const user = h("input", { type: "text", autocomplete: "username", autocapitalize: "none" });
  const pw = h("input", { type: "password", autocomplete: setup ? "new-password" : "current-password" });
  const submit = async (e) => {
    e.preventDefault();
    await act(() => api(setup ? "/api/setup" : "/api/login", { body: { username: user.value, password: pw.value } }));
    location.reload();
  };
  $("#title").textContent = ""; $("#who").innerHTML = "";
  const v = $("#view"); v.innerHTML = "";
  v.append(h("form", { class: "card login", onsubmit: submit },
    h("div", { class: "brand" }, h("img", { src: "/static/icons/icon-192.png", alt: "" }), h("span", {}, "SpaCast")),
    h("p", { class: "muted" }, setup ? "Welcome! Create the admin account for this SpaCast." : "Music and Video. Please log in."),
    field("User name", user), field(setup ? "Password (at least 8 characters)" : "Password", pw),
    h("div", { class: "row end" }, h("button", { class: "btn primary", type: "submit" }, setup ? "Create admin" : "Log in"))));
  user.focus();
}

// ---------- mini player (always visible) ----------
async function pollStatus() {
  try { state.status = await api("/api/music/status"); } catch (_) { state.status = null; }
  renderMini();
  if (state.tab === "music" && VIEWS.music.update) VIEWS.music.update();
}
function songLabel(s) { if (!s || !s.song) return "Nothing playing";
  const so = s.song; return so.artist ? `${so.title} — ${so.artist}` : so.title || so.name || so.file; }
function renderMini() {
  const m = $("#mini"); m.innerHTML = "";
  if (!state.status || state.tab === "music") return;
  const s = state.status;
  m.append(h("div", { class: "t", onclick: () => go("music"), style: "cursor:pointer" }, songLabel(s)),
    btn("⏮", () => control("previous"), "icon"),
    btn(s.state === "play" ? "⏸" : "▶", () => control("toggle"), "icon primary"),
    btn("⏭", () => control("next"), "icon"));
}
async function control(action) { await act(() => api("/api/music/control", { body: { action } })); pollStatus(); }

// ---------- views ----------
const VIEWS = {};

VIEWS.music = (v) => {
  const title = h("b"), sub = h("div", { class: "muted" }), time = h("span", { class: "small muted" });
  const seek = h("input", { type: "range", min: 0, max: 100, value: 0 });
  const vol = h("input", { type: "range", min: 0, max: 100, value: 50 });
  const playBtn = btn("▶", () => control("toggle"), "big");
  // Random order and repeat: big toggle buttons next to play (MPD remembers them across restarts).
  const modeBtn = (icon, label, key) => {
    const b = h("button", { class: "btn toggle", title: label, "aria-pressed": "false" }, icon);
    b.onclick = async () => {
      const on = b.getAttribute("aria-pressed") !== "true";
      b.setAttribute("aria-pressed", String(on)); b.classList.toggle("on", on);
      await act(() => api("/api/music/mode", { body: { [key]: on } }), `${label}: ${on ? "on" : "off"}`);
    };
    b.set = (on) => { b.setAttribute("aria-pressed", String(!!on)); b.classList.toggle("on", !!on); };
    return b;
  };
  const rnd = modeBtn("⤮", "Random order", "random");
  const rep = modeBtn("↻", "Repeat", "repeat");
  const modeNote = h("span", { class: "small muted" });
  let dragging = false;
  seek.addEventListener("input", () => (dragging = true));
  seek.addEventListener("change", async () => { dragging = false;
    await api("/api/music/seek", { body: { seconds: (seek.value / 100) * (state.status.duration || 0) } }); });
  vol.addEventListener("change", () => api("/api/music/volume", { body: { volume: +vol.value } }));
  const queueList = h("ul", { class: "list" });
  const noteEl = h("div", { class: "small warn" });
  const rate = rateCard();

  v.append(
    h("div", { class: "card" },
      h("div", { class: "now-card" }, h("div", { class: "art" }, "♫"), h("div", { class: "meta" }, title, sub, time)),
      seek,
      h("div", { class: "controls" }, rnd, btn("⏮", () => control("previous")), playBtn, btn("⏭", () => control("next")),
        btn("⏹", () => control("stop")), rep),
      h("div", { class: "row" }, h("span", {}, "🔈"), h("div", { class: "grow" }, vol), h("span", {}, "🔊")),
      h("div", { class: "row small", style: "margin-top:8px" }, modeNote, noteEl)),
    sessionCard(),
    rate.card,
    alwaysPlayCard(),
    autoplayCard(),
    playbackCard(),
    h("div", { class: "card" },
      h("div", { class: "row" }, h("h2", { class: "grow" }, "Up next"),
        btn("⤮ Mix up", async () => { await act(() => api("/api/music/shuffle-queue", { body: {} }), "Mixed up"); loadQueue(); }, "sm"),
        btn("Save as playlist", async () => {
          const name = prompt("Playlist name"); if (!name) return;
          await act(() => api("/api/music/playlists", { body: { name, from_queue: true } }), "Saved");
        }, "sm"),
        btn("Clear", async () => { await act(() => api("/api/music/queue/clear", { body: {} })); loadQueue(); }, "sm danger")),
      queueList));

  async function loadQueue() {
    const q = await api("/api/music/queue").catch(() => []);
    queueList.innerHTML = "";
    if (!q.length) queueList.append(h("li", { class: "muted" }, "The queue is empty. Add songs from the Library, Playlists or Radio."));
    const cur = state.status && state.status.song ? state.status.song.pos : -1;
    q.forEach((t, i) => queueList.append(h("li", { class: t.pos === cur ? "now" : "" },
      h("div", { class: "t", style: "cursor:pointer", onclick: async () => { await api("/api/music/queue/play", { body: { pos: i } }); pollStatus(); } },
        h("b", {}, t.title), h("div", { class: "small muted" }, t.stream ? "Web stream" : [t.artist, t.album].filter(Boolean).join(" · "))),
      h("span", { class: "small muted" }, t.duration ? fmtTime(t.duration) : ""),
      i > 0 ? btn("↑", async () => { await api("/api/music/queue/move", { body: { from: i, to: i - 1 } }); loadQueue(); }, "sm") : null,
      btn("✕", async () => { await api("/api/music/queue/remove", { body: { pos: i } }); loadQueue(); }, "sm"))));
  }
  let lastSong = null;
  VIEWS.music.update = () => {
    const s = state.status; if (!s) { title.textContent = "Music player is starting…"; return; }
    setMarquee(title, s.song ? s.song.title : "Nothing playing");
    sub.textContent = s.song ? (s.song.stream ? (s.song.name || "Web stream") : [s.song.artist, s.song.album].filter(Boolean).join(" · ")) : "Pick something from the Library or Radio";
    time.textContent = s.duration ? `${fmtTime(s.elapsed)} / ${fmtTime(s.duration)}` : s.elapsed ? fmtTime(s.elapsed) : "";
    if (!dragging) seek.value = s.duration ? (s.elapsed / s.duration) * 100 : 0;
    seek.disabled = !s.duration;
    if (document.activeElement !== vol && s.volume >= 0) vol.value = s.volume;
    playBtn.textContent = s.state === "play" ? "⏸" : "▶";
    rnd.set(s.random); rep.set(s.repeat);
    modeNote.textContent = [s.random ? "⤮ Random order" : "", s.repeat ? "↻ Repeat" : ""].filter(Boolean).join(" · ");
    const outs = s.outputs.filter((o) => o.enabled).map((o) => o.label || o.name);
    noteEl.textContent = outs.length ? "Playing on: " + outs.join(", ") : "";
    const key = s.song ? s.song.file + s.song.pos : "";
    if (key !== lastSong) { lastSong = key; loadQueue(); setTimeout(rate.load, 2500); }
  };
  VIEWS.music.update(); loadQueue();
  spotifyCard(v);
};

// ---------------- Play music when SpaCast starts ----------------
// Always play: music all day, looping forever, with a check that it really is playing.
function alwaysPlayCard() {
  const on = h("input", { type: "checkbox" });
  const src = h("select", { "aria-label": "Music to play" });
  const rnd = h("input", { type: "checkbox" });
  const pause = h("select", {}, [[5, "5 minutes"], [10, "10 minutes"], [30, "30 minutes"], [60, "1 hour"], [0, "Never (stay paused until I press play)"]]
    .map(([m, l]) => h("option", { value: m }, l)));
  const light = h("span", { style: "font-size:20px" }), msg = h("b", {}), detail = h("div", { class: "small muted" });
  const statusRow = h("div", { class: "row", style: "align-items:flex-start;margin:6px 0 10px" }, light, h("div", { class: "grow" }, msg, detail));
  const opts = h("div", {});
  const card = h("div", { class: "card" }, h("h2", {}, "Always play"),
    h("label", { class: "row", style: "margin:4px 0 8px" }, on, h("b", {}, "Keep music playing all the time, looping forever")),
    statusRow, opts);
  function ago(t) { const s = Math.max(0, Math.round(Date.now() / 1000 - t)); return s < 60 ? `${s} s ago` : `${Math.round(s / 60)} min ago`; }
  function show(a) {
    on.checked = a.enabled; rnd.checked = a.random; pause.value = String(a.pause_minutes);
    if (!src.options.length) {
      [["queue", "Carry on with the list"], ["library", "Whole library"], ...a.playlists.map((n) => ["playlist:" + n, "Playlist: " + n])]
        .forEach(([v, l]) => src.append(h("option", { value: v }, l)));
    }
    src.value = a.source; if (!src.value) src.value = "queue";
    opts.style.display = a.enabled ? "" : "none";
    statusRow.style.display = a.enabled ? "" : "none";
    const icon = a.ok === true ? "✅" : a.ok === false ? "⚠️" : a.state === "resting" ? "⏸" : "";
    light.textContent = a.state === "resting" ? "⏸" : icon;
    msg.textContent = a.message || "Checking…";
    const bits = [];
    if (a.song) bits.push("Now: " + a.song);
    (a.warnings || []).forEach((w) => bits.push("⚠ " + w));
    if (a.checked_at) bits.push("Checked " + ago(a.checked_at) + " (every 15 s)");
    if (a.last_fix) bits.push(`Last fix: ${a.last_fix}${a.last_fix_at ? " (" + new Date(a.last_fix_at * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" }) + ")" : ""}`);
    detail.innerHTML = ""; bits.forEach((b) => detail.append(h("div", {}, b)));
  }
  const put = (body, msgOk) => act(() => api("/api/music/always-play", { method: "PUT", body }), msgOk).then(show);
  on.onchange = () => { msg.textContent = on.checked ? "Starting and checking…" : ""; put({ enabled: on.checked }, on.checked ? "Always play is on" : "Always play is off"); };
  src.onchange = () => put({ source: src.value }, "Saved");
  rnd.onchange = () => put({ random: rnd.checked }, "Saved");
  pause.onchange = () => put({ pause_minutes: +pause.value }, "Saved");
  opts.append(field("What to play", src),
    h("label", { class: "row", style: "margin:6px 0" }, rnd, h("span", {}, "Random order")),
    field("After you press pause or stop, play again after", pause),
    h("p", { class: "small muted" }, "Every 15 seconds SpaCast checks the music is really playing (song time moving, repeat on, a speaker on, volume above 0) and fixes it if not. It stays quiet on purpose during closed hours, Spotify, AirPlay or Bluetooth from a phone, and videos with their own sound. Fixes are also listed in Admin → Monitor."),
    h("div", { class: "row end" }, btn("Check now", () => act(() => api("/api/music/always-play/check", { body: {} })).then(show), "sm")));
  api("/api/music/always-play").then(show).catch(() => card.remove());
  const timer = setInterval(() => { if (!document.body.contains(card)) return clearInterval(timer);
    if (on.checked) api("/api/music/always-play").then(show).catch(() => {}); }, 15000);
  return card;
}

function autoplayCard() {
  const sel = h("select", { "aria-label": "Music at power-on" });
  const card = h("div", { class: "card" }, h("h2", {}, "When SpaCast turns on"),
    field("Music", sel), h("p", { class: "small muted" }, "Starts by itself after a power-on or reboot (not after updates). If something is already playing, it's left alone."));
  api("/api/music/autoplay").then((a) => {
    const opts = [["off", "Don't play anything"], ["queue", "Carry on where it left off"], ["library", "Whole library, shuffled"],
      ...a.playlists.map((n) => ["playlist:" + n, "Playlist: " + n])];
    opts.forEach(([v, l]) => sel.append(h("option", { value: v }, l)));
    sel.value = a.enabled ? a.source : "off";
    if (!sel.value) sel.value = "queue";
    sel.onchange = () => act(() => api("/api/music/autoplay", { method: "PUT", body: sel.value === "off" ? { enabled: false } : { enabled: true, source: sel.value } }), "Saved");
  }).catch(() => card.remove());
  return card;
}

// ---------------- AirPlay to SpaCast (receiver) ----------------
function airplayInCard() {
  const card = h("div", { class: "card" }, h("h2", {}, "AirPlay to SpaCast"));
  api("/api/airplay-in").then((a) => {
    const name = h("input", { type: "text", value: a.name, maxlength: 40 });
    const opts = [["off", "Off", "SpaCast doesn't show up in the AirPlay list."],
      ["music", "Music only (recommended)", "iPhones, iPads and Macs can play music on SpaCast's speakers. The TV keeps showing your videos."],
      ["screen", "Music and screen mirroring", "Also lets a phone or Mac mirror its screen (photos, videos, slides) to the TV. When it stops, your videos come back."]];
    const radios = opts.map(([v, label, help]) => {
      const r = h("input", { type: "radio", name: "apin", value: v, checked: a.mode === v });
      const missing = (v === "music" && !a.shairport) || (v === "screen" && !a.uxplay);
      return h("label", { class: "row" }, r, h("div", {}, h("b", {}, label), h("div", { class: "small muted" }, help,
        missing ? h("span", { class: "warn" }, " Installs with the next Update (needs internet).") : "")));
    });
    const status = a.active ? h("div", { class: "notice good" }, `Now receiving ${a.screen ? "screen and sound" : "music"} from ${a.client || "a device"}.`) : "";
    card.append(h("p", { class: "small muted" }, "Lets people send music from their own phone, like to any AirPlay speaker. SpaCast's own music pauses while they play, and carries on when they stop."),
      status, ...radios, field("Name in the AirPlay list", name),
      h("div", { class: "row end" }, btn("Save", () => act(() => api("/api/airplay-in", { method: "PUT",
        body: { mode: (radios.map((l) => l.querySelector("input")).find((r) => r.checked) || {}).value || "music", name: name.value } }), "Saved"), "primary")));
  }).catch(() => card.remove());
  return card;
}

// ---------------- Bluetooth to SpaCast (receiver) ----------------
function bluetoothInCard() {
  const card = h("div", { class: "card" }, h("h2", {}, "Bluetooth to SpaCast"));
  const body = h("div"); card.append(body);
  async function load() {
    const b = await api("/api/bluetooth-in").catch(() => null);
    if (!b) return card.remove();
    body.innerHTML = "";
    const en = h("input", { type: "checkbox", checked: b.enabled }), mo = h("input", { type: "checkbox", checked: b.music_only });
    const name = h("input", { type: "text", value: b.name, maxlength: 40 });
    const save = async (extra = {}) => {
      const r = await act(() => api("/api/bluetooth-in", { method: "PUT", body: { enabled: en.checked, music_only: mo.checked, name: name.value, ...extra } }), "Saved");
      if (r && r.reboot) toast("Reboot the Pi once (Admin → Reboot) to switch Bluetooth on.");
      load();
    };
    en.onchange = () => save(); mo.onchange = () => save();
    const left = b.pairing_until ? Math.max(0, Math.round(b.pairing_until - Date.now() / 1000)) : 0;
    body.append(
      h("p", { class: "small muted" }, "Phones can play to SpaCast like a Bluetooth speaker. SpaCast's own music pauses while a phone plays, and carries on afterwards."),
      b.installed ? "" : h("p", { class: "small warn" }, "Installs with the next Update (needs internet)."),
      b.playing ? h("div", { class: "notice good" }, `Now playing from ${b.playing}.`) : "",
      h("label", { class: "row" }, en, h("div", {}, h("b", {}, "Let phones connect over Bluetooth"), h("div", { class: "small muted" }, "The first time, the Pi needs a reboot."))),
      h("label", { class: "row" }, mo, h("div", {}, h("b", {}, "Music only (recommended)"), h("div", { class: "small muted" },
        "Plays a phone's sound only while it says music is playing, so texts, alerts and key clicks stay silent. Calls never come through. A ding during a song can still slip in: use the phone's Do Not Disturb for that."))),
      b.enabled ? h("div", {},
        h("div", { class: "row" }, field("Bluetooth name", name), btn("Rename", () => save(), "sm")),
        h("div", { class: "row", style: "margin-top:8px" },
          left ? h("span", { class: "ok grow" }, `Pairing open: on the phone, choose “${b.name}” in Bluetooth settings (${Math.ceil(left / 60)} min left).`)
            : h("span", { class: "small muted grow" }, "New phones can pair only while pairing is open."),
          left ? "" : btn("Pair a phone", async () => { await act(() => api("/api/bluetooth-in/pair", { body: {} }), "Pairing open for 3 minutes"); load(); }, "primary")),
        h("h3", {}, "Paired phones"),
        h("ul", { class: "list" }, ...(b.devices.length ? b.devices.map((d) => h("li", {}, h("div", { class: "t" }, h("b", {}, d.name),
          h("div", { class: "small muted" }, d.playing ? "Playing" : d.connected ? "Connected" : "Not connected")),
          btn("Forget", async () => { if (await confirmBox(`Forget ${d.name}? It will need to pair again.`, "Forget")) { await act(() => api("/api/bluetooth-in/forget", { body: { mac: d.mac } }), "Forgotten"); load(); } }, "sm")))
          : [h("li", { class: "muted" }, "None yet.")]))) : "");
  }
  load();
  const t = setInterval(() => { if (!card.isConnected) return clearInterval(t); if (!document.activeElement || document.activeElement.tagName !== "INPUT") load(); }, 8000);
  return card;
}

// ---------------- Massage session timer ----------------
function fmtLeft(s) { s = Math.max(0, Math.round(s)); const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
  return hh ? `${hh}:${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}` : `${mm}:${String(ss).padStart(2, "0")}`; }
function sessionCard() {
  const body = h("div");
  const card = h("div", { class: "card" }, h("h2", {}, "⏱ Session timer"), body);
  let data = null, shownAt = 0, lastKey = "";
  const post = async (b, msg) => { await act(() => api("/api/session", { body: b }), msg); load(); };
  const PHASE = { fade_in: "Easing the music in…", playing: "", wind_down: "Winding down: the music is getting softer", fade_out: "Fading out…" };
  function draw() {
    const d = data;
    if (!d) return;
    if (d.active) {
      const left = d.left - (Date.now() - shownAt) / 1000;
      const key = "a";
      if (key !== lastKey) {
        lastKey = key; body.innerHTML = "";
        body.append(h("div", { class: "session-left" }), h("div", { class: "progress" }, h("div")), h("p", { class: "small muted session-phase" }),
          h("div", { class: "row" }, btn("+5 min", () => post({ action: "extend", minutes: 5 }, "Added 5 minutes")),
            btn("+10 min", () => post({ action: "extend", minutes: 10 }, "Added 10 minutes")),
            h("span", { class: "grow" }), btn("End now (fade out)", () => post({ action: "stop" }, "Fading out"))));
      }
      body.querySelector(".session-left").textContent = fmtLeft(left) + " left";
      body.querySelector(".progress > div").style.width = Math.min(100, (1 - left / (d.minutes * 60)) * 100) + "%";
      body.querySelector(".session-phase").textContent = `${d.minutes} min session` + (PHASE[d.phase] ? " · " + PHASE[d.phase] : "");
      return;
    }
    const key = "i" + JSON.stringify(d.next || null);
    if (key === lastKey) return;
    lastKey = key; body.innerHTML = "";
    if (d.next) body.append(h("div", { class: "notice good row" }, h("span", { class: "grow" }, (d.next.in_progress ? "Now: " : "Next: ") + d.next.label + ` (${d.next.minutes} min)`),
      btn(`Start ${d.next.in_progress ? "" : d.next.minutes + " min"}`.trim() || "Start", () => post({ action: "start", minutes: d.next.minutes }, "Session started"), "primary sm")));
    body.append(h("p", { class: "small" }, h("b", {}, "Not running."), " Tap a length to start one."),
      h("p", { class: "small muted" }, "Plays music for the whole massage: eases in, gets softer near the end, then fades out and stops. It only runs when you start it (or, if you add a booking calendar, when an appointment begins)."),
      h("div", { class: "row", style: "flex-wrap:wrap" }, ...[30, 45, 60, 75, 90, 120].map((m) =>
        btn(`${m} min`, () => post({ action: "start", minutes: m }, `${m} minute session started`)))),
      h("details", {}, h("summary", { class: "small muted" }, "Fades and the TV"), sessionSettings(d.settings)));
  }
  async function load() { data = await api("/api/session").catch(() => null); shownAt = Date.now(); if (!data) return card.remove(); draw(); }
  load();
  const t = setInterval(() => { if (!card.isConnected) return clearInterval(t); draw(); if ((Date.now() - shownAt) > 15000) load(); }, 1000);
  return card;
}
function sessionSettings(st) {
  const num = (k, min, max) => h("input", { type: "number", min, max, value: st[k], style: "width:80px" });
  const fi = num("fade_in", 0, 120), wd = num("wind_down", 0, 30), wt = num("wind_to", 10, 100), fo = num("fade_out", 0, 180);
  const tv = h("input", { type: "checkbox", checked: st.show_on_tv });
  return h("div", {}, field("Ease in (seconds)", fi), field("Get softer for the last … minutes", wd), field("…down to (% of the volume)", wt),
    field("Final fade out (seconds)", fo), h("label", { class: "row" }, tv, "Show the time left small in a corner of the TV"),
    h("div", { class: "row end" }, btn("Save", () => act(() => api("/api/session/settings", { method: "PUT",
      body: { fade_in: +fi.value, wind_down: +wd.value, wind_to: +wt.value, fade_out: +fo.value, show_on_tv: tv.checked } }), "Saved"), "primary")));
}
// ---------------- How music plays: crossfade, soft pause ----------------
function playbackCard() {
  const xf = h("input", { type: "range", min: 0, max: 12, step: 1, value: 0 });
  const xfl = h("span", { class: "small muted" });
  const fade = h("input", { type: "checkbox" });
  const card = h("div", { class: "card" }, h("h2", {}, "How songs change"),
    field("Blend songs into each other (crossfade)", h("div", { class: "row" }, h("div", { class: "grow" }, xf), xfl)),
    h("label", { class: "row" }, fade, "Soft pause and play (short fade instead of a hard stop)"));
  const show = () => (xfl.textContent = +xf.value ? `${xf.value} s` : "off");
  api("/api/music/playback").then((p) => { xf.value = p.crossfade; fade.checked = p.fade; show(); }).catch(() => card.remove());
  xf.oninput = show;
  xf.onchange = () => act(() => api("/api/music/playback", { method: "PUT", body: { crossfade: +xf.value } }), "Saved");
  fade.onchange = () => act(() => api("/api/music/playback", { method: "PUT", body: { fade: fade.checked } }), "Saved");
  return card;
}

// ---------------- Song votes: rate what just played ----------------
const VOTES = { favorite: ["❤️", "Favorite"], less: ["👎", "Play less"], never: ["🚫", "Never again"] };
function rateCard() {
  const list = h("ul", { class: "list" });
  const card = h("div", { class: "card" },
    h("div", { class: "row" }, h("h2", { class: "grow", style: "margin:0" }, "Rate what's playing"), btn("All votes", votesModal, "sm")),
    h("p", { class: "small muted" }, "❤️ adds it to the Favorites playlist. 👎 skips it 2 times out of 3. 🚫 always skips it. Tap again to clear. A song you start yourself always plays."),
    list);
  async function load() {
    const items = await api("/api/music/history").catch(() => null);
    if (!items || !card.isConnected) return;
    list.innerHTML = "";
    if (!items.length) list.append(h("li", { class: "muted" }, "Songs from your library show up here as they play."));
    for (const t of items) {
      const vb = (k) => h("button", { class: "btn sm vote" + (t.rating === k ? " on" : ""), title: VOTES[k][1], "aria-label": VOTES[k][1], "aria-pressed": String(t.rating === k),
        onclick: async () => { const r = t.rating === k ? null : k;
          await act(() => api("/api/music/vote", { body: { file: t.file, rating: r, title: t.title, artist: t.artist, album: t.album } }),
            r ? `${VOTES[r][0]} ${VOTES[r][1]}: ${t.title}` : "Vote cleared"); load(); } }, VOTES[k][0]);
      list.append(h("li", { class: t.now ? "now" : "" },
        h("div", { class: "t" }, h("b", {}, t.title), h("div", { class: "small muted" }, [t.now ? "Playing now" : ago(t.at), t.artist].filter(Boolean).join(" · "))),
        h("div", { class: "row vote-row" }, vb("favorite"), vb("less"), vb("never"))));
    }
  }
  load();
  const t = setInterval(() => (card.isConnected ? load() : clearInterval(t)), 20000);
  return { card, load };
}
function ago(ts) {
  if (!ts) return "";
  const m = Math.round((Date.now() / 1000 - ts) / 60);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
}
async function votesModal() {
  const list = h("ul", { class: "list" });
  const draw = async () => {
    const all = await api("/api/music/votes").catch(() => []);
    list.innerHTML = "";
    if (!all.length) list.append(h("li", { class: "muted" }, "No votes yet."));
    for (const k of Object.keys(VOTES)) {
      const group = all.filter((x) => x.rating === k);
      if (!group.length) continue;
      list.append(h("li", { class: "lib-group" }, h("b", { class: "grow" }, `${VOTES[k][0]} ${VOTES[k][1]} (${group.length})`)));
      for (const x of group) list.append(h("li", {},
        h("div", { class: "t" }, h("b", {}, x.title || x.file.split("/").pop()), h("div", { class: "small muted" }, [x.artist, x.by ? "by " + x.by : "", ago(x.at)].filter(Boolean).join(" · "))),
        btn("Clear", async () => { await act(() => api("/api/music/vote", { body: { file: x.file, rating: null } }), "Vote cleared"); draw(); }, "sm")));
    }
  };
  modal((close) => [h("h2", {}, "Song votes"), list, h("div", { class: "row end" }, btn("Close", close))]);
  draw();
}

// ---------------- Optimize videos for this Pi ----------------
// TV edges (overscan): some TVs cut off the edges of the picture. Shrink everything to fit, live.
function edgesCard(disp) {
  const o = { left: 0, right: 0, top: 0, bottom: 0, ...(disp.overscan || {}) };
  const same = o.left === o.right && o.top === o.bottom && o.left === o.top;
  const link = h("input", { type: "checkbox", checked: same });
  const sliders = {};
  const outs = {};
  let timer = null, testing = false;
  const send = (extra = {}) => api("/api/signage/settings", { method: "PUT", body: { overscan: o, ...extra } }).catch((e) => toast(e.message, true));
  const keepTest = () => { if (!testing) return; send({ edge_test: 90 }); };
  const changed = (k, val) => {
    const keys = link.checked ? ["left", "right", "top", "bottom"] : [k];
    keys.forEach((kk) => { o[kk] = val; sliders[kk].value = val; outs[kk].textContent = `${(+val).toFixed(1)}%`; });
    clearTimeout(timer); timer = setTimeout(() => send(testing ? { edge_test: 90 } : {}), 250);
  };
  const row = (k, label) => {
    sliders[k] = h("input", { type: "range", min: 0, max: 10, step: 0.5, value: o[k], oninput: (e) => changed(k, +e.target.value) });
    outs[k] = h("span", { class: "small muted", style: "width:44px;text-align:right" }, `${(+o[k]).toFixed(1)}%`);
    return field(label, h("div", { class: "row" }, h("div", { class: "grow" }, sliders[k]), outs[k]));
  };
  const testBtn = btn("Show the edge test on the TV", async () => {
    testing = !testing;
    testBtn.textContent = testing ? "Done (back to the videos)" : "Show the edge test on the TV";
    await send({ edge_test: testing ? 90 : 0 });
  }, "primary");
  const iv = setInterval(() => { if (!testBtn.isConnected) { clearInterval(iv); if (testing) send({ edge_test: 0 }); return; } keepTest(); }, 60000);
  return h("div", { class: "card" }, h("h2", {}, "TV edges (overscan)"),
    h("p", { class: "small muted" }, "If the TV cuts off the edges of the picture, shrink SpaCast's picture to fit. Videos, the logo, the CD overlay and the on-screen text all move inside. Changes show on the TV straight away."),
    h("p", { class: "small muted" }, "Tip: many TVs can switch this off themselves: look for “Just Scan”, “Screen Fit”, “Fit to screen” or “Overscan: Off” in the TV's picture size settings. That gives the sharpest picture."),
    testBtn,
    h("label", { class: "row", style: "margin-top:10px" }, link, "Same for all edges"),
    row("top", "Top"), row("bottom", "Bottom"), row("left", "Left"), row("right", "Right"),
    h("div", { class: "row end" }, btn("Reset to 0", () => { ["left", "right", "top", "bottom"].forEach((k) => { o[k] = 0; sliders[k].value = 0; outs[k].textContent = "0.0%"; }); send(testing ? { edge_test: 90 } : {}); }, "sm")));
}

async function tvProfileCard(v) {
  if (!isAdmin()) return;
  const t = await api("/api/system/tv-profile").catch(() => null);
  if (!t) return;
  const sel = h("select", {}, h("option", { value: "auto" }, "Read it from the TV (normal)"), h("option", { value: "fixed" }, "SpaCast's fixed HD TV profile"));
  sel.value = t.fixed ? "fixed" : "auto";
  sel.onchange = async () => {
    await act(() => api("/api/system/tv-profile", { method: "PUT", body: { fixed: sel.value === "fixed" } }), "Saved. Reboot (Admin → General) to apply.");
  };
  v.append(h("div", { class: "card" }, h("h2", {}, "TV profile"),
    !t.fixed && !t.tv_readable ? h("div", { class: "notice warn" }, "The Pi can't read your TV's profile over HDMI right now. That turns off HDMI sound and can make the screen blank. Choose the fixed profile below.") : null,
    field("TV profile", sel),
    h("p", { class: "small muted" }, "The fixed profile tells the Pi it's an HD TV with stereo sound (1080p and 720p, 60 or 50 Hz). Use it when the cable, a soundbar or an adapter garbles the TV's own profile.")));
}

async function optimizeCard(v, disp) {
  const card = h("div", { class: "card" });
  v.append(card);
  async function draw() {
    const o = await api("/api/signage/optimize").catch(() => null);
    if (!o || !card.isConnected) return false;
    const s = o.settings;
    const known = [...new Set(["1280x720", "1920x1080", ...s.sizes, ...(disp.resolution && disp.resolution !== "auto" ? [disp.resolution.split("@")[0]] : [])])];
    const boxes = known.map((k) => { const cb = h("input", { type: "checkbox", checked: s.sizes.includes(k), value: k }); return { k, cb }; });
    const auto = h("input", { type: "checkbox", checked: s.auto });
    const keepA = h("input", { type: "checkbox", checked: s.keep_audio });
    const save = async () => { await api("/api/signage/optimize", { method: "PUT", body: { auto: auto.checked, keep_audio: keepA.checked, sizes: boxes.filter((b) => b.cb.checked).map((b) => b.k) } }).catch((e) => toast(e.message, true)); draw(); };
    [auto, keepA, ...boxes.map((b) => b.cb)].forEach((el) => (el.onchange = save));
    const label = (k) => (k === "1280x720" ? "720p" : k === "1920x1080" ? "1080p" : k.replace("x", "×"));
    const cur = o.current && o.current.id ? h("div", { class: "notice warn" }, `Optimizing “${o.current.name}” for ${label(o.current.size)}: ${o.current.percent || 0}% (${o.current.encoder} encoder)`) : null;
    card.innerHTML = "";
    card.append(h("h2", {}, "Optimize videos for this Pi"),
      h("p", { class: "small muted" }, "SpaCast makes a copy of each video that's exactly right for this Pi at each TV resolution (H.264, the TV's size, 30 fps or less, steady bitrate). The screen plays the copy that matches your TV picture setting. Originals are kept, and downloads give you the original. It runs in the background at low priority" + (o.hardware ? ", using the Pi's hardware encoder." : ".")),
      h("label", { class: "row" }, auto, "Optimize new videos automatically"),
      field("Make copies for", h("div", { class: "row", style: "flex-wrap:wrap;gap:14px" }, boxes.map((b) => h("label", { class: "row" }, b.cb, label(b.k))))),
      h("label", { class: "row small" }, keepA, "Keep the sound track in copies (needed if you turn video sound on)"),
      cur || "",
      h("ul", { class: "list small" }, Object.entries(o.sizes).map(([k, x]) => h("li", {}, h("div", { class: "t" }, h("b", {}, label(k)), h("div", { class: "muted" },
        `${x.ready} of ${x.total} videos ready` + (x.failed ? ` · ${x.failed} failed` : ""))),
        x.ready === x.total ? h("span", { class: "pill on" }, "✓ ready") : h("span", { class: "pill" }, "working")))),
      h("p", { class: "small muted" }, `Optimized copies use ${fmtSize(o.bytes)}.` + (o.waiting ? ` ${o.waiting} still to do.` : "")),
      h("div", { class: "row" },
        btn("Optimize all now", async () => { await act(() => api("/api/signage/optimize/run", { body: {} }), "Started. Retrying any that failed too"); draw(); }, "primary"),
        btn("Delete optimized copies", async () => { if (await confirmBox("Delete all optimized copies? The originals stay. (They'll be made again if automatic is on.)")) { await act(() => api("/api/signage/optimize/remove", { body: {} }), "Deleted"); draw(); } }, "sm danger")));
    return true;
  }
  await draw();
  const t = setInterval(async () => { if (!(await draw())) clearInterval(t); }, 4000);
}

// ---------------- Spotify (on the Music page) ----------------
async function spotifyCard(v) {
  const meta = await api("/api/spotify").catch(() => null);
  if (!meta || (!meta.active && !isAdmin())) return;
  const card = h("div", { class: "card spot" });
  v.insertBefore(card, v.children[1] || null);
  if (!meta.links_supported) {
    card.append(h("h2", {}, "Spotify"), h("p", { class: "small muted" },
      `In the Spotify app, tap the speaker icon and choose “${meta.name}”. Update SpaCast to play Spotify links from here.`));
    return;
  }
  const linkIn = h("input", { type: "url", placeholder: "Paste a Spotify link (playlist, album, song…)" });
  const shuf = h("input", { type: "checkbox", checked: true });
  const now = h("div"), auth = h("div"), notice = h("div"), saved = h("ul", { class: "list" }), mine = h("div");
  const vol = h("input", { type: "range", min: 0, max: 100 });
  vol.addEventListener("change", () => api("/api/music/spotify/volume", { body: { volume: +vol.value } }));
  const sp = (action) => api("/api/music/spotify/" + action, { body: {} }).then(refresh).catch((e) => toast(e.message, true));
  async function playLink(link, shuffle) {
    const r = await api("/api/music/spotify/play", { body: { link, shuffle } }).catch((e) => { toast(e.message, true); return null; });
    if (r && r.ok) toast("Playing on SpaCast");
    else if (r && r.fallback) toast(`Spotify didn't start (${r.error}). Playing ${r.fallback} instead.`, true);
    setTimeout(refresh, 1500);
  }
  card.append(h("div", { class: "row" }, h("h2", { class: "grow", style: "margin:0" }, "Spotify")),
    notice, auth, now,
    h("div", { class: "row", style: "margin-top:10px" }, h("div", { class: "grow" }, linkIn),
      h("label", { class: "row small" }, shuf, "Shuffle"),
      btn("Play", () => linkIn.value && playLink(linkIn.value, shuf.checked), "primary"),
      btn("Save", async () => { if (!linkIn.value) return;
        await act(() => api("/api/music/spotify/links", { body: { link: linkIn.value } }), "Saved"); linkIn.value = ""; refresh(); })),
    h("h3", {}, "Saved"), saved,
    h("div", { class: "row", style: "margin-top:8px" }, btn("Show my Spotify playlists", async () => {
      mine.innerHTML = "Loading…";
      const pls = await api("/api/music/spotify/playlists").catch((e) => { mine.textContent = e.message; return null; });
      if (!pls) return;
      mine.innerHTML = "";
      mine.append(h("ul", { class: "list" }, pls.map((p) => h("li", {},
        p.image ? h("img", { src: p.image, alt: "", class: "spot-art sm" }) : null,
        h("div", { class: "t" }, h("b", {}, p.name), h("div", { class: "small muted" }, [p.owner, p.count != null ? `${p.count} songs` : ""].filter(Boolean).join(" · "))),
        btn("▶", () => playLink(p.uri, shuf.checked), "sm"),
        btn("☆ Save", async () => { await act(() => api("/api/music/spotify/links", { body: { link: p.uri, name: p.name } }), "Saved"); refresh(); }, "sm")))));
    }, "sm")), mine);

  let lastLinks = "";
  async function refresh() {
    const s = await api("/api/music/spotify").catch(() => null);
    if (!s || !card.isConnected) return;
    notice.innerHTML = "";
    const fb = s.watch && s.watch.last_fallback;
    if (fb && Date.now() / 1000 - fb.at < 3600)
      notice.append(h("div", { class: "notice warn" }, `${new Date(fb.at * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}: ${fb.reason}. `,
        fb.started ? `Switched to ${fb.started}.` : "Local music didn't start (fallback is off or the library is empty)."));
    auth.innerHTML = "";
    if (!s.available) auth.append(h("p", { class: "small bad" }, "Spotify isn't running on SpaCast right now. " + (isAdmin() ? "Turn it on in Speakers." : "")));
    else if (!s.signed_in) {
      const a = s.auth;
      auth.append(h("div", { class: "notice warn" },
        h("b", {}, "Sign SpaCast in to Spotify (once): "),
        a ? h("span", {}, "open ", h("a", { href: a.url, target: "_blank", rel: "noopener" }, "spotify.com/pair"), " on your phone or computer and enter ",
          h("b", { class: "pair-code" }, a.code), ". Google, Apple and Facebook logins all work.")
          : "waiting for a code from Spotify… (needs internet)"));
    }
    now.innerHTML = "";
    if (s.signed_in) {
      const t = s.track;
      now.append(h("div", { class: "now-card" },
        t && t.cover ? h("img", { src: t.cover, alt: "", class: "spot-art" }) : h("div", { class: "art" }, "♫"),
        h("div", { class: "meta" }, h("b", {}, t ? t.name : "Nothing playing on Spotify"),
          h("div", { class: "muted" }, t ? [t.artists, s.context].filter(Boolean).join(" · ") : `Signed in as ${s.user}`),
          t ? h("span", { class: "small muted" }, `${fmtTime(t.position)} / ${fmtTime(t.duration)}`) : null)),
        t ? h("div", { class: "controls" }, btn("⏮", () => sp("prev")), btn(s.playing ? "⏸" : "▶", () => sp(s.playing ? "pause" : "resume"), "big"), btn("⏭", () => sp("next"))) : null,
        t ? h("div", { class: "row" }, h("span", {}, "🔈"), h("div", { class: "grow" }, vol), h("span", {}, "🔊")) : null);
      if (document.activeElement !== vol) vol.value = s.volume;
    }
    const key = JSON.stringify(s.links);
    if (key !== lastLinks) {
      lastLinks = key; saved.innerHTML = "";
      if (!s.links.length) saved.append(h("li", { class: "muted small" }, "Paste a link above and tap Save to keep it here."));
      for (const l of s.links) saved.append(h("li", {},
        h("div", { class: "t", style: "cursor:pointer", onclick: () => playLink(l.uri, shuf.checked) }, h("b", {}, l.name), h("div", { class: "small muted" }, l.kind)),
        btn("▶", () => playLink(l.uri, shuf.checked), "sm"),
        btn("✕", async () => { await api("/api/music/spotify/unlink", { body: { uri: l.uri } }); refresh(); }, "sm")));
    }
  }
  await refresh();
  const timer = setInterval(() => (card.isConnected ? refresh() : clearInterval(timer)), 4000);
}

VIEWS.library = async (v) => {
  let items = [], selected = new Set(), filter = "";
  let sortBy = localStorage.getItem("spa.libSort") || "artist";
  const listEl = h("ul", { class: "list" });
  const SORTS = { title: "Title", artist: "Artist", album: "Album", folder: "Folder", genre: "Genre", year: "Year", added: "Recently added", length: "Length" };
  const sortSel = h("select", { "aria-label": "Sort by", style: "width:auto", onchange: () => { sortBy = sortSel.value; localStorage.setItem("spa.libSort", sortBy); draw(); } },
    ...Object.entries(SORTS).map(([k, l]) => h("option", { value: k, selected: k === sortBy }, "Sort: " + l)));
  const search = h("input", { type: "search", placeholder: "Search songs, artists, albums…",
    oninput: () => { filter = search.value.toLowerCase(); draw(); } });
  const bar = progressBar(); bar.style.display = "none";
  const selInfo = h("span", { class: "small muted" });
  const ytUrl = h("input", { type: "url", placeholder: "Paste a YouTube link" });
  const ytList = h("input", { type: "checkbox" });
  const ytAdd = h("select", {}, h("option", { value: "" }, "Don't add to a playlist"));
  const jobsEl = h("ul", { class: "list small" });

  const selected_uris = () => [...selected];
  v.append(
    h("div", { class: "card" }, h("h2", {}, "Add music"),
      dropZone("Tap to choose music files or a .zip of folders, or drop them here (mp3, m4a, flac, ogg, wav, zip…)", "audio/*,.mp3,.m4a,.flac,.ogg,.opus,.wav,.zip,application/zip",
        async (files) => {
          bar.style.display = "";
          const zips = files.filter((f) => /\.zip$/i.test(f.name)).length;
          await act(() => upload("/api/music/upload", files, "files", bar.set),
            zips ? "Uploaded. Unpacking the zip now: progress shows below." : `Uploaded ${files.length} file(s)`).catch(() => {});
          bar.style.display = "none"; setTimeout(load, 1500); loadJobs();
        }), bar,
      h("p", { class: "small muted" }, "A zip keeps its folders (Artist / Album / songs). Songs already on SpaCast are skipped."),
      h("h3", {}, "YouTube audio"),
      h("div", { class: "row" }, h("div", { class: "grow" }, ytUrl),
        btn("Save to library", async () => {
          await act(() => api("/api/youtube", { body: { url: ytUrl.value, playlist: ytList.checked, add_to: ytAdd.value } }), "Downloading…");
          ytUrl.value = ""; loadJobs();
        }, "primary"),
        btn("Play now", async () => { await act(() => api("/api/youtube/play", { body: { url: ytUrl.value } }), "Playing"); pollStatus(); })),
      h("div", { class: "row small", style: "margin-top:6px" }, h("label", { class: "row" }, ytList, "Whole playlist"), ytAdd),
      jobsEl),
    h("div", { class: "card" },
      h("div", { class: "row" }, h("div", { class: "grow" }, search), sortSel, btn("Rescan", async () => {
        await act(() => api("/api/music/rescan", { body: {} }), "Rescanning…"); setTimeout(load, 2000); }, "sm")),
      h("div", { class: "row", style: "margin:10px 0" }, selInfo,
        btn("Play", () => withSel((u) => api("/api/music/queue/add", { body: { uris: u, play_now: true } }), "Playing"), "sm primary"),
        btn("Add to queue", () => withSel((u) => api("/api/music/queue/add", { body: { uris: u } }), "Added"), "sm"),
        btn("Add to playlist", () => withSel(pickPlaylist), "sm"),
        btn("Select all", () => { shown().forEach((t) => selected.add(t.file)); draw(); }, "sm"),
        btn("Delete", () => withSel(async (u) => {
          if (await confirmBox(`Delete ${u.length} file(s) from the Pi? This can't be undone.`)) {
            await act(() => api("/api/music/delete", { body: { files: u } }), "Deleted"); selected.clear(); setTimeout(load, 1500);
          } }), "sm danger")),
      listEl));

  async function withSel(fn, msg) {
    const u = selected_uris(); if (!u.length) return toast("Select some songs first", true);
    await act(() => fn(u), msg); pollStatus();
  }
  async function pickPlaylist(uris) {
    const pls = await api("/api/music/playlists");
    const sel = h("select", {}, ...pls.map((p) => h("option", { value: p.name }, p.name)), h("option", { value: "__new" }, "+ New playlist…"));
    modal((close) => [h("h2", {}, "Add to playlist"), sel, h("div", { class: "row end", style: "margin-top:12px" },
      btn("Cancel", close), btn("Add", async () => {
        let name = sel.value;
        if (name === "__new") { name = prompt("New playlist name"); if (!name) return;
          await act(() => api("/api/music/playlists", { body: { name, uris } }), "Playlist created"); }
        else await act(() => api(`/api/music/playlists/${encodeURIComponent(name)}/add`, { body: { uris } }), "Added");
        close();
      }, "primary"))]);
  }
  const folderOf = (t) => { const p = t.file.split("/"); return p.length > 1 ? p.slice(0, -1).join(" / ") : "(top folder)"; };
  const artistOf = (t) => t.albumartist || t.artist || "Unknown artist";
  const cmp = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
  const inAlbum = (a, b) => (a.disc - b.disc) || (a.track - b.track) || cmp(a.file, b.file);
  // [group label, then-order] for each sort; songs inside an album keep track order
  const ORDER = {
    title: { key: (t) => t.title, then: (a, b) => cmp(artistOf(a), artistOf(b)) },
    artist: { group: artistOf, key: (t) => artistOf(t), then: (a, b) => cmp(a.album, b.album) || inAlbum(a, b) },
    album: { group: (t) => (t.album || "Unknown album") + (artistOf(t) ? " · " + artistOf(t) : ""), key: (t) => t.album || "\uffff", then: (a, b) => cmp(artistOf(a), artistOf(b)) || inAlbum(a, b) },
    folder: { group: folderOf, key: folderOf, then: (a, b) => inAlbum(a, b) },
    genre: { group: (t) => t.genre || "No genre", key: (t) => t.genre || "\uffff", then: (a, b) => cmp(artistOf(a), artistOf(b)) || cmp(a.album, b.album) || inAlbum(a, b) },
    year: { group: (t) => t.year || "No year", key: (t) => -(+t.year || 0), then: (a, b) => cmp(artistOf(a), artistOf(b)) || cmp(a.album, b.album) || inAlbum(a, b) },
    added: { key: (t) => t.added, desc: true, then: (a, b) => cmp(a.album, b.album) || inAlbum(a, b) },
    length: { key: (t) => t.duration, desc: true, then: (a, b) => cmp(a.title, b.title) },
  };
  const shown = () => {
    const o = ORDER[sortBy] || ORDER.artist;
    const list = items.filter((t) => !filter || `${t.title} ${t.artist} ${t.albumartist} ${t.album} ${t.genre} ${t.file}`.toLowerCase().includes(filter));
    return list.sort((a, b) => {
      const ka = o.key(a), kb = o.key(b);
      const c = typeof ka === "number" && typeof kb === "number" ? ka - kb : cmp(ka, kb);
      return (o.desc ? -c : c) || o.then(a, b);
    });
  };
  function draw() {
    listEl.innerHTML = "";
    const s = shown();
    const o = ORDER[sortBy] || ORDER.artist;
    selInfo.textContent = selected.size ? `${selected.size} selected` : `${s.length} songs`;
    if (!s.length) listEl.append(h("li", { class: "muted" }, items.length ? "No matches" : "No music yet. Upload some above."));
    let last = null;
    for (const t of s.slice(0, 500)) {
      if (o.group) {
        const g = o.group(t);
        if (g !== last) {
          last = g;
          const songs = s.filter((x) => o.group(x) === g);
          listEl.append(h("li", { class: "lib-group" }, h("b", { class: "grow" }, g), h("span", { class: "small muted" }, `${songs.length} song${songs.length === 1 ? "" : "s"}`),
            btn("Play", async () => { await act(() => api("/api/music/queue/add", { body: { uris: songs.map((x) => x.file), play_now: true } }), "Playing " + g); pollStatus(); }, "sm"),
            btn("Select", () => { const all = songs.every((x) => selected.has(x.file)); songs.forEach((x) => all ? selected.delete(x.file) : selected.add(x.file)); draw(); }, "sm")));
        }
      }
      const cb = h("input", { type: "checkbox", checked: selected.has(t.file),
        onchange: () => { cb.checked ? selected.add(t.file) : selected.delete(t.file); draw(); } });
      const sub = sortBy === "folder" ? [t.artist, t.album] : sortBy === "genre" ? [t.artist, t.album] : [t.artist, t.album, folderOf(t)];
      listEl.append(h("li", {}, cb,
        h("div", { class: "t", style: "cursor:pointer", onclick: async () => {
          await act(() => api("/api/music/queue/add", { body: { uris: [t.file], play_now: true } }), "Playing"); pollStatus(); } },
          h("b", {}, (t.track && (sortBy === "album" || sortBy === "folder") ? t.track + ". " : "") + t.title + (rated[t.file] ? " " + VOTES[rated[t.file]][0] : "")),
          h("div", { class: "small muted" }, [...sub, sortBy === "year" ? "" : t.year, sortBy === "genre" ? "" : t.genre].filter(Boolean).join(" · "))),
        h("span", { class: "small muted" }, fmtTime(t.duration)),
        h("a", { class: "btn sm", href: "/api/music/download?file=" + encodeURIComponent(t.file), download: "" }, "⬇")));
    }
    if (s.length > 500) listEl.append(h("li", { class: "muted small" }, `Showing 500 of ${s.length}. Use search to narrow down.`));
  }
  async function loadJobs() {
    const jobs = await api("/api/youtube/jobs").catch(() => []);
    jobsEl.innerHTML = "";
    jobs.slice(0, 5).forEach((j) => jobsEl.append(h("li", {}, h("span", { class: j.status === "error" ? "bad" : j.status === "done" ? "ok" : "" },
      j.status === "running" ? "⏳" : j.status === "done" ? "✓" : "⚠"), h("div", { class: "t" }, h("div", {}, j.message), h("div", { class: "muted" }, j.kind === "zip" ? "🗜 " + j.url : j.url)))));
    if (jobs.some((j) => j.status === "running") && state.tab === "library") setTimeout(() => { loadJobs(); load(); }, 3000);
  }
  let rated = {};
  async function load() {
    [items, rated] = await Promise.all([api("/api/music/library").catch(() => []),
      api("/api/music/votes").then((l) => Object.fromEntries(l.map((x) => [x.file, x.rating]))).catch(() => ({}))]);
    draw();
  }
  api("/api/music/playlists").then((pls) => pls.forEach((p) => ytAdd.append(h("option", { value: p.name }, "Add to: " + p.name)))).catch(() => {});
  load(); loadJobs();
  artworkCard(v);
};

// ---------------- album artwork ----------------
async function artworkCard(v) {
  const card = h("div", { class: "card" });
  v.append(card);
  const list = h("div", { class: "art-grid" });
  const jobLine = h("div");
  let open = false;
  const online = h("input", { type: "checkbox", onchange: () => api("/api/music/artwork/settings", { method: "PUT", body: { online: online.checked } }) });
  card.append(h("div", { class: "row" }, h("h2", { class: "grow", style: "margin:0" }, "Album artwork"),
    btn("Show albums", async (e) => { open = !open; e.target.textContent = open ? "Hide albums" : "Show albums"; open ? draw() : (list.innerHTML = ""); }, "sm")),
    h("p", { class: "small muted" }, "Covers show on the TV's CD animation. Your own artwork always comes first (a picture in the album's folder, then art inside the song files). Only albums with none get a cover found online (Apple Music, MusicBrainz). Wrong match? Tap Change to pick another, or Remove. Your music files are never changed."),
    h("label", { class: "row small" }, online, "Look up a missing cover automatically when a song plays"),
    h("div", { class: "row", style: "margin:8px 0" }, btn("Fill in all missing covers", async () => {
      await act(() => api("/api/music/artwork/auto", { body: {} }), "Looking for covers…"); poll(); }, "primary")),
    jobLine, list);
  const imgUrl = (a) => `/api/music/artwork/image?folder=${encodeURIComponent(a.folder)}&file=${encodeURIComponent(a.first)}&t=${Date.now()}`;
  async function draw() {
    const r = await api("/api/music/artwork").catch((e) => { toast(e.message, true); return null; });
    if (!r) return;
    online.checked = r.online;
    showJob(r.job);
    if (!open) return;
    list.innerHTML = "";
    const missing = r.albums.filter((a) => !a.cover).length;
    list.append(h("div", { class: "small muted", style: "grid-column:1/-1" }, `${r.albums.length} albums · ${missing} without a cover`));
    for (const a of r.albums) {
      const tag = a.cover === "spacast" ? (a.added_by === "auto" ? "found by SpaCast" : a.added_by === "uploaded" ? "uploaded by you" : "picked by you")
        : a.cover === "embedded" ? "local: in the song files" : a.cover === "folder" ? "local: from the folder" : a.locked_local ? "no cover (local only)" : "no cover";
      list.append(h("div", { class: "art-item" + (a.cover ? "" : " missing") },
        a.cover ? h("img", { src: imgUrl(a), alt: "", loading: "lazy" }) : h("div", { class: "art-none" }, "♫"),
        h("div", { class: "small" }, h("b", {}, a.album), h("div", { class: "muted" }, a.artist), h("div", { class: "muted" }, `${a.tracks} songs · ${tag}`)),
        h("div", { class: "row" }, btn(a.cover ? "Change" : "Find", () => finder(a), "sm" + (a.cover ? "" : " primary")),
          a.found ? btn(a.local ? "Use local artwork" : "Remove", async () => { await act(() => api("/api/music/artwork/undo", { body: { folder: a.folder } }), a.local ? "Using the album's own artwork" : "Removed"); draw(); }, "sm") : null)));
    }
  }
  function showJob(j) {
    jobLine.innerHTML = "";
    if (!j || !j.status) return;
    jobLine.append(h("div", { class: "notice " + (j.status === "running" ? "warn" : "good") },
      j.status === "running" ? `Finding covers… ${j.done || 0} of ${j.total ?? "?"} ${j.current ? "· " + j.current : ""}`
        : `Done: ${j.saved} cover(s) added, ${j.skipped} not found or not a close match (use Find on those).`));
  }
  async function poll() {
    const r = await api("/api/music/artwork").catch(() => null);
    if (!r || !card.isConnected) return;
    showJob(r.job);
    if (r.job.status === "running") setTimeout(poll, 2500); else draw();
  }
  function finder(a) {
    const artist = h("input", { type: "text", value: a.artist }), album = h("input", { type: "text", value: a.album });
    const results = h("div", { class: "art-results" });
    const search = async () => {
      results.innerHTML = "Searching…";
      const c = await api("/api/music/artwork/search", { body: { artist: artist.value, album: album.value } }).catch((e) => { results.textContent = e.message; return null; });
      if (!c) return;
      results.innerHTML = c.length ? "" : "Nothing found. Try shorter names, or upload a picture.";
      for (const x of c) results.append(h("button", { class: "art-pick", title: `${x.album} – ${x.artist} (${x.source})`, onclick: async () => {
        await act(() => api("/api/music/artwork/use", { body: { folder: a.folder, url: x.url, first: a.first } }), "Cover saved"); closeIt(); draw(); } },
        h("img", { src: x.thumb, alt: "", loading: "lazy", onerror: (e) => e.target.closest("button").remove() }),
        h("div", { class: "small" }, h("b", {}, x.album), h("div", { class: "muted" }, `${x.artist} · ${x.source}`))));
    };
    const up = dropZone("Or upload your own picture", "image/*", async (files) => {
      const fd = new FormData(); fd.append("folder", a.folder); fd.append("first", a.first); fd.append("file", files[0]);
      const r = await fetch("/api/music/artwork/upload", { method: "POST", body: fd, headers: { "X-Spa": "1" } });
      if (!r.ok) return toast((await r.json().catch(() => ({}))).detail || "Upload failed", true);
      toast("Cover saved"); closeIt(); draw();
    });
    const closeIt = modal((close) => [h("h2", {}, a.cover ? "Change cover" : "Find a cover"),
      h("p", { class: "small muted" }, a.folder + (a.local ? " · This album has its own artwork. A cover you pick here will be used instead, until you tap “Use local artwork”." : "")),
      h("div", { class: "row" }, h("div", { class: "grow" }, field("Artist", artist)), h("div", { class: "grow" }, field("Album", album))),
      h("div", { class: "row end" }, btn("Search", search, "primary")),
      results, up, h("div", { class: "row end" }, btn("Close", close))]);
    search();
  }
  draw();
}

VIEWS.playlists = async (v, open) => {
  v.innerHTML = "";
  if (open) {
    const tracks = await api(`/api/music/playlists/${encodeURIComponent(open)}`).catch(() => []);
    const list = h("ul", { class: "list" });
    tracks.forEach((t) => list.append(h("li", {}, h("div", { class: "t" }, h("b", {}, t.title),
      h("div", { class: "small muted" }, t.stream ? "Web stream" : t.artist)),
      btn("✕", async () => { await api(`/api/music/playlists/${encodeURIComponent(open)}/remove`, { body: { pos: t.pos } }); VIEWS.playlists(v, open); }, "sm"))));
    if (!tracks.length) list.append(h("li", { class: "muted" }, "Empty. Add songs from the Library."));
    v.append(h("div", { class: "card" },
      h("div", { class: "row" }, btn("← All playlists", () => VIEWS.playlists(v), "sm"), h("h2", { class: "grow", style: "margin:0" }, open)),
      h("div", { class: "row", style: "margin:12px 0" },
        btn("▶ Play", async () => { await act(() => api(`/api/music/playlists/${encodeURIComponent(open)}/play`, { body: {} }), "Playing"); pollStatus(); }, "primary"),
        btn("⤮ Shuffle", async () => { await act(() => api(`/api/music/playlists/${encodeURIComponent(open)}/play`, { body: { shuffle: true } }), "Playing"); pollStatus(); }),
        btn("Add to queue", () => act(() => api(`/api/music/playlists/${encodeURIComponent(open)}/queue`, { body: {} }), "Added")),
        btn("Rename", async () => { const n = prompt("New name", open); if (!n) return;
          await act(() => api(`/api/music/playlists/${encodeURIComponent(open)}/rename`, { body: { name: n } })); VIEWS.playlists(v, n); }),
        btn("Delete", async () => { if (await confirmBox(`Delete playlist "${open}"? Songs stay in the library.`)) {
          await act(() => api(`/api/music/playlists/${encodeURIComponent(open)}`, { method: "DELETE" }), "Deleted"); VIEWS.playlists(v); } }, "danger")),
      list));
    return;
  }
  const pls = await api("/api/music/playlists").catch(() => []);
  const list = h("ul", { class: "list" });
  pls.forEach((p) => list.append(h("li", {}, h("div", { class: "t", style: "cursor:pointer", onclick: () => VIEWS.playlists(v, p.name) },
    h("b", {}, p.name), h("div", { class: "small muted" }, `${p.count} item(s)`)),
    btn("▶", async () => { await act(() => api(`/api/music/playlists/${encodeURIComponent(p.name)}/play`, { body: {} }), "Playing"); pollStatus(); }, "sm primary"))));
  if (!pls.length) list.append(h("li", { class: "muted" }, "No playlists yet."));
  v.append(h("div", { class: "card" }, h("div", { class: "row" }, h("h2", { class: "grow" }, "Music playlists"),
    btn("+ New", async () => { const n = prompt("Playlist name"); if (!n) return;
      await act(() => api("/api/music/playlists", { body: { name: n } }), "Created"); VIEWS.playlists(v); }, "sm primary")), list));
};

VIEWS.jukebox = (v) => {
  const j = (state.me && state.me.jukebox) || {};
  v.append(h("div", { class: "card" }, h("h2", {}, "Jukebox"),
    h("p", {}, "Guests pick songs from their phones with jukebox codes like B7, vote on what plays next, and the TV app plays the music from Jellyfin."),
    j.url ? h("div", { class: "row" }, h("a", { class: "btn primary", href: j.url, target: "_blank", rel: "noopener" }, "Open the jukebox"))
      : h("p", { class: "small muted" }, "Add the jukebox's address in Admin → General.")));
};

VIEWS.radio = async (v) => {
  const streams = await api("/api/streams").catch(() => []);
  const name = h("input", { type: "text", placeholder: "Name (e.g. Spa Radio)" });
  const url = h("input", { type: "url", placeholder: "https://… stream link" });
  const list = h("ul", { class: "list" });
  streams.forEach((s) => list.append(h("li", {},
    h("div", { class: "t", style: "cursor:pointer", onclick: async () => { await act(() => api(`/api/streams/${s.id}/play`, { body: {} }), "Playing"); pollStatus(); } },
      h("b", {}, s.name), h("div", { class: "small muted" }, s.url)),
    btn("+ Playlist", async () => {
      const pls = await api("/api/music/playlists"); const n = prompt("Add to which playlist?\n" + pls.map((p) => p.name).join("\n"));
      if (n) await act(() => api(`/api/music/playlists/${encodeURIComponent(n)}/add`, { body: { uris: [s.url] } }), "Added");
    }, "sm"),
    btn("✕", async () => { if (await confirmBox(`Remove ${s.name}?`, "Remove")) { await api(`/api/streams/${s.id}`, { method: "DELETE" }); VIEWS.radio(v.replaceChildren() || v); } }, "sm"))));
  if (!streams.length) list.append(h("li", { class: "muted" }, "No web radio yet. Add an internet radio or stream link below."));
  v.append(h("div", { class: "card" }, h("h2", {}, "Web radio & streams"), list),
    h("div", { class: "card" }, h("h2", {}, "Add a stream"), field("Name", name), field("Stream link", url),
      h("p", { class: "small muted" }, "Tip: most internet radio stations list a direct stream link (.mp3, .aac, .m3u or .pls) on their website. Sites like radio-browser.info have thousands."),
      h("div", { class: "row end" }, btn("Add", async () => {
        await act(() => api("/api/streams", { body: { name: name.value, url: url.value } }), "Added"); v.innerHTML = ""; VIEWS.radio(v);
      }, "primary"))));
};

// ----- Screen (signage) -----
VIEWS.screen = async (v) => {
  let sub = VIEWS.screen.sub || "media";
  const d = await api("/api/signage").catch((e) => { toast(e.message, true); return null; });
  if (!d) return;
  const byId = Object.fromEntries(d.assets.map((a) => [a.id, a]));
  const plName = (id) => id === "all" ? "All videos & images" : (d.playlists.find((p) => p.id === id) || {}).name || "?";
  const reload = () => { v.innerHTML = ""; VIEWS.screen(v); };
  const playing = d.player && d.player.asset;

  // status card
  v.append(h("div", { class: "card" },
    h("div", { class: "row" }, h("div", { class: "grow" },
      h("b", {}, d.now.label), h("div", { class: "small muted" },
        playing ? `On screen: ${(byId[playing] || {}).name || d.player.name}` : (d.player.state === "idle" ? "Screen is idle" : "Starting…"),
        ` · ${d.now.count} item(s) in rotation · Pi time ${d.server_time.replace("T", " ").slice(0, 16)}`)),
      btn("⏭ Skip", () => act(() => api("/api/signage/skip", { body: {} }), "Skipped"), "sm"),
      d.override ? btn("Stop 'play now'", async () => { await api("/api/signage/play-now", { method: "DELETE" }); reload(); }, "sm primary") : null,
      btn(d.blank ? "Turn screen content on" : "Blank screen", async () => {
        await api("/api/signage/settings", { method: "PUT", body: { blank: !d.blank } }); reload(); }, "sm"))));

  const tabs = h("div", { class: "tabs2" });
  for (const [id, label] of [["media", "Videos & images"], ["playlists", "Video playlists"], ["schedules", "Schedules"], ["settings", "Screen settings"], ["branding", "Branding"], ["nowplaying", "Now playing"]])
    tabs.append(h("button", { class: sub === id ? "on" : "", onclick: () => { VIEWS.screen.sub = id; reload(); } }, label));
  v.append(tabs);

  if (sub === "media") {
    const sel = new Set();
    const bar = progressBar(); bar.style.display = "none";
    const urlIn = h("input", { type: "url", placeholder: "Link to a video (YouTube, Vimeo, direct .mp4…)" });
    const grid = h("div", { class: "grid" });
    const filterSel = h("select", { onchange: () => draw() }, h("option", { value: "" }, "All"), h("option", { value: "on" }, "Enabled"),
      h("option", { value: "off" }, "Disabled"), h("option", { value: "video" }, "Videos"), h("option", { value: "image" }, "Images"));
    v.append(h("div", { class: "card" }, h("h2", {}, "Add videos & images"),
      dropZone("Tap to choose files, or drop them here. H.264 MP4 up to 1080p plays best on a Pi 3.", "video/*,image/*", async (files) => {
        bar.style.display = "";
        await act(() => upload("/api/signage/upload", files, "files", bar.set), `Added ${files.length} file(s)`).catch(() => {});
        reload();
      }), bar,
      h("div", { class: "row", style: "margin-top:10px" }, h("div", { class: "grow" }, urlIn),
        btn("Download to Pi", async () => { await act(() => api("/api/signage/import-url", { body: { url: urlIn.value } }), "Downloading… it will appear here when done"); urlIn.value = ""; }, "primary")),
      d.imports.length ? h("ul", { class: "list small" }, d.imports.slice(0, 3).map((j) => h("li", {}, j.status === "running" ? "⏳" : j.status === "done" ? "✓" : "⚠", h("div", { class: "t" }, j.message)))) : null));
    const bulk = (action, extra = {}) => async () => {
      if (!sel.size) return toast("Select items first", true);
      if (action === "delete" && !(await confirmBox(`Delete ${sel.size} item(s) from the Pi?`))) return;
      await act(() => api("/api/signage/assets/bulk", { body: { ids: [...sel], action, ...extra } }), "Done"); reload();
    };
    v.append(h("div", { class: "card" },
      h("div", { class: "row", style: "margin-bottom:10px" }, h("h2", { class: "grow", style: "margin:0" }, `Library (${d.assets.length})`), filterSel),
      h("div", { class: "row small", style: "margin-bottom:10px" }, "Selected:",
        btn("Enable", bulk("enable"), "sm"), btn("Disable", bulk("disable"), "sm"),
        btn("Add to playlist", async () => {
          if (!d.playlists.length) return toast("Create a video playlist first", true);
          const s = h("select", {}, d.playlists.map((p) => h("option", { value: p.id }, p.name)));
          modal((close) => [h("h2", {}, "Add to playlist"), s, h("div", { class: "row end", style: "margin-top:12px" }, btn("Cancel", close),
            btn("Add", async () => { close(); await bulk("add_to_playlist", { playlist_id: s.value })(); }, "primary"))]);
        }, "sm"),
        btn("Delete", bulk("delete"), "sm danger")),
      grid));
    function draw() {
      grid.innerHTML = "";
      const f = filterSel.value;
      const list = d.assets.filter((a) => !f || (f === "on" && a.enabled) || (f === "off" && !a.enabled) || a.kind === f);
      if (!list.length) grid.append(h("div", { class: "muted" }, "Nothing here yet."));
      list.forEach((a, i) => {
        const cb = h("input", { type: "checkbox", class: "sel", onchange: () => cb.checked ? sel.add(a.id) : sel.delete(a.id) });
        const dateNote = (a.start_date || a.end_date) ? `📅 ${a.start_date || "…"} → ${a.end_date || "…"}` : "";
        grid.append(h("div", { class: "asset" + (a.enabled ? "" : " dis") },
          h("div", { class: "thumb", style: `background-image:url('/api/signage/assets/${a.id}/thumb')` },
            h("span", { class: "k" }, a.kind === "video" ? `▶ ${a.length ? fmtTime(a.length) : "video"}` : `🖼 ${a.duration || d.image_seconds}s`)),
          cb, playing === a.id ? h("span", { class: "pill on playing" }, "On screen") : null,
          h("div", { class: "body" }, h("div", { class: "name", title: a.name }, a.name),
            h("div", { class: "small muted" }, [a.enabled ? "Enabled" : "Disabled", a.source, fmtSize(a.size)].filter(Boolean).join(" · ")),
            dateNote ? h("div", { class: "small muted" }, dateNote) : null,
            a.warning ? h("div", { class: "small warn" }, "⚠ " + a.warning) : null,
            a.kind === "video" ? h("div", { class: "small muted" },
              Object.keys(a.variants || {}).filter((k) => !(a.variants[k] || {}).error).length ? "⚡ Optimized: " + Object.keys(a.variants).filter((k) => !a.variants[k].error).map((k) => k.split("x")[1] + "p").join(", ") : "",
              a.sound === true ? " · 🔊 sound on" : "") : null,
            h("div", { class: "row", style: "margin-top:6px" },
              h("label", { class: "row small", title: "Show this on screen" }, h("input", { type: "checkbox", checked: a.enabled, onchange: async (e) => {
                await api(`/api/signage/assets/${a.id}`, { method: "PUT", body: { enabled: e.target.checked } }); reload(); } }), "On"),
              btn("▶", () => playNow("asset", a.id, a.name), "sm"),
              btn("Edit", () => editAsset(a), "sm"),
              h("a", { class: "btn sm", href: `/api/signage/assets/${a.id}/download`, download: "" }, "⬇"),
              i > 0 && !f ? btn("←", async () => { const ids = d.assets.map((x) => x.id); [ids[i - 1], ids[i]] = [ids[i], ids[i - 1]];
                await api("/api/signage/assets/reorder", { body: { ids } }); reload(); }, "sm") : null))));
      });
    }
    draw();
  }

  if (sub === "playlists") {
    const list = h("ul", { class: "list" });
    d.playlists.forEach((p) => list.append(h("li", {},
      h("div", { class: "t" }, h("b", {}, p.name), h("div", { class: "small muted" }, `${p.items.length} item(s)${p.shuffle ? " · shuffle" : ""}${d.default_playlist === p.id ? " · default" : ""}`)),
      btn("▶", () => playNow("playlist", p.id, p.name), "sm primary"), btn("Edit", () => editPlaylist(p), "sm"))));
    if (!d.playlists.length) list.append(h("li", { class: "muted" }, "No video playlists yet. 'All videos & images' is always available."));
    v.append(h("div", { class: "card" }, h("div", { class: "row" }, h("h2", { class: "grow" }, "Video playlists"),
      btn("+ New playlist", () => editPlaylist(null), "sm primary")), list));
  }

  if (sub === "schedules") {
    const list = h("ul", { class: "list" });
    d.schedules.forEach((s, i) => list.append(h("li", {},
      h("input", { type: "checkbox", checked: s.enabled !== false, title: "On", onchange: async (e) => {
        await api(`/api/signage/schedules/${s.id}`, { method: "PUT", body: { enabled: e.target.checked } }); reload(); } }),
      h("div", { class: "t" }, h("b", {}, s.name || plName(s.playlist_id)),
        h("div", { class: "small muted" }, `${s.days.length === 7 ? "Every day" : s.days.map((x) => DAYS[x]).join(", ")} · ${s.start === s.end ? "all day" : `${s.start}–${s.end}`} · plays ${plName(s.playlist_id)}${s.start_date || s.end_date ? ` · ${s.start_date || "…"} → ${s.end_date || "…"}` : ""}`)),
      i > 0 ? btn("↑", async () => { const ids = d.schedules.map((x) => x.id); [ids[i - 1], ids[i]] = [ids[i], ids[i - 1]];
        await api("/api/signage/schedules/reorder", { body: { ids } }); reload(); }, "sm") : null,
      btn("Edit", () => editSchedule(s), "sm"))));
    if (!d.schedules.length) list.append(h("li", { class: "muted" }, "No schedules. The default playlist plays all the time."));
    v.append(h("div", { class: "card" }, h("div", { class: "row" }, h("h2", { class: "grow" }, "Schedules"),
      btn("+ New schedule", () => editSchedule(null), "sm primary")),
      h("p", { class: "small muted" }, "The first schedule (top of the list) that matches the current day and time wins. Outside all schedules, the default playlist plays. Disabled videos never play."),
      list));
  }

  if (sub === "settings") {
    const def = h("select", {}, h("option", { value: "all" }, "All videos & images"), d.playlists.map((p) => h("option", { value: p.id }, p.name)));
    def.value = d.default_playlist || "all";
    const secs = h("input", { type: "number", min: 1, value: d.image_seconds });
    const vSound = h("select", {}, h("option", { value: "off" }, "Off: music only (recommended)"), h("option", { value: "on" }, "On for all videos (music pauses)"));
    vSound.value = d.video_sound ? "on" : "off";
    const vVol = h("input", { type: "range", min: 0, max: 100, value: d.video_volume ?? 80 });
    const vVolOut = h("span", { class: "small muted" }, `${vVol.value}%`);
    vVol.oninput = () => (vVolOut.textContent = `${vVol.value}%`);
    const fadeOn = h("input", { type: "checkbox", checked: d.fade !== false });
    const fadeLen = h("select", {}, [0.5, 1, 1.5, 2, 3].map((x) => h("option", { value: x }, `${x} s`)));
    fadeLen.value = String(d.fade_seconds ?? 1);
    const disp = await api("/api/signage/display").catch(() => ({ resolution: "auto", fit: "fit", hwdec: "v4l2m2m-copy", modes: [] }));
    const common = ["1920x1080", "1280x720"];
    const resSel = h("select", {}, h("option", { value: "auto" }, "Auto (the TV's choice)"),
      [...new Set([...common, ...(disp.modes || [])])].filter((m) => !disp.modes.length || disp.modes.includes(m) || common.includes(m))
        .map((m) => h("option", { value: m }, m === "1920x1080" ? "1080p (1920×1080)" : m === "1280x720" ? "720p (1280×720)" : m.replace("x", "×"))));
    resSel.value = disp.resolution;
    const fitSel = h("select", {}, h("option", { value: "fit" }, "Fit: show everything (may add black bars)"),
      h("option", { value: "fill" }, "Fill: no black bars (trims edges)"), h("option", { value: "stretch" }, "Stretch to the screen"));
    fitSel.value = disp.fit;
    const decSel = h("select", {}, h("option", { value: "v4l2m2m-copy" }, "Hardware (recommended)"),
      h("option", { value: "v4l2m2m" }, "Hardware, direct (try if choppy)"), h("option", { value: "auto-safe" }, "Automatic"), h("option", { value: "no" }, "Software (slow)"));
    decSel.value = disp.hwdec;
    const rendSel = h("select", {}, h("option", { value: "gpu" }, "GPU, fast scaling (recommended)"),
      h("option", { value: "drm" }, "Direct (lightest; best when videos match the resolution)"));
    rendSel.value = disp.renderer || "gpu";
    const statsOn = h("input", { type: "checkbox", checked: disp.show_stats, onchange: async () => {
      await act(() => api("/api/signage/settings", { method: "PUT", body: { show_stats: statsOn.checked } }), statsOn.checked ? "FPS meter on the TV" : "FPS meter off"); } });
    const statsLine = h("div", { class: "small stats-line" });
    const showStats = (st) => {
      if (!st || Date.now() / 1000 - st.at > 10) { statsLine.textContent = "Play a video to measure. (Pictures and the idle screen aren't measured.)"; statsLine.className = "small stats-line muted"; return; }
      const bad = st.dropped_recent > 0 || (st.target_fps && st.fps && st.fps < st.target_fps * 0.9);
      statsLine.className = "small stats-line " + (bad ? "bad" : "good");
      statsLine.textContent = `${st.fps ?? "–"} fps of ${st.target_fps ?? "?"} · dropped ${st.dropped_recent} in the last 2 s (${st.dropped} total) · ${st.video} · decoder ${st.hwdec} · screen ${st.screen} · CPU load ${st.load}`;
    };
    showStats(disp.stats);
    const poll = setInterval(async () => {
      if (!statsLine.isConnected) return clearInterval(poll);
      const x = await api("/api/signage/display").catch(() => null);
      if (x) showStats(x.stats);
    }, 2000);
    v.append(h("div", { class: "card" }, h("h2", {}, "TV picture"),
      field("Resolution", resSel),
      h("p", { class: "small muted" }, disp.connected === false ? "No TV detected on HDMI right now." : "720p is smoothest on a Pi 3. 1080p is sharper. The screen restarts for a moment when you save."),
      field("Fit to screen", fitSel), field("Video decoding", decSel), field("Video drawing", rendSel),
      h("div", { class: "row end" }, btn("Save picture settings", async () => {
        await act(() => api("/api/signage/settings", { method: "PUT", body: { resolution: resSel.value, fit: fitSel.value, hwdec: decSel.value, renderer: rendSel.value } }), "Saved. The screen restarts now"); reload();
      }, "primary")),
      h("h3", {}, "Smoothness meter"),
      h("label", { class: "row" }, statsOn, "Show the FPS meter on the TV"),
      statsLine,
      h("p", { class: "small muted" }, "Green = smooth. Red = frames are being dropped. If it drops frames, try 720p + Direct, and check the video itself: 1080p H.264 at 30 fps or less plays best. 60 fps, 4K and HEVC/H.265 videos are too much for a Pi 3.")));
    v.append(h("div", { class: "card" }, h("h2", {}, "Screen settings"),
      field("Default playlist (plays when no schedule matches)", def),
      field("Seconds to show each image (unless set per image)", secs),
      field("Video sound", vSound),
      field("Video sound volume", h("div", { class: "row" }, h("div", { class: "grow" }, vVol), vVolOut)),
      h("label", { class: "row", style: "margin:8px 0" }, fadeOn, h("span", {}, "Fade videos and pictures in and out (from and to black)")),
      field("Fade length", fadeLen),
      h("p", { class: "small muted" }, "Recommended: off, so the music is the only sound. When a video plays with sound, the music pauses and picks up again after it. You can also turn sound on for single videos (Edit on a video). Video sound plays through the built-in output."),
      h("p", { class: "small muted" }, "Your logo and the overlay on top of videos are in Branding."),
      h("div", { class: "row end" }, btn("Save", async () => {
        await act(() => api("/api/signage/settings", { method: "PUT", body: { default_playlist: def.value, image_seconds: +secs.value, video_sound: vSound.value === "on", video_volume: +vVol.value, fade: fadeOn.checked, fade_seconds: +fadeLen.value } }), "Saved"); reload();
      }, "primary"))));
    if (isAdmin() && disp) v.append(edgesCard(disp));
    optimizeCard(v, disp);
    tvProfileCard(v);
  }

  if (sub === "nowplaying") {
    const n = await api("/api/signage/nowplaying");
    const sample = playing || (d.assets.find((a) => a.enabled && a.kind === "video") || {}).id || "";
    const img = h("img", { class: "np-preview", alt: "Preview" });
    let phase = "spin", corner = n.corner;
    const num = (key, min, max, step, unit, help) => {
      const el = h("input", { type: "range", min, max, step, value: n[key] });
      const out = h("span", { class: "muted small np-val" });
      const show = () => (out.textContent = unit(+el.value));
      el.oninput = show; el.onchange = () => save(); show();
      return { el, row: field(help, h("div", { class: "row" }, h("div", { class: "grow" }, el), out)), get: () => +el.value };
    };
    const chk = (key, label) => { const el = h("input", { type: "checkbox", checked: n[key], onchange: () => save() }); return { el, row: h("label", { class: "row" }, el, label) }; };
    const on = chk("enabled", h("b", {}, "Show the CD animation on the TV when a song starts"));
    const size = num("size", 8, 45, 1, (v) => `${v}% of the screen`, "Size of the CD case");
    const out = num("cd_out", 10, 100, 5, (v) => `${v}%`, "How far the CD comes out");
    const spin = num("spin_seconds", 0, 120, 1, (v) => (v ? `${v} s` : "the whole song"), "How long the CD spins (0 = the whole song)");
    const rpm = num("rpm", 2, 60, 1, (v) => `${v} turns a minute`, "Spin speed");
    const hold = num("hold_seconds", -1, 120, 1, (v) => (v < 0 ? "the whole song" : v ? `${v} s` : "hide right away"), "Keep the case and song info on screen after the CD goes back (-1 = the whole song)");
    const opac = num("opacity", 10, 100, 5, (v) => `${v}%`, "Opacity");
    const back = num("backdrop", 0, 100, 5, (v) => (v ? `${v}%` : "off"), "Darken behind it (contrast for bright videos)");
    const marg = num("margin", 0, 15, 0.5, (v) => `${v}%`, "Distance from the edge");
    const fps = num("fps", 4, 30, 1, (v) => `${v} frames a second`, "Smoothness (lower is lighter on the Pi; 12 is a good balance)");
    const title = chk("show_title", "Song title"), artist = chk("show_artist", "Artist"), album = chk("show_album", "Album"), time = chk("show_time", "Time and progress bar"), scroll = chk("scroll", "Scroll long titles");
    const cornerBtns = h("div", { class: "bp-corners" });
    const labels = { tl: "↖ Top left", tr: "↗ Top right", bl: "↙ Bottom left", br: "↘ Bottom right" };
    const drawCorners = () => { cornerBtns.innerHTML = "";
      for (const c of ["tl", "tr", "bl", "br"]) cornerBtns.append(h("button", { class: "btn sm" + (c === corner ? " primary" : ""), onclick: () => { corner = c; drawCorners(); save(); } }, labels[c])); };
    const phaseBtns = h("div", { class: "bp-corners" });
    const drawPhases = () => { phaseBtns.innerHTML = "";
      for (const [p, l] of [["in", "Case appears"], ["out", "CD coming out"], ["spin", "Spinning"], ["back", "CD back in"]])
        phaseBtns.append(h("button", { class: "btn sm" + (p === phase ? " primary" : ""), onclick: () => { phase = p; drawPhases(); refresh(); } }, l)); };
    const refresh = () => { img.src = `/api/signage/nowplaying/preview?phase=${phase}&bg=${sample}&t=${Date.now()}`; };
    let saving;
    async function save() {
      clearTimeout(saving);
      saving = setTimeout(async () => {
        await api("/api/signage/nowplaying", { method: "PUT", body: { enabled: on.el.checked, corner, size: size.get(), cd_out: out.get(), spin_seconds: spin.get(), rpm: rpm.get(),
          hold_seconds: hold.get(), opacity: opac.get(), backdrop: back.get(), margin: marg.get(), fps: fps.get(), show_title: title.el.checked, show_artist: artist.el.checked,
          show_album: album.el.checked, show_time: time.el.checked, scroll: scroll.el.checked } }).catch((e) => toast(e.message, true));
        refresh();
      }, 250);
    }
    drawCorners(); drawPhases(); refresh();
    v.append(h("div", { class: "card" }, h("h2", {}, "Now playing: CD animation"),
      h("p", { class: "small muted" }, "When a song starts (SpaCast music or Spotify), a CD case with the album cover slides in, the CD comes out and spins, then goes back in. It plays on top of videos and pictures. Changes save as you go."),
      on.row, img, phaseBtns,
      h("div", { class: "row", style: "margin:10px 0" }, btn("▶ Show it on the TV now", () => act(() => api("/api/signage/nowplaying/show", { body: {} }), "Playing the animation on the TV"), "primary"),
        h("span", { class: "small muted" }, "Uses the song playing now, or a demo.")),
      field("Corner", cornerBtns), size.row, out.row, spin.row, rpm.row, hold.row,
      h("h3", {}, "Song info"), h("div", { class: "row", style: "flex-wrap:wrap;gap:14px" }, title.row, artist.row, album.row, time.row, scroll.row),
      h("h3", {}, "Look"), back.row, opac.row, marg.row, fps.row,
      h("p", { class: "small muted" }, "Album covers come from a cover.jpg / folder.jpg in the album's folder, the picture inside the song file, or Spotify. Web radio shows your logo.")));
  }

  if (sub === "branding") {
    const b = await api("/api/signage/branding");
    const sample = playing || (d.assets.find((a) => a.enabled) || {}).id;
    const logoUrl = "/api/signage/logo?t=" + Date.now();
    const on = h("input", { type: "checkbox", checked: b.overlay });
    const size = h("input", { type: "range", min: 4, max: 30, step: 1, value: b.size });
    const opac = h("input", { type: "range", min: 10, max: 100, step: 5, value: b.opacity });
    const marg = h("input", { type: "range", min: 0, max: 10, step: 0.5, value: b.margin });
    let corner = b.corner;
    const logoImg = h("img", { src: logoUrl, alt: "", class: "bp-logo" });
    const offTag = h("div", { class: "bp-off" }, "Overlay is off: tick the box below to show it on the TV");
    const screen = h("div", { class: "bp-screen", style: sample ? `background-image:url('/api/signage/assets/${sample}/thumb')` : "" }, logoImg, offTag);
    const cornerBtns = h("div", { class: "bp-corners" });
    const labels = { tl: "↖ Top left", tr: "↗ Top right", bl: "↙ Bottom left", br: "↘ Bottom right" };
    function draw() {
      // sizes are % of the screen height; left/right % in CSS use the width, so scale those by 9/16
      const m = +marg.value;
      Object.assign(logoImg.style, { height: size.value + "%", opacity: opac.value / 100, filter: on.checked ? "" : "grayscale(1)",
        top: corner[0] === "t" ? m + "%" : "", bottom: corner[0] === "b" ? m + "%" : "",
        left: corner[1] === "l" ? (m * 9 / 16) + "%" : "", right: corner[1] === "r" ? (m * 9 / 16) + "%" : "" });
      offTag.style.display = on.checked ? "none" : "";
      cornerBtns.innerHTML = "";
      for (const c of ["tl", "tr", "bl", "br"])
        cornerBtns.append(h("button", { class: "btn sm" + (c === corner ? " primary" : ""), onclick: () => { corner = c; draw(); } }, labels[c]));
      sizeV.textContent = size.value + "%"; opacV.textContent = opac.value + "%"; margV.textContent = marg.value + "%";
    }
    const sizeV = h("span", { class: "muted small" }), opacV = h("span", { class: "muted small" }), margV = h("span", { class: "muted small" });
    for (const el of [on, size, opac, marg]) el.oninput = draw;
    v.append(h("div", { class: "card" }, h("h2", {}, "Logo on screen"),
      h("p", { class: "small muted" }, "Show your logo in a corner on top of every video and picture, like a TV channel does. It's never shown on the idle screen (that already has the big logo)."),
      screen,
      h("label", { class: "row", style: "margin:12px 0" }, on, h("b", {}, "Show the logo on top of videos & pictures")),
      field("Corner", cornerBtns),
      field("Size (height of the screen)", h("div", { class: "row" }, h("div", { class: "grow" }, size), sizeV)),
      field("Opacity", h("div", { class: "row" }, h("div", { class: "grow" }, opac), opacV)),
      field("Distance from the edge", h("div", { class: "row" }, h("div", { class: "grow" }, marg), margV)),
      h("div", { class: "row end" }, btn("Save", async () => {
        await act(() => api("/api/signage/branding", { method: "PUT", body: { overlay: on.checked, corner, size: +size.value, opacity: +opac.value, margin: +marg.value } }),
          "Saved. The TV updates in a few seconds");
      }, "primary"))));
    v.append(h("div", { class: "card" }, h("h2", {}, "Logo"),
      h("p", { class: "small muted" }, "Used on the idle screen and in the overlay. A PNG with a transparent background looks best."),
      h("div", { class: "row" },
        h("img", { src: logoUrl, alt: "logo", style: "width:72px;height:72px;object-fit:contain;background:#0a1214;border-radius:12px" }),
        dropZone("Tap to choose a new logo", "image/*", async (files) => {
          await act(() => upload("/api/signage/logo", files.slice(0, 1), "file"), "Logo updated"); reload(); }),
        btn("Use default logo", async () => { await act(() => api("/api/signage/logo", { method: "DELETE" }), "Default logo"); reload(); }, "sm"))));
    v.append(h("div", { class: "card" }, h("h2", {}, "Idle screen"),
      h("p", { class: "small muted" }, "What the TV shows when there's nothing to play: your logo and how to connect."),
      h("div", { class: "row" },
        h("a", { class: "btn sm", href: "/api/signage/idle-preview", target: "_blank" }, "Preview screen"),
        h("a", { class: "btn sm", href: "/api/signage/idle-preview?hotspot=1", target: "_blank" }, "Preview setup screen"))));
    v.append(await introCard());
    draw();
  }

  // Brand intro: a chosen video with the SpaCast CD animation on top, then the video plays out.
  async function introCard() {
    const it = await api("/api/signage/intro");
    const videos = d.assets.filter((a) => a.kind === "video");
    const vid = h("select", {}, h("option", { value: "" }, videos.length ? "Pick a video…" : "Upload a video in Videos & images first"),
      videos.map((a) => h("option", { value: a.id }, a.name)));
    vid.value = it.asset || "";
    const txt = (k, ph) => h("input", { type: "text", value: it[k] || "", placeholder: ph });
    const lead = txt("lead", "You are listening to"), title = txt("title", "SpaCast"), tag = txt("tagline", "Video and Music System"), url = txt("url", "spacast.ashurose.com");
    const size = h("input", { type: "range", min: 25, max: 70, step: 5, value: it.size });
    const sizeV = h("span", { class: "muted small" }, it.size + "%");
    size.oninput = () => { sizeV.textContent = size.value + "%"; };
    const hold = h("input", { type: "number", min: 0, max: 60, value: it.hold, style: "width:80px" });
    const atStart = h("input", { type: "checkbox", checked: it.at_start });
    const every = h("select", {}, [[0, "Never"], [15, "Every 15 minutes"], [30, "Every 30 minutes"], [60, "Every hour"], [120, "Every 2 hours"], [240, "Every 4 hours"]]
      .map(([m, l]) => h("option", { value: m }, l)));
    every.value = String(it.every_minutes);
    if (every.value !== String(it.every_minutes)) every.append(h("option", { value: it.every_minutes, selected: true }, `Every ${it.every_minutes} minutes`));
    const snd = h("input", { type: "checkbox", checked: it.sound });
    const prev = h("img", { alt: "intro preview", style: "width:100%;border-radius:10px;aspect-ratio:16/9;background:#0a1214;object-fit:cover" });
    let at = 5.5;
    const show = (t) => { at = t; prev.src = `/api/signage/intro/preview?t=${t}&r=${Date.now()}`; };
    const steps = h("div", { class: "row" }, [[0.7, "Case slides in"], [2.0, "CD comes out"], [5.5, "Full speed"], [8.5, "Back in"]]
      .map(([t, l]) => btn(l, () => show(t), "sm")));
    const body = () => ({ asset: vid.value || null, lead: lead.value, title: title.value, tagline: tag.value, url: url.value,
      size: +size.value, hold: +hold.value, at_start: atStart.checked, every_minutes: +every.value, sound: snd.checked });
    const save = () => api("/api/signage/intro", { method: "PUT", body: body() });
    show(at);
    return h("div", { class: "card" }, h("h2", {}, "Brand intro"),
      h("p", { class: "small muted" }, "Plays a video you pick with the SpaCast CD animation on top: the case slides in, the CD comes out, spins up and goes back in, with your name and web address beside it. The video then plays to its end and the screen goes back to normal, with the CD for the song that's playing."),
      prev, steps,
      field("Intro video", vid),
      h("div", { class: "row", style: "align-items:flex-start" },
        h("img", { src: "/api/signage/intro/cover?t=" + Date.now(), alt: "cover", style: "width:72px;height:72px;object-fit:cover;border-radius:8px" }),
        h("div", { class: "grow" }, h("b", {}, "CD cover"), h("p", { class: "small muted", style: "margin:2px 0 6px" }, it.custom_cover ? "Your own cover picture." : "The SpaCast cover."),
          h("div", { class: "row" },
            dropZone("Choose a cover picture", "image/*", async (files) => {
              await act(() => upload("/api/signage/intro/cover", files.slice(0, 1), "file"), "Cover updated"); reload(); }),
            it.custom_cover ? btn("Use the SpaCast cover", async () => { await act(() => api("/api/signage/intro/cover", { method: "DELETE" }), "SpaCast cover"); reload(); }, "sm") : null))),
      field("Small line on top", lead), field("Name", title), field("Under the name", tag), field("Web address", url),
      field("CD case size (height of the screen)", h("div", { class: "row" }, h("div", { class: "grow" }, size), sizeV)),
      field("Seconds the case and words stay after the CD goes back in", hold),
      h("label", { class: "row", style: "margin:8px 0" }, atStart, h("span", {}, "Play it when SpaCast starts up")),
      field("Also play it", every),
      h("label", { class: "row", style: "margin:8px 0" }, snd, h("span", {}, "Play the intro video's own sound (the music pauses)")),
      h("div", { class: "row end" },
        btn("Preview", async () => { await act(save, "Saved"); show(at); }, "sm"),
        btn("Play on the TV now", async () => { await act(async () => { await save(); await api("/api/signage/intro/play", { method: "POST" }); }, "Starting the intro on the TV"); }),
        btn("Save", async () => { await act(save, "Saved"); show(at); }, "primary")));
  }

  function playNow(kind, id, name) {
    const mins = h("select", {}, h("option", { value: "" }, "Until I stop it"), [5, 15, 30, 60, 120].map((m) => h("option", { value: m }, `${m} minutes`)));
    modal((close) => [h("h2", {}, `Play now: ${name}`), field("For how long?", mins),
      h("p", { class: "small muted" }, "This takes over the screen, then schedules resume."),
      h("div", { class: "row end" }, btn("Cancel", close), btn("Play now", async () => {
        await act(() => api("/api/signage/play-now", { body: { kind, id, minutes: mins.value ? +mins.value : null } }), "Playing on screen"); close(); reload();
      }, "primary"))]);
  }
  function editAsset(a) {
    const name = h("input", { type: "text", value: a.name });
    const dur = h("input", { type: "number", min: 0, value: a.duration || "" , placeholder: a.kind === "image" ? String(d.image_seconds) : "full" });
    const sd = h("input", { type: "date", value: a.start_date || "" }), ed = h("input", { type: "date", value: a.end_date || "" });
    const en = h("input", { type: "checkbox", checked: a.enabled });
    const snd = h("select", {}, h("option", { value: "" }, `Use the default (${d.video_sound ? "on" : "off"})`), h("option", { value: "on" }, "On: play its sound (music pauses)"), h("option", { value: "off" }, "Off: silent"));
    snd.value = a.sound === true ? "on" : a.sound === false ? "off" : "";
    const fade = h("select", {}, h("option", { value: "" }, `Use the default (${d.fade !== false ? "on" : "off"})`), h("option", { value: "on" }, "On: fade in and out"), h("option", { value: "off" }, "Off: cut straight in and out"));
    fade.value = a.fade === true ? "on" : a.fade === false ? "off" : "";
    const vars = Object.entries(a.variants || {}).map(([k, x]) => `${k.split("x")[1]}p ${x.error ? "⚠ failed" : x.original ? "✓ (original is perfect)" : "✓"}`).join(" · ");
    modal((close) => [h("h2", {}, "Edit"), field("Name", name),
      a.kind === "video" && a.has_audio !== false ? field("Sound", snd) : null,
      field("Fade in and out", fade),
      a.kind === "video" && vars ? h("p", { class: "small muted" }, "Optimized copies: " + vars) : null,
      field(a.kind === "image" ? "Seconds on screen (blank = default)" : "Stop after seconds (blank = play the whole video)", dur),
      h("div", { class: "row" }, h("div", { class: "grow" }, field("Show from (optional)", sd)), h("div", { class: "grow" }, field("Until (optional)", ed))),
      h("label", { class: "row" }, en, "Enabled"),
      a.codec ? h("p", { class: "small muted" }, `${a.codec} ${a.width || ""}×${a.height || ""} · ${fmtSize(a.size)} · ${a.filename}`) : null,
      h("div", { class: "row end", style: "margin-top:12px" },
        btn("Delete", async () => { if (await confirmBox(`Delete ${a.name}?`)) { await api(`/api/signage/assets/${a.id}`, { method: "DELETE" }); close(); reload(); } }, "danger"),
        h("span", { class: "grow" }), btn("Cancel", close),
        btn("Save", async () => { await act(() => api(`/api/signage/assets/${a.id}`, { method: "PUT",
          body: { name: name.value, duration: dur.value ? +dur.value : null, start_date: sd.value, end_date: ed.value, enabled: en.checked,
            sound: snd.value === "on" ? true : snd.value === "off" ? false : null,
            fade: fade.value === "on" ? true : fade.value === "off" ? false : null } }), "Saved"); close(); reload(); }, "primary"))]);
  }
  function editPlaylist(p) {
    let items = p ? p.items.map((i) => ({ ...i })) : [];
    const name = h("input", { type: "text", value: p ? p.name : "" });
    const shuffle = h("input", { type: "checkbox", checked: p ? p.shuffle : false });
    const list = h("ul", { class: "list" });
    const adder = h("select", {}, h("option", { value: "" }, "+ Add a video or image…"), d.assets.map((a) => h("option", { value: a.id }, a.name)));
    adder.onchange = () => { if (adder.value) { items.push({ asset_id: adder.value }); adder.value = ""; drawItems(); } };
    function drawItems() {
      list.innerHTML = "";
      items.forEach((it, i) => { const a = byId[it.asset_id]; if (!a) return;
        const du = h("input", { type: "number", min: 0, value: it.duration || "", placeholder: "secs", style: "width:70px",
          onchange: () => (it.duration = du.value ? +du.value : null) });
        list.append(h("li", {}, h("div", { class: "t" }, h("b", {}, a.name), h("div", { class: "small muted" }, a.kind + (a.enabled ? "" : " · disabled (won't play)"))), du,
          i > 0 ? btn("↑", () => { [items[i - 1], items[i]] = [items[i], items[i - 1]]; drawItems(); }, "sm") : null,
          btn("✕", () => { items.splice(i, 1); drawItems(); }, "sm"))); });
      if (!items.length) list.append(h("li", { class: "muted" }, "No items yet."));
    }
    drawItems();
    modal((close) => [h("h2", {}, p ? "Edit video playlist" : "New video playlist"), field("Name", name), adder, list,
      h("label", { class: "row", style: "margin-top:8px" }, shuffle, "Shuffle order"),
      h("p", { class: "small muted" }, "Seconds per item are optional: for images it's the display time, for videos it stops early."),
      h("div", { class: "row end", style: "margin-top:12px" },
        p ? btn("Delete", async () => { if (await confirmBox(`Delete playlist ${p.name}? Its schedules are removed too.`)) {
          await api(`/api/signage/playlists/${p.id}`, { method: "DELETE" }); close(); reload(); } }, "danger") : null,
        h("span", { class: "grow" }), btn("Cancel", close),
        btn("Save", async () => { const body = { name: name.value, items, shuffle: shuffle.checked };
          await act(() => p ? api(`/api/signage/playlists/${p.id}`, { method: "PUT", body }) : api("/api/signage/playlists", { body }), "Saved"); close(); reload(); }, "primary"))]);
  }
  function editSchedule(s) {
    s = s || { name: "", playlist_id: d.playlists[0] ? d.playlists[0].id : "all", days: [0, 1, 2, 3, 4, 5, 6], start: "09:00", end: "17:00", enabled: true };
    const name = h("input", { type: "text", value: s.name || "", placeholder: "e.g. Morning relaxation" });
    const pl = h("select", {}, h("option", { value: "all" }, "All videos & images"), d.playlists.map((p) => h("option", { value: p.id }, p.name)));
    pl.value = s.playlist_id;
    const st = h("input", { type: "time", value: s.start }), en = h("input", { type: "time", value: s.end });
    const sd = h("input", { type: "date", value: s.start_date || "" }), ed = h("input", { type: "date", value: s.end_date || "" });
    const dayBoxes = DAYS.map((dname, i) => h("input", { type: "checkbox", checked: s.days.includes(i) }));
    modal((close) => [h("h2", {}, s.id ? "Edit schedule" : "New schedule"), field("Name", name), field("Play this playlist", pl),
      h("div", { class: "days" }, DAYS.map((dname, i) => h("label", {}, dayBoxes[i], dname))),
      h("div", { class: "row" }, h("div", { class: "grow" }, field("From", st)), h("div", { class: "grow" }, field("To", en))),
      h("p", { class: "small muted" }, "Same start and end time = all day. An end before the start runs overnight."),
      h("div", { class: "row" }, h("div", { class: "grow" }, field("Starting on date (optional)", sd)), h("div", { class: "grow" }, field("Ending on date (optional)", ed))),
      h("div", { class: "row end", style: "margin-top:12px" },
        s.id ? btn("Delete", async () => { await api(`/api/signage/schedules/${s.id}`, { method: "DELETE" }); close(); reload(); }, "danger") : null,
        h("span", { class: "grow" }), btn("Cancel", close),
        btn("Save", async () => {
          const body = { name: name.value, playlist_id: pl.value, start: st.value, end: en.value, start_date: sd.value, end_date: ed.value,
            days: dayBoxes.map((b, i) => (b.checked ? i : -1)).filter((i) => i >= 0) };
          await act(() => s.id ? api(`/api/signage/schedules/${s.id}`, { method: "PUT", body }) : api("/api/signage/schedules", { body }), "Saved"); close(); reload();
        }, "primary"))]);
  }
};

// ----- Speakers -----
VIEWS.speakers = async (v) => {
  const out = await api("/api/outputs").catch(() => ({ jack: true, sonos: [], airplay: [], cards: [] }));
  const spot = await api("/api/spotify").catch(() => null);
  const cur = (out.cards || []).find((c) => c.id === out.card);
  const jack = h("input", { type: "checkbox", checked: out.jack, disabled: !isAdmin() });
  const sonosList = h("ul", { class: "list" }), apList = h("ul", { class: "list" });
  const chosen = new Set(out.sonos), chosenAp = new Set(out.airplay || []);
  async function save() {
    await act(() => api("/api/outputs", { method: "PUT", body: { jack: jack.checked, sonos: [...chosen], airplay: [...chosenAp] } }), "Speakers saved");
  }
  jack.onchange = save;
  const cardSel = h("select", { disabled: !isAdmin() }, (out.cards || []).map((c) => h("option", { value: c.id }, c.label || c.id)));
  cardSel.value = out.card;
  cardSel.onchange = () => act(() => api("/api/system/audio-card", { body: { card: cardSel.value } }), "Built-in output changed");
  v.append(h("div", { class: "card" }, h("h2", {}, "Primary speakers"),
    h("p", { class: "small muted" }, "Music plays on every speaker ticked here. Sonos and AirPlay speakers start and stop with the music, a couple of seconds behind the built-in output."),
    h("ul", { class: "list" }, h("li", {}, jack, h("div", { class: "t" }, h("b", {}, "Built-in output"),
      h("div", { class: "small muted" }, cur ? cur.label : "3.5 mm jack")), (out.cards || []).length ? cardSel : null)),
    h("div", { class: "row", style: "margin-top:10px" }, h("h3", { class: "grow" }, "AirPlay speakers (Sonos, HomePod, AirPlay TVs)"),
      btn("Refresh", () => loadAirplay(), "sm")),
    apList,
    h("div", { class: "row", style: "margin-top:10px" }, h("h3", { class: "grow" }, "Sonos (direct)"),
      btn("Search again", () => loadSonos(true), "sm")),
    sonosList, out.last_error ? h("p", { class: "small warn" }, out.last_error) : null,
    h("p", { class: "small muted" }, "Tip: pick a Sonos speaker under AirPlay or under Sonos (direct), not both. AirPlay usually starts faster."),
    isAdmin() ? null : h("p", { class: "small muted" }, "Only admins can change the primary speakers.")));
  if (isAdmin()) v.append(airplayInCard(), bluetoothInCard());
  if (spot) {
    const nameIn = h("input", { type: "text", value: spot.name });
    const fbOn = h("input", { type: "checkbox", checked: spot.fallback.enabled, disabled: !isAdmin() });
    const fbSrc = h("select", { disabled: !isAdmin() }, h("option", { value: "queue" }, "Resume SpaCast's music queue (or the whole library)"),
      h("option", { value: "library" }, "The whole music library, shuffled"));
    const mpl = await api("/api/music/playlists").catch(() => []);
    for (const p of mpl) fbSrc.append(h("option", { value: "playlist:" + p.name }, `Playlist: ${p.name}`));
    fbSrc.value = spot.fallback.source;
    const saveFb = () => act(() => api("/api/spotify", { body: { fallback: { enabled: fbOn.checked, source: fbSrc.value } } }), "Saved");
    fbOn.onchange = saveFb; fbSrc.onchange = saveFb;
    v.append(h("div", { class: "card" }, h("h2", {}, "Spotify"),
      h("p", {}, spot.active ? h("span", { class: "pill on" }, "On") : h("span", { class: "pill off" }, "Off"),
        ` In the Spotify app, tap the speaker icon and choose “${spot.name}”, or paste a Spotify link on the Music page. Needs Spotify Premium. It plays through the built-in output and takes turns with SpaCast music.`),
      h("p", { class: "small muted" }, "To play Spotify on Sonos, pick the Sonos speaker in Spotify directly: Sonos has Spotify built in."),
      spot.links_supported ? h("div", {}, h("h3", {}, "If Spotify fails"),
        h("label", { class: "row" }, fbOn, "Play local music automatically when Spotify stops, loses internet or gets signed out"),
        field("Play instead", fbSrc)) : null,
      isAdmin() ? h("div", { class: "row" }, h("div", { class: "grow" }, nameIn),
        btn("Rename", () => act(() => api("/api/spotify", { body: { name: nameIn.value } }), "Renamed"), "sm"),
        btn(spot.active ? "Turn off" : "Turn on", async () => { await act(() => api("/api/spotify", { body: { enabled: !spot.active } })); v.innerHTML = ""; VIEWS.speakers(v); }, "sm"),
        spot.links_supported ? btn("Sign out of Spotify", async () => { if (await confirmBox("Sign SpaCast out of Spotify?")) { await act(() => api("/api/spotify", { body: { signout: true } }), "Signed out"); } }, "sm danger") : null) : null));
  }
  async function loadAirplay() {
    apList.innerHTML = ""; apList.append(h("li", { class: "muted" }, "Looking for AirPlay speakers…"));
    const sp = await api("/api/airplay").catch((e) => { apList.innerHTML = ""; apList.append(h("li", { class: "muted" }, e.message)); return null; });
    if (!sp) return;
    apList.innerHTML = "";
    if (!sp.length) apList.append(h("li", { class: "muted" }, "No AirPlay speakers found yet. They can take a minute to appear after the Pi starts."));
    for (const s of sp) {
      const cb = h("input", { type: "checkbox", checked: chosenAp.has(s.id), disabled: !isAdmin(),
        onchange: () => { cb.checked ? chosenAp.add(s.id) : chosenAp.delete(s.id); save(); } });
      const vol = h("input", { type: "range", min: 0, max: 100, value: s.volume, style: "max-width:160px",
        onchange: () => api(`/api/airplay/${s.id}/volume`, { body: { volume: +vol.value } }) });
      apList.append(h("li", {}, cb, h("div", { class: "t" }, h("b", {}, s.name), h("div", { class: "small muted" }, s.type + (s.selected ? " · playing SpaCast" : ""))),
        s.needs_pin && isAdmin() ? btn("Enter PIN", async () => { const pin = prompt(`PIN shown on ${s.name}`); if (pin)
          await act(() => api(`/api/airplay/${s.id}/pin`, { body: { pin } }), "Paired"); }, "sm") : null, vol));
    }
  }
  async function loadSonos(refresh) {
    sonosList.innerHTML = ""; sonosList.append(h("li", { class: "muted" }, "Looking for Sonos speakers…"));
    const sp = await api("/api/sonos" + (refresh ? "?refresh=1" : "")).catch((e) => { sonosList.innerHTML = ""; sonosList.append(h("li", { class: "muted" }, e.message)); return null; });
    if (!sp) return;
    sonosList.innerHTML = "";
    if (!sp.length) sonosList.append(h("li", { class: "muted" }, "No Sonos speakers found on this network."));
    for (const s of sp) {
      const cb = h("input", { type: "checkbox", checked: chosen.has(s.uid), disabled: !isAdmin(),
        onchange: () => { cb.checked ? chosen.add(s.uid) : chosen.delete(s.uid); save(); } });
      const vol = h("input", { type: "range", min: 0, max: 100, value: s.volume || 0, style: "max-width:160px",
        onchange: () => api(`/api/sonos/${s.uid}/volume`, { body: { volume: +vol.value } }) });
      sonosList.append(h("li", {}, cb, h("div", { class: "t" }, h("b", {}, s.name),
        h("div", { class: "small muted" }, s.error ? s.error : s.playing_ours ? "Playing SpaCast" : (s.state || "").toLowerCase())), vol));
    }
  }
  loadAirplay(); loadSonos(false);
};

// ----- Admin -----
VIEWS.admin = async (v) => {
  if (!isAdmin()) return v.append(h("p", {}, "Admins only."));
  const sys = await api("/api/system").catch((e) => { toast(e.message, true); return null; });
  if (!sys) return;
  const reload = () => { v.innerHTML = ""; VIEWS.admin(v); };
  const sub = VIEWS.admin.sub || "general";
  const tabs = h("div", { class: "tabs2" });
  for (const [id, label] of [["general", "General"], ["hours", "Hours & bookings"], ["monitor", "Monitor"], ["network", "Wi-Fi & remote"], ["users", "Users"], ["drive", "Google Drive"], ["app", "Install app"], ["logs", "Logs"]])
    tabs.append(h("button", { class: sub === id ? "on" : "", onclick: () => { VIEWS.admin.sub = id; reload(); } }, label));
  v.append(tabs);

  if (sub === "hours") {
    const sl = await api("/api/sleep").catch(() => null);
    const ap = await api("/api/appointments").catch(() => null);
    if (sl) {
      const en = h("input", { type: "checkbox", checked: sl.enabled });
      const wake = h("input", { type: "time", value: sl.wake }), slp = h("input", { type: "time", value: sl.sleep });
      const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
      const days = DAYS.map((d, i) => h("input", { type: "checkbox", checked: sl.days.includes(i), value: i }));
      const mus = h("input", { type: "checkbox", checked: sl.music }), scr = h("input", { type: "checkbox", checked: sl.screen });
      const tvp = h("input", { type: "checkbox", checked: sl.tv_power });
      const when = sl.next_change ? new Date(sl.next_change).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" }) : "";
      v.append(h("div", { class: "card" }, h("h2", {}, "🌙 Open hours (sleep schedule)"),
        h("div", { class: "notice " + (sl.awake ? "good" : "") }, sl.awake ? "Open now" : "Sleeping now",
          sl.override ? " (changed by hand)" : "", when ? ` · ${sl.awake ? "closes" : "opens"} ${when}` : ""),
        h("label", { class: "row" }, en, "Use open hours"),
        h("div", { class: "row" }, field("Opens", wake), field("Closes", slp)),
        h("div", { class: "row small", style: "flex-wrap:wrap" }, ...days.map((cb, i) => h("label", { class: "row" }, cb, DAYS[i]))),
        h("p", { class: "small muted" }, "Outside open hours:"),
        h("label", { class: "row" }, mus, "Music fades out (and comes back at opening time)"),
        h("label", { class: "row" }, scr, "TV picture goes black"),
        h("label", { class: "row" }, tvp, "TV switches to standby and back on (HDMI-CEC)",
          sl.cec ? "" : h("span", { class: "small warn" }, " · arrives with the next update")),
        h("p", { class: "small muted" }, "HDMI-CEC needs it turned on in the TV's settings (Anynet+, SimpLink, Bravia Sync, …). Try it:"),
        h("div", { class: "row" }, btn("TV off", () => act(() => api("/api/sleep/tv-test", { body: { on: false } }), "Sent")),
          btn("TV on", () => act(() => api("/api/sleep/tv-test", { body: { on: true } }), "Sent")),
          h("span", { class: "grow" }),
          btn(sl.awake ? "Sleep now" : "Wake up now", () => act(() => api("/api/sleep/now", { body: { awake: !sl.awake } }), "OK").then(() => setTimeout(reload, 1500))),
          btn("Save", () => act(() => api("/api/sleep", { method: "PUT", body: { enabled: en.checked, wake: wake.value, sleep: slp.value,
            days: days.filter((c) => c.checked).map((c) => +c.value), music: mus.checked, screen: scr.checked, tv_power: tvp.checked } }), "Saved").then(reload), "primary"))));
    }
    if (ap) {
      const url = h("input", { type: "url", placeholder: "https://…/calendar.ics", value: ap.ics_url });
      const show = h("select", {}, h("option", { value: "full" }, "Time and appointment name"), h("option", { value: "time" }, "Time only"));
      show.value = ap.show;
      const tv = h("input", { type: "checkbox", checked: ap.on_tv }), auto = h("input", { type: "checkbox", checked: ap.auto_session });
      const list = h("ul", { class: "list" }, ...(ap.upcoming.length ? ap.upcoming.map((e) => h("li", {}, h("div", { class: "t" },
        h("b", {}, new Date(e.start).toLocaleDateString([], { weekday: "short" }) + " " + e.label), h("div", { class: "small muted" }, `${e.minutes} min`))))
        : [h("li", { class: "muted" }, ap.ics_set ? "No appointments in the next two weeks." : "Add your calendar link to see appointments here.")]));
      v.append(h("div", { class: "card" }, h("h2", {}, "📅 Appointments"),
        h("p", { class: "small muted" }, "Paste your booking calendar's private iCal (.ics) link. Google Calendar: Settings → your calendar → “Secret address in iCal format”. Square, Acuity, Vagaro, MassageBook and Calendly have one too (look for calendar sync / subscribe)."),
        field("Calendar link", url), field("Show", show),
        h("label", { class: "row" }, tv, "Show “Next: 3:00 PM” small on the TV in the hour before"),
        h("label", { class: "row" }, auto, "Start the session timer when an appointment begins (its length)"),
        ap.error ? h("p", { class: "small warn" }, "Last check: " + ap.error) : ap.fetched ? h("p", { class: "small muted" }, "Checked " + new Date(ap.fetched * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) + " (every 10 min)") : "",
        h("div", { class: "row end" }, btn("Check now", () => act(() => api("/api/appointments/refresh", { body: {} }), "Checked").then(reload)),
          btn("Save", () => act(() => api("/api/appointments", { method: "PUT", body: { ics_url: url.value, show: show.value, on_tv: tv.checked, auto_session: auto.checked } }), "Saved").then(() => setTimeout(reload, 2500)), "primary")),
        h("h3", {}, "Coming up"), list,
        h("p", { class: "small muted" }, "The link stays on SpaCast. Names show only on your phone unless you choose otherwise; on the TV pick “Time only” if clients can see the screen.")));
    }
  }

  if (sub === "monitor") {
    const tiles = h("div", { class: "mon-grid" });
    const warn = h("div");
    const svc = h("div", { class: "row small", style: "flex-wrap:wrap" });
    const fixes = h("ul", { class: "list small" });
    api("/api/system/recovery").then((r) => {
      if (!r.events.length) fixes.append(h("li", { class: "muted" }, "Nothing needed fixing. SpaCast restarts stuck music, a frozen screen player or a crashed service by itself and lists it here."));
      for (const e of r.events.slice(0, 15)) fixes.append(h("li", {}, h("div", { class: "t" },
        h("span", { class: e.level === "warn" ? "warn" : "" }, e.what + (e.fix ? " → " + e.fix : "")),
        h("div", { class: "muted" }, new Date(e.at * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })))));
    }).catch(() => {});
    const hist = { temp: [], fps: [], load: [], volts: [] };
    const gb = (b) => (b / 1073741824).toFixed(1) + " GB", mb = (b) => Math.round(b / 1048576) + " MB";
    const spark = (arr, lo, hi) => {
      if (arr.length < 2) return h("div", { class: "spark" });
      const pts = arr.map((y, i) => `${(i / (arr.length - 1)) * 100},${30 - ((Math.min(hi, Math.max(lo, y)) - lo) / (hi - lo)) * 28 - 1}`).join(" ");
      const d = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      d.setAttribute("viewBox", "0 0 100 30"); d.setAttribute("preserveAspectRatio", "none"); d.classList.add("spark");
      d.innerHTML = `<polyline fill="none" stroke="currentColor" stroke-width="1.5" vector-effect="non-scaling-stroke" points="${pts}"/>`;
      return d;
    };
    const dips = h("div");
    const when = (ts) => new Date(ts * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" });
    const powerTile = (p) => {
      if (!p) return null;
      if (p.volts != null) { hist.volts.push(p.volts); if (hist.volts.length > 120) hist.volts.shift(); }
      const level = p.low_now ? "bad" : p.last_24h ? "warn" : "good";
      const sub = p.low_now ? "Too low right now!" : p.last_24h ? `${p.last_24h} dip${p.last_24h === 1 ? "" : "s"} in 24 h · ${p.since_boot} since boot` : "No dips in 24 h";
      return tile("Power", p.low_now ? "⚡ Low" : p.volts != null ? `${p.volts.toFixed(2)} V core` : "OK", sub, level, spark(hist.volts, 0.8, 1.45));
    };
    const drawDips = (p) => {
      dips.innerHTML = "";
      if (!p) return;
      dips.append(h("h3", {}, "Power dips (under-voltage)"));
      if (!p.events.length) return dips.append(h("p", { class: "small muted" }, "None recorded. 👍"));
      dips.append(h("ul", { class: "list small" }, p.events.map((e) => h("li", {},
        h("div", { class: "t" }, h("b", {}, when(e.start)), h("div", { class: "muted" }, e.end == null ? "happening now" : `lasted ${e.seconds < 60 ? e.seconds + " s" : Math.round(e.seconds / 60) + " min"}`)),
        h("span", { class: "pill " + (e.end == null ? "off" : "") }, e.end == null ? "⚡ now" : "⚡")))),
        h("p", { class: "small muted" }, `${p.total} recorded in all. Frequent dips cause stutter, blank screens and SD-card damage: use the official 5.1 V 2.5 A supply and a short, thick cable, and don't power USB drives from the Pi.`));
    };
    const tile = (label, value, sub, level, sp) => h("div", { class: "mon " + (level || "") },
      h("div", { class: "small muted" }, label), h("div", { class: "mon-v" }, value), sub ? h("div", { class: "small muted" }, sub) : null, sp || null);
    async function tick() {
      if (!tiles.isConnected && hist.temp.length) return false;
      const m = await api("/api/system/health").catch(() => null);
      if (!m) return true;
      const st = m.screen && Date.now() / 1000 - m.screen.at < 10 ? m.screen : null;
      for (const [k, val] of [["temp", m.temp_c], ["fps", st ? st.fps : null], ["load", m.load[0]]]) {
        if (val != null) { hist[k].push(val); if (hist[k].length > 120) hist[k].shift(); }
      }
      const t = m.temp_c, slow = m.cpu_max_mhz && m.cpu_mhz && m.cpu_mhz < m.cpu_max_mhz * 0.9;
      const memUsed = m.mem_total - m.mem_available;
      tiles.innerHTML = "";
      tiles.append(
        tile("Temperature", t != null ? `${t} °C` : "?", t == null ? "" : t >= 70 ? "Too hot" : t >= 60 ? "Warm: may slow down" : "OK", t >= 70 ? "bad" : t >= 60 ? "warn" : "good", spark(hist.temp, 30, 85)),
        tile("CPU speed", m.cpu_mhz ? `${m.cpu_mhz} MHz` : "?", m.cpu_max_mhz ? `max ${m.cpu_max_mhz} MHz` : "", slow ? "warn" : "good"),
        tile("CPU load", `${m.load[0]}`, `of ${m.cores} cores · 5 min ${m.load[1]}`, m.load[0] > m.cores * 0.85 ? "bad" : m.load[0] > m.cores * 0.6 ? "warn" : "good", spark(hist.load, 0, m.cores)),
        tile("Video FPS", st ? `${st.fps ?? "–"}` : "–", st ? `target ${st.target_fps ?? "?"} · dropped ${st.dropped_recent} (2 s) · ${st.hwdec}` : "no video playing",
          st ? (st.dropped_recent > 0 ? "bad" : "good") : "", spark(hist.fps, 0, 60)),
        tile("Memory", m.mem_total ? `${mb(memUsed)} used` : "?", m.mem_total ? `of ${mb(m.mem_total)} · swap ${mb(m.swap_total - m.swap_free)}` : "",
          m.mem_available < 80 * 1048576 ? "warn" : "good"),
        tile("Storage", `${gb(m.disk.free)} free`, `of ${gb(m.disk.total)}`, m.disk.free < 1073741824 ? "warn" : "good"),
        powerTile(m.power),
        tile("Up for", m.uptime_s != null ? fmtUptime(m.uptime_s) : "?", m.throttled ? `throttle flags ${m.throttled}` : ""));
      warn.innerHTML = "";
      if (m.throttled_now.length) warn.append(h("div", { class: "notice bad" }, "Right now: " + m.throttled_now.join(" · ")));
      else if (m.throttled_since_boot.length) warn.append(h("div", { class: "notice warn" }, "Since boot (not now): " + m.throttled_since_boot.join(" · ")));
      else if (m.throttled) warn.append(h("div", { class: "notice good" }, "No overheating or power problems since boot."));
      drawDips(m.power);
      svc.innerHTML = "";
      for (const [n, on] of Object.entries(m.services)) svc.append(h("span", { class: "pill " + (on ? "on" : "off") }, (on ? "● " : "○ ") + n));
      return true;
    }
    v.append(h("div", { class: "card" }, h("h2", {}, "Monitor"),
      h("p", { class: "small muted" }, "Live, updates every 3 seconds. Graphs show the time this page has been open."),
      warn, tiles, dips, h("h3", {}, "Services"), svc, h("h3", {}, "Auto-fixes"), fixes,
      h("p", { class: "small muted" }, "Under-voltage means the power supply or cable is too weak (use the official 5.1 V 2.5 A supply). The soft temperature limit slows the Pi to keep it cool.")));
    await tick();
    const timer = setInterval(async () => { if (!(await tick())) clearInterval(timer); }, 3000);
  }

  if (sub === "general") {
    const updOut = h("div", { class: "small" });
    const card = h("select", {}, sys.audio_cards.map((c) => h("option", { value: c.id }, c.label || c.id)));
    card.value = sys.audio_card;
    const piTime = new Date(sys.time), drift = Math.abs(piTime - new Date()) / 60000;
    const localLogin = h("input", { type: "checkbox", checked: sys.local_login, onchange: () =>
      act(() => api("/api/system/local-login", { body: { required: localLogin.checked } }), "Saved") });
    v.append(
      h("div", { class: "card" }, h("h2", {}, "Updates"),
        h("p", { class: "small muted" }, `Version ${sys.version.commit || "?"} (${sys.version.date || ""}) — ${sys.version.message || ""}`),
        h("div", { class: "row" }, btn("Check for updates", async () => {
          updOut.textContent = "Checking…";
          const r = await api("/api/system/check-update").catch((e) => ({ ok: false, error: e.message }));
          updOut.innerHTML = "";
          if (!r.ok) updOut.append(h("span", { class: "bad" }, "Couldn't check: " + r.error));
          else if (!r.behind) updOut.append(h("span", { class: "ok" }, "You're up to date."));
          else updOut.append(h("div", {}, `${r.behind} update(s) available:`), h("ul", {}, r.changes.map((c) => h("li", {}, c))));
        }), btn("Update now", async () => {
          if (!(await confirmBox("Download and install the newest version? Music and screen restart briefly.", "Update"))) return;
          const t0 = Date.now() / 1000;
          await act(() => api("/api/system/update", { body: {} }));
          updateProgress(t0);
        }, "primary")), updOut),
      jukeboxCard(),
      h("div", { class: "card" }, h("h2", {}, "Music output"),
        field("Built-in music output", card),
        h("p", { class: "small muted" }, "3.5 mm jack, HDMI (the TV's speakers) or a USB sound card. Videos stay silent either way."),
        h("div", { class: "row end" }, btn("Use this sound card", () => act(() => api("/api/system/audio-card", { body: { card: card.value } }), "Switched"), "primary"))),
      h("div", { class: "card" }, h("h2", {}, "Clock"),
        h("p", {}, `Pi time: ${piTime.toLocaleString()}`, drift > 2 ? h("span", { class: "warn" }, ` (off by ${Math.round(drift)} min)`) : h("span", { class: "ok" }, " ✓")),
        h("p", { class: "small muted" }, "Schedules need the right time. Offline, the Pi can't fetch it, so set it from this device (or add a $5 RTC clock module)."),
        btn("Set Pi clock from this device", () => act(() => api("/api/system/time", { body: { epoch: Math.floor(Date.now() / 1000) } }), "Clock set"))),
      h("div", { class: "card" }, h("h2", {}, "Security"),
        h("label", { class: "row" }, localLogin, "Require login on the local network too (the remote link always requires it)"),
        h("p", { class: "small muted" }, "Also change the Pi's own login password (run passwd over SSH) or turn SSH off if you don't use it.")),
      h("div", { class: "card" }, h("h2", {}, "Backup"),
        h("p", { class: "small muted" }, "Settings, schedules, playlists and streams (not the media files)."),
        h("div", { class: "row" }, h("a", { class: "btn", href: "/api/backup", download: "" }, "Download backup"),
          dropZone("Restore: tap to choose a backup .zip", ".zip", async (files) => {
            await act(() => upload("/api/restore", files.slice(0, 1), "file"), "Restored"); reload(); })),
        autoBackups(reload)),
      h("div", { class: "card" }, h("h2", {}, "System"),
        h("p", { class: "small" }, `Address: ${sys.ips.join(", ") || "none"} · Disk: ${fmtSize(sys.disk.free)} free of ${fmtSize(sys.disk.total)}`),
        h("p", { class: "small" }, Object.entries(sys.services).map(([k, on]) => h("span", { class: "pill " + (on ? "on" : "off"), style: "margin-right:6px" }, `${k} ${on ? "running" : "stopped"}`))),
        h("div", { class: "row" },
          btn("Restart screen player", () => act(() => api("/api/system/restart-player", { body: {} }), "Restarted")),
          btn("Reboot", async () => { if (await confirmBox("Reboot the Pi?", "Reboot")) { await act(() => api("/api/system/reboot", { body: {} })); rebootWatch(); } }),
          btn("⏻ Shut down to unplug safely", safeUnplug, "danger"))));
  }

  if (sub === "network") {
    const hs = sys.hotspot;
    const ssid = h("input", { type: "text", value: hs.ssid }), pw = h("input", { type: "text", value: hs.password });
    const hsOn = h("input", { type: "checkbox", checked: hs.enabled });
    const wifiList = h("ul", { class: "list" });
    const remote = await api("/api/remote").catch(() => ({ mode: "off" }));
    const tok = h("input", { type: "password", placeholder: "Paste the tunnel token (or the whole install command)" });
    const rurl = h("input", { type: "url", placeholder: "https://spa.yourdomain.com", value: remote.mode === "token" ? remote.url : "" });
    v.append(
      h("div", { class: "card" }, h("h2", {}, "Wi-Fi"),
        h("p", { class: "small muted" }, hs.active ? `The SpaCast hotspot is on. Pick a Wi-Fi network below to join it.` : hs.wifi ? `Connected to “${hs.wifi}”.` : "Not on Wi-Fi."),
        h("div", { class: "row" }, btn("Scan for networks", () => scan(), "primary")), wifiList),
      h("div", { class: "card" }, h("h2", {}, "Setup hotspot (for new locations)"),
        h("p", { class: "small muted" }, "If the Pi has no network for about 2 minutes, it makes its own Wi-Fi. Join it on your phone and open http://10.42.0.1 to reach this page. Playback is never interrupted."),
        h("label", { class: "row" }, hsOn, "Turn on the hotspot automatically when there's no network"),
        field("Hotspot name", ssid), field("Hotspot password (8+ characters)", pw),
        h("div", { class: "row end" },
          btn("Start hotspot now", () => act(() => api("/api/system/hotspot", { body: { now: "start" } }), "Hotspot starting")),
          btn("Stop hotspot", () => act(() => api("/api/system/hotspot", { body: { now: "stop" } }), "Hotspot stopped")),
          btn("Save", () => act(() => api("/api/system/hotspot", { body: { enabled: hsOn.checked, ssid: ssid.value, password: pw.value } }), "Saved"), "primary"))),
      h("div", { class: "card" }, h("h2", {}, "Remote access (from anywhere)"),
        h("p", {}, remote.mode === "off" ? h("span", { class: "pill off" }, "Off") : h("span", { class: "pill on" }, "On"),
          remote.url ? h("span", {}, " ", h("a", { href: remote.url, target: "_blank" }, remote.url)) : null),
        !remote.installed ? h("p", { class: "warn small" }, "cloudflared isn't installed yet; run Update while online.") : null,
        h("p", { class: "small muted" }, "Uses a free Cloudflare Tunnel: no router changes, nothing opened to the internet except this page, and everyone must log in. See the README for the 10-minute setup, including Cloudflare Access so only invited email addresses get through."),
        h("h3", {}, "Permanent link (recommended)"), field("Tunnel token", tok), field("Your web address for it", rurl),
        h("div", { class: "row end" }, btn("Turn on", async () => { await act(() => api("/api/remote", { body: { mode: "token", token: tok.value, url: rurl.value } }), "Remote access on"); reload(); }, "primary")),
        h("h3", {}, "Quick test link"),
        h("p", { class: "small muted" }, "A random trycloudflare.com address with no Cloudflare account. It changes every restart and can't use Cloudflare Access, so use it only to try things out."),
        h("div", { class: "row" }, btn("Start quick link", async () => { await act(() => api("/api/remote", { body: { mode: "quick" } }), "Starting… refresh in 10 seconds"); setTimeout(reload, 10000); }),
          btn("Turn remote access off", async () => { await act(() => api("/api/remote", { body: { mode: "off" } }), "Off"); reload(); }, "danger"))));
    async function scan() {
      wifiList.innerHTML = ""; wifiList.append(h("li", { class: "muted" }, "Scanning…"));
      const r = await api("/api/wifi").catch((e) => { toast(e.message, true); return null; });
      wifiList.innerHTML = ""; if (!r) return;
      r.networks.forEach((n) => wifiList.append(h("li", {}, h("div", { class: "t" }, h("b", {}, n.ssid),
        h("div", { class: "small muted" }, `${n.signal}% ${n.secure ? "🔒" : "open"}${n.connected ? " · connected" : ""}${r.saved.includes(n.ssid) ? " · saved" : ""}`)),
        n.connected ? null : btn("Join", () => join(n), "sm primary"),
        r.saved.includes(n.ssid) ? btn("Forget", async () => { await act(() => api("/api/wifi/forget", { body: { name: n.ssid } }), "Forgotten"); scan(); }, "sm") : null)));
      if (!r.networks.length) wifiList.append(h("li", { class: "muted" }, "No networks found. (While the hotspot is on, scanning can be limited; try again.)"));
    }
    function join(n) {
      const p = h("input", { type: "password", placeholder: n.secure ? "Wi-Fi password" : "(open network)" });
      modal((close) => [h("h2", {}, `Join “${n.ssid}”`), n.secure ? field("Password", p) : null,
        h("p", { class: "small warn" }, "If your phone is on the SpaCast hotspot, it will disconnect. Join the same Wi-Fi on your phone, then open http://" + (state.me.hostname || "spacast") + ".local. If the password is wrong, the hotspot comes back within a couple of minutes."),
        h("div", { class: "row end" }, btn("Cancel", close), btn("Join", async () => {
          await act(() => api("/api/wifi/join", { body: { ssid: n.ssid, password: p.value } }), "Joining…"); close(); }, "primary"))]);
    }
  }

  if (sub === "users") {
    const users = await api("/api/users").catch(() => []);
    const un = h("input", { type: "text", autocapitalize: "none" }), up = h("input", { type: "password", autocomplete: "new-password" });
    const role = h("select", {}, h("option", { value: "member" }, "Member: music & screen"), h("option", { value: "admin" }, "Admin: everything"));
    const cur = h("input", { type: "password", autocomplete: "current-password" }), np = h("input", { type: "password", autocomplete: "new-password" });
    v.append(h("div", { class: "card" }, h("h2", {}, "People"),
      h("ul", { class: "list" }, users.map((u) => h("li", {}, h("div", { class: "t" }, h("b", {}, u.username), h("div", { class: "small muted" }, u.role)),
        btn("Reset password", async () => { const p = prompt(`New password for ${u.username} (8+ characters)`); if (p)
          await act(() => api(`/api/users/${u.username}`, { method: "PUT", body: { password: p } }), "Password changed"); }, "sm"),
        btn(u.role === "admin" ? "Make member" : "Make admin", async () => { await act(() => api(`/api/users/${u.username}`, { method: "PUT", body: { role: u.role === "admin" ? "member" : "admin" } })); reload(); }, "sm"),
        btn("Remove", async () => { if (await confirmBox(`Remove ${u.username}?`, "Remove")) { await act(() => api(`/api/users/${u.username}`, { method: "DELETE" })); reload(); } }, "sm danger"))))),
      h("div", { class: "card" }, h("h2", {}, "Invite someone"), field("User name", un), field("Password (8+ characters; they can change it)", up), field("Role", role),
        h("div", { class: "row end" }, btn("Add", async () => { await act(() => api("/api/users", { body: { username: un.value, password: up.value, role: role.value } }), "Added"); reload(); }, "primary"))),
      h("div", { class: "card" }, h("h2", {}, "My password"), field("Current password", cur), field("New password", np),
        h("div", { class: "row end" }, btn("Change", () => act(() => api("/api/me/password", { body: { current: cur.value, password: np.value } }), "Changed"), "primary"))));
  }

  if (sub === "drive") {
    const d = await api("/api/drive").catch(() => null); if (!d) return;
    const s = d.settings;
    const sigs = await api("/api/signage").catch(() => ({ playlists: [] }));
    const en = h("input", { type: "checkbox", checked: s.enabled }), folder = h("input", { type: "text", value: s.folder_id, placeholder: "Drive folder link or ID" });
    const tok = h("textarea", { rows: 3, placeholder: d.connected ? "Connected ✓ (paste a new token only to replace it)" : "Paste the token from rclone authorize" });
    const every = h("input", { type: "number", min: 5, value: s.interval_minutes });
    const enNew = h("input", { type: "checkbox", checked: s.enable_new }), rmDel = h("input", { type: "checkbox", checked: s.remove_deleted });
    const pl = h("select", {}, h("option", { value: "" }, "Just the library"), sigs.playlists.map((p) => h("option", { value: p.id }, p.name)));
    pl.value = s.playlist_id || "";
    v.append(h("div", { class: "card" }, h("h2", {}, "Google Drive drop folder"),
      h("p", { class: "small muted" }, "Put videos or images in a Google Drive folder and the Pi copies them in automatically when it's online. The Pi's own library stays the main copy; nothing on your Drive is changed."),
      h("p", {}, d.connected ? h("span", { class: "pill on" }, "Connected") : h("span", { class: "pill off" }, "Not connected"),
        ` Last check: ${d.last_run ? d.last_run.replace("T", " ") : "never"} — ${d.last_result}`),
      !d.rclone_installed ? h("p", { class: "warn small" }, "rclone isn't installed yet; run Update while online.") : null,
      h("label", { class: "row" }, en, "Check the folder automatically"), field("Folder", folder),
      field("Google sign-in token", tok),
      h("details", { class: "small muted" }, h("summary", {}, "How to get the token (once, 2 minutes)"),
        h("ol", {}, h("li", {}, "On a Mac or PC, install rclone from rclone.org/downloads."),
          h("li", {}, "In a terminal run: rclone authorize \"drive\" \"eyJzY29wZSI6ImRyaXZlLnJlYWRvbmx5In0\""),
          h("li", {}, "Sign in with Google in the browser that opens and allow access (read-only)."),
          h("li", {}, "Copy everything between the ---> and <--- lines and paste it above."))),
      h("div", { class: "row" }, h("span", {}, "Check every"), every, h("span", {}, "minutes")),
      h("label", { class: "row" }, enNew, "New files start enabled (show on screen right away)"),
      field("Also add new files to", pl),
      h("label", { class: "row" }, rmDel, "Delete from the Pi when deleted from Drive"),
      h("div", { class: "row end" },
        d.connected ? btn("Disconnect", async () => { await act(() => api("/api/drive", { method: "DELETE" }), "Disconnected"); reload(); }, "danger") : null,
        btn("Check now", () => act(() => api("/api/drive/sync", { body: {} }), "Checking…")),
        btn("Save", async () => { await act(() => api("/api/drive", { method: "PUT", body: { enabled: en.checked, folder: folder.value, token: tok.value,
          interval_minutes: +every.value, enable_new: enNew.checked, remove_deleted: rmDel.checked, playlist_id: pl.value } }), "Saved"); reload(); }, "primary"))));
  }

  if (sub === "app") v.append(installCard());

  if (sub === "logs") {
    const pre = h("pre", { class: "log" }, "Pick a service");
    const sel = h("select", {}, ["spa-web", "spa-player", "mpd", "spa-spotify", "raspotify", "spa-update", "spa-hotspot"].map((s) => h("option", { value: s }, s)));
    const load = async () => { pre.textContent = "Loading…"; const r = await api("/api/system/logs?service=" + sel.value).catch((e) => ({ log: e.message })); pre.textContent = r.log; pre.scrollTop = 1e9; };
    sel.onchange = load;
    v.append(h("div", { class: "card" }, h("h2", {}, "Full diagnostics report"),
      h("p", { class: "small muted" }, "One text file with the Pi's health, every SpaCast log, warnings, sound, screen and network info. Passwords and keys are masked. Send it to whoever is helping you."),
      h("a", { class: "btn primary", href: "/api/system/diagnostics", download: "" }, "⬇ Download report")));
    v.append(h("div", { class: "card" }, h("div", { class: "row" }, sel, btn("Refresh", load, "sm")), pre)); load();
  }
};

function installCard() {
  const ua = navigator.userAgent;
  const ios = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const android = /Android/.test(ua), mac = /Macintosh/.test(ua) && !ios, win = /Windows/.test(ua);
  const secure = location.protocol === "https:" || location.hostname === "localhost";
  const installBtn = state.installPrompt ? btn("Install SpaCast", async () => { state.installPrompt.prompt(); state.installPrompt = null; }, "primary") : null;
  const sect = (title, on, ...body) => h("div", { class: "card", style: on ? "border-color:var(--accent2)" : "" }, h("h2", {}, title + (on ? " (this device)" : "")), ...body);
  return h("div", {},
    h("div", { class: "card" }, h("h2", {}, "Put SpaCast on your home screen or desktop"),
      h("p", { class: "small muted" }, "It opens full screen like an app. Install it from the address you'll normally use: the local address at the spa, or your remote link for anywhere."),
      installBtn,
      !secure ? h("p", { class: "small muted" }, "Tip: phones and Chrome give the best app install over https, which your remote link provides. Over the local address, the shortcut options below always work.") : null),
    sect("iPhone / iPad", ios,
      h("ol", {}, h("li", {}, "Open this page in Safari."), h("li", {}, "Tap the Share button, then “Add to Home Screen”."), h("li", {}, "Tap Add."))),
    sect("Android", android,
      h("ol", {}, h("li", {}, "Open this page in Chrome."), h("li", {}, "Tap ⋮ then “Install app” or “Add to Home screen”."))),
    sect("Windows", win,
      h("p", {}, "In Chrome or Edge, click the install icon at the right of the address bar (or ⋮ → “Install SpaCast”)."),
      h("p", {}, "Or download a desktop shortcut: ", h("a", { class: "btn sm", href: "/shortcut/windows" }, "SpaCast.url"))),
    sect("Mac", mac,
      h("p", {}, "In Safari: File → “Add to Dock”. In Chrome: ⋮ → “Cast, save and share” → “Install page as app”."),
      h("p", {}, "Or download a shortcut for the Dock or desktop: ", h("a", { class: "btn sm", href: "/shortcut/mac" }, "SpaCast.webloc"))));
}

// ---------- boot ----------
window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); state.installPrompt = e; });
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});

function jukeboxCard() {
  const j = (state.me && state.me.jukebox) || {};
  const on = h("input", { type: "checkbox", checked: !!j.enabled });
  const url = h("input", { value: j.url || "", placeholder: "http://192.168.68.127:8097" });
  return h("div", { class: "card" }, h("h2", {}, "Jukebox"),
    h("label", { class: "row" }, on, "Show the Jukebox tab"),
    field("Jukebox address", url),
    h("p", { class: "small muted" }, "The jukebox is a separate app for your Jellyfin music with a Fire TV screen. Off by default."),
    h("div", { class: "row end" }, btn("Save", () => act(async () => {
      state.me.jukebox = await api("/api/system/jukebox", { method: "PUT", body: { enabled: on.checked, url: url.value } });
      renderNav();
    }, "Saved"), "primary")));
}

(async function boot() {
  try { state.me = await api("/api/me"); } catch (_) { return; }
  if (!state.me.user) return showLogin();
  if (state.me.user.setup) { state.me.needs_setup = true; return showLogin(); }
  const want = location.hash.slice(1);
  go(TABS.some((t) => t.id === want && (!t.admin || isAdmin())) ? want : "music");
  pollStatus();
  state.timer = setInterval(() => { if (!document.hidden) pollStatus(); }, 2000);
})();
