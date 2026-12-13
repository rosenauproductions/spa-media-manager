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
    if kind == "tv":
        from .tvlocal import TVLocal

        return TVLocal()
    if kind == "demo":
        from .demo import Demo

        return Demo()
    if kind == "kodi":
        from .kodi import Kodi

        return Kodi(cfg.get("kodi_url", ""), cfg.get("kodi_user", ""), cfg.get("kodi_pass", ""))
    if kind == "smb":
        from .remote import smb

        return smb(cfg.get("share_host", ""), cfg.get("share_user", ""), cfg.get("share_pass", ""), cfg.get("share_path", ""))
    if kind == "gdrive":
        from .remote import gdrive

        return gdrive(cfg.get("drive_token", ""), cfg.get("drive_folder", ""))
    raise SourceError(f"Unknown source: {kind}")


def get(cfg: dict) -> Source:
    """The source for these settings; made again only when the settings change."""
    global _current, _key
    if _forced is not None:
        return _forced
    key = tuple(sorted((k, str(v)) for k, v in cfg.items()))
    with _lock:
        if _current is None or key != _key:
            if _current is not None and hasattr(_current, "close"):
                _current.close()
            _current, _key = make(cfg), key
        return _current


def set_for_tests(src: Source | None) -> None:
    global _forced
    _forced = src
