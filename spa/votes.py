"""Play history and song votes.

Anyone signed in can rate the songs that just played from their phone:
  favorite  -> added to the "Favorites" playlist
  less      -> skipped 2 times out of 3 when it comes up
  never     -> always skipped (until the vote is cleared)
Votes are keyed by the song's file, so they follow it in every playlist and the queue.
A song you start on purpose (tap to play) is never skipped.
"""
from __future__ import annotations

import contextlib
import random
import threading
import time

from . import config, music

HISTORY = config.STATE_DIR / "history.json"
VOTES = config.STATE_DIR / "votes.json"
RATINGS = ("favorite", "less", "never")
FAVORITES = "Favorites"
LESS_SKIP = 2 / 3
KEEP = 50
_lock = threading.Lock()


def _brief(song: dict) -> dict:
    return {k: song.get(k) for k in ("file", "title", "artist", "album", "duration")}


def history(n: int = 4) -> list[dict]:
    """Newest first."""
    return config.read_json(HISTORY, [])[:n]


def record(song: dict) -> None:
    with _lock:
        h = config.read_json(HISTORY, [])
        if h and h[0].get("file") == song.get("file"):
            return
        h.insert(0, {**_brief(song), "at": int(time.time())})
        config.write_json(HISTORY, h[:KEEP])


def all_votes() -> dict:
    return config.read_json(VOTES, {})


def rating(file: str) -> str | None:
    return (all_votes().get(file) or {}).get("rating")


def _favorites(add: bool, file: str) -> None:
    with contextlib.suppress(Exception), music.mpd() as c:
        names = {p["playlist"] for p in c.listplaylists()}
        files = c.listplaylist(FAVORITES) if FAVORITES in names else []
        files = [f if isinstance(f, str) else f.get("file") for f in files]
        if add and file not in files:
            c.playlistadd(FAVORITES, file)
        elif not add:
            for i in reversed([i for i, f in enumerate(files) if f == file]):
                c.playlistdelete(FAVORITES, i)


def vote(file: str, value: str | None, user: str = "", info: dict | None = None) -> dict:
    if not file or "://" in file:
        raise ValueError("Only songs in the library can be rated")
    if value is not None and value not in RATINGS:
        raise ValueError("Unknown vote")
    with _lock:
        v = config.read_json(VOTES, {})
        before = (v.get(file) or {}).get("rating")
        if value is None:
            v.pop(file, None)
        else:
            known = next((x for x in config.read_json(HISTORY, []) if x.get("file") == file), {})
            v[file] = {**_brief({**known, **(info or {}), "file": file}), "rating": value, "by": user, "at": int(time.time())}
        config.write_json(VOTES, v)
    if value == "favorite" and before != "favorite":
        _favorites(True, file)
    elif before == "favorite" and value != "favorite":
        _favorites(False, file)
    if value == "never":
        with contextlib.suppress(Exception):
            st = music.status()
            if st["song"] and st["song"]["file"] == file and st["state"] == "play":
                music.control("next")
    return {"file": file, "rating": value}


class Tracker:
    """Watches MPD: records what plays and skips songs voted down."""

    def __init__(self):
        self.last = None
        self.grace_until = 0.0
        self.rand = random.random

    def chosen(self, seconds: float = 8) -> None:
        """You started a song on purpose: play it, whatever its votes."""
        self.grace_until = time.time() + seconds

    def tick(self, st: dict) -> str | None:
        song = st.get("song")
        if not song or song.get("stream") or st.get("state") != "play":
            return None
        f = song["file"]
        if f == self.last:
            return None
        self.last = f
        r = rating(f)
        if time.time() > self.grace_until and (r == "never" or (r == "less" and self.rand() < LESS_SKIP)):
            with contextlib.suppress(Exception):
                music.control("next")
            return "skipped"
        record(song)
        return "recorded"

    def _loop(self):
        while True:
            try:
                self.tick(music.status())
            except Exception:
                pass
            time.sleep(2)

    def start(self):
        threading.Thread(target=self._loop, name="votes", daemon=True).start()


tracker = Tracker()
