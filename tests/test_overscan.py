from spa import config, nowplaying, player


def test_safe_area_and_mpv_args():
    config.ensure_dirs()
    assert config.safe_area(1280, 720) == (0, 0, 1280, 720)
    config.save_settings({"signage": {"overscan": {"left": 5, "right": 5, "top": 2.5, "bottom": 2.5}}})
    assert config.safe_area(1280, 720) == (64, 18, 1152, 684)
    assert "--video-margin-ratio-left=0.0500" in player.mpv_args(config.load_settings())
    assert config.ass_pos(3) == "{\\an3\\pos(1204,690)}"
    config.save_settings({"signage": {"overscan": {"left": 99, "right": "x"}}})
    o = config.overscan()
    assert o["left"] == 0.15 and o["right"] == 0.0


def test_nowplaying_stays_inside(monkeypatch):
    config.ensure_dirs()
    config.save_settings({"signage": {"overscan": {"left": 5, "right": 5, "top": 5, "bottom": 5}}})
    s = nowplaying.settings()
    s.update(corner="bl", margin=0, backdrop=0)
    r = nowplaying.Renderer(dict(nowplaying.DEMO), s, 1280, 720)
    x, y = r.position()
    assert x >= 64 and y + r.h <= 720 - 36


def test_edge_test_api(monkeypatch):
    """Exercise the handler directly (the shared test users belong to test_web)."""
    from spa import web
    monkeypatch.setattr(web.sysinfo, "admin", lambda *a, **k: {"ok": True})
    web.signage_settings({"overscan": {"left": 3, "right": 3, "top": 2, "bottom": 2}, "edge_test": 60})
    assert config.load_settings()["signage"]["overscan"]["left"] == 3
    assert config.read_json(config.STATE_DIR / "edge-test.json", {})["until"] > 0


def test_music_output_named_after_real_card(monkeypatch):
    from spa import music, sysinfo
    monkeypatch.setattr(sysinfo, "current_audio_card", lambda: "vc4hdmi")
    monkeypatch.setattr(sysinfo, "audio_cards", lambda: [{"id": "Headphones", "label": "3.5 mm headphone jack"},
                                                         {"id": "vc4hdmi", "label": "HDMI (TV speakers)"}])
    assert music.output_label(music.JACK_OUTPUT) == "HDMI (TV speakers)"
    assert music.output_label("Sonos stream") == "Sonos"
