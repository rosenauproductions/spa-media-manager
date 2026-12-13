"""Start music by itself when SpaCast powers on (once per boot, not after updates)."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from . import config, music

log = logging.getLogger("spa.autoplay")
FLAG = Path("/dev/shm/spacast-autoplayed") if Path("/dev/shm").is_dir() else config.STATE_DIR / "autoplayed"
DEFAULTS = {"enabled": True, "source": "queue"}  # queue = carry on where it left off (or the library if empty)


def settings() -> dict:
    return {**DEFAULTS, **(config.load_settings().get("autoplay") or {})}


def save(body: dict) -> dict:
    s = settings()
    if "enabled" in body:
        s["enabled"] = bool(body["enabled"])
    if "source" in body:
        src = str(body["source"])
        if not (src in ("queue", "library") or (src.startswith("playlist:") and len(src) > 9)):
            raise ValueError("Unknown music source")
        s["source"] = src
    config.save_settings({"autoplay": s})
    return s


def _uptime() -> float:
    try:
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return 0.0


def run_once(wait: float = 120) -> str | None:
    """Wait for the music player, then start music if nothing is playing. Returns what started."""
    from . import spotify

    s = settings()
    if not s["enabled"] or FLAG.exists():
        return None
    from . import sleep

    if not sleep.awake():
        log.info("autoplay: closed hours (sleep schedule), staying quiet")
        return None
    deadline = time.time() + wait
    while True:
        try:
            st = music.status()
            break
        except music.MusicError:
            if time.time() > deadline:
                return None
            time.sleep(3)
    try:
        FLAG.touch()
    except OSError:
        pass
    if st["state"] == "play":
        return None
    try:
        what = spotify.start_local_music(s["source"] if s["source"] != "library" else "library")
        log.info("autoplay: started %s", what)
        return what
    except Exception as e:
        log.warning("autoplay: %s", e)
        return None


def start() -> None:
    # Only right after power-on: a web-app restart (update, settings) never restarts music.
    if _uptime() > 600:
        try:
            FLAG.touch()
        except OSError:
            pass
        return
    threading.Thread(target=run_once, name="autoplay", daemon=True).start()
