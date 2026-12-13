"""Disc art, the SpaCast way: the album's own picture always comes first (from the source, a
folder image, or the picture inside the song file). Only albums with none get a cover looked up
online (Apple Music / MusicBrainz, artist + album names only). Covers found or picked are kept in
the brain's data folder; your music is never changed. "Use local artwork" undoes a pick and
stops lookups for that album."""
from __future__ import annotations

import io
import logging
import threading
import urllib.request

from . import config

log = logging.getLogger("jukebox.art")
COVERS = config.DATA_DIR / "covers"
STATE = config.STATE_DIR / "covers.json"
_lock = threading.Lock()
_looking: set[str] = set()
OK_HOSTS = tuple(f"https://is{n}-ssl.mzstatic.com/" for n in range(1, 6)) + ("https://coverartarchive.org/",)


def _state() -> dict:
    return config.read_json(STATE, {})


def _set(aid: str, **kv) -> None:
    with _lock:
        st = _state()
        st.setdefault(aid, {}).update(kv)
        config.write_json(STATE, st)


def _clear_cache(aid: str) -> None:
    for f in config.ART_CACHE.glob(f"{aid}_*"):
        f.unlink(missing_ok=True)


def ours(aid: str):
    return COVERS / f"{aid}.jpg"


def embedded(path) -> tuple[bytes, str] | None:
    """The picture inside a song file (MP3, M4A, FLAC, OGG)."""
    try:
        import mutagen

        f = mutagen.File(path)
        if f is None:
            return None
        for p in getattr(f, "pictures", []) or []:            # FLAC / OGG
            return p.data, p.mime or "image/jpeg"
        tags = f.tags or {}
        for k in list(tags.keys()):
            if str(k).startswith("APIC"):                    # MP3
                return tags[k].data, tags[k].mime or "image/jpeg"
        if "covr" in tags and tags["covr"]:                  # M4A
            return bytes(tags["covr"][0]), "image/jpeg"
    except Exception:
        return None
    return None


def get(src, album: dict | None, item_id: str, size: int) -> tuple[bytes, str] | None:
    aid = album["id"] if album else item_id
    st = _state().get(aid, {})
    mine = ours(aid)
    if st.get("override") and mine.exists():
        return mine.read_bytes(), "image/jpeg"
    got = src.art(item_id, size)
    if got:
        return got
    if mine.exists():
        return mine.read_bytes(), "image/jpeg"
    if album and not st.get("local") and not st.get("tried") and config.load().get("art_online", True):
        _lookup_later(aid, album.get("artist", ""), album.get("title", ""))
    return None


def _lookup_later(aid: str, artist: str, title: str) -> None:
    if aid in _looking or not title:
        return
    _looking.add(aid)

    def run():
        try:
            from spa.artwork import candidates

            found = [c for c in candidates(artist, title) if c["score"] >= 0.72]
            _set(aid, tried=True)
            if found:
                save_url(aid, found[0]["url"], how="found")
        except Exception as e:
            log.info("cover lookup for %s failed: %s", title, e)
        finally:
            _looking.discard(aid)
    threading.Thread(target=run, daemon=True).start()


def find(artist: str, title: str) -> list[dict]:
    from spa.artwork import candidates

    return candidates(artist, title)


def save_url(aid: str, url: str, how: str = "picked") -> None:
    if not url.startswith(OK_HOSTS):
        raise ValueError("Only covers found here can be saved")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Jukebox/1.0"}), timeout=20) as r:
        data = r.read(12_000_000)
    from PIL import Image

    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((1000, 1000))
    COVERS.mkdir(parents=True, exist_ok=True)
    img.save(ours(aid), "JPEG", quality=90)
    _set(aid, how=how, override=how == "picked", local=False)
    _clear_cache(aid)


def use_local(aid: str) -> None:
    ours(aid).unlink(missing_ok=True)
    _set(aid, override=False, local=True, tried=True, how=None)
    _clear_cache(aid)


def info(aid: str) -> dict:
    st = _state().get(aid, {})
    return {"how": st.get("how"), "local_only": bool(st.get("local")), "ours": ours(aid).exists()}
