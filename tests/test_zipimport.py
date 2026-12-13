import io
import time
import zipfile

from spa import config, zipimport

EXT = {".mp3", ".flac"}


def make_zip(path, names):
    with zipfile.ZipFile(path, "w") as z:
        for n in names:
            z.writestr(n, b"x" * 100)


def wait(job):
    from spa import youtube
    for _ in range(100):
        j = next(x for x in youtube.jobs() if x["id"] == job["id"])
        if j["status"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError("zip job never finished")


def test_zip_keeps_artist_folders_and_blocks_escapes(tmp_path, monkeypatch):
    monkeypatch.setattr(zipimport.music, "update_library", lambda: None)
    z = tmp_path / "up.zip"
    make_zip(z, ["My Music/Enya/Watermark/01 Orinoco Flow.mp3", "My Music/Enya/Watermark/cover.jpg",
                 "My Music/Yanni/Live/02 Santorini.flac", "My Music/notes.txt",
                 "__MACOSX/My Music/._01.mp3", "../../evil.mp3", "My Music/../../../etc/x.mp3"])
    j = wait(zipimport.start(z, "Spa Songs.zip", EXT))
    assert j["status"] == "done", j
    m = config.MUSIC_DIR
    assert (m / "My Music/Enya/Watermark/01 Orinoco Flow.mp3").exists()
    assert (m / "My Music/Enya/Watermark/cover.jpg").exists()
    assert (m / "My Music/Yanni/Live/02 Santorini.flac").exists()
    assert not (m / "My Music/notes.txt").exists() and not (m / "__MACOSX").exists()
    assert not (m.parent / "evil.mp3").exists() and not list(m.parent.parent.glob("etc/x.mp3"))
    assert "2 song(s)" in j["message"] and not z.exists()
    # Same zip again: nothing duplicated
    make_zip(z, ["My Music/Enya/Watermark/01 Orinoco Flow.mp3"])
    j = wait(zipimport.start(z, "Spa Songs.zip", EXT))
    assert "already there" in j["message"]
    assert not (m / "My Music/Enya/Watermark/01 Orinoco Flow (2).mp3").exists()


def test_zip_without_wrapper_uses_zip_name(tmp_path, monkeypatch):
    monkeypatch.setattr(zipimport.music, "update_library", lambda: None)
    z = tmp_path / "b.zip"
    make_zip(z, ["Artist A/song.mp3", "Artist B/other.mp3"])
    j = wait(zipimport.start(z, "Relax Mix.zip", EXT))
    assert j["status"] == "done"
    assert (config.MUSIC_DIR / "Relax Mix/Artist A/song.mp3").exists()


def test_bad_zip_reports_error(tmp_path):
    z = tmp_path / "bad.zip"
    z.write_bytes(b"not a zip")
    j = wait(zipimport.start(z, "bad.zip", EXT))
    assert j["status"] == "error" and "valid zip" in j["message"]
