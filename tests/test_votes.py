from spa import music, votes


def _st(f, state="play"):
    return {"state": state, "song": {"file": f, "title": f, "artist": "A", "album": "B", "duration": 100, "stream": False}}


def test_history_and_skips(monkeypatch):
    skipped = []
    monkeypatch.setattr(music, "control", lambda a: skipped.append(a))
    monkeypatch.setattr(votes, "_favorites", lambda add, f: None)
    monkeypatch.setattr(music, "status", lambda: _st("x"))
    t = votes.Tracker()
    for f in ("a.mp3", "b.mp3", "c.mp3", "d.mp3", "e.mp3"):
        assert t.tick(_st(f)) == "recorded"
    assert t.tick(_st("e.mp3")) is None  # same song, nothing new
    assert [x["file"] for x in votes.history()] == ["e.mp3", "d.mp3", "c.mp3", "b.mp3"]

    votes.vote("n.mp3", "never", "chris")
    assert t.tick(_st("n.mp3")) == "skipped" and skipped == ["next"]
    t.chosen()                      # started on purpose: it plays
    t.last = None
    assert t.tick(_st("n.mp3")) == "recorded"

    votes.vote("l.mp3", "less")
    t.grace_until = 0
    t.rand = lambda: 0.1
    assert t.tick(_st("l.mp3")) == "skipped"
    t.last, t.rand = None, (lambda: 0.9)
    assert t.tick(_st("l.mp3")) == "recorded"

    votes.vote("l.mp3", None)
    assert votes.rating("l.mp3") is None
    assert votes.all_votes()["n.mp3"]["by"] == "chris"


def test_favorite_goes_to_playlist(monkeypatch):
    calls = []
    monkeypatch.setattr(votes, "_favorites", lambda add, f: calls.append((add, f)))
    monkeypatch.setattr(music, "status", lambda: _st("x"))
    votes.vote("f.mp3", "favorite")
    votes.vote("f.mp3", "less")
    assert calls == [(True, "f.mp3"), (False, "f.mp3")]


def test_rejects_streams_and_bad_votes():
    import pytest
    with pytest.raises(ValueError):
        votes.vote("http://radio/x", "never")
    with pytest.raises(ValueError):
        votes.vote("a.mp3", "love")
