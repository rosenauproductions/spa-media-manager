import struct
from pathlib import Path

from PIL import Image

from spa import splash


def test_boot_logo_meets_firmware_rules(tmp_path):
    p = splash.save_tga(tmp_path / "s.tga")
    raw = p.read_bytes()
    assert raw[2] == 2 and raw[16] == 24          # uncompressed truecolour, 24-bit
    img = Image.open(p)
    assert img.size == (1280, 720) and len(img.getcolors(100000)) <= 224
    assert img.getpixel((0, 0)) == img.getpixel((1279, 719))  # flat border colour


def test_framebuffer_16_and_32_bit(tmp_path, monkeypatch):
    for bpp in (16, 32):
        fb = tmp_path / f"fb{bpp}"
        monkeypatch.setattr(splash, "_fb_info", lambda _fb, bpp=bpp: (64, 36, bpp, 64 * bpp // 8 + 8))
        assert splash.to_framebuffer("Hi", str(fb))
        data = fb.read_bytes()
        assert len(data) == 36 * (64 * bpp // 8 + 8)
        if bpp == 16:
            v = struct.unpack_from("<H", data, 0)[0]
            r, g, b = (v >> 11) << 3, ((v >> 5) & 63) << 2, (v & 31) << 3
        else:
            b, g, r = data[0], data[1], data[2]
        assert abs(r - splash.BG[0]) < 9 and abs(g - splash.BG[1]) < 9 and abs(b - splash.BG[2]) < 9
