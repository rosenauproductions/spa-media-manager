from spa import config, music, player, spotify


def test_video_sound_off_by_default_and_per_video(monkeypatch):
    p = player.Player.__new__(player.Player)
    p.paused_for_video = None
    vid = {"kind": "video", "has_audio": True}
    assert not p.wants_sound(vid)                      # default: music only
    assert p.wants_sound(dict(vid, sound=True))        # turned on for this video
    config.save_settings({"signage": {"video_sound": True}})
    try:
        assert p.wants_sound(vid) and not p.wants_sound(dict(vid, sound=False))
        assert not p.wants_sound({"kind": "video", "has_audio": False})
        assert not p.wants_sound({"kind": "image"})
    finally:
        config.save_settings({"signage": {"video_sound": False}})


def test_music_pauses_and_resumes(monkeypatch):
    state = {"mpd": "play"}
    monkeypatch.setattr(music, "status", lambda: {"state": state["mpd"]})
    monkeypatch.setattr(music, "control", lambda a: state.__setitem__("mpd", "pause" if a == "pause" else "play"))
    monkeypatch.setattr(spotify, "status", lambda: None)
    p = player.Player.__new__(player.Player)
    p.paused_for_video = None
    p.pause_music()
    assert state["mpd"] == "pause"
    p.pause_music()  # a second video with sound: still paused, still remembered
    p.resume_music()
    assert state["mpd"] == "play" and p.paused_for_video is None
    # music that was already paused stays paused
    state["mpd"] = "pause"
    p.pause_music(); p.resume_music()
    assert state["mpd"] == "pause"
