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
