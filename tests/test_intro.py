import time

from spa import config, intro, library


def _clean():
    config.ensure_dirs()
    config.save_settings({"signage": {"overscan": {"left": 0, "right": 0, "top": 0, "bottom": 0}}})
    for p in (intro.REQUEST, intro.BOOT_FLAG):
        if p.exists():
            p.unlink()


def test_settings_save_and_limits():
    _clean()
    s = intro.save({"title": "X" * 100, "size": 99, "hold": -3, "every_minutes": "30", "at_start": 0})
    assert len(s["title"]) == 40 and s["size"] == 70 and s["hold"] == 0
    assert s["every_minutes"] == 30 and s["at_start"] is False
    assert intro.settings()["url"] == "spacast.ashurose.com"
    intro.save({"title": "SpaCast", "size": 50, "hold": 4, "every_minutes": 0, "at_start": True})


def test_due(monkeypatch):
    _clean()
    with library.Store() as data:
        data["assets"].append({"id": "vid1", "kind": "video", "name": "Intro", "filename": "intro.mp4", "enabled": True})
    intro.save({"asset": "vid1", "at_start": True, "every_minutes": 0})
    due = intro.Due()
    if intro.BOOT_FLAG.exists():  # this machine has been up a while: that counts as not a power-on
        intro.BOOT_FLAG.unlink()
    assert due.why() == "power-on"
    due.played()
    assert due.why() is None
    time.sleep(0.01)
    intro.request()
    assert due.requested() and due.why() == "asked"
    due.played()
    intro.save({"every_minutes": 15})
    due.last -= 16 * 60
    assert due.why() == "repeat"
    intro.save({"asset": None, "every_minutes": 0})
    assert due.why() is None


def test_animation_timeline():
    _clean()
    s = intro.settings()
    a = intro.Animation(s, 1280, 720)
    assert a.case_h == 360
    assert a.case_x(0) < 0 and a.case_x(a.SLIDE) == a.home_x
    assert a.disc_frame(0.5) is None              # still inside
    assert a.disc_frame(a.SPIN_AT + a.SPINUP) is not None
    assert a.rpm(a.SPIN_AT + a.SPINUP + 0.5) == a.MAX_RPM
    assert a.disc_frame(a.inside_at + 0.1) is None  # back in the case
    assert a.case_x(a.length) < 0 and a.done(a.length)
    text = a.text(a.inside_at)
    for words in ("You are listening to", "SpaCast", "Video and Music System", "spacast.ashurose.com"):
        assert words in text
    assert a.text(a.length) == ""
    # everything fits on the screen
    assert a.text_x + 100 < 1280 and a.case_y >= 0 and a.case_y + a.case_h <= 720
    img = a.preview(5.5)
    assert img.size == (1280, 720)


class FakeMpv:
    def __init__(self):
        self.calls = []

    def command(self, *args, **kw):
        self.calls.append(args)
        return {"error": "success"}


def test_animation_draws_with_mpv():
    _clean()
    a = intro.Animation(intro.settings(), 1280, 720)
    m = FakeMpv()
    for t in (0.1, 0.6, 2.5, 5.0, a.inside_at + 1, a.length - 0.2, a.length):
        a.step(m, t)
    kinds = {c[0] for c in m.calls}
    assert {"overlay-add", "osd-overlay", "overlay-remove"} <= kinds
    assert all(c[2] >= 0 for c in m.calls if c[0] == "overlay-add")  # never off the left edge
    a.clear(m)


def test_cover_upload_and_reset():
    import io

    from PIL import Image

    _clean()
    buf = io.BytesIO()
    Image.new("RGB", (2000, 1500), (10, 200, 100)).save(buf, "PNG")
    p = intro.set_cover(buf.getvalue())
    assert p.exists() and intro.cover_path() == p and max(Image.open(p).size) == 1024
    intro.reset_cover()
    assert intro.cover_path() == intro.DEFAULT_COVER and intro.DEFAULT_COVER.exists()


def test_fade_layer_and_setting():
    from spa import player

    _clean()
    p = player.Player.__new__(player.Player)
    p.mpv = FakeMpv()
    p.cover_level = 0.0
    p.set_cover(1)
    p.set_cover(1)  # no repeat call
    p.set_cover(0)
    calls = [c for c in p.mpv.calls if c[0] == "osd-overlay"]
    assert len(calls) == 2 and "\\1a&H00&" in calls[0][3] and calls[1][2] == "none"
    assert p.wants_fade({}) is True
    assert p.wants_fade({"fade": False}) is False
    config.save_settings({"signage": {"fade": False}})
    assert p.wants_fade({}) is False and p.wants_fade({"fade": True}) is True
    config.save_settings({"signage": {"fade": True}})
    assert abs(p.time_left({}, True, 10, time.time() - 4) - 6) < 0.1
