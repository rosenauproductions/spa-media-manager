from spa import autoplay, music, spotify


def test_starts_once_and_leaves_playing_music_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(autoplay, "FLAG", tmp_path / "flag")
    started = []
    monkeypatch.setattr(spotify, "start_local_music", lambda src: started.append(src) or "x")
    monkeypatch.setattr(music, "status", lambda: {"state": "pause"})
    assert autoplay.run_once() == "x" and started == ["queue"]
    assert autoplay.run_once() is None            # once per boot
    (tmp_path / "flag").unlink()
    monkeypatch.setattr(music, "status", lambda: {"state": "play"})
    assert autoplay.run_once() is None and len(started) == 1
    autoplay.save({"enabled": False})
    (tmp_path / "flag").unlink()
    assert autoplay.run_once() is None
    import pytest
    with pytest.raises(ValueError):
        autoplay.save({"source": "nope"})
