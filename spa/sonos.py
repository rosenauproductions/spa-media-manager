"""Sonos speakers: MPD publishes an MP3 stream; Sonos speakers are told to play it."""
from __future__ import annotations

import logging
import threading
import time

from . import config, music, sysinfo

log = logging.getLogger("spa.sonos")

try:
    import soco  # type: ignore
except ImportError:  # pragma: no cover
    soco = None

STREAM_PATH = "/spa.mp3"
_cache: dict[str, dict] = {}  # uid -> {"uid","name","ip"}
_cache_time = 0.0
_lock = threading.Lock()


class SonosError(Exception):
    pass


def _need():
    if soco is None:
        raise SonosError("Sonos support is not installed (pip install soco)")


def discover(force: bool = False) -> list[dict]:
    global _cache_time
    _need()
    with _lock:
        if force or time.time() - _cache_time > 300 or not _cache:
            found = soco.discover(timeout=4, allow_network_scan=True) or set()
            _cache.clear()
            for z in found:
                try:
                    _cache[z.uid] = {"uid": z.uid, "name": z.player_name, "ip": z.ip_address}
                except Exception as e:  # speaker went away mid-scan
                    log.warning("skipping speaker: %s", e)
            _cache_time = time.time()
        speakers = list(_cache.values())
    out = []
    for s in sorted(speakers, key=lambda s: s["name"]):
        info = dict(s)
        try:
            z = soco.SoCo(s["ip"])
            info["volume"] = z.volume
            info["playing_ours"] = is_playing_ours(z)
            info["state"] = z.get_current_transport_info().get("current_transport_state")
        except Exception as e:
            info["error"] = str(e)
        out.append(info)
    return out


def _zone(uid: str):
    _need()
    if uid not in _cache:
        discover(force=True)
    if uid not in _cache:
        raise SonosError("That Sonos speaker was not found on the network")
    return soco.SoCo(_cache[uid]["ip"])


def stream_url(zone) -> str:
    port = config.load_settings().get("sonos_stream_port", 8000)
    return f"http://{sysinfo.ip_for_peer(zone.ip_address)}:{port}{STREAM_PATH}"


def is_playing_ours(zone) -> bool:
    try:
        uri = zone.get_current_track_info().get("uri", "")
        state = zone.get_current_transport_info().get("current_transport_state")
        return STREAM_PATH in uri and state in ("PLAYING", "TRANSITIONING")
    except Exception:
        return False


def play(uid: str) -> None:
    z = _zone(uid)
    music.set_output(music.SONOS_OUTPUT, True)
    url = stream_url(z)
    # If the speaker is grouped, leave the group so it plays our stream.
    try:
        if z.group and z.group.coordinator.uid != z.uid:
            z.unjoin()
    except Exception:
        pass
    z.play_uri(url, title="SpaCast", force_radio=True)


def stop(uid: str) -> None:
    z = _zone(uid)
    if is_playing_ours(z):
        z.stop()


def set_volume(uid: str, volume: int) -> None:
    _zone(uid).volume = max(0, min(100, int(volume)))


def name_of(uid: str) -> str:
    return _cache.get(uid, {}).get("name", uid)
