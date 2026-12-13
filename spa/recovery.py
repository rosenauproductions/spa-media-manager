"""Auto recovery: notices when something gets stuck and fixes it without anyone touching the Pi.
Everything it does is logged (Admin → Monitor → Auto-fixes)."""
from __future__ import annotations

import logging
import shutil
import threading
import time

from . import config, music, sysinfo

log = logging.getLogger("spa.recovery")
LOG = config.STATE_DIR / "recovery.json"


def events() -> list[dict]:
    return config.read_json(LOG, []) or []


def note(what: str, fix: str = "", level: str = "fix") -> None:
    ev = events()
    ev.append({"at": int(time.time()), "what": what, "fix": fix, "level": level})
    config.write_json(LOG, ev[-60:])
    log.warning("%s%s", what, f" → {fix}" if fix else "")


class Watchdog:
    """Checks every 20 s. Each problem gets a gentle fix first, a firmer one if it persists."""

    def __init__(self, interval: float = 20):
        self.interval = interval
        self.mpd_down_since: float | None = None
        self.stuck = 0
        self.last_pos: tuple | None = None
        self.mpd_restarts: list[float] = []
        self.last_disk_note = 0.0

    # -- music --
    def check_music(self, now: float) -> None:
        try:
            st = music.status()
        except music.MusicError:
            if self.mpd_down_since is None:
                self.mpd_down_since = now
            elif now - self.mpd_down_since > 60:
                self.restart_mpd(now, "The music player stopped answering")
                self.mpd_down_since = now
            return
        self.mpd_down_since = None
        err = self.mpd_error()
        song = st.get("song") or {}
        if st["state"] == "play" and not song.get("stream"):
            pos = (song.get("file"), round(st["elapsed"], 1))
            if pos == self.last_pos:
                self.stuck += 1
            else:
                self.stuck = 0
            self.last_pos = pos
            if self.stuck == 2:  # ~40 s without moving
                note("Music was stuck" + (f" ({err})" if err else ""), "skipped to the next song")
                try:
                    music.control("next")
                except music.MusicError:
                    pass
            elif self.stuck >= 5:  # still stuck after skipping
                self.restart_mpd(now, "Music stayed stuck" + (f" ({err})" if err else ""))
                self.stuck = 0
        else:
            self.stuck, self.last_pos = 0, None

    @staticmethod
    def mpd_error() -> str:
        try:
            with music.mpd() as c:
                e = c.status().get("error", "")
                if e:
                    c.clearerror()
                return e
        except Exception:
            return ""

    def restart_mpd(self, now: float, why: str) -> None:
        self.mpd_restarts = [t for t in self.mpd_restarts if now - t < 3600]
        if len(self.mpd_restarts) >= 3:
            if len(self.mpd_restarts) == 3:
                note(why, "already restarted 3 times this hour; leaving it alone (see Admin → Logs)", "warn")
                self.mpd_restarts.append(now)
            return
        self.mpd_restarts.append(now)
        r = sysinfo.admin("restart-service", "mpd", timeout=60)
        note(why, "restarted the music player" if r.get("ok") else f"couldn't restart it: {r.get('output', '')[:120]}")
        if r.get("ok"):
            time.sleep(5)
            try:  # carry on playing what was playing
                music.control("play")
            except music.MusicError:
                pass

    # -- storage --
    def check_disk(self, now: float) -> None:
        tmp = config.DATA_DIR / "tmp"
        if tmp.is_dir():  # half-finished uploads left behind by a dropped connection
            for f in tmp.iterdir():
                try:
                    if now - f.stat().st_mtime > 86400:
                        shutil.rmtree(f) if f.is_dir() else f.unlink()
                except OSError:
                    pass
        free = shutil.disk_usage(config.DATA_DIR).free
        if free < 300 * 1024 * 1024 and now - self.last_disk_note > 6 * 3600:
            self.last_disk_note = now
            note(f"Storage almost full ({free // (1024 * 1024)} MB free)", "delete some videos or music, or use a bigger card", "warn")

    def tick(self) -> None:
        now = time.time()
        for check in (self.check_music, self.check_disk):
            try:
                check(now)
            except Exception as e:
                log.warning("recovery check %s: %s", check.__name__, e)

    def run(self) -> None:
        time.sleep(90)  # let everything start first
        while True:
            self.tick()
            time.sleep(self.interval)

    def start(self) -> None:
        threading.Thread(target=self.run, name="recovery", daemon=True).start()


watchdog = Watchdog()
