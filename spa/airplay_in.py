"""AirPlay *to* SpaCast (SpaCast as a receiver).

Modes (Admin → Speakers → "AirPlay to SpaCast"):
  off    – SpaCast doesn't show up as an AirPlay target.
  music  – (default) phones and Macs can send music; shairport-sync plays it on SpaCast's speakers.
  screen – music *and* screen mirroring; UxPlay receives both. The video is handed to SpaCast's
           screen player (mpv) over a local RTP stream, so the screen player keeps the TV and puts
           the schedule back the moment mirroring stops.

While someone AirPlays to SpaCast, SpaCast's own music pauses, and it carries on afterwards.

`python -m spa.airplay_in` is the UxPlay wrapper run by spa-airplay-screen.service: it starts
uxplay and turns its log into a small state file the screen player and the web app read.
"""
from __future__ import annotations

import logging
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import config

log = logging.getLogger("spa.airplay_in")
MODES = ("off", "music", "screen")
DEFAULTS = {"mode": "music", "name": "SpaCast"}
STATE = config.STATE_DIR / "airplay-in.json"
DACP = config.STATE_DIR / "uxplay.dacp"
PAUSED_FLAG = Path("/dev/shm/spacast-airplay-paused") if Path("/dev/shm").is_dir() else config.STATE_DIR / "airplay-in-paused"
SDP = config.STATE_DIR / "airplay-screen.sdp"
RTP_PORT = 5600


def settings() -> dict:
    return {**DEFAULTS, **(config.load_settings().get("airplay_in") or {})}


def clean_name(name: str) -> str:
    name = re.sub(r"[^\w .'-]", "", str(name or "")).strip()[:40]
    return name or "SpaCast"


def save_settings(body: dict) -> dict:
    s = settings()
    if "mode" in body:
        if body["mode"] not in MODES:
            raise ValueError("Pick off, music or screen")
        s["mode"] = body["mode"]
    if "name" in body:
        s["name"] = clean_name(body["name"])
    config.save_settings({"airplay_in": s})
    return s


def state() -> dict:
    st = config.read_json(STATE, {}) or {}
    # stale after the wrapper died, or once the phone disconnected (UxPlay removes the DACP file)
    if st.get("active") and (time.time() - st.get("at", 0) > 30 and not DACP.exists()):
        st = {"active": False}
    return st


def screen_active() -> bool:
    st = state()
    return bool(st.get("active") and st.get("screen") and settings()["mode"] == "screen")


def public() -> dict:
    st = state()
    return {**settings(), "active": bool(st.get("active")), "client": st.get("client", ""),
            "screen": bool(st.get("screen")), "uxplay": _have("uxplay"), "shairport": _have("shairport-sync")}


def _have(cmd: str) -> bool:
    return any(Path(p, cmd).exists() for p in ("/usr/bin", "/usr/local/bin", "/usr/sbin"))


# ---- SpaCast music steps aside while someone AirPlays to it ----
def pause_music() -> None:
    from . import music

    try:
        if music.status()["state"] == "play":
            music.control("pause")
            PAUSED_FLAG.touch()
    except Exception as e:  # MPD may be down; nothing to pause then
        log.info("pause: %s", e)


def resume_music() -> None:
    from . import music

    if not PAUSED_FLAG.exists():
        return
    PAUSED_FLAG.unlink(missing_ok=True)
    try:
        if music.status()["state"] != "play":
            music.control("play")
    except Exception as e:
        log.info("resume: %s", e)


# ---- the screen player's side ----
def write_sdp() -> Path:
    SDP.write_text("v=0\no=- 0 0 IN IP4 127.0.0.1\ns=AirPlay\nc=IN IP4 127.0.0.1\nt=0 0\n"
                   f"m=video {RTP_PORT} RTP/AVP 96\na=rtpmap:96 H264/90000\n")
    return SDP


# ---- UxPlay wrapper (spa-airplay-screen.service) ----
def uxplay_cmd(s: dict) -> list[str]:
    return ["uxplay", "-n", s["name"], "-nh",
            "-vrtp", f"config-interval=1 ! udpsink host=127.0.0.1 port={RTP_PORT} sync=false",
            "-as", "alsasink device=spa_out", "-dacp", str(DACP), "-nohold", "-taper"]


class Tracker:
    """Turns UxPlay's log lines into {active, screen, client}."""

    CONNECT = re.compile(r"connection request from (.*?) \((.*?)\)")
    FORMAT = re.compile(r"usingScreen=(\d)")

    def __init__(self):
        self.st = {"active": False, "screen": False, "client": ""}
        self.lock = threading.Lock()

    def line(self, text: str) -> None:
        with self.lock:
            m = self.CONNECT.search(text)
            if m:
                self._set(active=True, screen=False, client=m.group(1).strip())
                pause_music()
                return
            m = self.FORMAT.search(text)
            if m and self.st["active"]:
                self._set(screen=m.group(1) == "1")

    def poll(self) -> None:
        """The DACP file exists only while a phone is connected."""
        with self.lock:
            if self.st["active"] and not DACP.exists():
                self._set(active=False, screen=False, client="")
                resume_music()
            elif self.st["active"]:
                self._set()  # refresh the timestamp

    def _set(self, **kw) -> None:
        self.st.update(kw)
        config.write_json(STATE, {**self.st, "at": time.time()})


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config.ensure_dirs()
    s = settings()
    DACP.unlink(missing_ok=True)
    tr = Tracker()
    tr._set(active=False, screen=False, client="")
    proc = subprocess.Popen(uxplay_cmd(s), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    signal.signal(signal.SIGTERM, lambda *_: proc.terminate())

    def watch():
        while proc.poll() is None:
            tr.poll()
            time.sleep(1)

    threading.Thread(target=watch, daemon=True).start()
    for raw in proc.stdout:
        line = raw.rstrip()
        if line:
            print(line, flush=True)
            tr.line(line)
    tr._set(active=False, screen=False, client="")
    resume_music()
    return proc.wait()


if __name__ == "__main__":
    sys.exit(main())
