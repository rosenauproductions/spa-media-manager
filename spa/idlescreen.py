"""The picture shown on the TV when there's nothing to play: logo + how to connect.

Three versions:
  - hotspot on:     step-by-step "join this Wi-Fi, open this address" with QR codes
  - first setup:    same address, plus "create your admin account"
  - normal:         the address to manage SpaCast, with a QR code
"""
from __future__ import annotations

import socket
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config

W, H = 1920, 1080
TEAL = (94, 196, 176)
WHITE = (236, 245, 242)
MUTED = (150, 178, 175)
CARD = (22, 40, 44)
LOGO_DIR = config.DATA_DIR / "branding"
DEFAULT_LOGO = Path(__file__).parent / "static" / "icons" / "icon-512.png"
HOTSPOT_IP = "10.42.0.1"

FONT_DIRS = ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", "/usr/share/fonts/TTF"]


def font(size: int, bold: bool = False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for d in FONT_DIRS:
        p = Path(d) / name
        if p.exists():
            return ImageFont.truetype(str(p), size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def logo_path() -> Path:
    for name in ("logo.png", "logo.jpg", "logo.jpeg", "logo.webp"):
        p = LOGO_DIR / name
        if p.exists():
            return p
    return DEFAULT_LOGO


def qr(data: str, size: int) -> Image.Image | None:
    try:
        import qrcode  # type: ignore
    except ImportError:
        return None
    q = qrcode.QRCode(border=2, box_size=10)
    q.add_data(data)
    q.make(fit=True)
    img = q.make_image(fill_color="black", back_color="white").convert("RGB")
    return img.resize((size, size), Image.NEAREST)


def wifi_qr_text(ssid: str, password: str) -> str:
    esc = lambda s: "".join("\\" + c if c in '\\;,:"' else c for c in s)  # noqa: E731
    return f"WIFI:T:WPA;S:{esc(ssid)};P:{esc(password)};;"


def _background() -> Image.Image:
    img = Image.new("RGB", (W, H))
    px = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        px.line([(0, y), (W, y)], fill=(int(12 + 10 * t), int(38 - 14 * t), int(42 - 14 * t)))
    # soft glow behind the logo
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).ellipse([200, 200, 900, 900], fill=90)
    glow = glow.filter(ImageFilter.GaussianBlur(160))
    img.paste(Image.new("RGB", (W, H), (40, 110, 100)), (0, 0), glow)
    return img


def _rounded(img: Image.Image, box, radius: int, fill) -> None:
    ImageDraw.Draw(img).rounded_rectangle(box, radius=radius, fill=fill)


def render(info: dict, dest: Path) -> Path:
    """info: {"ips": [...], "hostname": str, "hotspot": bool, "ssid": str, "wifi_password": str,
              "setup": bool, "network": bool, "label": str}"""
    img = _background()
    d = ImageDraw.Draw(img)

    # ---- left: logo, name ----
    try:
        logo = Image.open(logo_path()).convert("RGBA")
        logo.thumbnail((440, 440))
        img.paste(logo, (550 - logo.width // 2, 300 - logo.height // 2 + 40), logo)
    except OSError:
        pass
    d.text((550, 640), "SpaCast", font=font(110, True), fill=WHITE, anchor="mm")
    d.text((550, 730), "Music and Video", font=font(44), fill=TEAL, anchor="mm")
    if info.get("label"):
        d.text((550, 980), info["label"], font=font(28), fill=MUTED, anchor="mm")

    # ---- right: how to connect ----
    x0, y0, x1, y1 = 1060, 120, 1820, 960
    _rounded(img, (x0, y0, x1, y1), 36, CARD)
    cx = x0 + 50
    host = info.get("hostname") or "spacast"
    ips = info.get("ips") or []

    if info.get("hotspot"):
        d.text((cx, y0 + 50), "Set up SpaCast", font=font(54, True), fill=WHITE)
        d.text((cx, y0 + 130), "1. Join this Wi-Fi:", font=font(34), fill=MUTED)
        d.text((cx + 40, y0 + 180), info.get("ssid", "SpaCast")[:16], font=font(48, True), fill=TEAL)
        d.text((cx + 40, y0 + 250), "Password:", font=font(32), fill=MUTED)
        d.text((cx + 40, y0 + 290), info.get("wifi_password", "")[:18], font=font(36, True), fill=WHITE)
        q1 = qr(wifi_qr_text(info.get("ssid", ""), info.get("wifi_password", "")), 190)
        if q1:
            img.paste(q1, (x1 - 230, y0 + 120))
        d.text((cx, y0 + 380), "2. Then open:", font=font(34), fill=MUTED)
        d.text((cx, y0 + 430), f"http://{HOTSPOT_IP}", font=font(44, True), fill=TEAL)
        q2 = qr(f"http://{HOTSPOT_IP}", 190)
        if q2:
            img.paste(q2, (x1 - 230, y0 + 390))
        step3 = "3. Create your admin account, then pick" if info.get("setup") else "3. Log in, then go to Admin → Wi-Fi"
        d.text((cx, y0 + 640), step3, font=font(34), fill=MUTED)
        d.text((cx + 40, y0 + 690), "your Wi-Fi in Admin → Wi-Fi & remote." if info.get("setup")
               else "& remote to join this location's Wi-Fi.", font=font(34), fill=MUTED)
        d.text((cx, y1 - 70), "Scan the codes with your phone camera.", font=font(28), fill=MUTED)
    elif info.get("network") and ips:
        url = f"http://{host}.local"
        d.text((cx, y0 + 50), "Welcome!" if info.get("setup") else "Manage SpaCast", font=font(54, True), fill=WHITE)
        d.text((cx, y0 + 140), "On a phone or computer, open:", font=font(32), fill=MUTED)
        d.text((cx, y0 + 195), url, font=font(56, True), fill=TEAL)
        d.text((cx, y0 + 275), f"or  http://{ips[0]}", font=font(40), fill=WHITE)
        q = qr(f"http://{ips[0]}", 300)
        if q:
            img.paste(q, (cx, y0 + 360))
        d.text((cx + 340, y0 + 400), "Scan with your", font=font(32), fill=MUTED)
        d.text((cx + 340, y0 + 445), "phone camera.", font=font(32), fill=MUTED)
        if info.get("setup"):
            d.text((cx, y0 + 700), "First time here? The page will ask you", font=font(32), fill=WHITE)
            d.text((cx, y0 + 745), "to create the admin account.", font=font(32), fill=WHITE)
        else:
            d.text((cx, y0 + 700), "Add videos and pictures in the Screen tab.", font=font(32), fill=WHITE)
            d.text((cx, y0 + 745), "Music plays from the Music tab.", font=font(32), fill=MUTED)
    else:
        d.text((cx, y0 + 50), "Connecting…", font=font(54, True), fill=WHITE)
        d.text((cx, y0 + 150), "No network yet.", font=font(36), fill=MUTED)
        d.text((cx, y0 + 220), "If none turns up, SpaCast makes its own", font=font(34), fill=WHITE)
        d.text((cx, y0 + 270), f"Wi-Fi “{info.get('ssid', 'SpaCast')}” in about 2 minutes,", font=font(34), fill=WHITE)
        d.text((cx, y0 + 320), "and this screen will show how to join it.", font=font(34), fill=WHITE)

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp.png")
    img.save(tmp, "PNG")
    tmp.replace(dest)
    return dest


def gather(label: str = "") -> dict:
    """Collect what the screen should say right now."""
    from . import auth, sysinfo

    s = config.load_settings()
    hs = sysinfo.hotspot_status()
    ips = [i for i in sysinfo.ip_addresses() if not (hs.get("active") and i == HOTSPOT_IP)]
    return {
        "ips": ips,
        "hostname": socket.gethostname(),
        "hotspot": bool(hs.get("active")),
        "ssid": s["hotspot"]["ssid"],
        "wifi_password": s["hotspot"]["password"],
        "setup": not auth.users(),
        "network": bool(ips),
        "label": label,
    }
