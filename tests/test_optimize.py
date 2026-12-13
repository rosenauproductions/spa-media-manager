import shutil
import subprocess

import pytest

from spa import config, library, media_tools, optimize

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def test_makes_pi_copies_per_resolution(tmp_path):
    config.ensure_dirs()
    src = config.SIGNAGE_DIR / "clip60.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=60:duration=2",
                    "-f", "lavfi", "-i", "sine=duration=2", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv444p", str(src)], check=True)
    a = media_tools.register_asset(src)
    info = media_tools.probe(src)
    with library.Store() as d:
        for x in d["assets"]:
            if x["id"] == a["id"]:
                x.update(info)
                a = x
    for size in ("1280x720", "1920x1080"):
        optimize._encode(a, size)
    a = next(x for x in library.load()["assets"] if x["id"] == a["id"])
    for size in ("1280x720", "1920x1080"):
        v = a["variants"][size]
        p = library.variants_dir(a["id"]) / v["file"]
        got = media_tools.probe(p)
        assert got["codec"] == "h264" and got["pix_fmt"] == "yuv420p"
        assert got["fps"] <= 30.5            # 60 fps halved
        assert (got["width"], got["height"]) == (1280, 720)  # never upscaled
        assert got["has_audio"]               # sound kept for "video sound on"
    # the player picks the copy that matches the screen, else the original
    assert library.play_path(a, "1280x720").parent == library.variants_dir(a["id"])
    assert library.play_path(a, "3840x2160") == library.asset_path(a)
    st = optimize.status()
    assert st["sizes"]["1280x720"]["ready"] >= 1


def test_perfect_original_is_not_copied():
    a = {"id": "x", "codec": "h264", "pix_fmt": "yuv420p", "width": 1920, "height": 1080, "fps": 30, "bitrate": 9_000_000}
    assert optimize.fits(a, 1920, 1080)
    assert not optimize.fits(dict(a, fps=60), 1920, 1080)
    assert not optimize.fits(a, 1280, 720)
