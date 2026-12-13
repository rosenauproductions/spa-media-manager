import json
import os
import time

from spa import player, splash


class FakeMpv:
    def __init__(self):
        self.calls = []

    def command(self, *a, **k):
        self.calls.append(a)
        return {"error": "success"}


class FakeNP:
    def hide(self):
        pass


def test_update_status_reads_file_and_ignores_stale(tmp_path):
    f = tmp_path / "u.json"
    assert splash.update_status(f) is None
    f.write_text(json.dumps({"step": "Services", "n": 3, "total": 9}))
    assert splash.update_status(f)["step"] == "Services"
    old = time.time() - 3600
    os.utime(f, (old, old))
    assert splash.update_status(f) is None


def test_update_steps_show_progress_and_stats():
    st = {"started": 100, "from": "3b4bf5e", "to": "abc1234", "changes": 2, "step": "Setting up the app (Python packages)", "n": 3, "total": 6}
    steps, prog = splash.update_steps(st, {"temp": 61.2, "load": 2.34, "mem_mb": 412}, now=172)
    text = " | ".join(t for _, t in steps)
    assert "3b4bf5e → abc1234" in text and "2 changes" in text and "(3/6)" in text
    assert "Time 1:12" in text and "61°C" in text and "412 MB" in text
    assert abs(prog - 0.5) < 1e-6
    hot, _ = splash.update_steps({"n": 0}, {"temp": 80, "load": 1, "mem_mb": 50})
    assert [s for s, t in hot if "CPU" in t] == ["warn"] and [s for s, t in hot if "memory" in t] == ["warn"]
    splash.render(1280, 720, steps=steps, progress=prog, subtitle="Updating…")  # draws without error


def test_player_shows_update_screen_until_done(monkeypatch, tmp_path):
    monkeypatch.setattr(player, "SPLASH_IMAGE", tmp_path / "s.png")
    monkeypatch.setattr(player.time, "sleep", lambda s: None)
    states = iter([{"n": 1, "total": 4, "step": "Services"}, {"n": 1, "total": 4}, {"n": 3, "total": 4}, None])
    monkeypatch.setattr(splash, "update_status", lambda *a: next(states))
    p = player.Player.__new__(player.Player)
    p.mpv, p.stopping, p.overlay_sig, p.idle_sig, p.nowplaying = FakeMpv(), False, "", "x", FakeNP()
    monkeypatch.setattr(p, "screen_size", lambda: "1280x720", raising=False)
    assert p.update_screen() is True
    assert len([c for c in p.mpv.calls if c[0] == "loadfile"]) == 2
    assert p.idle_sig == ""
    monkeypatch.setattr(splash, "update_status", lambda *a: None)
    assert p.update_screen() is False
