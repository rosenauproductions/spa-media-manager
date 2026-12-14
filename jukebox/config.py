"""Where the brain keeps its data, and its settings."""
from __future__ import annotations

import copy
import json
import os
import secrets
import threading
from pathlib import Path

DATA_DIR = Path(os.environ.get("JUKEBOX_DATA", str(Path.home() / ".jukebox")))
SETTINGS_FILE = DATA_DIR / "settings.json"
STATE_DIR = DATA_DIR / "state"
ART_CACHE = DATA_DIR / "art"

DEFAULTS: dict = {
    "name": "Jukebox",
    # Where the music comes from: "jellyfin", "folder" (also a USB drive or mounted share), "smb",
    # "gdrive", "kodi", "tv" (music on the TV itself or a USB stick in it) or "demo".
    "source": {
        "kind": os.environ.get("JUKEBOX_SOURCE", "jellyfin"),
        "jellyfin_url": os.environ.get("JELLYFIN_URL", ""),
        "jellyfin_api_key": os.environ.get("JELLYFIN_API_KEY", ""),
        "jellyfin_user": os.environ.get("JELLYFIN_USER", ""),  # name; empty = first admin
        "folder": os.environ.get("JUKEBOX_FOLDER", ""),
        # Kodi's web remote
        "kodi_url": os.environ.get("KODI_URL", ""), "kodi_user": "", "kodi_pass": "",
        # a Windows/NAS share (SMB): computer, user, password, share/folder
        "share_host": "", "share_user": "", "share_pass": "", "share_path": "",
        # a Google Drive folder (read-only), token from `rclone authorize "drive"`
        "drive_token": "", "drive_folder": "",
    },
    # The owner's PIN for the admin page (empty = set on first visit).
    "admin_pin": os.environ.get("JUKEBOX_ADMIN_PIN", ""),
    "guests": {
        "enabled": True,          # guests may pick songs
        "picks_per_hour": 3,      # per phone; 0 = no limit
        "join_code": "",          # if set, phones need it once (shown on the TV)
        "skip_votes": 3,          # "vote skip" from this many phones skips the song; 0 = off
        "order": "votes",         # "votes" (most votes first) or "fifo" (first come, first served)
    },
    # Card mode: the jukebox shows flip pages of selection cards from one category (e.g. a Christmas
    # playlist); phones pick by page + number. Off: albums and codes like B7 only.
    "cards": True,
    # How the 3D jukebox looks: interior lights and the camera (owner can change it from a phone)
    "look": {"lights": "bubbler", "tilt": 10, "side": 0, "zoom": 1.0, "lift": 0.0, "follow": False, "snow": False, "quality": "auto"},
    # When nobody picked anything: "shuffle" (whole collection) or "favorites".
    "filler": "shuffle",
    "cards_every": 0,          # minutes: a random song from the cards on show this often (0 = off)
    "radio": {"stations": [], "station": ""},   # internet radio (filler "radio")
    "no_repeat_minutes": 90,
    # albums with no picture of their own get a cover looked up online (artist + album names only)
    "art_online": True,      # a song that played recently isn't picked again by shuffle
}

_lock = threading.Lock()


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return copy.deepcopy(default)


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)


def load() -> dict:
    with _lock:
        return _merge(DEFAULTS, read_json(SETTINGS_FILE, {}))


def save(changes: dict) -> dict:
    with _lock:
        new = _merge(_merge(DEFAULTS, read_json(SETTINGS_FILE, {})), changes)
        write_json(SETTINGS_FILE, new)
        return new


def secret(name: str) -> str:
    """A random value made once and kept (e.g. the key that signs logins)."""
    f = STATE_DIR / "secrets.json"
    with _lock:
        s = read_json(f, {})
        if name not in s:
            s[name] = secrets.token_urlsafe(24)
            write_json(f, s)
        return s[name]
