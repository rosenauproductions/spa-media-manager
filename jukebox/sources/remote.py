"""Music on a network share or in the cloud, through rclone: a Windows/NAS share (SMB),
Google Drive, or any other rclone remote. Nothing is copied: the list of files is kept in the
brain's data folder, and songs stream through the brain when the TV plays them.

Names come from the folders and file names (Artist/Album/01 Title.mp3), like most music
folders are laid out; covers are the album's own picture (cover.jpg, folder.jpg …).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .. import config
from .base import Source, SourceError
from .folder import AUDIO

log = logging.getLogger("jukebox.remote")
IMG = (".jpg", ".jpeg", ".png", ".webp")
REMOTE = "jbsrc"


def _id(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:16]


def obscure(password: str) -> str:
    """rclone keeps passwords lightly scrambled in its config."""
    r = subprocess.run(["rclone", "obscure", password], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise SourceError("rclone could not store the password")
    return r.stdout.strip()


def drive_folder_id(link: str) -> str:
    m = re.search(r"/folders/([\w-]+)", link or "") or re.search(r"[?&]id=([\w-]+)", link or "")
    return m.group(1) if m else (link or "").strip()


def parse_name(rel: str) -> dict:
    """'Artist/Album/03 - Title.mp3' → artist, album, track, title. Works for most layouts."""
    parts = rel.split("/")
    stem = parts[-1].rsplit(".", 1)[0]
    album = parts[-2] if len(parts) > 1 else "Music"
    artist = parts[-3] if len(parts) > 2 else ""
    track = 0
    m = re.match(r"^\s*(?:(\d)[-.])?(\d{1,3})\s*[-._)]?\s+(.*)$", stem)
    if m and m.group(3):
        track, stem = int(m.group(2)), m.group(3)
    # "Artist - Title" inside an album folder of various artists
    song_artist = artist
    if " - " in stem:
        a, t = stem.split(" - ", 1)
        if not artist or artist.lower() in ("various artists", "various", "compilations"):
            song_artist, stem = a.strip(), t
        elif a.strip().lower() == artist.lower():
            stem = t
    m = re.match(r"^(.*?)\s*[-–]\s*(.*)$", album)
    if not artist and m:  # "Artist - Album" folder
        artist, album = m.group(1), m.group(2)
        song_artist = song_artist or artist
    return {"title": stem.strip() or parts[-1], "artist": song_artist.strip(), "album": album.strip(),
            "album_artist": artist.strip(), "track": track}


class Remote(Source):
    """Any rclone remote. `section` is the rclone config for it, `path` the music folder in it."""

    kind = "remote"
    cache_seconds = 6 * 3600

    def __init__(self, label: str, section: dict, path: str = ""):
        super().__init__()
        self.label = label
        self.section = section
        self.path = path.rstrip("/")
        self.key = _id(json.dumps(section, sort_keys=True) + self.path)
        self.conf = config.DATA_DIR / "rclone" / f"{self.key}.conf"
        self.index_file = config.STATE_DIR / f"index-{self.key}.json"
        self._songs: dict[str, dict] = {}
        self._by_album: dict[str, list[str]] = {}
        self._covers: dict[str, str] = {}
        self._serve: subprocess.Popen | None = None
        self._port = 0
        self._lock = threading.Lock()
        self._scanning = False

    # --- rclone ---
    def _write_conf(self) -> None:
        if not shutil.which("rclone"):
            raise SourceError("rclone is not installed on the brain's computer")
        self.conf.parent.mkdir(parents=True, exist_ok=True)
        body = f"[{REMOTE}]\n" + "".join(f"{k} = {v}\n" for k, v in self.section.items() if v != "")
        if not self.conf.exists() or self.conf.read_text() != body:
            self.conf.write_text(body)
            self.conf.chmod(0o600)

    def _rclone(self, *args: str, timeout: int = 600) -> subprocess.CompletedProcess:
        self._write_conf()
        return subprocess.run(["rclone", "--config", str(self.conf), *args], capture_output=True, text=True,
                              timeout=timeout)

    def _target(self, rel: str = "") -> str:
        return f"{REMOTE}:" + "/".join(p for p in (self.path, rel) if p)

    # --- the list of files ---
    def _list(self) -> list[dict]:
        r = self._rclone("lsjson", "-R", "--files-only", "--no-mimetype", self._target(), timeout=1800)
        if r.returncode != 0:
            err = (r.stderr or "").strip().splitlines()
            raise SourceError(f"Can't read {self.label}: " + (err[-1][-200:] if err else "unknown error"))
        return [{"p": f["Path"], "s": f.get("Size", 0)} for f in json.loads(r.stdout or "[]")]

    def _build(self, files: list[dict]) -> list[dict]:
        songs, by_album, albums, covers = {}, {}, {}, {}
        for f in sorted(files, key=lambda f: f["p"].lower()):
            rel = f["p"]
            folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
            ext = "." + rel.rsplit(".", 1)[-1].lower() if "." in rel else ""
            if ext in IMG:
                name = rel.rsplit("/", 1)[-1].lower()
                rank = next((i for i, k in enumerate(("cover", "folder", "front", "album")) if k in name), 9)
                if not any(k in name for k in ("fanart", "logo", "banner", "back")):
                    old = covers.get(folder)
                    if old is None or rank < old[0]:
                        covers[folder] = (rank, rel)
                continue
            if ext not in AUDIO:
                continue
            n = parse_name(rel)
            aid = _id("album:" + folder)
            s = {"id": _id(rel), "title": n["title"], "artist": n["artist"], "album": n["album"], "album_id": aid,
                 "duration": 0, "track": n["track"], "disc": 1, "path": rel}
            songs[s["id"]] = s
            by_album.setdefault(aid, []).append(s["id"])
            if aid not in albums:
                albums[aid] = {"id": aid, "title": n["album"], "artist": n["album_artist"] or n["artist"], "year": None,
                               "songs": 0, "dir": folder}
            albums[aid]["songs"] += 1
        self._songs, self._by_album = songs, by_album
        self._covers = {_id("album:" + k): v[1] for k, v in covers.items()}
        for a in albums.values():
            a["has_art"] = a["id"] in self._covers
        return sorted(albums.values(), key=lambda a: (a["artist"].lower(), a["title"].lower()))

    def _rescan(self) -> list[dict]:
        files = self._list()
        self.index_file.parent.mkdir(parents=True, exist_ok=True)
        self.index_file.write_text(json.dumps({"at": time.time(), "files": files}))
        return self._build(files)

    def _rescan_later(self) -> None:
        def run():
            try:
                self._albums = self._rescan()
                self._albums_at = time.time()
            except Exception as e:
                log.warning("rescan of %s failed: %s", self.label, e)
            finally:
                self._scanning = False
        if not self._scanning:
            self._scanning = True
            threading.Thread(target=run, daemon=True).start()

    def _load_albums(self) -> list[dict]:
        saved = config.read_json(self.index_file, None)
        if saved and saved.get("files"):
            albums = self._build(saved["files"])
            if time.time() - saved.get("at", 0) > self.cache_seconds:
                self._rescan_later()  # use the saved list now, refresh it in the background
            return albums
        return self._rescan()

    def rescan(self) -> int:
        self._albums = self._rescan()
        self._albums_at = time.time()
        return len(self._albums)

    # --- the Source API ---
    def album_songs(self, album_id: str) -> list[dict]:
        self.albums()
        songs = [self._songs[i] for i in self._by_album.get(album_id, [])]
        return sorted(songs, key=lambda s: (s["track"] or 999, s["title"].lower()))

    def song(self, song_id: str) -> dict | None:
        self.albums()
        return self._songs.get(song_id)

    def search(self, q: str, limit: int = 30) -> dict:
        q = q.lower()
        albums = self.albums()
        songs = [s for s in self._songs.values() if q in s["title"].lower() or q in s["artist"].lower() or q in s["album"].lower()]
        return {"songs": songs[:limit], "albums": [a for a in albums if q in a["title"].lower() or q in a["artist"].lower()][:12]}

    def stream_url(self, song_id: str) -> str:
        return f"/media/{song_id}"

    def categories(self) -> list[dict]:
        """Top folders (e.g. Christmas/, Jazz/) work like playlists for the selection cards."""
        self.albums()
        tops = sorted({s["path"].split("/")[0] for s in self._songs.values() if "/" in s["path"]}, key=str.lower)
        return [{"id": f"folder:{t}", "name": t, "kind": "folder"} for t in tops] if len(tops) > 1 else []

    def category_songs(self, cid: str) -> list[dict]:
        if cid.startswith("folder:"):
            top = cid[7:] + "/"
            out = []
            for a in self.albums():
                if (a["dir"] + "/").startswith(top):
                    out += self.album_songs(a["id"])
            return out
        return super().category_songs(cid)

    # --- streaming: one `rclone serve http` on localhost; the brain passes the bytes on ---
    def _server(self) -> int:
        with self._lock:
            if self._serve and self._serve.poll() is None:
                return self._port
            self._write_conf()
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                self._port = s.getsockname()[1]
            self._serve = subprocess.Popen(
                ["rclone", "--config", str(self.conf), "serve", "http", self._target(), "--read-only",
                 "--addr", f"127.0.0.1:{self._port}", "--dir-cache-time", "1h", "--vfs-read-chunk-size", "4M"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(50):
                try:
                    with socket.create_connection(("127.0.0.1", self._port), timeout=0.2):
                        return self._port
                except OSError:
                    time.sleep(0.1)
            raise SourceError(f"Can't start streaming from {self.label}")

    def proxy_url(self, rel: str) -> str:
        return f"http://127.0.0.1:{self._server()}/" + urllib.parse.quote(rel)

    def song_proxy(self, song_id: str) -> str | None:
        s = self.song(song_id)
        return self.proxy_url(s["path"]) if s else None

    def art(self, item_id: str, size: int = 500):
        self.albums()
        aid = item_id if item_id in self._covers else (self._songs.get(item_id) or {}).get("album_id")
        rel = self._covers.get(aid or "")
        if not rel:
            return None
        try:
            with urllib.request.urlopen(self.proxy_url(rel), timeout=30) as r:
                data = r.read(15_000_000)
        except Exception:
            return None
        return data, "image/png" if rel.lower().endswith(".png") else "image/jpeg"

    def close(self) -> None:
        if self._serve and self._serve.poll() is None:
            self._serve.terminate()

    def status(self) -> dict:
        n = self.rescan()
        return {"ok": True, "kind": self.kind, "server": self.label, "albums": n, "songs": len(self._songs)}


def smb(host: str, user: str, password: str, path: str) -> Remote:
    """A Windows or NAS share. path = share name and folder, e.g. Music or Media/Music."""
    host = re.sub(r"^(smb:)?[\\/]+", "", host.strip()).strip("\\/")
    if "\\" in host or "/" in host:  # someone pasted \\PC\Share\Folder into the address box
        host, rest = re.split(r"[\\/]", host, 1)
        path = rest + ("/" + path if path else "")
    if not host:
        raise SourceError("Type the computer's name or address")
    if not path.strip("\\/"):
        raise SourceError("Type the share name (and folder), e.g. Music")
    section = {"type": "smb", "host": host, "user": user or "guest"}
    if password:
        section["pass"] = obscure(password)
    r = Remote(f"\\\\{host}", section, path.replace("\\", "/").strip("/"))
    r.kind = "smb"
    return r


def gdrive(token: str, folder: str) -> Remote:
    """A Google Drive folder, read-only. token = the output of `rclone authorize "drive"`."""
    m = re.search(r"\{.*\}", token or "", re.S)
    if not m or "access_token" not in m.group(0):
        raise SourceError("Paste the token from rclone authorize (it starts with {)")
    section = {"type": "drive", "scope": "drive.readonly", "token": json.dumps(json.loads(m.group(0)))}
    fid = drive_folder_id(folder)
    if fid:
        section["root_folder_id"] = fid
    r = Remote("Google Drive", section, "")
    r.kind = "gdrive"
    return r
