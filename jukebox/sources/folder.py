"""A plain music folder as the source (e.g. SpaCast's library or a USB stick).
Albums are folders; the brain itself serves the files to the TV at /media/<id>."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .base import Source, SourceError

AUDIO = {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wav"}
COVERS = ("cover.jpg", "cover.png", "folder.jpg", "front.jpg", "cover-spacast.jpg")


def _id(rel: str) -> str:
    return hashlib.sha1(rel.encode()).hexdigest()[:16]


def _tags(path: Path) -> dict:
    try:
        import mutagen

        f = mutagen.File(path, easy=True)
        if f is None:
            return {}
        t = {k: (v[0] if isinstance(v, list) and v else v) for k, v in (f.tags or {}).items()}
        return {**t, "length": getattr(f.info, "length", 0)}
    except Exception:
        return {}


class Folder(Source):
    kind = "folder"

    def __init__(self, root: str):
        super().__init__()
        self.root = Path(root).expanduser() if root else None
        self._songs: dict[str, dict] = {}
        self._by_album: dict[str, list[str]] = {}

    def _scan(self) -> list[dict]:
        if not self.root or not self.root.is_dir():
            raise SourceError(f"Music folder not found: {self.root}")
        songs, by_album, albums = {}, {}, {}
        for p in sorted(self.root.rglob("*")):
            if p.suffix.lower() not in AUDIO or not p.is_file():
                continue
            rel = p.relative_to(self.root).as_posix()
            folder = p.parent.relative_to(self.root).as_posix()
            aid = _id("album:" + folder)
            t = _tags(p)
            # untagged files in Artist/Album/song layout: take the names from the folders
            guess_artist = p.parent.parent.name if p.parent.parent != self.root and p.parent != self.root else ""
            try:
                track = int(str(t.get("tracknumber", "0")).split("/")[0] or 0)
            except ValueError:
                track = 0
            s = {"id": _id(rel), "title": t.get("title") or p.stem, "artist": t.get("artist") or guess_artist,
                 "album": t.get("album") or p.parent.name, "album_id": aid, "duration": round(t.get("length") or 0),
                 "track": track, "disc": 1, "path": rel}
            songs[s["id"]] = s
            by_album.setdefault(aid, []).append(s["id"])
            if aid not in albums:
                albums[aid] = {"id": aid, "title": s["album"], "artist": t.get("albumartist") or s["artist"],
                               "year": None, "songs": 0, "has_art": any((p.parent / c).exists() for c in COVERS),
                               "dir": folder}
            albums[aid]["songs"] += 1
        self._songs, self._by_album = songs, by_album
        return sorted(albums.values(), key=lambda a: (a["artist"].lower(), a["title"].lower()))

    def _load_albums(self) -> list[dict]:
        return self._scan()

    def album_songs(self, album_id: str) -> list[dict]:
        self.albums()
        songs = [self._songs[i] for i in self._by_album.get(album_id, [])]
        return sorted(songs, key=lambda s: (s["track"] or 999, s["title"]))

    def song(self, song_id: str) -> dict | None:
        self.albums()
        return self._songs.get(song_id)

    def search(self, q: str, limit: int = 30) -> dict:
        q = q.lower()
        songs = [s for s in (self.albums() and self._songs.values())
                 if q in s["title"].lower() or q in s["artist"].lower() or q in s["album"].lower()]
        albums = [a for a in self.albums() if q in a["title"].lower() or q in a["artist"].lower()]
        return {"songs": songs[:limit], "albums": albums[:12]}

    def stream_url(self, song_id: str) -> str:
        return f"/media/{song_id}"

    def file(self, song_id: str) -> Path | None:
        s = self.song(song_id)
        return (self.root / s["path"]) if s else None

    def art(self, item_id: str, size: int = 500):
        a = next((x for x in self.albums() if x["id"] == item_id), None)
        if a is None:
            s = self.song(item_id)
            a = next((x for x in self.albums() if s and x["id"] == s["album_id"]), None)
        if a:
            for c in COVERS:
                p = self.root / a["dir"] / c
                if p.exists():
                    return p.read_bytes(), "image/png" if p.suffix == ".png" else "image/jpeg"
            # any other picture in the album folder, then the picture inside the first song
            d = self.root / a["dir"]
            pics = sorted(x for x in d.iterdir() if x.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
                          and not any(k in x.stem.lower() for k in ("fanart", "logo", "banner", "back")))
            if pics:
                return pics[0].read_bytes(), "image/png" if pics[0].suffix.lower() == ".png" else "image/jpeg"
            from ..art import embedded

            for sid in self._by_album.get(a["id"], [])[:1]:
                got = embedded(self.root / self._songs[sid]["path"])
                if got:
                    return got
        return None

    def status(self) -> dict:
        return {"ok": True, "kind": self.kind, "folder": str(self.root), "albums": len(self.albums(refresh=True))}
