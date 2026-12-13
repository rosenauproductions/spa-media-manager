from __future__ import annotations

import random
import time


class SourceError(Exception):
    pass


class Source:
    """Songs: {id, title, artist, album, album_id, duration, track}.
    Albums: {id, title, artist, year, songs}."""

    kind = "base"
    cache_seconds = 600

    def __init__(self):
        self._albums: list[dict] | None = None
        self._albums_at = 0.0

    # --- what each source implements ---
    def _load_albums(self) -> list[dict]:
        raise NotImplementedError

    def album_songs(self, album_id: str) -> list[dict]:
        raise NotImplementedError

    def song(self, song_id: str) -> dict | None:
        raise NotImplementedError

    def search(self, q: str, limit: int = 30) -> dict:
        raise NotImplementedError

    def stream_url(self, song_id: str) -> str:
        raise NotImplementedError

    def categories(self) -> list[dict]:
        """Extra ways to fill the selection cards: [{id: "genre:Jazz", name: "Jazz", kind: "genre"}]."""
        return []

    def category_songs(self, cid: str) -> list[dict]:
        """Songs for a category. "all" = every song, album by album."""
        if cid == "all":
            out = []
            for a in self.albums():
                out += self.album_songs(a["id"])
            return out
        return []

    def art(self, item_id: str, size: int = 500) -> tuple[bytes, str] | None:
        return None

    def status(self) -> dict:
        return {"ok": True, "kind": self.kind}

    # --- shared ---
    def albums(self, refresh: bool = False) -> list[dict]:
        if refresh or self._albums is None or time.time() - self._albums_at > self.cache_seconds:
            self._albums = self._load_albums()
            self._albums_at = time.time()
        return self._albums

    def random_songs(self, n: int = 20) -> list[dict]:
        albums = self.albums()
        picked = random.sample(albums, min(len(albums), max(5, n // 2)))
        per = -(-n // max(1, len(picked))) + 1
        out: list[dict] = []
        for a in picked:
            songs = self.album_songs(a["id"])
            out += random.sample(songs, min(len(songs), per))
        random.shuffle(out)
        return out[:n]
