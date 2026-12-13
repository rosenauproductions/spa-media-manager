"""Sleep schedule: outside the hours SpaCast is "open", the music fades out, the TV goes black
(and optionally into standby over HDMI-CEC); at opening time everything comes back."""
from __future__ import annotations

import datetime as dt
import logging
import shutil
import subprocess
import threading
import time

from . import config, music

log = logging.getLogger("spa.sleep")
STATE = config.STATE_DIR / "sleep.json"
DEFAULTS = {
    "enabled": False,
    "days": [0, 1, 2, 3, 4, 5, 6],  # Monday = 0; the day the open hours start
    "wake": "08:00",
    "sleep": "21:00",
    "music": True,      # fade the music out at night, back on in the morning
    "screen": True,     # black screen at night
    "tv_power": False,  # also switch the TV to standby / on (HDMI-CEC)
}
_lock = threading.Lock()


def _hm(text: str) -> dt.time:
    h, m = (int(x) for x in str(text).split(":"))
    return dt.time(h, m)


def settings() -> dict:
    return {**DEFAULTS, **(config.load_settings().get("sleep") or {})}


def save_settings(body: dict) -> dict:
    s = settings()
    for k in ("wake", "sleep"):
        if k in body:
            _hm(body[k])  # raises ValueError on a bad time
            s[k] = str(body[k])
    if "days" in body:
        days = sorted({int(d) for d in body["days"] if 0 <= int(d) <= 6})
        s["days"] = days
    for k in ("enabled", "music", "screen", "tv_power"):
        if k in body:
            s[k] = bool(body[k])
    if s["wake"] == s["sleep"]:
        raise ValueError("Opening and closing times must differ")
    config.save_settings({"sleep": s})
    with _lock:  # a new schedule cancels any "stay awake/asleep until…" override
        st = state()
        st.pop("override", None)
        _write(st)
    return s


def state() -> dict:
    return config.read_json(STATE, {}) or {}


def _write(st: dict) -> None:
    config.write_json(STATE, st)


def scheduled_awake(s: dict, now: dt.datetime) -> bool:
    if not s["enabled"]:
        return True
    w, z, t = _hm(s["wake"]), _hm(s["sleep"]), now.time()
    today, yesterday = now.weekday(), (now.weekday() - 1) % 7
    if w < z:
        return today in s["days"] and w <= t < z
    # open hours run past midnight (e.g. 18:00 → 01:00)
    return (today in s["days"] and t >= w) or (yesterday in s["days"] and t < z)


def next_change(s: dict, now: dt.datetime) -> dt.datetime | None:
    """When the schedule next flips between awake and asleep (minute steps, up to 8 days)."""
    if not s["enabled"] or not s["days"]:
        return None
    cur = scheduled_awake(s, now)
    t = now.replace(second=0, microsecond=0)
    for _ in range(8 * 24 * 4):
        t += dt.timedelta(minutes=15)
        # check exact boundaries inside this 15-minute step
        for hm in (s["wake"], s["sleep"]):
            b = dt.datetime.combine(t.date(), _hm(hm))
            if t - dt.timedelta(minutes=15) < b <= t and scheduled_awake(s, b) != cur:
                return b
        if scheduled_awake(s, t) != cur:
            return t
    return None


def awake(now: dt.datetime | None = None) -> bool:
    now = now or dt.datetime.now()
    s, st = settings(), state()
    ov = st.get("override")
    if ov and ov.get("until") and dt.datetime.fromisoformat(ov["until"]) > now:
        return ov["awake"]
    return scheduled_awake(s, now)


def screen_asleep() -> bool:
    """The screen player asks this: show black instead of the schedule."""
    try:
        return settings()["screen"] and not awake()
    except Exception:
        return False


def public() -> dict:
    now = dt.datetime.now()
    s, st = settings(), state()
    nc = next_change(s, now)
    ov = st.get("override")
    if ov and ov.get("until") and dt.datetime.fromisoformat(ov["until"]) <= now:
        ov = None
    return {**s, "awake": awake(now), "override": ov,
            "next_change": (dt.datetime.fromisoformat(ov["until"]) if ov else nc).isoformat(timespec="minutes") if (ov or nc) else None,
            "cec": shutil.which("cec-ctl") is not None}


