"""Spotify through go-librespot's local API (http://127.0.0.1:3678), plus a watcher that
falls back to local music when Spotify fails.

go-librespot is a Spotify Connect speaker (phones see "SpaCast") that SpaCast can also
control: play a pasted playlist link, pause, skip, list the account's playlists.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, music

log = logging.getLogger("spa.spotify")
API = os.environ.get("SPA_SPOTIFY_API", "http://127.0.0.1:3678")
KINDS = ("playlist", "album", "track", "artist", "show", "episode")
FREEZE_SECONDS = 20  # "playing" but the position hasn't moved for this long = failed


class SpotifyError(Exception):
    pass


def _call(method: str, path: str, body: dict | None = None, timeout: float = 6):
    """Returns parsed JSON, None for 204 (no session), or raises SpotifyError."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status == 204:
                return None
            raw = r.read()
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")[:200]
        raise SpotifyError(f"Spotify said: {msg or e.reason}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise SpotifyError("Spotify isn't running on SpaCast") from e


def available() -> bool:
    try:
        _call("GET", "/", timeout=2)
        return True
    except SpotifyError:
        return False


def status() -> dict | None:
    """Player status, or None when not signed in. Raises SpotifyError if the daemon is down."""
    return _call("GET", "/status", timeout=3)


def auth_code() -> dict | None:
    try:
        return _call("GET", "/auth/code", timeout=3)
    except SpotifyError:
        return None


# ---------------- links ----------------
_LINK = re.compile(r"open\.spotify\.com/(?:intl-[a-z-]+/|embed/)?(" + "|".join(KINDS) + r")/([A-Za-z0-9]{10,40})")
_URI = re.compile(r"^spotify:(" + "|".join(KINDS) + r"):([A-Za-z0-9]{10,40})$")


def parse_link(text: str) -> str:
    """https://open.spotify.com/playlist/ID?si=… (or spotify:playlist:ID, or a spotify.link
    short link) -> spotify:playlist:ID."""
    text = (text or "").strip()
    m = _URI.match(text) or _LINK.search(text)
    if not m and re.match(r"^https://(spotify\.link|spoti\.fi)/\w+", text):
        try:  # short links redirect to open.spotify.com
            with urllib.request.urlopen(urllib.request.Request(text, method="HEAD"), timeout=6) as r:
                m = _LINK.search(r.geturl())
        except (urllib.error.URLError, OSError):
            m = None
    if not m:
        raise SpotifyError("That doesn't look like a Spotify link (open.spotify.com/…)")
    return f"spotify:{m.group(1)}:{m.group(2)}"


def link_title(uri: str) -> str:
    """The playlist/album name, from Spotify's public oEmbed (no sign-in needed)."""
    _, kind, ident = uri.split(":")
    url = "https://open.spotify.com/oembed?url=" + urllib.parse.quote(f"https://open.spotify.com/{kind}/{ident}")
    try:
        with urllib.request.urlopen(url, timeout=6) as r:
            return (json.loads(r.read()).get("title") or "").strip()[:80]
    except (urllib.error.URLError, OSError, ValueError):
        return ""


def saved_links() -> list[dict]:
    return config.load_settings().get("spotify_links") or []


def save_link(link: str, name: str = "") -> dict:
    uri = parse_link(link)
    links = [l for l in saved_links() if l["uri"] != uri]
    kind = uri.split(":")[1]
    entry = {"uri": uri, "name": (name or link_title(uri) or f"Spotify {kind}").strip()[:80], "kind": kind}
    links.append(entry)
    config.save_settings({"spotify_links": links})
    return entry


def delete_link(uri: str) -> None:
    config.save_settings({"spotify_links": [l for l in saved_links() if l["uri"] != uri]})


# ---------------- control ----------------
def play(uri: str, shuffle: bool = False) -> None:
    if status() is None:
        raise SpotifyError("SpaCast isn't signed in to Spotify yet")
    _call("POST", "/player/shuffle_context", {"shuffle_context": bool(shuffle)})
    _call("POST", "/player/play", {"uri": uri}, timeout=15)
    watcher.note_play()


def command(action: str) -> None:
    paths = {"pause": "/player/pause", "resume": "/player/resume", "next": "/player/next",
             "prev": "/player/prev", "toggle": "/player/playpause"}
    if action not in paths:
        raise SpotifyError("Unknown action")
    _call("POST", paths[action], {} if action in ("next", "prev") else None)
    if action in ("pause", "toggle"):
        watcher.note_user_pause()


def set_volume(percent: int) -> None:
    v = _call("GET", "/player/volume") or {"max": 100}
    _call("POST", "/player/volume", {"volume": round(max(0, min(100, percent)) * int(v.get("max") or 100) / 100)})


def my_playlists() -> list[dict]:
    r = _call("GET", "/library/playlists?limit=200", timeout=15)
    if r is None:
        raise SpotifyError("SpaCast isn't signed in to Spotify yet")
    return [{"uri": p["uri"], "name": p.get("name", ""), "owner": p.get("owner_username", ""),
             "count": p.get("length"), "image": p.get("image_url")} for p in r.get("items", [])]


def view() -> dict:
    """Everything the Music page shows about Spotify."""
    out = {"available": False, "signed_in": False, "links": saved_links(),
           "fallback": fallback_settings(), "watch": watcher.info()}
    try:
        st = status()
    except SpotifyError:
        return out
    out["available"] = True
    if st is None:
        out["auth"] = auth_code()
        return out
    t = st.get("track") or {}
    out.update(signed_in=True, user=st.get("username"), device=st.get("device_name"),
               playing=bool(t) and not st.get("stopped") and not st.get("paused"),
               paused=bool(st.get("paused")), stopped=bool(st.get("stopped")),
               context=st.get("context_name"), context_uri=st.get("context_uri"),
               volume=round(100 * (st.get("volume") or 0) / max(1, st.get("volume_steps") or 100)),
               track={"name": t.get("name"), "artists": ", ".join(t.get("artist_names") or []),
                      "album": t.get("album_name"), "cover": t.get("album_cover_url"),
                      "position": (t.get("position") or 0) / 1000, "duration": (t.get("duration") or 0) / 1000} if t else None)
    return out


# ---------------- fallback to local music ----------------
def fallback_settings() -> dict:
    return {"enabled": True, "source": "queue", **(config.load_settings().get("spotify_fallback") or {})}


def start_local_music(source: str) -> str:
    """Start SpaCast's own music. Returns a description of what started."""
    st = music.status()
    if source.startswith("playlist:"):
        name = source.split(":", 1)[1]
        music.playlist_play(name, shuffle=True)
        return f"playlist {name}"
    if source == "queue" and st.get("queue_length", 0) > 0:
        music.control("play")
        return "the music queue"
    files = [t["file"] for t in music.library() if not t["stream"]]
    if not files:
        raise music.MusicError("no songs in the library")
    with music.mpd() as c:
        c.clear()
        for f in files:
            c.add(f)
        c.shuffle()
        c.play(0)
    return "the whole library, shuffled"


class Watcher:
    """Every 3 s: Spotify and SpaCast music take turns, and if Spotify fails while it's
    meant to be playing, local music starts."""

    def __init__(self, interval: float = 3):
        self.interval = interval
        self.mode = "idle"  # idle | spotify (should be playing) | paused | local
        self.last_pos: float | None = None
        self.last_move = 0.0
        self.last_fallback: dict | None = None
        self.grace_until = 0.0
        self._lock = threading.Lock()

    def info(self) -> dict:
        return {"mode": self.mode, "last_fallback": self.last_fallback}

    def note_play(self) -> None:
        with self._lock:
            self.mode = "spotify"
            self.last_pos = None
            self.last_move = time.time()
            self.grace_until = time.time() + 25  # loading a playlist can take a while

    def note_user_pause(self) -> None:
        with self._lock:
            self.mode = "paused"

    def fail(self, reason: str) -> None:
        fb = fallback_settings()
        self.mode = "idle"
        if not fb.get("enabled", True):
            self.last_fallback = {"at": int(time.time()), "reason": reason, "started": None}
            return
        try:
            _call("POST", "/player/pause", timeout=3)
        except SpotifyError:
            pass
        try:
            what = start_local_music(fb.get("source") or "queue")
            self.mode = "local"
        except music.MusicError as e:
            what = None
            log.error("fallback failed: %s", e)
        self.last_fallback = {"at": int(time.time()), "reason": reason, "started": what}
        log.warning("Spotify failed (%s); started %s", reason, what)

    def tick(self) -> None:
        with self._lock:
            now = time.time()
            try:
                st = status()
                down = None
            except SpotifyError as e:
                st, down = None, str(e)
            t = (st or {}).get("track") or {}
            playing = bool(st and t and not st.get("stopped") and not st.get("paused"))
            try:
                mpd_state = music.status().get("state")
            except music.MusicError:
                mpd_state = None

            if playing:
                if self.mode != "spotify":  # Spotify started (from a phone or from SpaCast)
                    self.mode = "spotify"
                    self.last_pos, self.last_move = None, now
                    if mpd_state == "play":
                        music.control("pause")  # take turns, never play both
                    return
                if mpd_state == "play" and now > self.grace_until:
                    # Someone started SpaCast music while Spotify was playing: Spotify gives way.
                    _call("POST", "/player/pause", timeout=3)
                    self.mode = "local"
                    return
                pos = float(t.get("position") or 0)
                if self.last_pos is None or abs(pos - self.last_pos) > 1:
                    self.last_pos, self.last_move = pos, now
                elif now - self.last_move > FREEZE_SECONDS and now > self.grace_until:
                    self.fail("Spotify stopped receiving music (internet down?)")
                return

            if self.mode == "spotify":
                if now < self.grace_until:
                    return
                if down:
                    self.fail("the Spotify service stopped")
                elif st is None:
                    self.fail("Spotify signed out or lost its connection")
                elif st.get("stopped") or not t:
                    self.fail("Spotify stopped")
                elif st.get("paused"):
                    self.mode = "paused"  # paused from a phone: that's a choice, not a failure
            elif self.mode == "paused" and (down or st is None or st.get("stopped")):
                self.mode = "idle"
            elif self.mode == "local" and mpd_state != "play":
                self.mode = "idle"

    def run(self) -> None:
        while True:
            try:
                self.tick()
            except Exception as e:  # never let the watcher die
                log.error("spotify watcher: %s", e)
            time.sleep(self.interval)

    def start(self) -> None:
        threading.Thread(target=self.run, daemon=True, name="spotify-watch").start()


watcher = Watcher()
