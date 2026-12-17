"""The SpaCast splash: shown from power-on, and whenever the screen player starts, stops or
restarts (updates, reboots, settings changes), so the TV never shows Linux text.

  python -m spa.splash --tga /lib/firmware/spacast-splash.tga   # boot logo (installer)
  python -m spa.splash --fb "Starting…"                         # draw on the screen now
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from . import idlescreen

BG = (14, 33, 37)  # one flat colour: the boot logo's border is filled with the top-left pixel


def render(w: int = 1280, h: int = 720, message: str = "", steps: list | None = None, progress: float | None = None,
           subtitle: str = "Music and Video") -> Image.Image:
    img = Image.new("RGB", (w, h), BG)
    s = h / 720
    glow = Image.new("L", (w, h), 0)
    up = steps is not None or progress is not None  # make room for the progress list
    ly, ty, sy, by = (.31, .52, .595, .67) if up else (.40, .66, .765, .83)
    r = int(260 * s)
    ImageDraw.Draw(glow).ellipse([w // 2 - r, int(h * ly) - r, w // 2 + r, int(h * ly) + r], fill=70)
    glow = glow.filter(ImageFilter.GaussianBlur(int(110 * s)))
    img.paste(Image.new("RGB", (w, h), (36, 96, 88)), (0, 0), glow)
    d = ImageDraw.Draw(img)
    try:
        logo = Image.open(idlescreen.logo_path()).convert("RGBA")
        logo.thumbnail((int(220 * s if up else 250 * s),) * 2)
        img.paste(logo, (w // 2 - logo.width // 2, int(h * ly) - logo.height // 2), logo)
    except OSError:
        pass
    d.text((w // 2, int(h * ty)), "SpaCast", font=idlescreen.font(int((64 if up else 76) * s), True), fill=idlescreen.WHITE, anchor="mm")
    d.text((w // 2, int(h * sy)), subtitle, font=idlescreen.font(int((26 if up else 30) * s)), fill=idlescreen.TEAL, anchor="mm")
    if progress is not None:
        bw, bh, y = int(460 * s), max(4, int(6 * s)), int(h * by)
        d.rounded_rectangle([w // 2 - bw // 2, y, w // 2 + bw // 2, y + bh], radius=bh // 2, fill=(32, 58, 62))
        fill = int(bw * max(0.0, min(1.0, progress)))
        if fill > bh:
            d.rounded_rectangle([w // 2 - bw // 2, y, w // 2 - bw // 2 + fill, y + bh], radius=bh // 2, fill=idlescreen.TEAL)
    if steps:
        # two tidy columns of "✓ Music player" lines under the bar
        f = idlescreen.font(int(17 * s))
        col_w, line_h = int(340 * s), int(28 * s)
        cols = 2 if len(steps) > 3 else 1
        per = -(-len(steps) // cols)
        x0 = w // 2 - (col_w * cols) // 2
        y0 = int(h * by) + int(26 * s)
        for i, (state, text) in enumerate(steps):
            x, y = x0 + (i // per) * col_w, y0 + (i % per) * line_h
            mark, colour = {"ok": ("✓", idlescreen.TEAL), "wait": ("○", idlescreen.MUTED), "warn": ("!", (232, 180, 90)), "off": ("–", (90, 110, 110)), "info": ("•", idlescreen.TEAL)}[state]
            d.text((x, y), mark, font=f, fill=colour)
            d.text((x + int(24 * s), y), text, font=f, fill=idlescreen.WHITE if state in ("ok", "info") else idlescreen.MUTED)
    elif message:
        d.text((w // 2, int(h * .88)), message, font=idlescreen.font(int(24 * s)), fill=idlescreen.MUTED, anchor="mm")
    return img


def render_edges(w: int = 1280, h: int = 720) -> Image.Image:
    """TV edge test: a bright frame on the very edge of the picture. Adjust until all of it shows."""
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    s = h / 720
    t = max(4, int(6 * s))
    d.rectangle([0, 0, w - 1, h - 1], outline=idlescreen.TEAL, width=t)
    L = int(70 * s)
    for cx, cy, dx, dy in ((0, 0, 1, 1), (w - 1, 0, -1, 1), (0, h - 1, 1, -1), (w - 1, h - 1, -1, -1)):
        d.line([(cx, cy), (cx + dx * L, cy + dy * L)], fill=idlescreen.WHITE, width=t)
        d.line([(cx + dx * L * 0.45, cy + dy * t), (cx + dx * t, cy + dy * t), (cx + dx * t, cy + dy * L * 0.45)], fill=idlescreen.WHITE, width=t)
    for i, (x, y, lab) in enumerate(((w // 2, int(30 * s), "▲ top"), (w // 2, h - int(30 * s), "▼ bottom"),
                                     (int(60 * s), h // 2, "◀ left"), (w - int(60 * s), h // 2, "right ▶"))):
        d.text((x, y), lab, font=idlescreen.font(int(22 * s)), fill=idlescreen.WHITE, anchor="mm")
    d.text((w // 2, h // 2 - int(26 * s)), "TV edges", font=idlescreen.font(int(46 * s), True), fill=idlescreen.WHITE, anchor="mm")
    d.text((w // 2, h // 2 + int(30 * s)), "Adjust until you can see the whole frame and all four corner arrows",
           font=idlescreen.font(int(22 * s)), fill=idlescreen.MUTED, anchor="mm")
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


def _screen_mode(fb_w: int, fb_h: int) -> tuple[int, int]:
    """The resolution the TV is showing: the Screen setting if one is chosen, else the framebuffer's."""
    try:
        from . import config

        res = (config.load_settings()["signage"].get("resolution") or "auto").split("@")[0]
        if res != "auto":
            w, h = (int(x) for x in res.split("x"))
            if w <= fb_w and h <= fb_h:
                return w, h
    except Exception:
        pass
    return fb_w, fb_h


