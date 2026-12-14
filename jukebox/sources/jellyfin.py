"""Jellyfin as the music source. Needs the server address and an API key
(Jellyfin Dashboard → API Keys → +). The TV streams songs straight from Jellyfin."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from .base import Source, SourceError

TICKS = 10_000_000  # Jellyfin counts time in 100 ns ticks
CONTAINERS = "mp3,aac,m4a|aac,m4b|aac,flac,webma,webm|webma,wav,ogg"


def song_from(item: dict) -> dict:
    return {
        "id": item["Id"],
        "title": item.get("Name") or "",
        "artist": ", ".join(item.get("Artists") or []) or item.get("AlbumArtist") or "",
        "album": item.get("Album") or "",
        "album_id": item.get("AlbumId") or "",
        "duration": round((item.get("RunTimeTicks") or 0) / TICKS),
        "track": item.get("IndexNumber") or 0,
        "disc": item.get("ParentIndexNumber") or 1,
    }


def album_from(item: dict) -> dict:
    return {
        "id": item["Id"],
        "title": item.get("Name") or "",
        "artist": item.get("AlbumArtist") or ", ".join(item.get("Artists") or []),
        "year": item.get("ProductionYear") or None,
        "songs": item.get("ChildCount") or None,
        "has_art": bool((item.get("ImageTags") or {}).get("Primary")),
    }


class Forbidden(SourceError):
    pass


class Jellyfin(Source):
    kind = "jellyfin"

    def __init__(self, url: str, api_key: str, user: str = "", device_id: str = "jukebox-brain"):
        super().__init__()
        self.url = (url or "").rstrip("/")
        self.key = api_key or ""
        self.user_name = user or ""
        self.device_id = device_id
        self._uid: str | None = None

    # --- HTTP ---
    def _get(self, path: str, params: dict | None = None, raw: bool = False, timeout: float = 15):
        if not self.url or not self.key:
            raise SourceError("Jellyfin isn't set up yet: add its address and an API key in Admin")
        q = ("?" + urllib.parse.urlencode(params)) if params else ""
        req = urllib.request.Request(self.url + path + q, headers={
            "X-Emby-Token": self.key, "Accept": "application/json" if not raw else "*/*",
            "X-Emby-Authorization": f'MediaBrowser Client="Jukebox", Device="Brain", DeviceId="{self.device_id}", Version="1.0"',
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
                return (body, r.headers.get("Content-Type", "image/jpeg")) if raw else json.loads(body or b"null")
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise SourceError("Jellyfin refused the API key") from e
            if raw and e.code == 404:
                return None
            raise SourceError(f"Jellyfin answered {e.code} for {path}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SourceError(f"Can't reach Jellyfin at {self.url}: {getattr(e, 'reason', e)}") from e

    def _send(self, method: str, path: str, params: dict | None = None, body=None):
        """POST / DELETE for the playlist editor."""
        if not self.url or not self.key:
            raise SourceError("Jellyfin isn't set up yet: add its address and an API key in Admin")
        q = ("?" + urllib.parse.urlencode(params)) if params else ""
        data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
        req = urllib.request.Request(self.url + path + q, data=data, method=method, headers={
            "X-Emby-Token": self.key, "Accept": "application/json", "Content-Type": "application/json",
            "X-Emby-Authorization": f'MediaBrowser Client="Jukebox", Device="Brain", DeviceId="{self.device_id}", Version="1.0"',
        })
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                return json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise Forbidden("Jellyfin won't let the jukebox change this playlist") from e
            raise SourceError(f"Jellyfin answered {e.code} for {path}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SourceError(f"Can't reach Jellyfin at {self.url}: {getattr(e, 'reason', e)}") from e

    # --- playlist editor ---
    def playlists(self) -> list[dict]:
        items = self._items(IncludeItemTypes="Playlist", SortBy="SortName", Fields="ChildCount")
        return [{"id": p["Id"], "name": p.get("Name") or "", "count": p.get("ChildCount")} for p in items
                if (p.get("MediaType") or "Audio") == "Audio"]

    def playlist_items(self, pid: str) -> list[dict]:
        """Every entry in order. "entry" is the entry's own id (the same song can be in twice)."""
        items = (self._get(f"/Playlists/{pid}/Items", {"UserId": self.user_id()}, timeout=60) or {}).get("Items") or []
        return [{**song_from(i), "entry": i.get("PlaylistItemId") or ""} for i in items]

    def playlist_remove(self, pid: str, entries: list[str]) -> None:
        for k in range(0, len(entries), 50):   # a few at a time keeps the address short
            self._send("DELETE", f"/Playlists/{pid}/Items", {"entryIds": ",".join(entries[k:k + 50])})

    def playlist_add(self, pid: str, ids: list[str]) -> None:
        for k in range(0, len(ids), 50):
            self._send("POST", f"/Playlists/{pid}/Items", {"ids": ",".join(ids[k:k + 50]), "userId": self.user_id()})

    def playlist_move(self, pid: str, entry: str, index: int) -> None:
        self._send("POST", f"/Playlists/{pid}/Items/{entry}/Move/{int(index)}")

    def playlist_create(self, name: str, ids: list[str] | None = None) -> str:
        r = self._send("POST", "/Playlists", body={"Name": name, "Ids": ids or [], "UserId": self.user_id(), "MediaType": "Audio"}) or {}
        return r.get("Id") or ""

    def playlist_replace(self, pid: str, name: str, ids: list[str]) -> str:
        """Newer Jellyfin lets only the playlist's owner take songs out, and an API key isn't a user. So build
        the playlist again in the wanted order under the same name, then delete the old one."""
        new = self.playlist_create(name, ids[:200])
        if not new:
            raise SourceError("Jellyfin didn't make the new playlist")
        if len(ids) > 200:
            self.playlist_add(new, ids[200:])
        self._send("DELETE", f"/Items/{pid}")
        return new

    def playlist_rename(self, pid: str, name: str) -> None:
        self._send("POST", f"/Playlists/{pid}", body={"Name": name})

    def user_id(self) -> str:
        if self._uid:
            return self._uid
        users = self._get("/Users") or []
        if not users:
            raise SourceError("Jellyfin has no users")
        pick = next((u for u in users if self.user_name and u.get("Name", "").lower() == self.user_name.lower()), None)
        if self.user_name and not pick:
            raise SourceError(f"No Jellyfin user called {self.user_name}")
        pick = pick or next((u for u in users if (u.get("Policy") or {}).get("IsAdministrator")), users[0])
        self._uid = pick["Id"]
        return self._uid

    def _items(self, **params) -> list[dict]:
        params.setdefault("Recursive", "true")
        return (self._get(f"/Users/{self.user_id()}/Items", params) or {}).get("Items") or []

    # --- Source ---
    def _load_albums(self) -> list[dict]:
        items = self._items(IncludeItemTypes="MusicAlbum", SortBy="AlbumArtist,SortName",
                            Fields="ChildCount,ProductionYear")
        return [album_from(i) for i in items]

    def album_songs(self, album_id: str) -> list[dict]:
        items = self._items(ParentId=album_id, IncludeItemTypes="Audio", SortBy="ParentIndexNumber,IndexNumber,SortName")
        return [song_from(i) for i in items]

    def song(self, song_id: str) -> dict | None:
        try:
            return song_from(self._get(f"/Users/{self.user_id()}/Items/{song_id}"))
        except SourceError:
            return None

    def search(self, q: str, limit: int = 30) -> dict:
        songs = self._items(searchTerm=q, IncludeItemTypes="Audio", Limit=limit)
        albums = self._items(searchTerm=q, IncludeItemTypes="MusicAlbum", Limit=12, Fields="ChildCount,ProductionYear")
        return {"songs": [song_from(i) for i in songs], "albums": [album_from(i) for i in albums]}

    def random_songs(self, n: int = 20) -> list[dict]:
        return [song_from(i) for i in self._items(IncludeItemTypes="Audio", SortBy="Random", Limit=n)]

    def categories(self) -> list[dict]:
        out = []
        genres = self._get("/Genres", {"UserId": self.user_id(), "IncludeItemTypes": "Audio,MusicAlbum",
                                       "Recursive": "true", "SortBy": "SortName"}) or {}
        out += [{"id": "genre:" + g["Name"], "name": g["Name"], "kind": "genre"} for g in genres.get("Items") or []]
        out += [{"id": "playlist:" + p["Id"], "name": p["Name"], "kind": "playlist"}
                for p in self._items(IncludeItemTypes="Playlist", SortBy="SortName")]
        return out

    def category_songs(self, cid: str) -> list[dict]:
        order = "AlbumArtist,Album,ParentIndexNumber,IndexNumber,SortName"
        if cid == "all":
            items = self._items(IncludeItemTypes="Audio", SortBy=order, Limit=20000)
        elif cid.startswith("genre:"):
            items = self._items(IncludeItemTypes="Audio", Genres=cid[6:], SortBy=order, Limit=5000)
        elif cid.startswith("playlist:"):
            items = (self._get(f"/Playlists/{cid[9:]}/Items", {"UserId": self.user_id()}) or {}).get("Items") or []
        else:
            return []
        return [song_from(i) for i in items if i.get("Type", "Audio") == "Audio"]

    def category_page(self, cid: str, start: int, n: int):
        """Just the cards on one page, so a library of thousands of songs answers quickly."""
        q = {"IncludeItemTypes": "Audio", "Recursive": "true", "SortBy": "AlbumArtist,Album,ParentIndexNumber,IndexNumber,SortName",
             "StartIndex": start, "Limit": n, "EnableTotalRecordCount": "true", "EnableImages": "false"}
        if cid.startswith("genre:"):
            q["Genres"] = cid[6:]
        elif cid != "all":
            return None
        r = self._get(f"/Users/{self.user_id()}/Items", q) or {}
        return [song_from(i) for i in r.get("Items") or []], int(r.get("TotalRecordCount") or 0)

    def stream_url(self, song_id: str) -> str:
        """Jellyfin sends the file as it is when the TV can play it, else turns it into MP3."""
        q = urllib.parse.urlencode({
            "UserId": self.user_id(), "DeviceId": self.device_id, "api_key": self.key,
            "Container": CONTAINERS, "TranscodingContainer": "mp3", "TranscodingProtocol": "http",
            "AudioCodec": "mp3", "MaxStreamingBitrate": 320000,
        })
        return f"{self.url}/Audio/{song_id}/universal?{q}"

    def art(self, item_id: str, size: int = 500):
        return self._get(f"/Items/{item_id}/Images/Primary", {"maxHeight": size, "quality": 85}, raw=True)

    def status(self) -> dict:
        info = self._get("/System/Info/Public")
        return {"ok": True, "kind": self.kind, "server": info.get("ServerName"), "version": info.get("Version"),
                "albums": len(self.albums(refresh=True))}
