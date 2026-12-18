import time

from spa import alwaysplay, config, music


class FakeConn:
    def __init__(self, st):
        self.st = st

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def status(self):
        return {"repeat": "1" if self.st["repeat"] else "0", "consume": "1" if self.st["consume"] else "0", "single": "0",
                "random": "1" if self.st["random"] else "0"}

    def repeat(self, v):
        self.st["repeat"] = bool(v)

    def consume(self, v):
        self.st["consume"] = bool(v)

    def single(self, v):
        pass

    def random(self, v):
        self.st["random"] = bool(v)


def setup(monkeypatch, state="stop", queue=5, broken=False):
    config.ensure_dirs()
    for p in (alwaysplay.USER_PAUSE, alwaysplay.STATUS, alwaysplay.VIDEO_SOUND_FLAG):
        p.unlink(missing_ok=True)
    st = {"state": state, "repeat": False, "consume": True, "random": False, "elapsed": 1.0, "plays": 0}

    def status():
        return {"state": st["state"], "volume": 60, "elapsed": st["elapsed"], "duration": 200, "random": st["random"],
                "repeat": st["repeat"], "queue_length": queue, "song": {"file": "a.mp3", "title": "Song A", "stream": False},
                "outputs": [{"id": 0, "name": "x", "label": "HDMI", "enabled": True}]}

    def control(action):
        if action == "play" and not broken:
            st["state"] = "play"
            st["plays"] += 1

    monkeypatch.setattr(music, "status", status)
    monkeypatch.setattr(music, "control", control)
    monkeypatch.setattr(music, "mpd", lambda: FakeConn(st))
    monkeypatch.setattr("spa.sleep.awake", lambda *a, **k: True)
    monkeypatch.setattr("spa.recovery.note", lambda *a, **k: None)
    return st


def test_off_does_nothing(monkeypatch):
    st = setup(monkeypatch)
    alwaysplay.save({"enabled": False})
    r = alwaysplay.Checker().check(settle=0)
    assert r["state"] == "off" and st["plays"] == 0


def test_starts_music_and_loops(monkeypatch):
    st = setup(monkeypatch)
    alwaysplay.save({"enabled": True, "random": True, "pause_minutes": 10})
    r = alwaysplay.Checker().check(settle=0)
    assert r["ok"] and r["state"] == "playing" and st["plays"] == 1
    assert st["repeat"] and not st["consume"] and st["random"]
    assert alwaysplay.status()["last_fix"] == "pressed play"


def test_respects_user_pause(monkeypatch):
    st = setup(monkeypatch, state="pause")
    alwaysplay.save({"enabled": True, "pause_minutes": 10})
    alwaysplay.user_paused(True)
    c = alwaysplay.Checker()
    r = c.check(settle=0)
    assert r["state"] == "resting" and st["plays"] == 0 and "10 min" in r["message"]
    alwaysplay.USER_PAUSE.write_text(str(time.time() - 11 * 60))  # 11 minutes later
    r = c.check(settle=0)
    assert r["state"] == "playing" and st["plays"] == 1


def test_video_sound_and_stuck(monkeypatch):
    st = setup(monkeypatch, state="play")
    alwaysplay.save({"enabled": True})
    alwaysplay.VIDEO_SOUND_FLAG.touch()
    c = alwaysplay.Checker()
    assert c.check(settle=0)["state"] == "resting"
    alwaysplay.VIDEO_SOUND_FLAG.unlink()
    assert c.check(settle=0)["state"] == "playing"
    c.check(settle=0)
    r = c.check(settle=0)  # the time hasn't moved for 3 checks
    assert r["state"] == "stuck" and r["ok"] is False


def test_wont_start_reports(monkeypatch):
    setup(monkeypatch, broken=True)
    alwaysplay.save({"enabled": True})
    r = alwaysplay.Checker().check(settle=0)
    assert r["ok"] is False and r["state"] == "stopped"
    alwaysplay.save({"enabled": False})
