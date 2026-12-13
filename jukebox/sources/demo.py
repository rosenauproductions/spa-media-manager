"""A made-up library for trying the jukebox without any music: 320 albums with printed labels
and short tunes. Pick "Demo library" as the source (or JUKEBOX_SOURCE=demo)."""
from __future__ import annotations

import hashlib
import io
import math
import random
import struct
import wave
from pathlib import Path

from .. import config
from .base import Source

ADJ = ["Velvet", "Midnight", "Golden", "Electric", "Blue", "Silver", "Neon", "Lonely", "Atomic", "Starlight", "Rocket",
       "Crimson", "Moonlit", "Honey", "Wild", "Lucky", "Satin", "Sunset", "Cosmic", "Cherry", "Rainy", "Diamond"]
NOUN = ["Highway", "Diner", "Heart", "Boulevard", "Jukebox", "Radio", "Ballroom", "Summer", "River", "Cadillac",
        "Twist", "Serenade", "Harbor", "Parade", "Rendezvous", "Lights", "Avenue", "Shuffle", "Holiday", "Dream"]
FIRST = ["Buddy", "Peggy", "Duke", "Ruby", "Johnny", "Dottie", "Ray", "Etta", "Frankie", "Connie", "Sammy", "Nina",
         "Chet", "Patsy", "Otis", "Wanda", "Dean", "Lula", "Hank", "Della"]
LAST = ["& The Comets", "Valentine", "Starr", "& The Satellites", "Holloway", "Lane", "& His Orchestra", "Sparks",
        "Monroe", "& The Tremors", "Rivers", "Gale", "Diamond", "& The Jets", "Carter", "Bell"]
GENRES = ["Rock & Roll", "Doo-Wop", "Swing", "Soul", "Country", "Jazz", "Christmas", "Surf"]
PALETTE = [((233, 69, 96), (255, 230, 180)), ((26, 115, 232), (240, 240, 255)), ((255, 193, 7), (40, 30, 20)),
           ((46, 204, 113), (15, 40, 25)), ((155, 89, 182), (255, 240, 255)), ((230, 126, 34), (30, 20, 10)),
           ((20, 20, 24), (255, 215, 90)), ((236, 240, 241), (200, 30, 40)), ((0, 150, 136), (255, 255, 240)),
           ((192, 57, 43), (255, 240, 200))]


class Demo(Source):
    kind = "demo"

    def __init__(self, count: int = 320):
        super().__init__()
        rnd = random.Random(7)
        self._songs: dict[str, dict] = {}
        self._by_album: dict[str, list[str]] = {}
        self._list = []
        for i in range(count):
            aid = f"demo{i:03d}"
            artist = f"{rnd.choice(FIRST)} {rnd.choice(LAST)}"
            title = f"{rnd.choice(ADJ)} {rnd.choice(NOUN)}"
            genre = GENRES[i % len(GENRES)]
            a = {"id": aid, "title": title, "artist": artist, "year": 1954 + rnd.randrange(30), "songs": 0,
                 "has_art": True, "genre": genre, "style": i % len(PALETTE)}
            ids = []
            for t in range(rnd.randint(6, 10)):
                sid = f"{aid}t{t + 1:02d}"
                song = {"id": sid, "title": f"{rnd.choice(ADJ)} {rnd.choice(NOUN)}", "artist": artist, "album": title,
                        "album_id": aid, "duration": 25, "track": t + 1, "disc": 1, "genre": genre}
                self._songs[sid] = song
                ids.append(sid)
            a["songs"] = len(ids)
            self._by_album[aid] = ids
            self._list.append(a)
        self._list.sort(key=lambda a: (a["artist"].lower(), a["title"].lower()))

    def _load_albums(self) -> list[dict]:
        return list(self._list)

    def album_songs(self, album_id: str) -> list[dict]:
        return [self._songs[i] for i in self._by_album.get(album_id, [])]

    def song(self, song_id: str) -> dict | None:
        return self._songs.get(song_id)

    def search(self, q: str, limit: int = 30) -> dict:
        q = q.lower()
        songs = [s for s in self._songs.values() if q in s["title"].lower() or q in s["artist"].lower()]
        return {"songs": songs[:limit], "albums": [a for a in self._list if q in a["title"].lower() or q in a["artist"].lower()][:12]}

    def categories(self) -> list[dict]:
        return [{"id": f"genre:{g}", "name": g, "kind": "genre"} for g in GENRES]

    def category_songs(self, cid: str) -> list[dict]:
        if cid.startswith("genre:"):
            g = cid[6:]
            return [s for a in self._list if a["genre"] == g for s in self.album_songs(a["id"])]
        return super().category_songs(cid)

    def stream_url(self, song_id: str) -> str:
        return f"/media/{song_id}"

    # a short, quiet tune per song, made once
    def file(self, song_id: str) -> Path | None:
        if song_id not in self._songs:
            return None
        d = config.DATA_DIR / "demo"
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{song_id}.wav"
        if not p.exists():
            p.write_bytes(_tune(song_id, self._songs[song_id]["duration"]))
        return p

    def art(self, item_id: str, size: int = 500):
        a = next((x for x in self._list if x["id"] == item_id), None)
        if a is None and item_id in self._songs:
            a = next(x for x in self._list if x["id"] == self._songs[item_id]["album_id"])
        if a is None:
            return None
        return _label(a, max(64, min(1000, size))), "image/png"

    def status(self) -> dict:
        return {"ok": True, "kind": self.kind, "server": "Demo library", "albums": len(self._list)}


