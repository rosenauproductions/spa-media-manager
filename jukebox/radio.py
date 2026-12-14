"""Internet radio for the jukebox, played a little behind live.

The brain listens to the station itself and passes the sound on to the TV DELAY seconds late. The
station announces each new song in the stream (ICY "StreamTitle"); the brain hears that announcement
DELAY seconds before the TV plays the song, which is time enough to find the song's cover online,
so the robot arm can load a disc with the right picture just as the song starts.
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
import urllib.parse
import urllib.request

from . import config

log = logging.getLogger("jukebox.radio")

DELAY = 20.0          # seconds behind live
KEEP = DELAY + 25     # seconds of sound kept for TVs that join late
IDLE_STOP = 120       # stop listening this long after the last TV leaves
UA = "Jukebox/1.0"


def parse_title(raw: str) -> tuple[str, str]:
    """'Artist - Title' as most stations send it; anything else is all title."""
    raw = (raw or "").strip()
    if " - " in raw:
        a, t = raw.split(" - ", 1)
        return a.strip(), t.strip()
    return "", raw


def track_id(station_url: str, raw: str) -> str:
    return "radio-" + hashlib.sha1(f"{station_url}|{raw}".encode()).hexdigest()[:14]


def find_cover(artist: str, title: str) -> bytes | None:
    """The song's cover from Apple's music search (the one picture that best matches)."""
    if not title:
        return None
    try:
        from spa.artwork import _get_json
        q = urllib.parse.urlencode({"term": f"{artist} {title}".strip(), "entity": "song", "limit": 5, "media": "music"})
        res = _get_json("https://itunes.apple.com/search?" + q).get("results", [])
        norm = lambda s: re.sub(r"[^a-z0-9]+", "", (s or "").lower())
        best = next((r for r in res if norm(artist) and norm(artist) in norm(r.get("artistName"))), res[0] if res else None)
        if not best or not best.get("artworkUrl100"):
            return None
        url = best["artworkUrl100"].replace("100x100bb", "600x600bb")
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=10) as r:
            return r.read()
    except Exception as e:   # no cover: the disc keeps a plain label
        log.info("radio cover: %s", e)
        return None


class Station:
    """One station being listened to: the sound kept for a while, and the songs as they were announced."""

    def __init__(self, url: str, name: str = ""):
        self.url, self.name = url, name or url
        self.chunks: list[tuple[float, bytes]] = []
        self.tracks: list[dict] = []          # {id, title, artist, raw, live, has_art}
        self.content_type = "audio/mpeg"
        self.error = ""
        self.cond = threading.Condition()
        self.stop = False
        self.last_client = time.time()
        self.clients = 0
        self.thread = threading.Thread(target=self._run, name="jukebox-radio", daemon=True)
        self.thread.start()

    # --- listening ---
    def _run(self) -> None:
        fails = 0
        while not self.stop and time.time() - self.last_client < IDLE_STOP:
            try:
                self._listen()
                fails = 0
            except Exception as e:
                self.error = str(e)
                log.warning("radio %s: %s", self.url, e)
                fails += 1
            time.sleep(min(30, 2 * fails))
        self.stop = True

    def _listen(self) -> None:
        req = urllib.request.Request(self.url, headers={"Icy-MetaData": "1", "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            self.content_type = r.headers.get("Content-Type", "audio/mpeg").split(";")[0]
            if not self.name or self.name == self.url:
                self.name = r.headers.get("icy-name") or self.name
            every = int(r.headers.get("icy-metaint") or 0)
            self.error = ""
            while not self.stop and time.time() - self.last_client < IDLE_STOP:
                data = r.read(every or 8192)
                if not data:
                    raise ConnectionError("the station stopped sending")
                self._add(data)
                if every:
                    n = r.read(1)
                    if n and n[0]:
                        self._meta(r.read(n[0] * 16).rstrip(b"\0").decode("utf-8", "replace"))

    def _add(self, data: bytes) -> None:
        now = time.time()
        with self.cond:
            self.chunks.append((now, data))
            while self.chunks and now - self.chunks[0][0] > KEEP:
                self.chunks.pop(0)
            self.cond.notify_all()

    def _meta(self, text: str) -> None:
        m = re.search(r"StreamTitle='(.*?)';", text)
        if not m:
            return
        raw = m.group(1).strip()
        if not raw or (self.tracks and self.tracks[-1]["raw"] == raw):
            return
        artist, title = parse_title(raw)
        t = {"id": track_id(self.url, raw), "raw": raw, "artist": artist, "title": title or raw,
             "live": time.time(), "has_art": False}
        self.tracks.append(t)
        del self.tracks[:-20]
        threading.Thread(target=self._cover, args=(t,), daemon=True).start()

    def _cover(self, t: dict) -> None:
        f = covers_dir() / f"{t['id']}.jpg"
        if not f.exists():
            data = find_cover(t["artist"], t["title"])
            if data:
                f.write_bytes(data)
        t["has_art"] = f.exists()

    # --- passing it on, DELAY seconds late ---
    def stream(self):
        self.clients += 1
        try:
            with self.cond:
                start = time.time() - DELAY
                i = next((k for k, (t, _) in enumerate(self.chunks) if t >= start), len(self.chunks))
                sent_t = self.chunks[i - 1][0] if i else 0.0
            while not self.stop:
                with self.cond:
                    out = [c for t, c in self.chunks if t > sent_t]
                    if out:
                        sent_t = self.chunks[-1][0]
                    else:
                        self.cond.wait(10)
                    self.last_client = time.time()
                for c in out:
                    yield c
        finally:
            self.clients -= 1
            self.last_client = time.time()

    def playing(self, now: float | None = None) -> dict | None:
        """The song the TV is hearing right now (announced DELAY seconds ago), and when the next starts."""
        now = now or time.time()
        heard = [t for t in self.tracks if t["live"] + DELAY <= now]
        cur = heard[-1] if heard else None
        nxt = next((t for t in self.tracks if t["live"] + DELAY > now), None)
        return {"station": self.name, "error": self.error,
                "track": cur and self.song(cur), "next": nxt and {**self.song(nxt), "at": nxt["live"] + DELAY}}

    def song(self, t: dict) -> dict:
        return {"id": t["id"], "title": t["title"], "artist": t["artist"], "album": self.name, "album_id": t["id"],
                "duration": 0, "radio": True}


def covers_dir():
    d = config.DATA_DIR / "radio-covers"
    d.mkdir(parents=True, exist_ok=True)
    return d


_station: Station | None = None
_lock = threading.Lock()


def tune(url: str, name: str = "") -> Station:
    """The station being listened to, starting it (or switching to it) if needed."""
    global _station
    with _lock:
        if _station and _station.url == url and not _station.stop:
            _station.last_client = time.time()
            return _station
        if _station:
            _station.stop = True
        _station = Station(url, name)
        return _station


def current() -> Station | None:
    return _station if _station and not _station.stop else None
