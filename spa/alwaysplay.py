"""Always play: keep music going all day, looping forever, and keep checking that it really is.

Every 15 s (and right away when it's turned on) it checks:
  - the music is playing and the song time is moving
  - repeat is on (the list loops forever), "consume" is off (songs aren't removed after playing)
  - at least one speaker output is on, and the volume isn't 0
and fixes what it can: press play, start the chosen music if the list is empty, turn repeat on.
If the music still won't play it tries the whole library, and the auto recovery watchdog restarts
the music player if it's stuck.

It leaves the music alone when that is on purpose: closed hours (sleep schedule), Spotify,
AirPlay or Bluetooth playing, a video with its own sound, and for a while after someone pressed
pause (or a massage session ended)."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from . import config, music

log = logging.getLogger("spa.alwaysplay")

DEFAULTS = {
    "enabled": False,
    "source": "queue",       # queue (carry on with the list) | library | playlist:NAME
    "random": True,
    "pause_minutes": 10,     # after someone presses pause or stop, start again after this long (0 = stay paused)
}
STATUS = config.RUN_DIR / "always-play.json"  # in memory: rewritten every 15 s
USER_PAUSE = config.RUN_DIR / "music-paused-by-user"
VIDEO_SOUND_FLAG = Path("/dev/shm/spacast-video-sound") if Path("/dev/shm").is_dir() else config.STATE_DIR / "video-sound"


def settings() -> dict:
    return {**DEFAULTS, **(config.load_settings().get("always_play") or {})}


def save(body: dict) -> dict:
    s = settings()
    for key in ("enabled", "random"):
        if key in body:
            s[key] = bool(body[key])
    if "source" in body:
        src = str(body["source"])
        if not (src in ("queue", "library") or (src.startswith("playlist:") and len(src) > 9)):
            raise ValueError("Unknown music source")
        s["source"] = src
    if "pause_minutes" in body:
        try:
            s["pause_minutes"] = int(max(0, min(240, float(body["pause_minutes"]))))
        except (TypeError, ValueError):
            raise ValueError("Bad pause time")
    config.save_settings({"always_play": s})
    return s


def user_paused(on: bool) -> None:
    """The web app calls this when someone presses pause/stop (on) or play (off)."""
    try:
        if on:
            USER_PAUSE.parent.mkdir(parents=True, exist_ok=True)
            USER_PAUSE.write_text(str(time.time()))
        else:
            USER_PAUSE.unlink(missing_ok=True)
    except OSError:
        pass


def status() -> dict:
    return {**settings(), **(config.read_json(STATUS, {}) or {})}


_spotify_paused_since = 0.0


def _on_purpose(s: dict, now: float) -> str | None:
    """Why the music is quiet on purpose right now, or None."""
    from . import airplay_in, bluetooth_in, sleep

    try:
        if not sleep.awake():
            return "Closed hours: music is off until opening time"
    except Exception:
        pass
    try:
        from . import spotify

        mode = spotify.watcher.info().get("mode")
        if mode == "spotify":
            return "Spotify is playing"
        global _spotify_paused_since
        if mode == "paused":  # paused from a phone: same as pressing pause here
            _spotify_paused_since = _spotify_paused_since or now
        else:
            _spotify_paused_since = 0.0
    except Exception:
        pass
    if airplay_in.PAUSED_FLAG.exists():
        return "A phone is playing through AirPlay"
    if bluetooth_in.PAUSED_FLAG.exists():
        return "A phone is playing through Bluetooth"
    if VIDEO_SOUND_FLAG.exists():
        return "A video with sound is playing"
    wait = s["pause_minutes"] * 60
    try:
        paused_at = float(USER_PAUSE.read_text())
    except (OSError, ValueError):
        paused_at = 0.0
    try:
        from . import session

        ended = ((session.public().get("last") or {}).get("ended")) or 0
        paused_at = max(paused_at, float(ended))
    except Exception:
        pass
    paused_at = max(paused_at, _spotify_paused_since)
    if paused_at:
        if s["pause_minutes"] == 0:
            return "Paused by you (it stays paused until you press play)"
        left = paused_at + wait - now
        if left > 0:
            return f"Paused by you: starts again in {max(1, round(left / 60))} min"
    return None


class Checker:
    def __init__(self, interval: float = 15):
        self.interval = interval
        self.last_pos: tuple | None = None
        self.still = 0
        self.fails = 0
        self._lock = threading.Lock()

    def record(self, **st) -> dict:
        st["checked_at"] = int(time.time())
        old = config.read_json(STATUS, {}) or {}
        if "last_fix" not in st and old.get("last_fix"):
            st["last_fix"] = old["last_fix"]
            st["last_fix_at"] = old.get("last_fix_at")
        config.write_json(STATUS, st)
        return st

    def fixed(self, what: str) -> None:
        from . import recovery

        log.info("always play: %s", what)
        recovery.note("Always play: the music had stopped", what)
        old = config.read_json(STATUS, {}) or {}
        old.update(last_fix=what, last_fix_at=int(time.time()))
        config.write_json(STATUS, old)

    def start_music(self, s: dict, st: dict) -> str:
        """Carry on with the list that's there; if it's empty, start the chosen music."""
        from . import spotify

        if st["queue_length"] > 0:
            music.control("play")
            return "pressed play"
        return "started " + spotify.start_local_music(s["source"] if s["source"] != "queue" else "library")

    def check(self, now: float | None = None, settle: float = 6) -> dict:
        """One check (with fixes). Returns the status that's also shown in the web app."""
        with self._lock:
            return self._check(now or time.time(), settle)

    def _check(self, now: float, settle: float) -> dict:
        s = settings()
        if not s["enabled"]:
            self.still = self.fails = 0
            return self.record(ok=None, state="off", message="Always play is off")
        why = _on_purpose(s, now)
        if why:
            self.still = 0
            return self.record(ok=True, state="resting", message=why)
        try:
            st = music.status()
        except music.MusicError as e:
            return self.record(ok=False, state="error", message=f"The music player isn't answering ({e}); auto recovery restarts it")
        warnings = []
        # Loop forever: repeat on, consume off; random as chosen.
        try:
            with music.mpd() as c:
                raw = c.status()
                if raw.get("repeat") != "1":
                    c.repeat(1)
                if raw.get("consume") not in (None, "0"):
                    c.consume(0)
                if raw.get("single") not in (None, "0"):
                    c.single(0)
                if (raw.get("random") == "1") != s["random"]:
                    c.random(int(s["random"]))
        except Exception as e:
            log.debug("always play modes: %s", e)
        if not any(o["enabled"] for o in st["outputs"]):
            warnings.append("No speaker output is turned on (Speakers tab)")
        if st["volume"] == 0:
            warnings.append("The volume is at 0")
        song = st.get("song") or {}
        if st["state"] != "play":
            try:
                what = self.start_music(s, st)
            except Exception as e:
                self.fails += 1
                return self.record(ok=False, state="stopped", message=f"Music is stopped and wouldn't start: {e}", warnings=warnings)
            time.sleep(settle)
            try:
                st2 = music.status()
            except music.MusicError:
                st2 = {"state": "stop"}
            if st2["state"] == "play":
                self.fails = 0
                self.fixed(what)
                self.last_pos = None
                return self.record(ok=not warnings, state="playing", message=f"Music had stopped: {what}", warnings=warnings,
                                   song=(st2.get("song") or {}).get("title"))
            self.fails += 1
            if self.fails >= 2:  # the list itself may be broken: start the whole library
                try:
                    from . import spotify

                    what = spotify.start_local_music("library")
                    self.fixed(f"started {what} (the list wouldn't play)")
                except Exception as e:
                    log.warning("always play: library: %s", e)
            return self.record(ok=False, state="stopped", message="Music won't start; trying again", warnings=warnings)
        # Playing: is the time really moving? (Radio streams have no song time.)
        if not song.get("stream"):
            pos = (song.get("file"), round(st["elapsed"], 1))
            self.still = self.still + 1 if pos == self.last_pos else 0
            self.last_pos = pos
            if self.still >= 2:
                return self.record(ok=False, state="stuck", message="Music says it's playing but the time isn't moving; auto recovery skips or restarts it",
                                   warnings=warnings, song=song.get("title"))
        self.fails = 0
        return self.record(ok=not warnings, state="playing", message="Playing, looping forever",
                           warnings=warnings, song=song.get("title") or song.get("name"))

    def run(self) -> None:
        time.sleep(100)  # after power-on: let autoplay and the music player start first
        while True:
            try:
                self.check()
            except Exception as e:
                log.warning("always play: %s", e)
            time.sleep(self.interval)

    def start(self) -> None:
        threading.Thread(target=self.run, name="alwaysplay", daemon=True).start()


checker = Checker()
