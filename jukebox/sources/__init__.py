"""Media sources. The brain only needs: list albums, songs of an album, search, random songs,
cover art, and a URL the TV can stream a song from. Jellyfin first; a plain folder works too."""
from __future__ import annotations

import threading

from .base import Source, SourceError  # noqa: F401

_lock = threading.Lock()
_current: Source | None = None
_key = None
_forced: Source | None = None


def make(cfg: dict) -> Source:
    kind = cfg.get("kind", "jellyfin")
    if kind == "jellyfin":
        from .jellyfin import Jellyfin

        return Jellyfin(cfg.get("jellyfin_url", ""), cfg.get("jellyfin_api_key", ""), cfg.get("jellyfin_user", ""))
    if kind == "folder":
        from .folder import Folder

        return Folder(cfg.get("folder", ""))
    raise SourceError(f"Unknown source: {kind}")


def get(cfg: dict) -> Source:
    """The source for these settings; made again only when the settings change."""
    global _current, _key
    if _forced is not None:
        return _forced
    key = tuple(sorted((k, str(v)) for k, v in cfg.items()))
    with _lock:
        if _current is None or key != _key:
            _current, _key = make(cfg), key
        return _current


def set_for_tests(src: Source | None) -> None:
    global _forced
    _forced = src
