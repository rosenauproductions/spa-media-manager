"""Massage session timer: music for a set time, eased in at the start, gently wound down near the
end and faded out when time is up. The time left can show small in a corner of the TV."""
from __future__ import annotations

import logging
import threading
import time

from . import config, music

log = logging.getLogger("spa.session")
STATE = config.STATE_DIR / "session.json"
DEFAULTS = {
    "fade_in": 20,       # seconds to ease the music in at the start
    "wind_down": 5,      # minutes before the end when the music starts getting softer
    "wind_to": 60,       # % of the session volume it eases down to during the wind-down
    "fade_out": 45,      # seconds of the final fade before the music pauses
    "show_on_tv": False, # small "time left" in a corner of the TV
}
_lock = threading.Lock()


def settings() -> dict:
    return {**DEFAULTS, **(config.load_settings().get("session") or {})}


def save_settings(body: dict) -> dict:
    s = settings()
    limits = {"fade_in": (0, 120), "wind_down": (0, 30), "wind_to": (10, 100), "fade_out": (0, 180)}
    for k, (lo, hi) in limits.items():
        if k in body:
            s[k] = max(lo, min(hi, int(body[k])))
    if "show_on_tv" in body:
        s["show_on_tv"] = bool(body["show_on_tv"])
    config.save_settings({"session": s})
    return s


def state() -> dict:
    return config.read_json(STATE, {}) or {}


def _write(st: dict) -> None:
    config.write_json(STATE, st)


def public(now: float | None = None) -> dict:
    """What the web page and the TV need: active?, minutes, seconds left, progress 0..1."""
    now = now or time.time()
    st = state()
    if not st.get("active"):
        return {"active": False, "last": st.get("last")}
    total = max(1.0, st["ends"] - st["started"])
    left = max(0.0, st["ends"] - now)
    return {"active": True, "minutes": st["minutes"], "left": int(left), "progress": min(1.0, 1 - left / total),
            "phase": st.get("phase", "playing"), "ends": st["ends"], "show_on_tv": settings()["show_on_tv"]}


def start(minutes: int, now: float | None = None) -> dict:
    minutes = int(minutes)
    if not 1 <= minutes <= 240:
        raise ValueError("Pick 1 to 240 minutes")
    now = now or time.time()
    with _lock:
        st = music.status()
        vol = st["volume"] if st["volume"] > 0 else 70
        prev = state()
        if prev.get("active"):  # restarting: keep the volume the session was meant to have
            vol = prev.get("volume", vol)
        _write({"active": True, "started": now, "ends": now + minutes * 60, "minutes": minutes,
                "volume": vol, "phase": "fade_in"})
        if st["state"] != "play":
            if not st.get("queue_length"):
                from . import spotify

                spotify.start_local_music("library")
            music.set_volume(0 if settings()["fade_in"] else vol)
            music.control("play")
        elif settings()["fade_in"]:
            # already playing: no need to fade in from silence
            _write({**state(), "phase": "playing"})
    log.info("session: %s min", minutes)
    return public(now)


def extend(minutes: int) -> dict:
    with _lock:
        st = state()
        if not st.get("active"):
            raise ValueError("No session running")
        st["ends"] = max(time.time(), st["ends"]) + int(minutes) * 60
        st["minutes"] = st.get("minutes", 0) + int(minutes)
        if st.get("phase") in ("wind_down", "fade_out"):
            st["phase"] = "playing"
            music.set_volume(st["volume"])
        _write(st)
    return public()


def stop(fade: bool = True) -> dict:
    """End now: fade out (unless fade=False), pause, and put the volume back for next time."""
    with _lock:
        st = state()
        if not st.get("active"):
            return public()
        st["ends"] = time.time() + (settings()["fade_out"] if fade else 0)
        st["phase"] = "fade_out"
        st["fade_from"] = time.time()
        _write(st)
    if not fade:
        _finish(st)
    return public()


def _finish(st: dict) -> None:
    try:
        music.control("pause")
        music.set_volume(st.get("volume", 70))
    except music.MusicError as e:
        log.warning("session end: %s", e)
    _write({"active": False, "last": {"minutes": st.get("minutes"), "ended": int(time.time())}})
    log.info("session: ended")


def target_volume(st: dict, s: dict, now: float) -> tuple[int | None, str]:
    """The volume the music should have right now, and the phase. None = leave it alone."""
    vol = st["volume"]
    since, left = now - st["started"], st["ends"] - now
    if st.get("phase") == "fade_out":
        span = max(1.0, st["ends"] - st.get("fade_from", st["ends"] - s["fade_out"]))
        return int(vol * (s["wind_to"] / 100 if s["wind_down"] else 1) * max(0.0, left / span)), "fade_out"
    if s["fade_out"] and left <= s["fade_out"]:
        st["fade_from"] = st["ends"] - s["fade_out"]
        return target_volume({**st, "phase": "fade_out"}, s, now)
    if st.get("phase") == "fade_in" and s["fade_in"] and since < s["fade_in"]:
        return int(vol * since / s["fade_in"]), "fade_in"
    wind = s["wind_down"] * 60
    if wind and left <= wind + s["fade_out"]:
        k = (wind + s["fade_out"] - left) / max(1, wind)
        return int(vol * (1 - (1 - s["wind_to"] / 100) * min(1.0, k))), "wind_down"
    return (vol if st.get("phase") in ("fade_in", "wind_down") else None), "playing"


def tick(now: float | None = None) -> None:
    now = now or time.time()
    with _lock:
        st = state()
        if not st.get("active"):
            return
        s = settings()
        if now >= st["ends"]:
            done = st
        else:
            done = None
            vol, phase = target_volume(st, s, now)
            if vol is not None:
                try:
                    music.set_volume(max(0, min(100, vol)))
                except music.MusicError:
                    pass
            if phase != st.get("phase"):
                st["phase"] = phase
                if phase == "fade_out":
                    st.setdefault("fade_from", now)
                _write(st)
    if done:
        _finish(done)


def _loop() -> None:
    while True:
        try:
            tick()
        except Exception as e:  # never let the timer thread die
            log.warning("session: %s", e)
        time.sleep(1)


def start_thread() -> None:
    threading.Thread(target=_loop, name="session", daemon=True).start()
