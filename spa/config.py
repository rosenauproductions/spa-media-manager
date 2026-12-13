"""Paths and persistent settings."""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("SPA_DATA", "/var/lib/spa-media-manager"))
MUSIC_DIR = DATA_DIR / "music"
SIGNAGE_DIR = DATA_DIR / "signage"
STATE_DIR = DATA_DIR / "state"
SETTINGS_FILE = DATA_DIR / "settings.json"
STREAMS_FILE = DATA_DIR / "streams.json"
SIGNAGE_FILE = DATA_DIR / "signage.json"
THUMBS_DIR = DATA_DIR / "thumbs"
MPV_SOCKET = Path(os.environ.get("SPA_MPV_SOCKET", str(STATE_DIR / "mpv.sock")))
SIGNAGE_STATE = STATE_DIR / "signage.json"
MPD_HOST = os.environ.get("SPA_MPD_HOST", "localhost")
MPD_PORT = int(os.environ.get("SPA_MPD_PORT", "6600"))
ADMIN_CMD = os.environ.get("SPA_ADMIN_CMD", "/usr/local/sbin/spa-admin")

DEFAULTS: dict = {
    # Require login on the local network too (the remote link always requires it).
    "local_login": True,
    # Where music plays. "jack" = 3.5 mm output (or USB card), "sonos" = list of speaker ids.
    "outputs": {"jack": True, "sonos": []},
    "sonos_stream_port": 8000,
    "spotify_name": "SpaCast",
    "hotspot": {"enabled": True, "ssid": "SpaCast", "password": "spacast123"},
    "signage": {
        "image_seconds": 10,
        "hwdec": "v4l2m2m-copy",
        # HDMI mode for the screen: "auto" (the TV's preferred) or e.g. "1920x1080", "1280x720".
        "resolution": "auto",
        # How pictures/videos fill the screen: "fit" (whole picture, may letterbox),
        # "fill" (fill the screen, crops edges) or "stretch".
        "fit": "fit",
        # "gpu" (smooth scaling) or "drm" (direct, lightest on a Pi 3; best when the video
        # already matches the screen resolution).
        "renderer": "gpu",
        # Show an FPS / dropped-frames meter in the corner of the TV.
        "show_stats": False,
        # Video sound: off by default (music owns the speakers). Per video: asset["sound"].
        "video_sound": False,
        "video_volume": 80,
        "mpv_extra_args": [],
    },
    # Jukebox spin-off (Jellyfin + Fire TV app, branch "jukebox"). Off: the Jukebox tab stays hidden.
    "jukebox": {"enabled": False, "url": ""},
    # Logo shown on top of videos and pictures (a "bug" like TV channels use).
    "branding": {
        "overlay": False,
        "corner": "br",     # tl, tr, bl, br
        "size": 12,         # logo height, % of the screen height
        "opacity": 70,      # %
        "margin": 3,        # distance from the edges, % of the screen height
    },
}

_lock = threading.Lock()


def ensure_dirs() -> None:
    for d in (DATA_DIR, MUSIC_DIR, SIGNAGE_DIR, STATE_DIR, THUMBS_DIR, MUSIC_DIR / "Uploads", MUSIC_DIR / "YouTube"):
        d.mkdir(parents=True, exist_ok=True)


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in extra.items():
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


def load_settings() -> dict:
    with _lock:
        return _merge(DEFAULTS, read_json(SETTINGS_FILE, {}))


def save_settings(changes: dict) -> dict:
    with _lock:
        current = _merge(DEFAULTS, read_json(SETTINGS_FILE, {}))
        new = _merge(current, changes)
        write_json(SETTINGS_FILE, new)
        return new
