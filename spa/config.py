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
        # TV overscan: % of the screen hidden by the TV at each edge. SpaCast keeps the picture,
        # the logo, the CD overlay and text inside what's left.
        "overscan": {"left": 0, "right": 0, "top": 0, "bottom": 0},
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


def overscan(settings: dict | None = None) -> dict:
    """{left, right, top, bottom} as fractions (0..0.15) of the screen the TV cuts off."""
    o = ((settings or load_settings())["signage"].get("overscan") or {})
    out = {}
    for k in ("left", "right", "top", "bottom"):
        try:
            out[k] = max(0.0, min(15.0, float(o.get(k, 0)))) / 100
        except (TypeError, ValueError):
            out[k] = 0.0
    return out


def safe_area(w: int, h: int, settings: dict | None = None) -> tuple[int, int, int, int]:
    """(x, y, width, height) of the part of a w×h screen the TV really shows."""
    o = overscan(settings)
    x, y = round(w * o["left"]), round(h * o["top"])
    return x, y, max(1, w - x - round(w * o["right"])), max(1, h - y - round(h * o["bottom"]))


def ass_pos(an: int, settings: dict | None = None, pad: int = 12) -> str:
    """ASS tags putting OSD text in a corner of the visible area (osd-overlay uses 1280x720)."""
    x, y, w, h = safe_area(1280, 720, settings)
    px = {1: x + pad, 4: x + pad, 7: x + pad, 3: x + w - pad, 6: x + w - pad, 9: x + w - pad}.get(an, x + w // 2)
    py = {7: y + pad, 8: y + pad, 9: y + pad, 1: y + h - pad, 2: y + h - pad, 3: y + h - pad}.get(an, y + h // 2)
    return f"{{\\an{an}\\pos({px},{py})}}"
