"""AirPlay speakers (Sonos, HomePod, AirPlay TVs …) through OwnTone.

MPD writes the music into a pipe (its "AirPlay stream" output); OwnTone reads that pipe
and plays it to whichever AirPlay speakers are selected. OwnTone's API listens on
localhost only, so only SpaCast controls it.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

API = os.environ.get("SPA_OWNTONE", "http://127.0.0.1:3689/api")


class AirPlayError(Exception):
    pass


def _call(method: str, path: str, body: dict | None = None, timeout: float = 5):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raise AirPlayError(f"AirPlay service error {e.code}") from e
    except (urllib.error.URLError, OSError) as e:
        raise AirPlayError("The AirPlay service (OwnTone) isn't running. Run Update while online to install it.") from e


def speakers() -> list[dict]:
    outs = (_call("GET", "/outputs") or {}).get("outputs", [])
    return [
        {
            "id": str(o["id"]),
            "name": o.get("name", "?"),
            "type": o.get("type", ""),
            "selected": bool(o.get("selected")),
            "volume": int(o.get("volume") or 0),
            "needs_pin": bool(o.get("requires_auth") or o.get("needs_auth_key")),
        }
        for o in outs
        if str(o.get("type", "")).lower().startswith("airplay")
    ]


def select(ids: list[str]) -> None:
    """Exactly these AirPlay speakers get the music."""
    _call("PUT", "/outputs/set", {"outputs": [str(i) for i in ids]})


def set_volume(output_id: str, volume: int) -> None:
    _call("PUT", f"/outputs/{output_id}", {"volume": max(0, min(100, int(volume)))})


def send_pin(output_id: str, pin: str) -> None:
    """Some AirPlay devices (Apple TV) show a PIN the first time."""
    _call("PUT", f"/outputs/{output_id}", {"pin": pin, "selected": True})


def player_state() -> str:
    return (_call("GET", "/player") or {}).get("state", "stop")


def start_pipe() -> None:
    """Start the SpaCast pipe (OwnTone usually autostarts it as soon as music flows)."""
    if player_state() == "play":
        return
    res = _call("GET", "/search?type=tracks&expression=" + urllib.request.quote("data_kind is pipe")) or {}
    items = (res.get("tracks") or {}).get("items") or []
    if items:
        _call("POST", "/queue/items/add?clear=true&playback=start&uris=" + urllib.request.quote(items[0]["uri"]))


def stop() -> None:
    try:
        _call("PUT", "/player/stop")
    except AirPlayError:
        pass
