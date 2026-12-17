from spa import bluetooth_in as bt, config

PHONE = "AA:BB:CC:11:22:33"
PCM = "/org/bluealsa/hci0/dev_AA_BB_CC_11_22_33/a2dpsnk/source"


def fake_run(state):
    def run(*cmd, timeout=5):
        state["calls"].append(cmd)
        if cmd[:2] == ("bluealsa-cli", "list-pcms"):
            return PCM + "\n" if state["connected"] else ""
        if cmd[:2] == ("bluealsa-cli", "info"):
            return f"Device: x\nRunning: {'true' if state['running'] else 'false'}\nMute: false\n"
        if cmd[:2] == ("busctl", "tree"):
            return "/org/bluez/hci0/dev_AA_BB_CC_11_22_33/player0\n"
        if cmd[:2] == ("busctl", "get-property"):
            return f's "{state["status"]}"\n'
        return ""
    return run


def test_music_only_mutes_notifications_and_pauses_spacast(monkeypatch):
    config.ensure_dirs()
    bt.save_settings({"enabled": True})
    assert bt.settings()["music_only"] is True
    st = {"calls": [], "connected": True, "running": True, "status": "stopped"}
    monkeypatch.setattr(bt, "_run", fake_run(st))
    monkeypatch.setattr(bt.shutil, "which", lambda c: "/usr/bin/" + c)
    music = []
    monkeypatch.setattr(bt.sysinfo, "admin", lambda *a, **k: {"ok": True})
    from spa import music as m
    monkeypatch.setattr(m, "status", lambda: {"state": "play"})
    monkeypatch.setattr(m, "control", lambda a: music.append(a))
    w = bt.Watcher()
    # a notification: stream open, phone not "playing" → muted, SpaCast keeps playing
    w.tick()
    assert ("bluealsa-cli", "mute", PCM, "on") in st["calls"] and music == []
    # music starts on the phone → unmuted, SpaCast pauses
    st["status"] = "playing"
    w.tick()
    assert ("bluealsa-cli", "mute", PCM, "off") in st["calls"] and music == ["pause"]
    # phone stops → SpaCast carries on
    st["running"], st["status"] = False, "paused"
    w.tick()
    assert music == ["pause", "play"]


def test_everything_mode_passes_all_sound(monkeypatch):
    config.ensure_dirs()
    bt.save_settings({"enabled": True, "music_only": False})
    st = {"calls": [], "connected": True, "running": True, "status": ""}
    monkeypatch.setattr(bt, "_run", fake_run(st))
    monkeypatch.setattr(bt.shutil, "which", lambda c: "/usr/bin/" + c)
    assert bt.playing_devices() == {PHONE}
