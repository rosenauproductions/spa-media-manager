"""Spotify link parsing and the fall-back-to-local-music watcher, against a stub go-librespot."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from spa import spotify

ST = {"signed_in": True, "stopped": False, "paused": False, "pos": 1000, "down": False}
CALLS = []


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        body = json.dumps(obj).encode() if obj is not None else b""
        self.send_response(204 if obj is None else code)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/status":
            if not ST["signed_in"]:
                return self._send(None)
            return self._send({"username": "chris", "device_name": "SpaCast", "stopped": ST["stopped"],
                               "paused": ST["paused"], "volume": 50, "volume_steps": 100, "context_name": "Spa",
                               "track": None if ST["stopped"] else {"name": "Rain", "artist_names": ["A"], "position": ST["pos"], "duration": 200000}})
        if self.path == "/auth/code":
            return self._send({"url": "https://spotify.com/pair", "code": "ABCD", "expires_at": 0})
        self._send({})

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        CALLS.append((self.path, json.loads(self.rfile.read(n)) if n else None))
        if self.path == "/player/pause":
            ST["paused"] = True
        self._send({})


@pytest.fixture()
def stub(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(spotify, "API", f"http://127.0.0.1:{srv.server_port}")
    ST.update(signed_in=True, stopped=False, paused=False, pos=1000)
    CALLS.clear()
    started = []
    mpd = {"state": "pause"}
    monkeypatch.setattr(spotify.music, "status", lambda: {"state": mpd["state"], "queue_length": 3})
    monkeypatch.setattr(spotify.music, "control", lambda a: mpd.__setitem__("state", "play" if a == "play" else "pause"))
    monkeypatch.setattr(spotify, "start_local_music", lambda src: (started.append(src), mpd.__setitem__("state", "play"))[0] and "the music queue")
    yield {"started": started, "mpd": mpd}
    srv.shutdown()


def test_parse_link():
    assert spotify.parse_link("https://open.spotify.com/playlist/3kiQRgo4i0yy1QA12loAb2?si=abc") == "spotify:playlist:3kiQRgo4i0yy1QA12loAb2"
    assert spotify.parse_link("https://open.spotify.com/intl-de/album/1A2GTWGtFfWp7KSQTwWOyo") == "spotify:album:1A2GTWGtFfWp7KSQTwWOyo"
    assert spotify.parse_link("spotify:track:4uLU6hMCjMI75M1A2tKUQC") == "spotify:track:4uLU6hMCjMI75M1A2tKUQC"
    with pytest.raises(spotify.SpotifyError):
        spotify.parse_link("https://example.com/playlist/xyz")


def test_spotify_start_pauses_local_music(stub):
    w = spotify.Watcher()
    stub["mpd"]["state"] = "play"
    w.tick()
    assert w.mode == "spotify" and stub["mpd"]["state"] == "pause"


def test_frozen_playback_falls_back(stub, monkeypatch):
    w = spotify.Watcher()
    w.tick()  # starts tracking
    t = [1000.0]
    monkeypatch.setattr(spotify.time, "time", lambda: t[0])
    w.last_move, w.last_pos = 1000.0, 1000.0  # position never moves after this
    t[0] = 1000 + spotify.FREEZE_SECONDS + 1
    w.tick()
    assert stub["started"] == ["queue"]
    assert w.mode == "local" and "internet" in w.last_fallback["reason"]
    assert ("/player/pause", None) in CALLS


def test_signed_out_or_stopped_falls_back(stub):
    w = spotify.Watcher()
    w.tick()
    ST["signed_in"] = False
    w.tick()
    assert stub["started"] == ["queue"] and "signed out" in w.last_fallback["reason"]


def test_user_pause_is_not_a_failure(stub):
    w = spotify.Watcher()
    w.tick()
    ST["paused"] = True
    w.tick()
    ST["stopped"] = True
    w.tick()
    assert stub["started"] == [] and w.mode == "idle"


def test_daemon_down_falls_back(stub, monkeypatch):
    w = spotify.Watcher()
    w.tick()
    monkeypatch.setattr(spotify, "API", "http://127.0.0.1:9")
    w.tick()
    assert stub["started"] == ["queue"]


def test_fallback_can_be_turned_off(stub):
    spotify.config.save_settings({"spotify_fallback": {"enabled": False, "source": "queue"}})
    try:
        w = spotify.Watcher()
        w.tick()
        ST["stopped"] = True
        w.tick()
        assert stub["started"] == [] and w.last_fallback["started"] is None
    finally:
        spotify.config.save_settings({"spotify_fallback": {"enabled": True, "source": "queue"}})


def test_view_shows_pairing_code(stub):
    ST["signed_in"] = False
    v = spotify.view()
    assert v["available"] and not v["signed_in"] and v["auth"]["code"] == "ABCD"
