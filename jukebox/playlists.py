"""The owner's playlist editor: look at a Jellyfin playlist, take songs out, move them, add them,
and clear out repeats. Before anything is taken out, the playlist's order is saved, so it can be put back."""
from __future__ import annotations

import json
import re
import time

from . import config
from .sources.base import SourceError

BACKUPS = 10   # kept per playlist


def editor(src):
    if not hasattr(src, "playlist_items"):
        raise SourceError("Playlists can be edited when the music comes from Jellyfin")
    return src


def _key(song: dict, loose: bool) -> str:
    if not loose:
        return song["id"]
    norm = lambda t: re.sub(r"\s+", " ", re.sub(r"\(.*?\)|\[.*?\]|[^\w\s]", "", (t or "").lower())).strip()
    return norm(song.get("title")) + "|" + norm((song.get("artist") or "").split(",")[0])


def duplicates(items: list[dict], loose: bool = False) -> list[dict]:
    """Entries that repeat an earlier one; the first of each stays. loose: same title and artist counts too
    (the same song from two albums)."""
    seen, out = set(), []
    for it in items:
        k = _key(it, loose)
        if k in seen:
            out.append(it)
        else:
            seen.add(k)
    return out


def _dir(pid: str):
    d = config.DATA_DIR / "playlist-backups" / re.sub(r"[^\w-]", "", pid)
    d.mkdir(parents=True, exist_ok=True)
    return d


def backup(pid: str, name: str, items: list[dict], why: str) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = _dir(pid) / f"{stamp}.json"
    path.write_text(json.dumps({"id": pid, "name": name, "why": why, "at": time.time(),
                                "songs": [{"id": i["id"], "title": i.get("title"), "artist": i.get("artist")} for i in items]}))
    for old in sorted(_dir(pid).glob("*.json"))[:-BACKUPS]:
        old.unlink()
    return stamp


def backups(pid: str) -> list[dict]:
    out = []
    for p in sorted(_dir(pid).glob("*.json"), reverse=True):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        out.append({"stamp": p.stem, "why": d.get("why", ""), "at": d.get("at"), "count": len(d.get("songs") or [])})
    return out


def name_of(src, pid: str) -> str:
    return next((p["name"] for p in src.playlists() if p["id"] == pid), "Playlist")


def change(src, pid: str, direct, wanted) -> str:
    """Try the change itself; if Jellyfin refuses (newer versions let only the owner edit), build the playlist
    again with the wanted songs in order. Returns the playlist's id, which is new after a rebuild."""
    try:
        direct()
        return pid
    except SourceError as e:
        if type(e).__name__ != "Forbidden" or not hasattr(src, "playlist_replace"):
            raise
    new = src.playlist_replace(pid, name_of(src, pid), wanted())
    for f in _dir(pid).glob("*.json"):   # the saved copies go with it
        f.replace(_dir(new) / f.name)
    return new


def _move_list(items: list[dict], entry: str, index: int) -> list[str]:
    ids = [i for i in items if i["entry"] != entry]
    it = next((i for i in items if i["entry"] == entry), None)
    if it:
        ids.insert(max(0, min(len(ids), index)), it)
    return [i["id"] for i in ids]


def remove(src, pid: str, entries: list[str]) -> str:
    items = src.playlist_items(pid)
    backup(pid, name_of(src, pid), items, f"before taking out {len(entries)}")
    return change(src, pid, lambda: src.playlist_remove(pid, entries), lambda: [i["id"] for i in items if i["entry"] not in set(entries)])


def move(src, pid: str, entry: str, index: int) -> str:
    items = src.playlist_items(pid)
    return change(src, pid, lambda: src.playlist_move(pid, entry, index), lambda: _move_list(items, entry, index))


def restore(src, pid: str, stamp: str) -> tuple[int, str]:
    p = _dir(pid) / (re.sub(r"[^\w-]", "", stamp) + ".json")
    if not p.exists():
        raise SourceError("That saved copy is gone")
    songs = [s["id"] for s in json.loads(p.read_text()).get("songs") or []]
    now = src.playlist_items(pid)
    backup(pid, name_of(src, pid), now, "before putting back " + stamp)

    def direct():
        if now:
            src.playlist_remove(pid, [i["entry"] for i in now])
        src.playlist_add(pid, songs)
    return len(songs), change(src, pid, direct, lambda: songs)


def remove_duplicates(src, pid: str, loose: bool) -> dict:
    items = src.playlist_items(pid)
    dup = duplicates(items, loose)
    if not dup:
        return {"removed": 0, "left": len(items), "id": pid}
    stamp = backup(pid, name_of(src, pid), items, f"before removing {len(dup)} repeats")
    gone = {d["entry"] for d in dup}
    new = change(src, pid, lambda: src.playlist_remove(pid, list(gone)), lambda: [i["id"] for i in items if i["entry"] not in gone])
    return {"removed": len(dup), "left": len(items) - len(dup), "backup": stamp, "id": new}
