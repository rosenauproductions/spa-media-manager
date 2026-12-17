"""Bluetooth to SpaCast: phones play to it like a Bluetooth speaker (BlueALSA, A2DP sink).

Off by default. Turned on in Admin → Speakers. New phones can pair only while the pairing
window is open (Admin "Pair a phone", 3 minutes); phones already paired reconnect any time.
While a phone plays, SpaCast's own music pauses, and it carries on when the phone stops.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import config, sysinfo

log = logging.getLogger("spa.bluetooth_in")
DEFAULTS = {"enabled": False, "name": "SpaCast", "music_only": True}
PAUSED_FLAG = Path("/dev/shm/spacast-bt-paused") if Path("/dev/shm").is_dir() else config.STATE_DIR / "bt-paused"
PAIR_SECONDS = 180


def settings() -> dict:
    return {**DEFAULTS, **(config.load_settings().get("bluetooth_in") or {})}


def save_settings(body: dict) -> dict:
    from .airplay_in import clean_name

    s = settings()
    for k in ("enabled", "music_only"):
        if k in body:
            s[k] = bool(body[k])
    if "name" in body:
        s["name"] = clean_name(body["name"])
    config.save_settings({"bluetooth_in": s})
    return s


def apply(s: dict | None = None) -> dict:
    s = s or settings()
    r = sysinfo.admin("bluetooth", "on", s["name"], timeout=90) if s["enabled"] else sysinfo.admin("bluetooth", "off", timeout=30)
    return {"ok": r.get("ok", False), "reboot": "REBOOT" in r.get("output", ""), "output": r.get("output", "")}


def _run(*cmd: str, timeout: float = 5) -> str:
    try:
        return subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def devices() -> list[dict]:
    """Paired phones, and which one is connected / playing."""
    if not shutil.which("bluetoothctl"):
        return []
    connected = set(re.findall(r"Device ((?:[0-9A-F]{2}:){5}[0-9A-F]{2})", _run("bluetoothctl", "devices", "Connected")))
    playing = playing_devices()
    out = []
    for mac, name in re.findall(r"Device ((?:[0-9A-F]{2}:){5}[0-9A-F]{2}) (.*)", _run("bluetoothctl", "devices", "Paired")):
        out.append({"mac": mac, "name": name.strip(), "connected": mac in connected, "playing": mac in playing})
    return out


def phone_pcms() -> dict[str, tuple[str, bool]]:
    """{MAC: (BlueALSA PCM path, running)} for connected phones (running = sound is coming in)."""
    if not shutil.which("bluealsa-cli"):
        return {}
    out = {}
    for pcm in _run("bluealsa-cli", "list-pcms").split():
        if "/a2dpsnk/" not in pcm:
            continue
        m = re.search(r"dev_([0-9A-F_]{17})", pcm)
        if m:
            out[m.group(1).replace("_", ":")] = (pcm, "Running: true" in _run("bluealsa-cli", "info", pcm))
    return out


def running_pcms() -> dict[str, str]:
    return {mac: pcm for mac, (pcm, run) in phone_pcms().items() if run}


def media_status(mac: str) -> str:
    """What the phone says over AVRCP: 'playing', 'paused', 'stopped'… or '' if it doesn't say.
    Music apps set this; notification sounds, keyboard clicks and alerts don't."""
    dev = "/org/bluez/hci0/dev_" + mac.replace(":", "_")
    for path in re.findall(re.escape(dev) + r"/player\d+", _run("busctl", "tree", "--list", "org.bluez")):
        out = _run("busctl", "get-property", "org.bluez", path, "org.bluez.MediaPlayer1", "Status")
        m = re.search(r'"(\w+)"', out)
        if m:
            return m.group(1).lower()
    return ""


def playing_devices(music_only: bool | None = None) -> set[str]:
    """Phones actually playing music to SpaCast (with Music only: AVRCP says 'playing')."""
    music_only = settings()["music_only"] if music_only is None else music_only
    return {mac for mac in running_pcms() if not music_only or media_status(mac) == "playing"}


def public() -> dict:
    s = settings()
    devs = devices() if s["enabled"] else []
    return {**s, "installed": bool(shutil.which("bluealsa-aplay")), "devices": devs,
            "playing": next((d["name"] for d in devs if d["playing"]), ""),
            "pairing_until": _pair_until if _pair_until > time.time() else 0}


_pair_until = 0.0


def open_pairing() -> dict:
    global _pair_until
    r = sysinfo.admin("bluetooth", "pair", str(PAIR_SECONDS), timeout=20)
    if not r.get("ok"):
        raise RuntimeError(r.get("output") or "Couldn't open pairing")
    _pair_until = time.time() + PAIR_SECONDS
    return public()


def forget(mac: str) -> None:
    r = sysinfo.admin("bluetooth", "forget", mac.upper(), timeout=20)
    if not r.get("ok"):
        raise RuntimeError(r.get("output") or "Couldn't forget it")


# ---- SpaCast music steps aside while a phone plays over Bluetooth ----
class Watcher:
    def __init__(self):
        self.was_playing = False
        self.trusted_at = 0.0
        self.muted: dict[str, bool] = {}

    def tick(self) -> None:
        from . import music

        if not settings()["enabled"]:
            return
        s = settings()
        phones = phone_pcms()
        status = {mac: media_status(mac) for mac in phones} if s["music_only"] else {}
        playing = {mac for mac, (_, run) in phones.items() if run and (not s["music_only"] or status[mac] == "playing")}
        # Music only: a connected phone stays muted until it says music is playing (AVRCP), so
        # its notification sounds, alerts and clicks stay silent.
        for mac, (pcm, _) in phones.items():
            want_mute = s["music_only"] and status.get(mac) != "playing"
            if self.muted.get(pcm) != want_mute:
                _run("bluealsa-cli", "mute", pcm, "on" if want_mute else "off")
                self.muted[pcm] = want_mute
        for pcm in list(self.muted):
            if pcm not in {p for p, _ in phones.values()}:
                self.muted.pop(pcm)
        now_playing = bool(playing)
        if now_playing and not self.was_playing:
            log.info("Bluetooth audio started: pausing SpaCast music")
            try:
                if music.status()["state"] == "play":
                    music.control("pause")
                    PAUSED_FLAG.touch()
            except Exception as e:
                log.info("pause: %s", e)
        elif self.was_playing and not now_playing and PAUSED_FLAG.exists():
            PAUSED_FLAG.unlink(missing_ok=True)
            try:
                music.control("play")
            except Exception as e:
                log.info("resume: %s", e)
        self.was_playing = now_playing
        # a phone paired during the window should reconnect later without asking: trust it
        if _pair_until and time.time() - self.trusted_at > 10 and time.time() < _pair_until + 60:
            self.trusted_at = time.time()
            sysinfo.admin("bluetooth", "trust-paired", timeout=20)

    def run(self) -> None:
        while True:
            try:
                self.tick()
            except Exception as e:
                log.warning("bluetooth: %s", e)
            time.sleep(0.5 if self.muted else 2)

    def start(self) -> None:
        threading.Thread(target=self.run, name="bluetooth-in", daemon=True).start()


watcher = Watcher()
