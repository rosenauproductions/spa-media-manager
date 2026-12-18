"""The "now playing" overlay on the TV: a CD case slides in, the CD comes out and spins,
then goes back in. Drawn with Pillow and shown on top of videos with mpv's overlay-add.

All drawing lives here so the web app can render the same thing as a preview picture.
"""
from __future__ import annotations

import hashlib
import io
import logging
import math
import os
import threading
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import config

log = logging.getLogger("spa.nowplaying")

DEFAULTS = {
    "enabled": False,
    "corner": "bl",          # tl, tr, bl, br
    "size": 22,              # CD case height, % of the screen height
    "cd_out": 60,            # how far the CD comes out, % of its width
    "spin_seconds": 12,      # 0 = spin for the whole song
    "rpm": 20,               # spin speed
    "hold_seconds": 6,       # case + text stay this long after the CD goes back in; -1 = whole song
    "show_title": True,
    "show_artist": True,
    "show_album": False,
    "show_time": True,
    "scroll": True,          # long titles scroll sideways instead of being cut off with "…"
    "opacity": 95,
    "backdrop": 50,          # soft dark glow behind it for contrast, % (0 = off)
    "fps": 12,
    "margin": 4,             # % of the screen height
}
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
COVERS = config.STATE_DIR / "covers"
SLIDE, EJECT, INSERT = 0.6, 1.1, 1.1


def settings() -> dict:
    return {**DEFAULTS, **(config.load_settings().get("nowplaying") or {})}


def _font(path: str, size: int):
    try:
        return ImageFont.truetype(path, max(8, size))
    except OSError:
        return ImageFont.load_default()


