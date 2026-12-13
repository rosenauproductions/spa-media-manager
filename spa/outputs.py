"""Keeps the chosen primary speakers in step with the music player.

Settings["outputs"] = {"jack": bool, "sonos": [speaker uids], "airplay": [OwnTone output ids]}.
When music starts, the chosen Sonos speakers are told to play the stream; when it stops, they stop.
"""
from __future__ import annotations

import logging
import threading
import time

from . import airplay, config, music, sonos

log = logging.getLogger("spa.outputs")


class OutputManager:
    def __init__(self, interval: float = 3):
        self.interval = interval
        self.last_state = None
        self.last_targets: tuple = ()
        self.last_error = ""
        self.last_airplay: tuple = ()
        self._wake = threading.Event()

    def poke(self) -> None:
        """Re-apply now (called after settings change)."""
        self.last_targets = ("__changed__",)
        self.last_airplay = ("__changed__",)
        self._wake.set()

    def apply_once(self) -> None:
        out = config.load_settings()["outputs"]
        jack = bool(out.get("jack", True))
        targets = tuple(out.get("sonos") or [])
        ap = tuple(sorted(out.get("airplay") or []))
        if not jack and not targets and not ap:
            jack = True  # never leave music with nowhere to go
        st = music.status()
        names = {o["name"]: o["enabled"] for o in st["outputs"]}
        if music.JACK_OUTPUT in names and names[music.JACK_OUTPUT] != jack:
            music.set_output(music.JACK_OUTPUT, jack)
        if music.SONOS_OUTPUT in names and names[music.SONOS_OUTPUT] != bool(targets):
            music.set_output(music.SONOS_OUTPUT, bool(targets))
        if music.AIRPLAY_OUTPUT in names and names[music.AIRPLAY_OUTPUT] != bool(ap):
            music.set_output(music.AIRPLAY_OUTPUT, bool(ap))
        self._sync_airplay(ap, st["state"] == "play")

        playing = st["state"] == "play"
        changed = targets != self.last_targets
        if playing and (self.last_state != "play" or changed):
            for uid in targets:
                try:
                    sonos.play(uid)
                except Exception as e:
                    self.last_error = f"{sonos.name_of(uid)}: {e}"
                    log.warning("sonos play failed: %s", self.last_error)
        if changed and self.last_targets and self.last_targets != ("__changed__",):
            for uid in set(self.last_targets) - set(targets):
                try:
                    sonos.stop(uid)
                except Exception:
                    pass
        if not playing and self.last_state == "play":
            for uid in targets:
                try:
                    sonos.stop(uid)
                except Exception:
                    pass
        self.last_state = st["state"]
        self.last_targets = targets

    def _sync_airplay(self, ap: tuple, playing: bool) -> None:
        if not ap and not self.last_airplay:
            return
        try:
            if ap != self.last_airplay:
                airplay.select(list(ap))
                if not ap:
                    airplay.stop()
            if ap and playing:
                airplay.start_pipe()
            self.last_airplay = ap
        except airplay.AirPlayError as e:
            self.last_error = f"AirPlay: {e}"

    def run(self) -> None:
        while True:
            try:
                self.apply_once()
            except Exception as e:  # MPD restarting, network blips, etc.
                log.debug("output manager: %s", e)
            self._wake.wait(self.interval)
            self._wake.clear()

    def start(self) -> None:
        threading.Thread(target=self.run, daemon=True, name="outputs").start()


manager = OutputManager()
