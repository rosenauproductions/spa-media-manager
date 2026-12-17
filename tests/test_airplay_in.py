from spa import airplay_in, config


def test_settings_default_music_and_validation():
    config.ensure_dirs()
    assert airplay_in.settings()["mode"] == "music"
    s = airplay_in.save_settings({"mode": "screen", "name": "Spa <Room> 1!"})
    assert s["mode"] == "screen" and s["name"] == "Spa Room 1"
    try:
        airplay_in.save_settings({"mode": "bogus"})
        assert False
    except ValueError:
        pass


def test_tracker_follows_uxplay_log(monkeypatch, tmp_path):
    config.ensure_dirs()
    monkeypatch.setattr(airplay_in, "DACP", tmp_path / "dacp")
    events = []
    monkeypatch.setattr(airplay_in, "pause_music", lambda: events.append("pause"))
    monkeypatch.setattr(airplay_in, "resume_music", lambda: events.append("resume"))
    airplay_in.save_settings({"mode": "screen"})
    t = airplay_in.Tracker()
    t.line("connection request from Chris's iPhone (iPhone15,2) with deviceID = AA:BB")
    (tmp_path / "dacp").write_text("x")
    assert airplay_in.state()["active"] and not airplay_in.screen_active()
    t.line("ct=8 spf=480 usingScreen=1 isMedia=0  audioFormat=0x1000000")
    assert airplay_in.screen_active() and airplay_in.state()["client"] == "Chris's iPhone"
    t.poll()
    assert airplay_in.screen_active()
    (tmp_path / "dacp").unlink()
    t.poll()
    assert not airplay_in.state()["active"] and events == ["pause", "resume"]
    # music-only mode never takes the screen
    airplay_in.save_settings({"mode": "music"})
    t.line("connection request from Mac (Mac14,2)")
    t.line("usingScreen=1")
    assert not airplay_in.screen_active()


def test_uxplay_command_hands_video_to_player():
    cmd = airplay_in.uxplay_cmd({"name": "SpaCast"})
    assert cmd[:3] == ["uxplay", "-n", "SpaCast"] and "-vrtp" in cmd and "-dacp" in cmd
    assert f"port={airplay_in.RTP_PORT}" in cmd[cmd.index("-vrtp") + 1]
    sdp = airplay_in.write_sdp().read_text()
    assert f"m=video {airplay_in.RTP_PORT} RTP/AVP 96" in sdp and "H264/90000" in sdp
