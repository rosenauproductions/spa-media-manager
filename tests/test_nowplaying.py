import time

from spa import config, nowplaying


class FakeMpv:
    def __init__(self):
        self.calls = []

    def command(self, *a, timeout=5):
        self.calls.append(a)
        if a[:2] == ("get_property", "osd-width"):
            return {"data": 1280, "error": "success"}
        if a[:2] == ("get_property", "osd-height"):
            return {"data": 720, "error": "success"}
        return {"error": "success"}


class FakePlayer:
    def __init__(self):
        self.mpv = FakeMpv()
        self.idle_sig = ""


def test_overlay_plays_through_and_hides(monkeypatch):
    song = {"id": "mpd:a.mp3", "title": "Rain", "artist": "Calm", "album": "X", "elapsed": 1.0, "duration": 100.0, "source": "music"}
    cur = {"song": song}
    monkeypatch.setattr(nowplaying, "current_song", lambda: cur["song"])
    monkeypatch.setattr(nowplaying, "load_art", lambda s: None)
    config.save_settings({"nowplaying": {"enabled": True, "spin_seconds": 1, "hold_seconds": 0}})
    clock = [1000.0]
    monkeypatch.setattr(nowplaying.time, "time", lambda: clock[0])
    p = FakePlayer()
    ov = nowplaying.Overlay(p)
    ov.tick()
    adds = [c for c in p.mpv.calls if c[0] == "overlay-add"]
    assert adds and adds[-1][1] == nowplaying.OVERLAY_ID and adds[-1][6] == "bgra"
    w, h = adds[-1][7], adds[-1][8]
    x, y = adds[-1][2], adds[-1][3]
    assert x >= 0 and y + h <= 720 and x + w <= 1280  # inside the screen, bottom-left by default
    # run the whole animation: in, out, spin 1 s, back in, hold 0, fade out
    for _ in range(80):
        clock[0] += 0.1
        ov.tick()
    assert ("overlay-remove", nowplaying.OVERLAY_ID) in p.mpv.calls and ov.renderer is None
    # a new song starts it again
    cur["song"] = dict(song, id="mpd:b.mp3", title="Waves")
    n = len(p.mpv.calls)
    ov.tick()
    assert any(c[0] == "overlay-add" for c in p.mpv.calls[n:])
    # turning it off hides it
    config.save_settings({"nowplaying": {"enabled": False}})
    ov.tick()
    assert p.mpv.calls[-1] == ("overlay-remove", nowplaying.OVERLAY_ID)


def test_preview_renders():
    data = nowplaying.preview_png(None, "spin", dict(nowplaying.DEMO))
    assert data[:2] == b"\xff\xd8" and len(data) > 5000
