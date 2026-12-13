from spa import config, player


class FakeMpv:
    def __init__(self):
        self.calls = []

    def command(self, *a):
        self.calls.append(a)
        if a[:2] == ("get_property", "osd-width"):
            return {"data": 1280}
        if a[:2] == ("get_property", "osd-height"):
            return {"data": 720}
        return {"error": "success"}


def test_logo_overlay_is_added_once_and_leaves_the_fps_meter_alone(monkeypatch):
    config.ensure_dirs()
    s = config.load_settings()
    s["branding"]["overlay"] = True
    config.save_settings(s)
    p = player.Player.__new__(player.Player)
    p.mpv, p.overlay_sig, p.overlay_check, p.stats_on, p.paused_for_video = FakeMpv(), "", 0.0, True, None
    for _ in range(5):
        p.update_overlay(force=True)
    adds = [c for c in p.mpv.calls if c[0] == "overlay-add"]
    assert len(adds) == 1
    assert not [c for c in p.mpv.calls if c[0] in ("overlay-remove", "osd-overlay")]
    assert p.stats_on


def test_startup_screen_shows_progress_in_mpv(monkeypatch, tmp_path):
    from spa import splash
    monkeypatch.setattr(player, "SPLASH_IMAGE", tmp_path / "s.png")
    monkeypatch.setattr(player, "BOOT_DONE", tmp_path / "done")
    monkeypatch.setattr(player.time, "sleep", lambda s: None)
    monkeypatch.setattr(splash, "_uptime", lambda: 20)
    calls = iter([([("wait", "Music player…")], 0.3, False), ([("ok", "Music player")], 1.0, True)])
    monkeypatch.setattr(splash, "boot_steps", lambda e: next(calls))
    clock = iter([0, 1, 5, 9, 9, 9])
    monkeypatch.setattr(player.time, "time", lambda: next(clock))
    p = player.Player.__new__(player.Player)
    p.mpv, p.stopping = FakeMpv(), False
    monkeypatch.setattr(p, "screen_size", lambda: "1280x720", raising=False)
    p.startup_screen()
    loads = [c for c in p.mpv.calls if c[0] == "loadfile"]
    assert len(loads) == 2 and (tmp_path / "done").exists()
    from PIL import Image
    assert Image.open(tmp_path / "s.png").size == (1280, 720)
    # a later start just shows the plain splash once
    p.mpv.calls.clear()
    p.startup_screen()
    assert len([c for c in p.mpv.calls if c[0] == "loadfile"]) == 1
