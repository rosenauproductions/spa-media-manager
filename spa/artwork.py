"""Album artwork: find covers online for albums that have none, and save them as cover.jpg
in the album's folder (so they work offline afterwards and everywhere SpaCast shows art).

Sources (no account needed): Apple's iTunes Search API and MusicBrainz + Cover Art Archive.
Only the artist and album names are sent.
"""
from __future__ import annotations

import collections
import datetime as dt
import difflib
import io
import json
import logging
import re
import threading
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

from . import config, media_tools, music

log = logging.getLogger("spa.artwork")
UA = {"User-Agent": "SpaCast/1.0 (spa music player)"}
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")
CACHE = config.STATE_DIR / "artwork.json"
_lock = threading.Lock()
job: dict = {}


def _get_json(url: str, timeout: float = 8):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read(2_000_000))


OURS = "cover-spacast.jpg"  # covers SpaCast found or you uploaded; your own files are never touched


def folder_image(folder: Path) -> Path | None:
    """The album's own picture (from your music), if it has one."""
    if not folder.is_dir():
        return None
    imgs = [f for f in folder.iterdir() if f.suffix.lower() in IMG_EXT and not f.name.startswith(".") and f.name != OURS
            and not any(k in f.stem.lower() for k in ("fanart", "logo", "banner", "clearart"))]
    rank = lambda f: next((i for i, k in enumerate(("cover", "folder", "front", "album")) if k in f.stem.lower()), 9)
    return sorted(imgs, key=rank)[0] if imgs else None


def _embedded(file: str) -> bool:
    try:
        with music.mpd() as c:
            data = c.readpicture(file)
        return bool(data and data.get("binary"))
    except Exception:
        return False


def albums() -> list[dict]:
    """Albums = folders of songs, with their artist/album tags and whether they have a cover."""
    groups: dict[str, list[dict]] = collections.defaultdict(list)
    for t in music.library():
        if t["stream"] or "/" not in t["file"]:
            continue
        groups[t["file"].rsplit("/", 1)[0]].append(t)
    cache = config.read_json(CACHE, {})
    out = []
    for folder, tracks in sorted(groups.items()):
        p = config.MUSIC_DIR / folder
        cover = "folder" if folder_image(p) else None
        if not cover:
            key = f"embedded:{tracks[0]['file']}"
            if key not in cache:
                cache[key] = _embedded(tracks[0]["file"])
            cover = "embedded" if cache[key] else None
        ours = (p / OURS).exists()
        in_use = "spacast" if ours and (cache.get(f"override:{folder}") or not cover) else cover
        common = lambda k: (collections.Counter(t[k] for t in tracks if t.get(k)).most_common(1) or [("", 0)])[0][0]
        parts = folder.split("/")
        out.append({"folder": folder, "artist": common("artist") or (parts[-2] if len(parts) > 1 else ""),
                    "album": common("album") or parts[-1], "tracks": len(tracks),
                    "cover": in_use, "local": cover, "found": ours, "added_by": cache.get(f"cover:{folder}") if ours else None,
                    "locked_local": bool(cache.get(f"local:{folder}")), "first": tracks[0]["file"]})
    config.write_json(CACHE, cache)
    return out


def _norm(s: str) -> str:
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", (s or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def score(artist: str, album: str, c: dict) -> float:
    a = difflib.SequenceMatcher(None, _norm(album), _norm(c.get("album", ""))).ratio()
    if not artist or _norm(artist) in ("various artists", "various"):
        return a
    b = difflib.SequenceMatcher(None, _norm(artist), _norm(c.get("artist", ""))).ratio()
    return a * 0.65 + b * 0.35


def candidates(artist: str, album: str) -> list[dict]:
    """Cover options, best first: [{url, thumb, album, artist, source, score}]."""
    found = []
    term = f"{artist} {album}".strip() if _norm(artist) not in ("various artists", "various") else album
    try:
        q = urllib.parse.urlencode({"term": term, "entity": "album", "limit": 10, "media": "music"})
        for r in _get_json("https://itunes.apple.com/search?" + q).get("results", []):
            art = r.get("artworkUrl100")
            if art:
                found.append({"url": art.replace("100x100bb", "1000x1000bb"), "thumb": art.replace("100x100bb", "300x300bb"),
                              "album": r.get("collectionName", ""), "artist": r.get("artistName", ""), "source": "Apple Music"})
    except Exception as e:
        log.info("itunes: %s", e)
    try:
        query = f'release:"{album}"' + (f' AND artist:"{artist}"' if _norm(artist) not in ("various artists", "various", "") else "")
        q = urllib.parse.urlencode({"query": query, "fmt": "json", "limit": 6})
        for r in _get_json("https://musicbrainz.org/ws/2/release/?" + q).get("releases", []):
            if (r.get("cover-art-archive") or {}).get("front") is False:
                continue
            rid = r["id"]
            found.append({"url": f"https://coverartarchive.org/release/{rid}/front-1200",
                          "thumb": f"https://coverartarchive.org/release/{rid}/front-250",
                          "album": r.get("title", ""), "artist": ", ".join(a.get("name", "") for a in r.get("artist-credit", []) if isinstance(a, dict)),
                          "source": "MusicBrainz"})
    except Exception as e:
        log.info("musicbrainz: %s", e)
    for c in found:
        c["score"] = round(score(artist, album, c), 2)
    seen, out = set(), []
    for c in sorted(found, key=lambda c: -c["score"]):
        if c["url"] not in seen:
            seen.add(c["url"])
            out.append(c)
    return out[:12]