def set_now(awake_now: bool) -> dict:
    """'Wake up now' / 'Sleep now' until the schedule's next change (or 12 h without a schedule)."""
    now = dt.datetime.now()
    nc = next_change(settings(), now) or now + dt.timedelta(hours=12)
    with _lock:
        st = state()
        st["override"] = {"awake": bool(awake_now), "until": nc.isoformat(timespec="minutes")}
        _write(st)
    apply()
    return public()


# ---- doing it ----
def cec(action: str) -> bool:
    """TV standby / on over HDMI-CEC (needs cec-ctl from v4l-utils and a TV with CEC turned on)."""
    if not shutil.which("cec-ctl"):
        return False
    try:
        subprocess.run(["cec-ctl", "-d", "/dev/cec0", "--playback"], capture_output=True, timeout=10)
        arg = "--standby" if action == "off" else "--image-view-on"
        r = subprocess.run(["cec-ctl", "-d", "/dev/cec0", "--to", "0", arg], capture_output=True, timeout=10)
        if action == "on":
            subprocess.run(["cec-ctl", "-d", "/dev/cec0", "--to", "0", "--active-source", "phys-addr=1.0.0.0"],
                           capture_output=True, timeout=10)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _fade(to: int, seconds: float) -> None:
    try:
        start = music.status()["volume"]
    except music.MusicError:
        return
    steps = max(1, int(seconds * 4))
    for i in range(1, steps + 1):
        try:
            music.set_volume(int(start + (to - start) * i / steps))
        except music.MusicError:
            return
        time.sleep(seconds / steps)


def _go_to_sleep(s: dict, st: dict, quick: bool) -> None:
    log.info("sleep: closing for the night")
    if s["music"]:
        try:
            m = music.status()
            st["was_playing"] = m["state"] == "play"
            if m["state"] == "play":
                vol = m["volume"]
                st["volume"] = vol
                if not quick:
                    _fade(0, 15)
                music.control("pause")
                music.set_volume(vol)
        except music.MusicError as e:
            log.warning("sleep: %s", e)
    if s["tv_power"]:
        cec("off")


def _wake_up(s: dict, st: dict) -> None:
    log.info("sleep: opening")
    if s["tv_power"]:
        cec("on")
    if s["music"]:
        from . import autoplay

        try:
            m = music.status()
            if m["state"] != "play" and (st.get("was_playing") or autoplay.settings()["enabled"]):
                vol = st.get("volume") or (m["volume"] if m["volume"] > 0 else 70)
                if not m.get("queue_length"):
                    from . import spotify

                    spotify.start_local_music(autoplay.settings()["source"])
                music.set_volume(0)
                music.control("play")
                _fade(vol, 10)
        except Exception as e:
            log.warning("wake: %s", e)


def apply(quick: bool = False) -> None:
    """Make things match the schedule. Only acts on a change, so manual play at night is left alone."""
    want = awake()
    with _lock:
        st = state()
        if st.get("applied") == ("awake" if want else "asleep"):
            return
        st["applied"] = "awake" if want else "asleep"
        _write(st)
    s = settings()
    if want:
        _wake_up(s, st)
    else:
        _go_to_sleep(s, st, quick)
    with _lock:
        cur = state()
        cur.update({k: st[k] for k in ("was_playing", "volume") if k in st})
        _write(cur)


def is_sleeping_now() -> bool:
    return state().get("applied") == "asleep"


def _loop() -> None:
    first = True
    while True:
        try:
            if first:
                # At power-on just take the current state: at night stay quiet (and the TV off);
                # in the day the "When SpaCast turns on" setting decides about music.
                night = not awake()
                with _lock:
                    st = state()
                    st["applied"] = "asleep" if night else "awake"
                    _write(st)
                if night and settings()["tv_power"]:
                    cec("off")
            else:
                apply()
        except Exception as e:
            log.warning("sleep: %s", e)
        first = False
        time.sleep(20)


def start_thread() -> None:
    threading.Thread(target=_loop, name="sleep", daemon=True).start()
