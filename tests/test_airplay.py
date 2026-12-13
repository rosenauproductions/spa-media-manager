import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from spa import airplay, outputs

CALLS = []
STATE = {"outputs": [
    {"id": 1, "name": "Living Room Sonos", "type": "AirPlay 2", "selected": False, "volume": 30},
    {"id": 0, "name": "Computer", "type": "ALSA", "selected": False, "volume": 50},
], "player": "stop"}


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj=None, code=200):
        body = json.dumps(obj).encode() if obj is not None else b""
        self.send_response(code if obj is not None else 204)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        CALLS.append(("GET", self.path))
        if self.path == "/api/outputs":
            return self._send({"outputs": STATE["outputs"]})
        if self.path == "/api/player":
            return self._send({"state": STATE["player"]})
        if self.path.startswith("/api/search"):
            return self._send({"tracks": {"items": [{"uri": "library:track:7"}]}})
        self._send({}, 404)

    def _body(self):
        n = int(self.headers.get("content-length") or 0)
        return json.loads(self.rfile.read(n)) if n else None

    def do_PUT(self):
        CALLS.append(("PUT", self.path, self._body()))
        self._send()

    def do_POST(self):
        CALLS.append(("POST", self.path, self._body()))
        STATE["player"] = "play"
        self._send({"count": 1})


@pytest.fixture(scope="module")
def stub():
    srv = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    old = airplay.API
    airplay.API = f"http://127.0.0.1:{srv.server_port}/api"
    yield
    airplay.API = old
    srv.shutdown()


def test_lists_only_airplay(stub):
    sp = airplay.speakers()
    assert [s["name"] for s in sp] == ["Living Room Sonos"]
    assert sp[0]["id"] == "1"


def test_output_manager_selects_and_starts(stub, monkeypatch):
    CALLS.clear()
    enabled = {}
    monkeypatch.setattr(outputs.config, "load_settings", lambda: {"outputs": {"jack": False, "sonos": [], "airplay": ["1"]}})
    monkeypatch.setattr(outputs.music, "status", lambda: {"state": "play", "outputs": [
        {"name": outputs.music.JACK_OUTPUT, "enabled": True},
        {"name": outputs.music.AIRPLAY_OUTPUT, "enabled": False}]})
    monkeypatch.setattr(outputs.music, "set_output", lambda n, e: enabled.__setitem__(n, e))
    m = outputs.OutputManager()
    m.apply_once()
    assert enabled == {outputs.music.JACK_OUTPUT: False, outputs.music.AIRPLAY_OUTPUT: True}
    assert ("PUT", "/api/outputs/set", {"outputs": ["1"]}) in CALLS
    assert any(c[0] == "POST" and "library%3Atrack%3A7" in c[1] for c in CALLS)
    assert m.last_error == ""


def test_offline_owntone_gives_friendly_error():
    old = airplay.API
    airplay.API = "http://127.0.0.1:9/api"
    try:
        with pytest.raises(airplay.AirPlayError, match="isn't running"):
            airplay.speakers()
    finally:
        airplay.API = old