def _fb_info(fb: str) -> tuple[int, int, int, int]:
    base = Path("/sys/class/graphics") / Path(fb).name
    w, h = (int(x) for x in (base / "virtual_size").read_text().strip().split(","))
    bpp = int((base / "bits_per_pixel").read_text())
    stride = int((base / "stride").read_text()) if (base / "stride").exists() else w * bpp // 8
    return w, h, bpp, stride


def to_framebuffer(message: str = "", fb: str = "/dev/fb0", img: Image.Image | None = None, out: str | None = None) -> bool:
    """Draw the splash straight on the HDMI screen (works whenever mpv isn't holding it).
    With out=, save the raw screen bytes to that file instead (for the shutdown screen)."""
    try:
        w, h, bpp, stride = _fb_info(fb)
    except (OSError, ValueError):
        return False
    # The framebuffer is sized for the boot mode (often 1080p), but the TV may be showing a
    # smaller mode set later (e.g. 720p): only the top-left part is visible then. Draw the
    # picture at the size that's actually on screen, in that corner.
    mw, mh = _screen_mode(w, h)
    pic = img.resize((mw, mh)) if img is not None else render(mw, mh, message)
    img = Image.new("RGB", (w, h), BG)
    img.paste(pic, (0, 0))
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
        with open(out or fb, "wb") as f:
            f.write(raw)
    except OSError:
        return False
    return True


MESSAGE_FILE = Path("/run/spacast-splash")


# ---- boot progress: what's starting, shown until the essentials are up ----
def _active(units: list[str]) -> dict:
    import subprocess

    try:
        out = subprocess.run(["systemctl", "is-active", *units], capture_output=True, text=True, timeout=4).stdout.split()
    except Exception:
        out = []
    return {u: (out[i] if i < len(out) else "unknown") for i, u in enumerate(units)}


def _enabled(unit: str) -> bool:
    import subprocess

    try:
        return subprocess.run(["systemctl", "is-enabled", "--quiet", unit], timeout=4).returncode == 0
    except Exception:
        return False


UPDATE_STATUS = Path("/run/spacast-update.json")


def update_status(path: Path | None = None) -> dict | None:
    """What update.sh / install.sh --update are doing right now, or None when no update is running.
    A file older than 30 minutes is a leftover from an update that died: ignore it."""
    f = path or UPDATE_STATUS
    try:
        if time.time() - f.stat().st_mtime > 1800:
            return None
        import json

        return json.loads(f.read_text() or "{}")
    except (OSError, ValueError):
        return None


def system_stats() -> dict:
    """CPU temperature, load and free memory for the update screen."""
    import os

    out: dict = {}
    try:
        out["temp"] = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
    except (OSError, ValueError):
        out["temp"] = None
    try:
        out["load"] = os.getloadavg()[0]
    except OSError:
        out["load"] = None
    try:
        info = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line)
        out["mem_mb"] = int(info["MemAvailable"].split()[0]) // 1024
    except (OSError, KeyError, ValueError):
        out["mem_mb"] = None
    return out


def _clip(text: str, n: int = 30) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def update_steps(st: dict, stats: dict, now: float | None = None) -> tuple[list, float]:
    """The update screen: what's happening (left) and how the Pi is coping (right)."""
    now = now or time.time()
    n, total = int(st.get("n") or 0), max(1, int(st.get("total") or 1))
    progress = max(0.03, min(0.97, n / total)) if n else 0.03
    spent = max(0, int(now - float(st.get("started") or now)))
    frm, to = st.get("from") or "", st.get("to") or ""
    left = [
        ("ok", f"Version {frm} → {to}" if frm and to else (f"From version {frm}" if frm else "Checking for changes")),
        ("ok" if st.get("changes") else "wait",
         f"{st['changes']} change{'s' if st['changes'] != 1 else ''} to apply" if st.get("changes") else "Downloading"),
        ("wait", _clip(f"Now: {re.sub(r'\s*\(.*?\)', '', st.get('step') or 'Starting')}", 25) + (f" ({n}/{total})" if n else "")),
    ]
    t, ld, mem = stats.get("temp"), stats.get("load"), stats.get("mem_mb")
    right = [
        ("info", f"Time {spent // 60}:{spent % 60:02d}"),
        ("warn" if t and t >= 75 else "info", f"CPU {t:.0f}°C · load {ld:.1f}" if t is not None and ld is not None else "CPU –"),
        ("warn" if mem is not None and mem < 80 else "info", f"Free memory {mem} MB" if mem is not None else "Free memory –"),
    ]
    return left + right, progress