def _tune(seed: str, seconds: int) -> bytes:
    rnd = random.Random(seed)
    rate = 16000
    root = rnd.choice([196.0, 220.0, 246.9, 261.6, 293.7])
    steps = [0, 4, 7, 12, 7, 4, 9, 5]
    rnd.shuffle(steps)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        beat = 0.5
        for n in range(int(seconds / beat)):
            f = root * 2 ** (steps[n % len(steps)] / 12)
            for k in range(int(rate * beat)):
                t = k / rate
                env = min(1, t * 40) * math.exp(-t * 4)
                v = 0.18 * env * (math.sin(2 * math.pi * f * t) + 0.3 * math.sin(4 * math.pi * f * t))
                frames += struct.pack("<h", int(v * 32767))
        w.writeframes(bytes(frames))
    return buf.getvalue()


def _label(a: dict, size: int) -> bytes:
    """A printed CD face: bold colours, the title round the top, the artist below, rings."""
    from PIL import Image, ImageDraw, ImageFont

    S = 512
    bg, fg = PALETTE[a["style"]]
    h = int(hashlib.md5(a["id"].encode()).hexdigest(), 16)
    img = Image.new("RGB", (S, S), bg)
    d = ImageDraw.Draw(img)
    # a pattern so labels are easy to tell apart, even small
    kind = h % 4
    accent = tuple(min(255, int(c * 0.75 + f * 0.25)) for c, f in zip(bg, fg))
    if kind == 0:
        for r in range(40, 360, 28):
            d.ellipse([S / 2 - r, S / 2 - r, S / 2 + r, S / 2 + r], outline=accent, width=6)
    elif kind == 1:
        for x in range(-S, S, 48):
            d.polygon([(x, 0), (x + 24, 0), (x + 24 + S, S), (x + S, S)], fill=accent)
    elif kind == 2:
        d.pieslice([-S / 2, -S / 2, S * 1.5, S * 1.5], 200, 340, fill=accent)
    else:
        for y in range(0, S, 64):
            d.rectangle([0, y, S, y + 24], fill=accent)

    def font(px):
        for name in ("DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "Arial Bold.ttf"):
            try:
                return ImageFont.truetype(name, px)
            except OSError:
                continue
        return ImageFont.load_default()

    def center(text, y, px, fill):
        f = font(px)
        while d.textlength(text, font=f) > S * 0.78 and px > 18:
            px -= 4
            f = font(px)
        d.text((S / 2, y), text, font=f, fill=fill, anchor="mm")

    center(a["title"].upper(), S * 0.22, 54, fg)
    center(a["artist"], S * 0.78, 34, fg)
    center(f"{a['genre']} · {a['year']}", S * 0.87, 22, fg)
    # the hole and the clear ring round it (the TV draws the disc's own hub on top)
    d.ellipse([S / 2 - 70, S / 2 - 70, S / 2 + 70, S / 2 + 70], fill=fg)
    d.ellipse([S / 2 - 58, S / 2 - 58, S / 2 + 58, S / 2 + 58], fill=bg)
    img = img.resize((size, size), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()
