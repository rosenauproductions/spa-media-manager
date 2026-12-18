"""Brand intro: play a chosen video with the SpaCast "CD" animation on top, let the video play to
its end, then go back to the normal screen (and the now-playing CD for the music).

On top of the video: the screen dims, a big CD case (half the screen high, with the intro cover
art) slides in from the left, the CD comes out, spins up to full speed and goes back in, while
"You are listening to / SpaCast / Video and Music System / spacast.ashurose.com" fades in beside
it. Then the case slides away and the video plays on.

It is drawn live, so any video works and nothing is re-encoded:
  - the case is one bitmap (mpv overlay-add id 5), only moved while it slides
  - the disc is a second bitmap (id 7): just the part outside the case, rotations pre-drawn
  - the dim backdrop and the text are ASS (osd-overlay id 6)
The video itself keeps using the hardware decoder.
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from PIL import Image, ImageFilter

from . import config

log = logging.getLogger("spa.intro")

DEFAULTS = {
    "asset": None,          # id of the video (from Screen → Videos & images)
    "at_start": True,       # play it once each time SpaCast powers on
    "every_minutes": 0,     # also play it every N minutes, between videos (0 = off)
    "lead": "You are listening to",
    "title": "SpaCast",
    "tagline": "Video and Music System",
    "url": "spacast.ashurose.com",
    "size": 50,             # CD case height, % of the screen height
    "hold": 4,              # seconds the case and text stay after the CD goes back in
    "sound": False,         # the intro video's own sound (off: the music keeps playing)
}
REQUEST = config.STATE_DIR / "intro-request"
BOOT_FLAG = Path("/dev/shm/spacast-intro-played") if Path("/dev/shm").is_dir() else config.STATE_DIR / "intro-played"
CASE_ID, TEXT_ID, DISC_ID = 5, 6, 7
FPS = 20
COVER_DIR = config.DATA_DIR / "branding"
DEFAULT_COVER = Path(__file__).parent / "static" / "intro-cover.jpg"


def settings() -> dict:
    return {**DEFAULTS, **(config.load_settings().get("intro") or {})}


def save(body: dict) -> dict:
    s = settings()
    if "asset" in body:
        s["asset"] = str(body["asset"]) if body["asset"] else None
    for key in ("at_start", "sound"):
        if key in body:
            s[key] = bool(body[key])
    for key, limit in (("lead", 60), ("title", 40), ("tagline", 60), ("url", 80)):
        if key in body:
            s[key] = str(body[key] or "").strip()[:limit]
    for key, lo, hi in (("every_minutes", 0, 24 * 60), ("hold", 0, 60), ("size", 25, 70)):
        if key in body:
            try:
                s[key] = int(max(lo, min(hi, float(body[key]))))
            except (TypeError, ValueError):
                raise ValueError(f"Bad {key}")
    config.save_settings({"intro": s})
    return s


def cover_path() -> Path:
    for name in ("intro-cover.png", "intro-cover.jpg", "intro-cover.jpeg", "intro-cover.webp"):
        p = COVER_DIR / name
        if p.exists():
            return p
    return DEFAULT_COVER


def set_cover(data: bytes) -> Path:
    """Save an uploaded cover picture (any image), squared off and sized for the TV."""
    import io

    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((1024, 1024), Image.LANCZOS)
    COVER_DIR.mkdir(parents=True, exist_ok=True)
    for old in COVER_DIR.glob("intro-cover.*"):
        old.unlink()
    dest = COVER_DIR / "intro-cover.jpg"
    img.save(dest, quality=90)
    return dest


def reset_cover() -> None:
    for old in COVER_DIR.glob("intro-cover.*"):
        old.unlink()


def request() -> None:
    """Ask the screen player to play the intro now (from the web app)."""
    REQUEST.parent.mkdir(parents=True, exist_ok=True)
    REQUEST.write_text(str(time.time()))


def video(s: dict | None = None) -> dict | None:
    from . import library

    s = s or settings()
    if not s.get("asset"):
        return None
    for a in library.load()["assets"]:
        if a["id"] == s["asset"] and a.get("kind") == "video":
            return a
    return None


class Due:
    """Decides when the player should show the intro: asked for, power-on, or every N minutes."""

    def __init__(self):
        self.req_mtime = REQUEST.stat().st_mtime if REQUEST.exists() else 0.0
        self.last = time.time()
        try:  # the player restarted long after power-on (an update): that's not a power-on
            if float(Path("/proc/uptime").read_text().split()[0]) > 600:
                BOOT_FLAG.touch()
        except (OSError, ValueError, IndexError):
            pass

    def requested(self) -> bool:
        try:
            return REQUEST.stat().st_mtime != self.req_mtime
        except OSError:
            return False

    def why(self) -> str | None:
        if self.requested():
            return "asked"
        s = settings()
        if not s.get("asset"):
            return None
        if s["at_start"] and not BOOT_FLAG.exists():
            return "power-on"
        if s["every_minutes"] and time.time() - self.last >= s["every_minutes"] * 60:
            return "repeat"
        return None

    def played(self) -> None:
        self.req_mtime = REQUEST.stat().st_mtime if REQUEST.exists() else 0.0
        self.last = time.time()
        try:
            BOOT_FLAG.touch()
        except OSError:
            pass




# ---------------- the animation ----------------
def _smooth(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def _ramp(t: float, start: float, length: float) -> float:
    return _smooth((t - start) / length)


def _alpha(o: float) -> str:
    return "&H%02X&" % round((1 - max(0.0, min(1.0, o))) * 255)


def _esc(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


class Animation:
    """Timeline, in seconds after the video's picture appears."""

    SLIDE = 1.2                  # case slides in from the left (and away again at the end)
    EJECT_AT, EJECT = 1.2, 1.0   # the CD comes out
    SPIN_AT, SPINUP = 1.6, 3.0   # it spins up...
    FULL = 1.6                   # ...runs at full speed...
    INSERT = 1.0                 # ...and goes back in, still spinning
    TEXT_AT = 2.4
    MAX_RPM = 150
    BLUR_FROM = 50               # rpm where the label starts to smear

    def __init__(self, s: dict, screen_w: int, screen_h: int, cover: Path | None = None):
        from .nowplaying import DEFAULTS as NP, Renderer, default_art

        self.s = s
        self.sw, self.sh = screen_w, screen_h
        self.insert_at = self.SPIN_AT + self.SPINUP + self.FULL
        self.inside_at = self.insert_at + self.INSERT
        self.exit_at = self.inside_at + float(s["hold"])
        self.length = self.exit_at + self.SLIDE
        try:
            art = Image.open(cover or cover_path()).convert("RGB")
        except OSError:
            art = default_art()
        # The now-playing CD drawing, at intro size. Its pieces are re-used here.
        np = {**NP, "size": max(25, min(70, float(s["size"]))), "corner": "bl", "cd_out": 75, "backdrop": 0,
              "show_title": False, "show_artist": False, "show_album": False, "show_time": False}
        r = Renderer({"art": art}, np, screen_w, screen_h, rotations=36)
        self.case = r.case
        self.case_w, self.case_h, self.disc_d, self.out_max = r.case_w, r.case_h, r.disc_d, r.out_max
        self.discs = [Image.alpha_composite(d, r.sheen) for d in r.discs]
        n = len(self.discs)
        # Smeared copies for full speed: each is several neighbouring rotations averaged.
        self.blurred = []
        for i in range(n):
            acc = self.discs[i]
            for k in range(1, 5):
                acc = Image.blend(acc, self.discs[(i + k) % n], 1 / (k + 1))
            self.blurred.append(acc)
        # Layout: case + room for the CD + text, centred in the part of the screen the TV shows.
        ax, ay, aw, ah = config.safe_area(screen_w, screen_h)
        from .nowplaying import FONT, FONT_BOLD, _font
        from PIL import ImageDraw

        px = lambda f: round(f * self.case_h)  # noqa: E731  (text sizes follow the case)
        self.fonts = {"lead": px(0.075), "title": px(0.2), "tagline": px(0.085), "url": px(0.07)}
        probe = ImageDraw.Draw(Image.new("L", (1, 1)))
        tw = 0
        for key in ("lead", "title", "tagline", "url"):
            if s.get(key):
                f = _font(FONT_BOLD if key == "title" else FONT, self.fonts[key])
                tw = max(tw, probe.textlength(s[key], font=f) + (len(s[key]) * 0.04 * self.fonts[key] if key == "title" else 0))
        self.gap = px(0.12)
        block = self.case_w + self.out_max + (self.gap + tw if tw else 0)
        self.home_x = round(ax + max(px(0.1), (aw - block) / 2))
        self.case_y = round(ay + (ah - self.case_h) / 2)
        self.text_x = self.home_x + self.case_w + self.out_max + self.gap
        self.text_cy = self.case_y + self.case_h / 2
        self.case_bgra = None
        self.files = {k: [Path("/dev/shm" if os.path.isdir("/dev/shm") else config.STATE_DIR) / f"spacast-intro-{k}{i}.bgra" for i in (0, 1)]
                      for k in ("case", "disc")}
        self.flip = {"case": 0, "disc": 0}
        self.last = {"text": None, "case": None, "disc": None}

    # -- where things are at time t --
    def case_x(self, t: float) -> int:
        if t < self.SLIDE:
            k = _smooth(t / self.SLIDE)
        elif t > self.exit_at:
            k = 1 - _smooth((t - self.exit_at) / self.SLIDE)
        else:
            k = 1.0
        start = -self.case_w - 10
        return round(start + (self.home_x - start) * k)

    def out(self, t: float) -> float:
        if t < self.insert_at:
            return _ramp(t, self.EJECT_AT, self.EJECT)
        return 1 - _ramp(t, self.insert_at, self.INSERT)

    def rpm(self, t: float) -> float:
        if t < self.SPIN_AT or t > self.inside_at:
            return 0.0
        return self.MAX_RPM * min(1.0, (t - self.SPIN_AT) / self.SPINUP)

    def angle(self, t: float) -> float:
        """Degrees turned: speeds up evenly to MAX_RPM, then holds that speed."""
        t = min(t, self.inside_at)
        if t < self.SPIN_AT:
            return 0.0
        dps = self.MAX_RPM * 6  # degrees per second at full speed
        a = t - self.SPIN_AT
        if a < self.SPINUP:
            return dps * a * a / (2 * self.SPINUP)
        return dps * self.SPINUP / 2 + dps * (a - self.SPINUP)

    def dim(self, t: float) -> float:
        if t > self.exit_at:
            return 0.5 * (1 - _ramp(t, self.exit_at, self.SLIDE))
        return 0.5 * _ramp(t, 0, 1.0)

    def text_alpha(self, t: float) -> float:
        if t > self.exit_at:
            return 1 - _ramp(t, self.exit_at, self.SLIDE * 0.8)
        return _ramp(t, self.TEXT_AT, 1.0)

    # -- drawing --
    def text(self, t: float) -> str:
        """ASS events: the dim backdrop and the words, in the OSD's 1280x720 units."""
        ev = []
        d = self.dim(t)
        if d > 0.01:
            ev.append("{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H000000&\\1a" + _alpha(d) + "\\p1}m 0 0 l 1280 0 1280 720 0 720{\\p0}")
        o = self.text_alpha(t)
        if o > 0.01:
            u = 720 / self.sh  # screen pixels -> OSD units
            x = self.text_x * 1280 / self.sw
            settle = 1 - _ramp(t, self.TEXT_AT, 1.6)  # the name's letters close up as it appears
            rows = [(k, self.s.get(k)) for k in ("lead", "title", "tagline", "url") if self.s.get(k)]
            sizes = {k: self.fonts[k] * u for k, _ in rows}
            gaps = {"lead": 0.35, "title": 0.15, "tagline": 0.9, "url": 0}
            total = sum(sizes[k] * (1.15 + gaps[k]) for k, _ in rows)
            y = self.text_cy * u - total / 2
            style = {"lead": ("0", "&HC8D2D0&", 0.85), "title": ("1", "&HF5F7F2&", 1.0),
                     "tagline": ("0", "&HE1EBBE&", 1.0), "url": ("0", "&HF5F7F2&", 0.9)}
            for k, value in rows:
                bold, colour, strength = style[k]
                sp = (2 + 18 * settle) if k == "title" else 1
                ev.append(f"{{\\an7\\pos({x:.0f},{y:.0f})\\fnDejaVu Sans\\b{bold}\\fs{sizes[k]:.0f}\\fsp{sp:.1f}"
                          f"\\1c{colour}\\bord0\\shad2\\4c&H000000&\\blur1.5\\alpha{_alpha(o * strength)}}}{_esc(value)}")
                if k == "tagline" and self.s.get("url"):  # a short line between the name and the address
                    ly = y + sizes[k] * 1.6
                    w = 0.5 * self.case_h * u * _ramp(t, self.TEXT_AT + 0.6, 0.8)
                    ev.append(f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c&HB0C45E&\\alpha{_alpha(0.8 * o)}\\p1}}"
                              f"m {x:.0f} {ly:.0f} l {x + w:.0f} {ly:.0f} {x + w:.0f} {ly + 2:.0f} {x:.0f} {ly + 2:.0f}{{\\p0}}")
                y += sizes[k] * (1.15 + gaps[k])
        return "\n".join(ev)

    def disc_frame(self, t: float) -> tuple[Image.Image, int] | None:
        """The part of the CD outside the case, and the screen x where it starts."""
        out_px = round(self.out_max * self.out(t))
        if out_px <= 0:
            return None
        cx = self.case_x(t)
        disc_left = cx + (self.case_w - self.disc_d) // 2 + out_px
        edge = cx + self.case_w - 2
        cut = edge - disc_left
        if cut >= self.disc_d - 1:
            return None
        n = len(self.discs)
        i = int(round(self.angle(t) / 360 * n)) % n
        img = self.blurred[i] if self.rpm(t) >= self.BLUR_FROM else self.discs[i]
        if cut > 0:
            img = img.crop((cut, 0, self.disc_d, self.disc_d))
        return img, max(edge, disc_left)

    def _show(self, mpv, kind: str, oid: int, img: Image.Image, x: int, y: int) -> None:
        from .nowplaying import to_bgra

        if x < 0:  # partly off the left edge: mpv wants it on screen
            if img.width + x <= 0:
                self._hide(mpv, kind, oid)
                return
            img = img.crop((-x, 0, img.width, img.height))
            x = 0
        f = self.files[kind][self.flip[kind]]
        self.flip[kind] ^= 1
        f.write_bytes(to_bgra(img))
        mpv.command("overlay-add", oid, x, y, str(f), 0, "bgra", img.width, img.height, img.width * 4)

    def _hide(self, mpv, kind: str, oid: int) -> None:
        if self.last[kind] != "hidden":
            mpv.command("overlay-remove", oid)
            self.last[kind] = "hidden"

    def moving(self, t: float) -> bool:
        return t < self.inside_at or t > self.exit_at

    def done(self, t: float) -> bool:
        return t >= self.length

    def step(self, mpv, t: float) -> float:
        """Draw the animation at time t. Returns how long to wait before the next step."""
        text = self.text(t)
        if text != self.last["text"]:
            mpv.command("osd-overlay", TEXT_ID, "ass-events" if text else "none", text)
            self.last["text"] = text
        cx = self.case_x(t)
        if cx != self.last["case"]:
            self._show(mpv, "case", CASE_ID, self.case, cx, self.case_y)
            self.last["case"] = cx
        d = self.disc_frame(t)
        if d is None:
            self._hide(mpv, "disc", DISC_ID)
        else:
            img, x = d
            self._show(mpv, "disc", DISC_ID, img, x, self.case_y + (self.case_h - self.disc_d) // 2)
            self.last["disc"] = "shown"
        return 1 / FPS if self.moving(t) else 0.25

    def clear(self, mpv) -> None:
        for args in (("overlay-remove", CASE_ID), ("overlay-remove", DISC_ID), ("osd-overlay", TEXT_ID, "none", "")):
            try:
                mpv.command(*args)
            except Exception:
                pass

    def preview(self, t: float, bg: Image.Image | None = None) -> Image.Image:
        """A still of the animation at time t (case, disc and a plain text stand-in), for the web app."""
        from .nowplaying import FONT, FONT_BOLD, _font
        from PIL import ImageDraw

        img = (bg.convert("RGB").resize((self.sw, self.sh)) if bg else Image.new("RGB", (self.sw, self.sh), (16, 40, 44))).convert("RGBA")
        img = Image.alpha_composite(img, Image.new("RGBA", img.size, (0, 0, 0, round(255 * self.dim(t)))))
        d = self.disc_frame(t)
        if d:
            im, x = d
            img.alpha_composite(im, (max(0, x), self.case_y + (self.case_h - self.disc_d) // 2))
        cx = self.case_x(t)
        if cx + self.case_w > 0:
            c = self.case.crop((max(0, -cx), 0, self.case_w, self.case_h))
            img.alpha_composite(c, (max(0, cx), self.case_y))
        o = self.text_alpha(t)
        if o > 0.01:
            dr = ImageDraw.Draw(img)
            rows = [(k, self.s.get(k)) for k in ("lead", "title", "tagline", "url") if self.s.get(k)]
            gaps = {"lead": 0.35, "title": 0.15, "tagline": 0.9, "url": 0}
            total = sum(self.fonts[k] * (1.15 + gaps[k]) for k, _ in rows)
            y = self.text_cy - total / 2
            cols = {"lead": (208, 210, 200), "title": (242, 247, 245), "tagline": (190, 235, 225), "url": (242, 247, 245)}
            for k, value in rows:
                f = _font(FONT_BOLD if k == "title" else FONT, self.fonts[k])
                dr.text((self.text_x, y), value, font=f, fill=(*cols[k], round(255 * o)))
                y += self.fonts[k] * (1.15 + gaps[k])
        return img.convert("RGB")