def boot_steps(elapsed: float, state: dict | None = None) -> tuple[list, float, bool]:
    """Returns (steps, progress 0..1, done). Waits for network (up to 25 s), music and the web app."""
    from . import sysinfo

    spotify = "spa-spotify" if Path("/usr/local/bin/go-librespot").exists() else "raspotify"
    units = ["mpd", "spa-web", spotify, "owntone"]
    st = state if state is not None else _active(units)
    ips = sysinfo.ip_addresses()
    hs = sysinfo.hotspot_status() if not ips or ips == ["10.42.0.1"] else {"active": False, "wifi": None}
    if not hs.get("wifi") and ips:
        hs = sysinfo.hotspot_status()
    steps = [("ok", "Storage and settings")]
    if hs.get("active"):
        steps.append(("warn", "Hotspot on: join Wi-Fi “SpaCast”"))
        net_done = True
    elif ips:
        name = (hs.get("wifi") or "").removeprefix("netplan-wlan0-")
        steps.append(("ok", f"Wi-Fi {name} · {ips[0]}" if name else f"Network · {ips[0]}"))
        net_done = True
    else:
        net_done = elapsed > 25
        steps.append(("warn" if net_done else "wait", "No Wi-Fi yet (hotspot in ~2 min)" if net_done else "Connecting to Wi-Fi…"))
    def svc(unit, label, needed=True):
        a = st.get(unit, "unknown")
        if a == "active":
            return ("ok", label), True
        if not needed and not _enabled(unit):
            return ("off", label + " (off)"), True
        if a == "failed":
            return ("warn", label + " (problem)"), True
        return ("wait", label + "…"), not needed
    parts = [svc("mpd", "Music player"), svc("spa-web", "Admin page"),
             svc(spotify, "Spotify", needed=False), svc("owntone", "AirPlay speakers", needed=False)]
    steps += [p[0] for p in parts]
    steps.append(("wait", "Screen"))
    ready = [s for s, _ in steps if s in ("ok", "off", "warn")]
    done = net_done and all(p[1] for p in parts)
    return steps, len(ready) / len(steps), done


def boot(limit: float = 45, interval: float = 0.8) -> int:
    """Show startup progress on the TV, then return so the screen player can take over."""
    t0 = time.time()
    shown = 0.0
    while True:
        elapsed = time.time() - t0
        steps, prog, done = boot_steps(elapsed)
        shown = max(shown, prog)  # never go backwards
        if (done and elapsed > 3) or elapsed > limit:  # at least 3 s, so it can be read
            steps = [(("ok" if t == "Screen" else s), t) for s, t in steps]
            to_framebuffer(img=render(1280, 720, steps=steps, progress=1.0))
            return 0
        to_framebuffer(img=render(1280, 720, steps=steps, progress=shown))
        time.sleep(interval)


def _uptime() -> float:
    try:
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return 1e9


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
    ap.add_argument("--safe-fb", metavar="FILE", help="pre-draw the 'Safe to unplug' screen as raw framebuffer bytes")
    ap.add_argument("--boot", action="store_true", help="show startup progress until the essentials are up")
    a = ap.parse_args(argv)
    if a.tga:
        save_tga(Path(a.tga))
    if a.png:
        render(1920, 1080, "Starting…").save(a.png)
    if a.safe_fb:
        img = render(1280, 720, steps=[("ok", "SpaCast is off. Safe to unplug."), ("ok", "Plug back in to start again.")], progress=1.0)
        to_framebuffer(img=img, out=a.safe_fb)
    if a.boot:
        return boot()
    if a.fb is not None:
        if a.fb == "auto" and update_status():
            return 0  # the player is back in a moment with the update screen; the raw framebuffer
            #           picture can come out the wrong shape while the TV is between modes
        if a.fb == "auto" and _uptime() < 120 and not MESSAGE_FILE.exists():
            # just after the startup progress: keep showing it rather than jump to a plain splash
            steps, _, _ = boot_steps(999)
            to_framebuffer(img=render(1280, 720, steps=steps, progress=0.97))
        else:
            to_framebuffer(auto_message() if a.fb == "auto" else a.fb)
    return 0


if __name__ == "__main__":
    sys.exit(main())
