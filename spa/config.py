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
# Things that change every few seconds and don't need to survive a power cut (status, triggers,
# pictures for the TV) live in memory, so the SD card is only written when something real changes.
_DEFAULT_DATA = "/var/lib/spa-media-manager"
RUN_DIR = Path(os.environ.get("SPA_RUN") or ("/dev/shm/spacast" if str(DATA_DIR) == _DEFAULT_DATA and os.path.isdir("/dev/shm")
                                             else str(DATA_DIR / "run")))
BACKUP_DIR = DATA_DIR / "backups"
SETTINGS_FILE = DATA_DIR / "settings.json"
STREAMS_FILE = DATA_DIR / "streams.json"
SIGNAGE_FILE = DATA_DIR / "signage.json"
THUMBS_DIR = DATA_DIR / "thumbs"
MPV_SOCKET = Path(os.environ.get("SPA_MPV_SOCKET", str(STATE_DIR / "mpv.sock")))
SIGNAGE_STATE = RUN_DIR / "signage.json"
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
        # Fade each video and picture in from black and out to black (per item: asset["fade"]).
        "fade": True,
        "fade_seconds": 1.0,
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
    for d in (DATA_DIR, MUSIC_DIR, SIGNAGE_DIR, STATE_DIR, RUN_DIR, THUMBS_DIR, MUSIC_DIR / "Uploads", MUSIC_DIR / "YouTube"):
        d.mkdir(parents=True, exist_ok=True)


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _last_good(path: Path) -> Path:
    return path.with_name(path.name + ".last-good")


# Files that hold your setup: saved straight to the card, with a last-good copy beside each.
def important(path: Path) -> bool:
    return path.parent == DATA_DIR and path.suffix == ".json"


def read_json(path: Path, default):
    try:
        text = path.read_text()
        if not text.strip():
            raise json.JSONDecodeError("empty file", "", 0)
        return json.loads(text)
    except FileNotFoundError:
        if not important(path) or not _last_good(path).exists():
            return copy.deepcopy(default)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        if not important(path):
            return copy.deepcopy(default)
    # A setup file is missing or damaged (a power cut on a very unlucky moment): use the last-good copy.
    try:
        data = json.loads(_last_good(path).read_text())
    except (OSError, ValueError):
        return copy.deepcopy(default)
    try:
        write_json(path, data, keep_last_good=False)
        _note_restored(path)
    except OSError:
        pass
    return data


def _note_restored(path: Path) -> None:
    import logging

    logging.getLogger("spa.config").warning("%s was damaged; restored the last good copy", path.name)
    try:
        from . import recovery

        recovery.note(f"{path.name} was damaged (power cut?)", "restored its last good copy")
    except Exception:
        pass


def _fsync_dir(d: Path) -> None:
    try:
        fd = os.open(str(d), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def write_json(path: Path, data, keep_last_good: bool = True) -> None:
    """Write via a temporary file + rename, so a power cut leaves the old or the new file, never half
    of one. Setup files are also flushed to the card right away and keep a last-good copy."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    text = json.dumps(data, indent=2)
    durable = important(path)
    try:  # keep the file's permissions (users.json is private)
        mode = path.stat().st_mode & 0o777
    except OSError:
        mode = None
    with open(tmp, "w") as f:
        if mode is not None:
            os.chmod(tmp, mode)
        f.write(text)
        if durable:
            f.flush()
            os.fsync(f.fileno())
    if durable and keep_last_good and path.exists():
        try:
            old = path.read_text()
            json.loads(old)  # only a good file becomes the last-good copy
            lg = _last_good(path)
            lgt = lg.with_suffix(lg.suffix + ".tmp")
            with open(lgt, "w") as f:
                if mode is not None:
                    os.chmod(lgt, mode)
                f.write(old)
                f.flush()
                os.fsync(f.fileno())
            os.replace(lgt, lg)
        except (OSError, ValueError):
            pass
    os.replace(tmp, path)
    if durable:
        _fsync_dir(path.parent)


def check_files() -> list[str]:
    """At start-up: make sure every setup file reads; restore damaged ones. Returns what it fixed."""
    fixed = []
    for p in sorted(DATA_DIR.glob("*.json")):
        try:
            json.loads(p.read_text())
        except (OSError, ValueError):
            if _last_good(p).exists():
                read_json(p, None)
                fixed.append(p.name)
    for lg in DATA_DIR.glob("*.json.last-good"):
        main = DATA_DIR / lg.name[: -len(".last-good")]
        if not main.exists():
            read_json(main, None)
            fixed.append(main.name)
    return fixed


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