def _folder(folder: str) -> Path:
    try:
        d = media_tools.inside(config.MUSIC_DIR, folder)
    except ValueError as e:
        raise ValueError("Bad folder") from e
    if not d.is_dir():
        raise ValueError("That album folder doesn't exist")
    return d


def _mark(folder: str, how: str | None) -> None:
    cache = config.read_json(CACHE, {})
    if how:
        cache[f"cover:{folder}"] = how
    else:
        cache.pop(f"cover:{folder}", None)
    config.write_json(CACHE, cache)


def how_added(folder: str) -> str | None:
    """'auto' (matched by SpaCast), 'picked', 'uploaded', or None."""
    return config.read_json(CACHE, {}).get(f"cover:{folder}")


def has_local(folder: str, first_file: str | None = None) -> bool:
    d = config.MUSIC_DIR / folder
    if folder_image(d):
        return True
    return bool(first_file) and _embedded(first_file)


def best_cover(folder: str, first_file: str | None = None) -> tuple[str, Path | bytes] | None:
    """Local first, always: the album's own picture, then art inside the song file, then a
    cover SpaCast found/you uploaded. (Only if you chose a cover for an album that has its own
    art does your choice come first; "Use local artwork" undoes that.)"""
    d = config.MUSIC_DIR / folder
    ours = d / OURS
    override = config.read_json(CACHE, {}).get(f"override:{folder}")
    if override and ours.exists():
        return "spacast", ours
    img = folder_image(d)
    if img:
        return "folder", img
    if first_file:
        try:
            with music.mpd() as c:
                data = c.readpicture(first_file)
            if data and data.get("binary"):
                return "embedded", data["binary"]
        except Exception:
            pass
    if ours.exists():
        return "spacast", ours
    return None


def _save_image(folder: str, data: bytes, how: str, first_file: str | None = None) -> Path:
    dest_dir = _folder(folder)
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    img.thumbnail((1000, 1000))
    dest = dest_dir / OURS
    img.save(dest, "JPEG", quality=90)
    _mark(folder, how)
    cache = config.read_json(CACHE, {})
    if how in ("picked", "uploaded") and has_local(folder, first_file):
        cache[f"override:{folder}"] = True  # you chose this over the album's own art
    cache.pop(f"local:{folder}", None)
    config.write_json(CACHE, cache)
    return dest


def use_local(folder: str) -> str:
    """Force the album's own artwork: remove what SpaCast added and never match it online again."""
    d = _folder(folder)
    (d / OURS).unlink(missing_ok=True)
    cache = config.read_json(CACHE, {})
    for k in (f"cover:{folder}", f"override:{folder}"):
        cache.pop(k, None)
    cache[f"local:{folder}"] = True
    cache[f"tried:{folder}"] = True
    config.write_json(CACHE, cache)
    return "Using the album's own artwork" if folder_image(d) else "Removed the cover SpaCast added"


def undo(folder: str) -> str:
    return use_local(folder)


def save_from_url(folder: str, url: str, how: str = "picked", first_file: str | None = None) -> Path:
    if not url.startswith(("https://is1-ssl.mzstatic.com/", "https://is2-ssl.mzstatic.com/", "https://is3-ssl.mzstatic.com/",
                           "https://is4-ssl.mzstatic.com/", "https://is5-ssl.mzstatic.com/", "https://coverartarchive.org/")):
        raise ValueError("Only covers found by SpaCast can be saved this way")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=15) as r:
        data = r.read(12_000_000)
    return _save_image(folder, data, how, first_file)


def save_upload(folder: str, data: bytes, first_file: str | None = None) -> Path:
    return _save_image(folder, data, "uploaded", first_file)


def auto_fill(min_score: float = 0.72) -> dict:
    """Give every album without a cover the best match, when it's a close match."""
    job.clear()
    job.update(status="running", done=0, saved=0, skipped=0, started=dt.datetime.now().isoformat(timespec="seconds"))

    def work():
        try:
            todo = [a for a in albums() if not a["cover"] and not a["locked_local"]]
            job["total"] = len(todo)
            for a in todo:
                job["current"] = f"{a['artist']} – {a['album']}"
                try:
                    best = next(iter(candidates(a["artist"], a["album"])), None)
                    if best and best["score"] >= min_score:
                        save_from_url(a["folder"], best["url"], "auto")
                        job["saved"] += 1
                    else:
                        job["skipped"] += 1
                except Exception as e:
                    log.info("auto artwork %s: %s", a["folder"], e)
                    job["skipped"] += 1
                job["done"] += 1
            job.update(status="done", current="")
        except Exception as e:
            job.update(status="error", current=str(e))

    threading.Thread(target=work, daemon=True).start()
    return dict(job)


def find_for_song(file: str) -> Image.Image | None:
    """Used by the TV overlay when a playing song has no art: fetch the best close match once
    and keep it as the album's cover.jpg."""
    if not config.load_settings().get("artwork_online", True) or "/" not in file:
        return None
    folder = file.rsplit("/", 1)[0]
    cache = config.read_json(CACHE, {})
    if cache.get(f"tried:{folder}") or cache.get(f"local:{folder}"):
        return None
    cache[f"tried:{folder}"] = True
    config.write_json(CACHE, cache)
    try:
        a = next((x for x in albums() if x["folder"] == folder), None)
        if not a:
            return None
        best = next(iter(candidates(a["artist"], a["album"])), None)
        if best and best["score"] >= 0.72:
            return Image.open(save_from_url(folder, best["url"], "auto")).convert("RGB")
    except Exception as e:
        log.info("artwork for %s: %s", folder, e)
    return None
