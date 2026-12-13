"""Kodi's music library as the source, through Kodi's web remote (JSON-RPC).

In Kodi: Settings → Services → Control → "Allow remote control via HTTP" (port 8080, set a user
name and password). The TV streams songs straight from Kodi; covers come from Kodi too.
"""
from __future__ import annotations

import base64
import json
import urllib.parse
import urllib.request

from .base import Source, SourceError

SONG_PROPS = ["title", "artist", "album", "albumid", "duration", "track", "disc", "file", "genre"]


class Kodi(Source):
    kind = "kodi"

    def __init__(self, url: str, user: str = "", password: str = ""):
        super().__init__()
        url = (url or "").strip().rstrip("/")
        if url and "://" not in url:
            url = "http://" + url
        if url and url.count(":") < 2:
            url += ":8080"
        self.url = url
        self.auth = ("Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()) if user else ""
        self._songs: dict[str, dict] = {}

    def _call(self, method: str, **params):
        if not self.url:
            raise SourceError("Kodi's address is not set")
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        req = urllib.request.Request(self.url + "/jsonrpc", data=body, headers={"Content-Type": "application/json"})
        if self.auth:
            req.add_header("Authorization", self.auth)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                out = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise SourceError("Kodi refused the user name or password" if e.code == 401 else f"Kodi: HTTP {e.code}")
        except Exception as e:
            raise SourceError(f"Can't reach Kodi at {self.url} ({e})")
        if "error" in out:
            raise SourceError("Kodi: " + str(out["error"].get("message")))
        return out.get("result") or {}

    def _song(self, s: dict) -> dict:
        out = {"id": str(s["songid"]), "title": s.get("title") or s.get("label", ""),
               "artist": ", ".join(s.get("artist") or []), "album": s.get("album", ""),
               "album_id": str(s.get("albumid", "")), "duration": int(s.get("duration") or 0),
               "track": int(s.get("track") or 0), "disc": int(s.get("disc") or 1), "file": s.get("file", ""),
               "genre": s.get("genre") or []}
        self._songs[out["id"]] = out
        return out

    def _load_albums(self) -> list[dict]:
        res = self._call("AudioLibrary.GetAlbums", properties=["title", "artist", "year", "thumbnail"],
                         sort={"method": "artist", "ignorearticle": True})
        out = []
        for a in res.get("albums", []):
            out.append({"id": str(a["albumid"]), "title": a.get("title") or a.get("label", ""),
                        "artist": ", ".join(a.get("artist") or []), "year": a.get("year") or None,
                        "songs": 0, "has_art": bool(a.get("thumbnail")), "thumb": a.get("thumbnail", "")})
        return out

    def album_songs(self, album_id: str) -> list[dict]:
        res = self._call("AudioLibrary.GetSongs", properties=SONG_PROPS, filter={"albumid": int(album_id)},
                         sort={"method": "track"})
        return [self._song(s) for s in res.get("songs", [])]

    def song(self, song_id: str) -> dict | None:
        if song_id in self._songs:
            return self._songs[song_id]
        try:
            return self._song(self._call("AudioLibrary.GetSongDetails", songid=int(song_id), properties=SONG_PROPS)["songdetails"])
        except (SourceError, KeyError, ValueError):
            return None

    def search(self, q: str, limit: int = 30) -> dict:
        res = self._call("AudioLibrary.GetSongs", properties=SONG_PROPS, limits={"start": 0, "end": limit},
                         filter={"or": [{"field": "title", "operator": "contains", "value": q},
                                        {"field": "artist", "operator": "contains", "value": q},
                                        {"field": "album", "operator": "contains", "value": q}]})
        ql = q.lower()
        albums = [a for a in self.albums() if ql in a["title"].lower() or ql in a["artist"].lower()][:12]
        return {"songs": [self._song(s) for s in res.get("songs", [])], "albums": albums}

    def random_songs(self, n: int = 20) -> list[dict]:
        res = self._call("AudioLibrary.GetSongs", properties=SONG_PROPS, limits={"start": 0, "end": n},
                         sort={"method": "random"})
        return [self._song(s) for s in res.get("songs", [])]

    def categories(self) -> list[dict]:
        res = self._call("AudioLibrary.GetGenres")
        return [{"id": f"genre:{g['genreid']}", "name": g["label"], "kind": "genre"} for g in res.get("genres", [])]

    def category_songs(self, cid: str) -> list[dict]:
        if cid.startswith("genre:"):
            res = self._call("AudioLibrary.GetSongs", properties=SONG_PROPS, filter={"genreid": int(cid[6:])},
                             sort={"method": "album"})
            return [self._song(s) for s in res.get("songs", [])]
        return super().category_songs(cid)

    def _vfs(self, path: str) -> str:
        url = self.url
        if self.auth:  # the TV can't send our header, so the login goes in the address
            user, pw = base64.b64decode(self.auth[6:]).decode().split(":", 1)
            scheme, rest = url.split("://", 1)
            url = f"{scheme}://{urllib.parse.quote(user, safe='')}:{urllib.parse.quote(pw, safe='')}@{rest}"
        return url + "/" + path

    def stream_url(self, song_id: str) -> str:
        s = self.song(song_id)
        if not s:
            raise SourceError("Song not found in Kodi")
        r = self._call("Files.PrepareDownload", path=s["file"])
        return self._vfs(r["details"]["path"])

    def song_proxy(self, song_id: str) -> str | None:
        """Kodi with a password: the brain passes the song on (browsers drop user:pass@ in addresses)."""
        return self.stream_url(song_id) if self.auth else None

    def art(self, item_id: str, size: int = 500):
        a = next((x for x in self.albums() if x["id"] == item_id), None)
        if a is None:
            s = self.song(item_id)
            a = next((x for x in self.albums() if s and x["id"] == s["album_id"]), None)
        if not a or not a.get("thumb"):
            return None
        req = urllib.request.Request(self.url + "/image/" + urllib.parse.quote(a["thumb"], safe=""))
        if self.auth:
            req.add_header("Authorization", self.auth)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read(15_000_000), r.headers.get("Content-Type", "image/jpeg")
        except Exception:
            return None

    def status(self) -> dict:
        v = self._call("Application.GetProperties", properties=["name", "version"])
        ver = v.get("version") or {}
        return {"ok": True, "kind": self.kind, "server": f"{v.get('name', 'Kodi')} {ver.get('major', '')}".strip(),
                "albums": len(self.albums(refresh=True))}