def _ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def default_art(size: int = 512) -> Image.Image:
    from .idlescreen import logo_path

    bg = Image.new("RGB", (size, size), (18, 52, 54))
    try:
        logo = Image.open(logo_path()).convert("RGBA")
        logo.thumbnail((int(size * 0.8), int(size * 0.8)))
        bg.paste(logo, ((size - logo.width) // 2, (size - logo.height) // 2), logo)
    except Exception:
        pass
    return bg


# ---------------- album art ----------------
def cover_for_file(music_file: str) -> Image.Image | None:
    """Album art for a local song, local art first (see artwork.best_cover)."""
    from . import artwork

    if "://" in music_file or "/" not in music_file:
        return None
    found = artwork.best_cover(music_file.rsplit("/", 1)[0], music_file)
    if not found:
        return None
    try:
        kind, src = found
        return Image.open(io.BytesIO(src) if isinstance(src, bytes) else src).convert("RGB")
    except Exception:
        return None


def cover_from_url(url: str) -> Image.Image | None:
    if not url:
        return None
    COVERS.mkdir(parents=True, exist_ok=True)
    f = COVERS / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".jpg")
    try:
        if not f.exists():
            with urllib.request.urlopen(url, timeout=6) as r:
                f.write_bytes(r.read(5_000_000))
            for old in sorted(COVERS.glob("*.jpg"), key=lambda x: x.stat().st_mtime)[:-50]:
                old.unlink(missing_ok=True)  # keep the cache small
        return Image.open(f).convert("RGB")
    except Exception:
        return None


# ---------------- drawing ----------------
class Renderer:
    """Pre-draws the case, the disc (in many rotations) and the text for one song, then
    makes each animation frame cheaply."""

    ROTATIONS = 48

    def __init__(self, song: dict, s: dict, screen_w: int, screen_h: int, rotations: int | None = None):
        self.s, self.song = s, song
        self.ROTATIONS = rotations or Renderer.ROTATIONS
        self.sw, self.sh = screen_w, screen_h
        art = song.get("art") or default_art()
        art = art.convert("RGB")
        h = max(60, int(screen_h * max(8, min(70, float(s["size"]))) / 100))
        self.case_h = h
        self.case_w = int(h * 1.08)
        self.disc_d = int(h * 0.94)
        self.out_max = int(self.disc_d * max(10, min(100, float(s["cd_out"]))) / 100)
        self.right = s["corner"] in ("tr", "br")
        self.case = self._case(art)
        self.discs = self._discs(art)
        self.sheen = self._sheen()
        self.text_img = self._text()
        gap = int(h * 0.12)
        tw = self.text_img.width if self.text_img else 0
        self.w = self.case_w + self.out_max + (gap + tw if tw else 0) + 4
        self.h = max(self.case_h, self.text_img.height if self.text_img else 0) + 4
        # x positions inside the region (mirrored on the right side of the screen)
        if self.right:
            self.case_x = self.w - self.case_w - 2
            self.text_x = 2
        else:
            self.case_x = 2
            self.text_x = self.case_w + self.out_max + gap
        self.case_y = (self.h - self.case_h) // 2
        self.time_cache: tuple[str, Image.Image] | None = None
        # Soft dark glow behind everything so it reads well on bright videos.
        strength = max(0.0, min(100.0, float(s.get("backdrop", 0)))) / 100
        self.pad = int(h * 0.3) if strength > 0 else 0
        if self.pad:
            P = self.pad
            self.case_x += P
            self.text_x += P
            self.case_y += P
            self.w += 2 * P
            self.h += 2 * P
            back = Image.new("L", (self.w, self.h), 0)
            ImageDraw.Draw(back).rounded_rectangle((P, P, self.w - P, self.h - P), P // 2, fill=int(255 * min(1.0, strength * 1.1)))
            back = back.filter(ImageFilter.GaussianBlur(P / 3))
            self.backdrop = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 255))
            self.backdrop.putalpha(back)
        else:
            self.backdrop = None

    # -- pieces --
    def _case(self, art: Image.Image) -> Image.Image:
        w, h = self.case_w, self.case_h
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        r = max(3, h // 40)
        spine = int(w * 0.08)
        # shadow-ish dark base and clear plastic edge
        d.rounded_rectangle((0, 0, w - 1, h - 1), r, fill=(20, 22, 26, 235), outline=(200, 210, 215, 200), width=max(1, h // 120))
        cover = art.resize((w - spine - r * 2, h - r * 2), Image.LANCZOS)
        img.paste(cover, (spine + r, r))
        # spine (hinge side) with ridges
        sx = 0 if not self.right else w - spine
        if self.right:  # hinge faces the screen edge
            img.paste(art.resize((w - spine - r * 2, h - r * 2), Image.LANCZOS), (r, r))
        d.rectangle((sx, 0, sx + spine, h), fill=(32, 34, 40, 255))
        for y in range(r * 2, h - r * 2, max(3, h // 30)):
            d.line((sx + spine * 0.25, y, sx + spine * 0.75, y), fill=(70, 74, 82, 255), width=1)
        # glass glare
        glare = Image.new("L", (w, h), 0)
        gd = ImageDraw.Draw(glare)
        gd.polygon([(int(w * 0.35), 0), (int(w * 0.62), 0), (int(w * 0.25), h), (0, h), (0, int(h * 0.9))], fill=38)
        glare = glare.filter(ImageFilter.GaussianBlur(h // 25))
        white = Image.new("RGBA", (w, h), (255, 255, 255, 0))
        white.putalpha(ImageChops.multiply(glare, img.getchannel("A")))
        return Image.alpha_composite(img, white)

    def _disc_base(self, art: Image.Image) -> Image.Image:
        dd = self.disc_d
        ss = 2  # draw big, shrink: smooth edges
        D = dd * ss
        img = Image.new("RGBA", (D, D), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((0, 0, D - 1, D - 1), fill=(198, 204, 210, 255))  # silver
        # the label: the album art printed on the disc
        lab = int(D * 0.9)
        art_sq = art.resize((lab, lab), Image.LANCZOS).convert("RGBA")
        m = Image.new("L", (lab, lab), 0)
        ImageDraw.Draw(m).ellipse((0, 0, lab - 1, lab - 1), fill=255)
        img.paste(art_sq, ((D - lab) // 2, (D - lab) // 2), m)
        # clear centre ring and the hole
        c = D // 2
        ring = int(D * 0.2)
        d.ellipse((c - ring, c - ring, c + ring, c + ring), fill=(225, 230, 235, 150))
        d.ellipse((c - ring, c - ring, c + ring, c + ring), outline=(255, 255, 255, 120), width=max(1, D // 150))
        hole = int(D * 0.075)
        d.ellipse((c - hole, c - hole, c + hole, c + hole), fill=(0, 0, 0, 0))
        d.ellipse((0, 0, D - 1, D - 1), outline=(235, 238, 242, 255), width=max(2, D // 90))
        # a mark so the spin is visible even on plain art
        d.arc((int(D * 0.12), int(D * 0.12), int(D * 0.88), int(D * 0.88)), 200, 250, fill=(255, 255, 255, 110), width=max(2, D // 60))
        return img.resize((dd, dd), Image.LANCZOS)

    def _discs(self, art: Image.Image) -> list[Image.Image]:
        base = self._disc_base(art)
        return [base.rotate(-360 * i / self.ROTATIONS, resample=Image.BICUBIC) for i in range(self.ROTATIONS)]

    def _sheen(self) -> Image.Image:
        """Rainbow shimmer that stays still while the disc turns (like a real CD)."""
        dd = self.disc_d
        sheen = Image.new("RGBA", (dd, dd), (0, 0, 0, 0))
        px = sheen.load()
        c = dd / 2
        for y in range(0, dd, 2):
            for x in range(0, dd, 2):
                r = math.hypot(x - c, y - c)
                if r > c or r < dd * 0.2:
                    continue
                a = math.atan2(y - c, x - c)
                k = (math.sin(a * 2) + 1) / 2
                hue = (math.sin(a * 2 + r / dd * 6) + 1) / 2
                col = (int(255 * hue), int(255 * (1 - abs(hue - 0.5) * 2)), int(255 * (1 - hue)), int(45 * k))
                for yy in (y, y + 1):
                    for xx in (x, x + 1):
                        if xx < dd and yy < dd:
                            px[xx, yy] = col
        return sheen.filter(ImageFilter.GaussianBlur(max(1, dd // 60)))

    def _lines(self) -> list[tuple[str, ImageFont.FreeTypeFont, tuple]]:
        s, song, h = self.s, self.song, self.case_h
        lines = []
        if s["show_title"] and song.get("title"):
            lines.append((song["title"], _font(FONT_BOLD, int(h * 0.15)), (255, 255, 255, 255)))
        if s["show_artist"] and song.get("artist"):
            lines.append((song["artist"], _font(FONT, int(h * 0.12)), (190, 235, 225, 255)))
        if s["show_album"] and song.get("album"):
            lines.append((song["album"], _font(FONT, int(h * 0.1)), (180, 190, 195, 255)))
        return lines

    @staticmethod
    def _fit(draw, text, font, maxw):
        if draw.textlength(text, font=font) <= maxw:
            return text
        while text and draw.textlength(text + "…", font=font) > maxw:
            text = text[:-1]
        return text + "…"

    def _text(self) -> Image.Image | None:
        lines = self._lines()
        show_time = self.s["show_time"] and (self.song.get("duration") or self.song.get("elapsed") is not None)
        if not lines and not show_time:
            return None
        h = self.case_h
        pad = int(h * 0.1)
        maxw = int(self.sw * 0.34)
        probe = ImageDraw.Draw(Image.new("L", (1, 1)))
        scroll = bool(self.s.get("scroll", True))
        self.scrollers = []
        fitted = []
        for t, f, c in lines:
            if scroll and probe.textlength(t, font=f) > maxw:
                fitted.append(("", f, c, t))  # drawn per frame, scrolling
            else:
                fitted.append((self._fit(probe, t, f, maxw), f, c, None))
        self.time_font = _font(FONT, int(h * 0.1))
        widths = [maxw if long else probe.textlength(t, font=f) for t, f, _, long in fitted] + ([probe.textlength("00:00 / 00:00", font=self.time_font)] if show_time else [])
        w = int(max(widths)) + pad * 2
        heights = [f.size * 1.25 for _, f, _, _ in fitted] + ([self.time_font.size * 1.6] if show_time else [])
        th = int(sum(heights)) + pad * 2
        img = Image.new("RGBA", (w, th), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((0, 0, w - 1, th - 1), int(h * 0.08), fill=(8, 14, 16, 120 if float(self.s.get("backdrop", 0)) > 0 else 175))
        y = pad
        for t, f, c, long in fitted:
            if long:
                tw = int(probe.textlength(long, font=f)) + 2
                strip = Image.new("RGBA", (tw, int(f.size * 1.3)), (0, 0, 0, 0))
                ImageDraw.Draw(strip).text((0, 0), long, font=f, fill=c)
                self.scrollers.append({"strip": strip, "x": pad, "y": y, "w": maxw, "over": tw - maxw})
            else:
                d.text((pad, y), t, font=f, fill=c)
            y += int(f.size * 1.25)
        if self.scrollers:  # soft edges where the text runs on past the box
            fw = max(4, int(h * 0.12))
            ramp = Image.linear_gradient("L").rotate(90).resize((fw, 1))  # 255 -> 0, left to right
            self.fade_l = Image.new("L", (maxw, 1), 255)
            self.fade_l.paste(ramp.transpose(Image.FLIP_LEFT_RIGHT), (0, 0))
            self.fade_r = Image.new("L", (maxw, 1), 255)
            self.fade_r.paste(ramp, (maxw - fw, 0))
        self.time_xy = (pad, y + int(self.time_font.size * 0.3)) if show_time else None
        self.bar = (pad, y + int(self.time_font.size * 0.05), w - pad) if show_time else None
        return img

    # -- timeline --
    def state(self, t: float, ending_at: float | None) -> dict:
        """Where everything is at t seconds into the animation."""
        s = self.s
        spin = float(s["spin_seconds"])
        hold = float(s["hold_seconds"])
        rpm = float(s["rpm"])
        st = {"alpha": 1.0, "out": 0.0, "angle": 0.0, "done": False, "t": t}
        st["angle"] = (t * rpm / 60.0) * 360 if t > SLIDE else 0.0
        t_eject_end = SLIDE + EJECT
        if spin <= 0:  # spin for the whole song: the CD goes back only when the song ends
            spin_end = ending_at if ending_at is not None else float("inf")
        else:
            spin_end = t_eject_end + spin
            if ending_at is not None:
                spin_end = min(spin_end, ending_at)
        insert_end = spin_end + INSERT
        hold_end = float("inf") if hold < 0 and ending_at is None else insert_end + max(0.0, hold if hold >= 0 else 0)
        if t < SLIDE:
            st["alpha"] = _ease(t / SLIDE)
        elif t < t_eject_end:
            st["out"] = _ease((t - SLIDE) / EJECT)
        elif t < spin_end:
            st["out"] = 1.0
        elif t < insert_end:
            st["out"] = 1 - _ease((t - spin_end) / INSERT)
        elif t < hold_end:
            st["angle"] = 0 if math.isinf(spin_end) else st["angle"]
        elif t < hold_end + SLIDE:
            st["alpha"] = 1 - _ease((t - hold_end) / SLIDE)
        else:
            st["done"] = True
        if t >= insert_end:
            st["angle"] = (insert_end * rpm / 60.0) * 360  # stops turning once it's back in
        return st

    # -- scrolling long text: wait, glide to the end, wait, glide back; three times, then rest --
    SCROLL_START, SCROLL_WAIT, SCROLL_BACK, SCROLL_TIMES = SLIDE + EJECT, 2.5, 0.8, 3

    def _scroll_cycle(self, over: int) -> float:
        return self.SCROLL_WAIT * 2 + over / self._scroll_speed() + self.SCROLL_BACK

    def _scroll_speed(self) -> float:
        return max(20.0, self.case_h * 0.35)  # pixels a second

    def scroll_offset(self, t: float, over: int) -> int:
        a = t - self.SCROLL_START
        cycle = self._scroll_cycle(over)
        if a <= 0 or a >= cycle * self.SCROLL_TIMES:
            return 0
        a %= cycle
        run = over / self._scroll_speed()
        if a < self.SCROLL_WAIT:
            return 0
        a -= self.SCROLL_WAIT
        if a < run:
            return int(over * a / run)
        a -= run
        if a < self.SCROLL_WAIT:
            return over
        return int(over * (1 - _ease(min(1.0, (a - self.SCROLL_WAIT) / self.SCROLL_BACK))))

    def scrolling(self, t: float) -> bool:
        a = t - self.SCROLL_START
        return any(0 < a < self._scroll_cycle(sc["over"]) * self.SCROLL_TIMES for sc in getattr(self, "scrollers", []))

    def frame(self, st: dict, elapsed: float | None, duration: float | None) -> Image.Image:
        out_px = int(self.out_max * st["out"])
        # The text sits next to the disc: when the disc is (partly) back in the case, the text and
        # the whole picture close up by the space the disc isn't using.
        shift = self.out_max - out_px
        w = self.w - shift
        self.cur_w = w
        if self.backdrop is not None:
            img = self.backdrop.copy() if shift == 0 else self.backdrop.resize((w, self.h), Image.BILINEAR)
        else:
            img = Image.new("RGBA", (w, self.h), (0, 0, 0, 0))
        case_x = self.case_x - shift if self.right else self.case_x
        text_x = self.text_x if self.right else self.text_x - shift
        # The disc sits behind the case and slides out of its open side.
        dy = self.case_y + (self.case_h - self.disc_d) // 2
        cx = case_x + (self.case_w - self.disc_d) // 2
        dx = cx - out_px if self.right else cx + out_px
        if out_px > 0:
            disc = self.discs[int(round(st["angle"] / 360 * self.ROTATIONS)) % self.ROTATIONS]
            img.alpha_composite(disc, (dx, dy))
            img.alpha_composite(self.sheen, (dx, dy))
        img.alpha_composite(self.case, (case_x, self.case_y))
        if self.text_img is not None:
            ty = (self.h - self.text_img.height) // 2
            img.alpha_composite(self.text_img, (text_x, ty))
            for sc in self.scrollers:
                off = self.scroll_offset(st.get("t", 0.0), sc["over"])
                win = sc["strip"].crop((off, 0, off + sc["w"], sc["strip"].height))
                a = win.getchannel("A")
                if off > 0:
                    a = ImageChops.multiply(a, self.fade_l.resize(win.size))
                if off < sc["over"]:
                    a = ImageChops.multiply(a, self.fade_r.resize(win.size))
                win.putalpha(a)
                img.alpha_composite(win, (text_x + sc["x"], ty + sc["y"]))
            if self.time_xy and elapsed is not None:
                d = ImageDraw.Draw(img)
                txt = fmt(elapsed) + (f" / {fmt(duration)}" if duration else "")
                x, y = self.time_xy
                d.text((text_x + x, ty + y + int(self.time_font.size * 0.4)), txt, font=self.time_font, fill=(200, 210, 212, 255))
                if duration:
                    bx0, by, bx1 = self.bar
                    by = ty + by + int(self.time_font.size * 0.15)
                    d.rounded_rectangle((text_x + bx0, by, text_x + bx1, by + 3), 2, fill=(255, 255, 255, 60))
                    fx = text_x + bx0 + int((bx1 - bx0) * max(0, min(1, elapsed / duration)))
                    d.rounded_rectangle((text_x + bx0, by, fx, by + 3), 2, fill=(79, 195, 161, 255))
        a = st["alpha"] * max(5, min(100, float(self.s["opacity"]))) / 100
        if a < 0.999:
            img.putalpha(img.getchannel("A").point(lambda v: int(v * a)))
        return img

    def position(self) -> tuple[int, int]:
        m = int(self.sh * max(0, min(15, float(self.s["margin"]))) / 100) - self.pad  # the glow may reach the edge
        w = getattr(self, "cur_w", self.w)
        ax, ay, aw, ah = config.safe_area(self.sw, self.sh)  # inside what the TV really shows
        x = ax + aw - w - m if self.right else ax + m
        y = ay + m if self.s["corner"] in ("tl", "tr") else ay + ah - self.h - m
        return max(0, min(x, self.sw - w)), max(0, min(y, self.sh - self.h))


def fmt(sec: float | None) -> str:
    sec = int(sec or 0)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def to_bgra(img: Image.Image) -> bytes:
    r, g, b, a = img.split()
    r, g, b = (ImageChops.multiply(ch, a) for ch in (r, g, b))
    return Image.merge("RGBA", (b, g, r, a)).tobytes()


# ---------------- what's playing ----------------
def current_song() -> dict | None:
    """The song playing now, from SpaCast music or Spotify, or None."""
    from . import music, spotify

    try:
        st = spotify.status()
        t = (st or {}).get("track")
        if st and t and not st.get("stopped") and not st.get("paused"):
            return {"id": "sp:" + (t.get("uri") or t.get("name", "")), "title": t.get("name"),
                    "artist": ", ".join(t.get("artist_names") or []), "album": t.get("album_name"),
                    "elapsed": (t.get("position") or 0) / 1000, "duration": (t.get("duration") or 0) / 1000,
                    "art_url": t.get("album_cover_url"), "source": "spotify"}
    except Exception:
        pass
    try:
        st = music.status()
    except Exception:
        return None
    s = st.get("song")
    if st.get("state") != "play" or not s:
        return None
    return {"id": "mpd:" + s["file"] + str(s.get("pos")), "title": s["title"],
            "artist": s.get("artist") or (s.get("name") if s.get("stream") else ""),
            "album": s.get("album"), "elapsed": st.get("elapsed"), "duration": st.get("duration") or None,
            "file": s["file"], "source": "music"}


def load_art(song: dict) -> Image.Image | None:
    if song.get("source") == "spotify":
        return cover_from_url(song.get("art_url") or "")
    if song.get("file"):
        art = cover_for_file(song["file"])
        if art is None and "://" not in song["file"]:
            from . import artwork

            art = artwork.find_for_song(song["file"])  # once per album, saved as cover.jpg
        return art
    return None


DEMO = {"id": "demo", "title": "Orinoco Flow", "artist": "SpaCast Music and Video", "album": "Demo",
        "elapsed": 42.0, "duration": 265.0}


def preview_png(bg: Image.Image | None, phase: str = "spin", song: dict | None = None) -> bytes:
    """A still of the overlay on a 1280×720 picture, for the settings page."""
    s = settings()
    sw, sh = 1280, 720
    canvas = (bg or Image.new("RGB", (sw, sh), (25, 60, 64))).convert("RGBA")
    canvas = canvas.resize((sw, sh), Image.LANCZOS) if canvas.size != (sw, sh) else canvas
    song = dict(song or DEMO)
    song.setdefault("art", None)
    if song.get("art") is None:
        song["art"] = load_art(song)
    r = Renderer(song, s, sw, sh)
    t = {"in": SLIDE * 0.6, "out": SLIDE + EJECT * 0.6, "spin": SLIDE + EJECT + 1.3, "back": SLIDE + EJECT + 0.1}.get(phase, SLIDE + EJECT + 1.3)
    st = r.state(t, None)
    if phase == "back":
        st.update(out=0.0)
    img = r.frame(st, song.get("elapsed"), song.get("duration"))
    canvas.alpha_composite(img, r.position())
    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, "JPEG", quality=88)
    return buf.getvalue()


# ---------------- the TV overlay (runs in the player process) ----------------
TRIGGER = config.STATE_DIR / "nowplaying-trigger"
OVERLAY_ID = 2


class Overlay:
    def __init__(self, player):
        self.player = player
        self.song_id = None
        self.renderer: Renderer | None = None
        self.started = 0.0
        self.ending_at: float | None = None
        self.shown = False
        self.files = [Path("/dev/shm" if os.path.isdir("/dev/shm") else config.STATE_DIR) / f"spacast-np{i}.bgra" for i in (0, 1)]
        self.flip = 0
        self.trigger_mtime = TRIGGER.stat().st_mtime if TRIGGER.exists() else 0
        self.screen = (0, 0, 0.0)
        self.sig = ""
        self.last_add = None

    def _mpv(self, *args):
        m = self.player.mpv
        return m.command(*args) if m else {}

    def screen_size(self) -> tuple[int, int]:
        w, h, at = self.screen
        if time.time() - at > 5 or not w:
            try:
                w = int(self._mpv("get_property", "osd-width").get("data") or 0)
                h = int(self._mpv("get_property", "osd-height").get("data") or 0)
            except Exception:
                w = h = 0
            self.screen = (w, h, time.time())
        return w, h

    def hide(self):
        if self.shown:
            try:
                self._mpv("overlay-remove", OVERLAY_ID)
            except Exception:
                pass
            self.shown = False

    def redraw(self) -> None:
        """Re-show the last frame right away (after a video change)."""
        if self.shown and self.last_add:
            try:
                self._mpv(*self.last_add)
            except Exception:
                pass

    def start(self, song: dict, s: dict) -> None:
        sw, sh = self.screen_size()
        if sw < 64:
            return
        song = dict(song)
        song["art"] = load_art(song)
        self.renderer = Renderer(song, s, sw, sh)
        self.song_id = song["id"]
        self.started = time.time()
        self.ending_at = None
        self.song = song
        self.song_clock = (time.time(), song.get("elapsed"))

    def tick(self) -> float:
        """One step. Returns how long to sleep."""
        s = settings()
        sig = json_sig(s)
        if not s["enabled"] or getattr(self.player, "idle_sig", "") in ("blank", "update", "airplay", "intro"):
            self.hide()
            self.song_id, self.renderer = None, None
            return 1.0
        forced = TRIGGER.exists() and TRIGGER.stat().st_mtime != self.trigger_mtime
        if forced:
            self.trigger_mtime = TRIGGER.stat().st_mtime
        song = current_song()
        changed, self.sig = sig != self.sig, sig
        if forced or (changed and self.renderer is not None):
            self.start(song or DEMO, s)  # replay (or redraw with the new settings)
        elif song and song["id"] != self.song_id:
            self.start(song, s)
        elif not song and self.renderer is not None and self.song_id != "demo" and self.ending_at is None:
            self.ending_at = time.time() - self.started  # music stopped: put the CD away
        if song and self.song_id == song["id"]:
            self.song_clock = (time.time(), song.get("elapsed"))
        r = self.renderer
        if r is None:
            self.hide()
            return 0.5
        t = time.time() - self.started
        st = r.state(t, self.ending_at)
        if st["done"]:
            self.hide()
            self.renderer = None
            return 0.5
        at, el = self.song_clock
        elapsed = (el or 0) + (time.time() - at) if el is not None and self.ending_at is None else el
        img = r.frame(st, elapsed, self.song.get("duration"))
        f = self.files[self.flip]
        self.flip ^= 1
        f.write_bytes(to_bgra(img))
        x, y = r.position()
        self.last_add = ("overlay-add", OVERLAY_ID, x, y, str(f), 0, "bgra", img.width, img.height, img.width * 4)
        res = self._mpv(*self.last_add)
        self.shown = res.get("error") in (None, "success")
        moving = st["alpha"] < 1 or 0 < st["out"] < 1 or (st["out"] >= 1) or r.scrolling(t)
        return 1 / max(2, min(30, float(s["fps"]))) if moving else 0.5

    def run(self):
        while True:
            try:
                delay = self.tick()
            except Exception as e:
                log.warning("now playing overlay: %s", e)
                delay = 2.0
            time.sleep(delay)

    def start_thread(self):
        threading.Thread(target=self.run, daemon=True, name="nowplaying").start()


def json_sig(s: dict) -> str:
    import json

    return json.dumps(s, sort_keys=True)
