"""The SpaCast splash: shown from power-on, and whenever the screen player starts, stops or
restarts (updates, reboots, settings changes), so the TV never shows Linux text.

  python -m spa.splash --tga /lib/firmware/spacast-splash.tga   # boot logo (installer)
  python -m spa.splash --fb "Starting…"                         # draw on the screen now
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from . import idlescreen

BG = (14, 33, 37)  # one flat colour: the boot logo's border is filled with the top-left pixel


def render(w: int = 1280, h: int = 720, message: str = "") -> Image.Image:
    img = Image.new("RGB", (w, h), BG)
    s = h / 720
    glow = Image.new("L", (w, h), 0)
    r = int(260 * s)
    ImageDraw.Draw(glow).ellipse([w // 2 - r, int(h * .42) - r, w // 2 + r, int(h * .42) + r], fill=70)
    glow = glow.filter(ImageFilter.GaussianBlur(int(110 * s)))
    img.paste(Image.new("RGB", (w, h), (36, 96, 88)), (0, 0), glow)
    d = ImageDraw.Draw(img)
    try:
        logo = Image.open(idlescreen.logo_path()).convert("RGBA")
        logo.thumbnail((int(250 * s), int(250 * s)))
        img.paste(logo, (w // 2 - logo.width // 2, int(h * .40) - logo.height // 2), logo)
    except OSError:
        pass
    d.text((w // 2, int(h * .66)), "SpaCast", font=idlescreen.font(int(76 * s), True), fill=idlescreen.WHITE, anchor="mm")
    d.text((w // 2, int(h * .765)), "Music and Video", font=idlescreen.font(int(30 * s)), fill=idlescreen.TEAL, anchor="mm")
    if message:
        d.text((w // 2, int(h * .88)), message, font=idlescreen.font(int(24 * s)), fill=idlescreen.MUTED, anchor="mm")
    return img


def save_tga(dest: Path) -> Path:
    """The firmware boot logo: uncompressed 24-bit TGA, at most 224 colours, up to 1920x1080.
    720p so it fits any TV; on a bigger screen the border is filled with the same background."""
    img = render(1280, 720).quantize(colors=200, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).convert("RGB")
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, format="TGA", compression=None)
    return dest


def _rgb565(img: Image.Image) -> bytes:
    """RGB565 little-endian, the Pi framebuffer's usual 16-bit format (no numpy needed)."""
    r, g, b = img.split()
    high = ImageChops.add(r.point(lambda v: v & 0xF8), g.point(lambda v: v >> 5))
    low = ImageChops.add(g.point(lambda v: (v << 3) & 0xE0), b.point(lambda v: v >> 3))
    return Image.merge("LA", (low, high)).tobytes()


def _fb_info(fb: str) -> tuple[int, int, int, int]:
    base = Path("/sys/class/graphics") / Path(fb).name
    w, h = (int(x) for x in (base / "virtual_size").read_text().strip().split(","))
    bpp = int((base / "bits_per_pixel").read_text())
    stride = int((base / "stride").read_text()) if (base / "stride").exists() else w * bpp // 8
    return w, h, bpp, stride


def to_framebuffer(message: str = "", fb: str = "/dev/fb0") -> bool:
    """Draw the splash straight on the HDMI screen (works whenever mpv isn't holding it)."""
    try:
        w, h, bpp, stride = _fb_info(fb)
    except (OSError, ValueError):
        return False
    img = render(w, h, message)
    if bpp == 32:
        raw = img.convert("RGBX").tobytes("raw", "BGRX")
        row = w * 4
    elif bpp == 16:
        raw = _rgb565(img)
        row = w * 2
    else:
        return False
    if stride != row:
        raw = b"".join(raw[y * row:(y + 1) * row].ljust(stride, b"\0") for y in range(h))
    try:
        with open(fb, "wb") as f:
            f.write(raw)
    except OSError:
        return False
    return True


MESSAGE_FILE = Path("/run/spacast-splash")


def auto_message() -> str:
    """What's happening: the installer leaves a note while updating; otherwise ask systemd."""
    try:
        note = MESSAGE_FILE.read_text().strip()
        if note:
            return note
    except OSError:
        pass
    try:
        import subprocess

        state = subprocess.run(["systemctl", "is-system-running"], capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        state = ""
    return "Restarting…" if state == "stopping" else "Starting…"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tga")
    ap.add_argument("--png")
    ap.add_argument("--fb", nargs="?", const="", default=None, metavar="MESSAGE")
    a = ap.parse_args(argv)
    if a.tga:
        save_tga(Path(a.tga))
    if a.png:
        render(1920, 1080, "Starting…").save(a.png)
    if a.fb is not None:
        to_framebuffer(auto_message() if a.fb == "auto" else a.fb)
    return 0


if __name__ == "__main__":
    sys.exit(main())
