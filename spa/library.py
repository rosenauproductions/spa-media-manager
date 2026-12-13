"""Video/image signage store: assets, playlists, schedules and what should be on screen now.

Everything lives in one JSON file (config.SIGNAGE_FILE) shared by the web app and the player.
"""
from __future__ import annotations

import datetime as dt
import random
import threading
import uuid
from pathlib import Path

from . import config

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
VIDEO_EXT = {".mp4", ".m4v", ".mkv", ".mov", ".webm", ".avi", ".mpg", ".mpeg", ".ts"}
ALL_ID = "all"  # built-in playlist: every enabled asset, in library order

EMPTY = {
    "assets": [],
    "playlists": [],
    "schedules": [],
    "default_playlist": ALL_ID,
    "override": None,
    "blank": False,
}

_lock = threading.RLock()


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def kind_for(filename: str) -> str | None:
    ext = Path(filename).suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    return None


def load() -> dict:
    data = config.read_json(config.SIGNAGE_FILE, EMPTY)
    for k, v in EMPTY.items():
        data.setdefault(k, v)
    return data


def save(data: dict) -> None:
    config.write_json(config.SIGNAGE_FILE, data)


class Store:
    """Locked read-modify-write: `with Store() as data: ...` saves on exit."""

    def __enter__(self) -> dict:
        _lock.acquire()
        self.data = load()
        return self.data

    def __exit__(self, exc_type, *_):
        try:
            if exc_type is None:
                save(self.data)
        finally:
            _lock.release()


def asset_path(asset: dict) -> Path:
    return config.SIGNAGE_DIR / asset["filename"]


def variants_dir(asset_id: str) -> Path:
    return config.SIGNAGE_DIR / ".optimized" / asset_id


def play_path(asset: dict, screen: str | None) -> Path:
    """The file to play: the copy optimized for this screen size if there is one."""
    if screen and asset.get("kind") == "video":
        v = (asset.get("variants") or {}).get(screen)
        if v and v.get("file"):
            p = variants_dir(asset["id"]) / v["file"]
            if p.exists():
                return p
    return asset_path(asset)


# ---------- scheduling ----------

def _parse_hm(s: str) -> dt.time:
    h, m = (s or "00:00").split(":")[:2]
    return dt.time(int(h), int(m))


def _parse_date(s: str | None) -> dt.date | None:
    if not s:
        return None
    try:
        return dt.date.fromisoformat(s[:10])
    except ValueError:
        return None


def in_date_window(item: dict, day: dt.date) -> bool:
    start, end = _parse_date(item.get("start_date")), _parse_date(item.get("end_date"))
    if start and day < start:
        return False
    if end and day > end:
        return False
    return True


def schedule_matches(rule: dict, now: dt.datetime) -> bool:
    """Days are 0=Mon..6=Sun. A window that ends before it starts runs overnight."""
    if not rule.get("enabled", True):
        return False
    days = rule.get("days") or list(range(7))
    start, end = _parse_hm(rule.get("start", "00:00")), _parse_hm(rule.get("end", "00:00"))
    t = now.time()
    if start == end:  # all day
        day = now.date()
    elif start < end:
        if not (start <= t < end):
            return False
        day = now.date()
    else:  # overnight
        if t >= start:
            day = now.date()
        elif t < end:
            day = now.date() - dt.timedelta(days=1)
        else:
            return False
    return day.weekday() in days and in_date_window(rule, day)


def playable(asset: dict, today: dt.date) -> bool:
    return bool(asset.get("enabled", True)) and in_date_window(asset, today)


def playlist_assets(data: dict, playlist_id: str, today: dt.date) -> list[dict]:
    by_id = {a["id"]: a for a in data["assets"]}
    if playlist_id == ALL_ID:
        items = [dict(a) for a in data["assets"]]
        shuffle = False
    else:
        pl = next((p for p in data["playlists"] if p["id"] == playlist_id), None)
        if not pl:
            return []
        items = []
        for entry in pl.get("items", []):
            a = by_id.get(entry["asset_id"])
            if a:
                a = dict(a)
                if entry.get("duration"):
                    a["duration"] = entry["duration"]
                items.append(a)
        shuffle = pl.get("shuffle", False)
    items = [a for a in items if playable(a, today)]
    if shuffle:
        random.shuffle(items)
    return items


def playlist_name(data: dict, pid: str | None) -> str:
    if pid == ALL_ID:
        return "All videos & images"
    return next((p["name"] for p in data["playlists"] if p["id"] == pid), "(missing playlist)")


def resolve(data: dict, now: dt.datetime | None = None) -> dict:
    """What should the screen show right now?"""
    now = now or dt.datetime.now()
    today = now.date()
    if data.get("blank"):
        return {"source": "blank", "label": "Screen blanked", "items": []}
    from . import sleep

    if sleep.screen_asleep():
        return {"source": "blank", "label": "Screen blanked", "items": [], "sleep": True}

    ov = data.get("override")
    if ov:
        until = ov.get("until")
        if until and dt.datetime.fromisoformat(until) <= now:
            ov = None
    if ov:
        if ov["kind"] == "asset":
            a = next((x for x in data["assets"] if x["id"] == ov["id"]), None)
            items = [a] if a else []
            label = f"Playing now: {a['name']}" if a else "Playing now"
        else:
            # A "play now" playlist ignores the disabled flag? No: disabled stays disabled.
            items = playlist_assets(data, ov["id"], today)
            label = f"Playing now: {playlist_name(data, ov['id'])}"
        return {"source": "override", "label": label, "playlist_id": ov.get("id"), "items": items}

    for rule in data.get("schedules", []):
        if schedule_matches(rule, now):
            items = playlist_assets(data, rule["playlist_id"], today)
            if items:
                return {
                    "source": "schedule",
                    "label": f"Schedule: {rule.get('name') or playlist_name(data, rule['playlist_id'])}",
                    "schedule_id": rule["id"],
                    "playlist_id": rule["playlist_id"],
                    "items": items,
                }

    pid = data.get("default_playlist") or ALL_ID
    return {
        "source": "default",
        "label": f"Default: {playlist_name(data, pid)}",
        "playlist_id": pid,
        "items": playlist_assets(data, pid, today),
    }
