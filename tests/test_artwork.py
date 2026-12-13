import io

from PIL import Image

from spa import artwork, config


def _jpg():
    b = io.BytesIO()
    Image.new("RGB", (50, 50), (200, 30, 30)).save(b, "JPEG")
    return b.getvalue()


def test_scoring_prefers_the_right_album():
    good = {"album": "Watermark (Remastered)", "artist": "Enya"}
    bad = {"album": "Shepherd Moons", "artist": "Enya"}
    assert artwork.score("Enya", "Watermark", good) > 0.8 > artwork.score("Enya", "Watermark", bad)
    assert artwork.score("Various Artists", "Celtic Odyssey", {"album": "Celtic Odyssey", "artist": "Someone"}) > 0.9


def test_local_first_and_force_local():
    folder = "Enya/Watermark"
    d = config.MUSIC_DIR / folder
    d.mkdir(parents=True, exist_ok=True)
    # an album that came with its own cover: local wins
    Image.new("RGB", (10, 10), (0, 0, 255)).save(d / "cover.jpg")
    assert artwork.best_cover(folder)[0] == "folder"
    # a matched cover never beats local art
    artwork._save_image(folder, _jpg(), "auto")
    assert artwork.best_cover(folder)[0] == "folder"
    # a cover you pick on purpose does, without touching your own file
    artwork.save_upload(folder, _jpg())
    assert artwork.best_cover(folder)[0] == "spacast"
    assert Image.open(d / "cover.jpg").getpixel((5, 5))[2] > 150
    # "Use local artwork" puts the album's own art back and locks it
    artwork.use_local(folder)
    assert not (d / artwork.OURS).exists()
    assert artwork.best_cover(folder)[0] == "folder"
    assert config.read_json(artwork.CACHE, {}).get(f"local:{folder}")
    # an album with no cover: SpaCast adds one; removing it stops retries
    folder2 = "Yanni/Live"
    d2 = config.MUSIC_DIR / folder2
    d2.mkdir(parents=True, exist_ok=True)
    artwork._save_image(folder2, _jpg(), "auto")
    assert artwork.best_cover(folder2)[0] == "spacast"
    assert "Removed" in artwork.undo(folder2) and not (d2 / artwork.OURS).exists()
    assert config.read_json(artwork.CACHE, {}).get(f"tried:{folder2}")


def test_refuses_outside_paths_and_foreign_urls():
    import pytest

    with pytest.raises(ValueError):
        artwork.save_upload("../../etc", _jpg())
    with pytest.raises(ValueError):
        artwork.save_from_url("Enya/Watermark", "http://evil.example/x.jpg")
