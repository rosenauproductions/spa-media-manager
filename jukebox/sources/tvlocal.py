"""Music stored on the TV itself, or on a USB stick plugged into it. The TV app reads its own
library and sends the list (and album pictures) here; the brain does the line, votes and cards
as usual, and the TV plays each song from its own storage. Only the TV that has the music can
play it."""
from __future__ import annotations

import time

from .. import config
from .base import Source

LIB = "tv-library.json"


class TVLocal(Source):
    kind = "tv"
    cache_seconds = 30

    def __init__(self):
        super().__init__()
        self._songs: dict[str, dict] = {}
        self._by_album: dict[str, list[str]] = {}

    @property
    def art_dir(self):
        return config.DATA_DIR / "tv-art"

    def save_library(self, songs: list[dict], screen: str) -> dict:
        clean = []
        for s in songs[:50000]:
            sid, aid = str(s.get("id", "")), str(s.get("album_id", ""))
            if not sid.startswith("tv") or not aid.startswith("tva"):
                continue
            clean.append({"id": sid[:40], "title": str(s.get("title", ""))[:200], "artist": str(s.get("artist", ""))[:200],
                          "album": str(s.get("album", ""))[:200] or "Unknown album", "album_id": aid[:40],
                          "duration": int(s.get("duration") or 0), "track": int(s.get("track") or 0),
                          "disc": int(s.get("disc") or 1)})
        config.write_json(config.STATE_DIR / LIB, {"at": time.time(), "screen": screen, "songs": clean})
        albums = self.albums(refresh=True)
        return {"songs": len(clean), "albums": len(albums),
                "need_art": [a["id"] for a in albums if not (self.art_dir / f"{a['id']}.jpg").exists()]}

    def save_art(self, album_id: str, data: bytes) -> None:
        if not album_id.startswith("tva") or not album_id[3:].isdigit() or len(data) > 5_000_000:
            raise ValueError("bad picture")
        self.art_dir.mkdir(parents=True, exist_ok=True)
        (self.art_dir / f"{album_id}.jpg").write_bytes(data)

    def _load_albums(self) -> list[dict]:
        lib = config.read_json(config.STATE_DIR / LIB, {"songs": []})
        songs, by_album, albums = {}, {}, {}
        for s in lib["songs"]:
            songs[s["id"]] = s
            by_album.setdefault(s["album_id"], []).append(s["id"])
            a = albums.setdefault(s["album_id"], {"id": s["album_id"], "title": s["album"], "artist": s["artist"],
                                                  "year": None, "songs": 0})
            a["songs"] += 1
            if a["artist"] != s["artist"] and s["artist"]:
                a["artist"] = a["artist"] if a["songs"] > 1 and a["artist"] in ("", "Various Artists") else a["artist"] or s["artist"]
        for a in albums.values():
            a["has_art"] = (self.art_dir / f"{a['id']}.jpg").exists()
        self._songs, self._by_album = songs, by_album
        self.screen = lib.get("screen", "")
        return sorted(albums.values(), key=lambda a: (a["artist"].lower(), a["title"].lower()))

    def album_songs(self, album_id: str) -> list[dict]:
        self.albums()
        return sorted((self._songs[i] for i in self._by_album.get(album_id, [])), key=lambda s: (s["disc"], s["track"] or 999, s["title"]))

    def song(self, song_id: str) -> dict | None:
        self.albums()
        return self._songs.get(song_id)

    def search(self, q: str, limit: int = 30) -> dict:
        q = q.lower()
        albums = self.albums()
        songs = [s for s in self._songs.values() if q in s["title"].lower() or q in s["artist"].lower() or q in s["album"].lower()]
        return {"songs": songs[:limit], "albums": [a for a in albums if q in a["title"].lower() or q in a["artist"].lower()][:12]}

    def stream_url(self, song_id: str) -> str:
        return f"local:{song_id}"   # the TV maps this to its own storage

    def art(self, item_id: str, size: int = 500):
        p = self.art_dir / f"{item_id}.jpg"
        if not p.exists():
            s = self.song(item_id)
            p = self.art_dir / f"{s['album_id']}.jpg" if s else p
        return (p.read_bytes(), "image/jpeg") if p.exists() else None

    def status(self) -> dict:
        lib = config.read_json(config.STATE_DIR / LIB, {"songs": [], "at": 0})
        n = len(self.albums(refresh=True))
        if not lib["songs"]:
            return {"ok": True, "kind": self.kind, "server": "the TV (no list yet: open the jukebox app on the TV)", "albums": 0}
        return {"ok": True, "kind": self.kind, "server": "the TV's own music", "albums": n,
                "updated": time.strftime("%Y-%m-%d %H:%M", time.localtime(lib["at"]))}
