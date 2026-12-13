"""Import a .zip of music (Artist/Album/Song.mp3 …) into the library, keeping its folders.

Runs in the background and reports progress through the same job list as YouTube
downloads, so the Library page shows it.
"""
from __future__ import annotations

import datetime as dt
import logging
import shutil
import threading
import uuid
import zipfile
from pathlib import Path, PurePosixPath

from . import config, music, youtube
from .media_tools import safe_name

log = logging.getLogger("spa.zipimport")
COVER_EXT = {".jpg", ".jpeg", ".png", ".webp"}
SKIP_PARTS = {"__MACOSX", ".DS_Store", "Thumbs.db", "desktop.ini"}
KEEP_FREE = 1024**3  # always leave 1 GB free


def _clean_parts(info: zipfile.ZipInfo) -> list[str] | None:
    """Safe folder/file names for one zip entry, or None to skip it."""
    name = info.filename
    if not info.flag_bits & 0x800 and not name.isascii():
        try:  # zips without the UTF-8 flag (e.g. made on a Mac) get misread as cp437
            name = name.encode("cp437").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    parts = [p for p in PurePosixPath(name.replace("\\", "/")).parts if p not in ("", ".", "/")]
    if not parts or any(p == ".." or p in SKIP_PARTS or p.startswith("._") for p in parts):
        return None
    return [safe_name(p)[:120] for p in parts]


def plan(zip_path: Path, music_ext: set[str], zip_name: str) -> tuple[list[tuple[zipfile.ZipInfo, Path]], int]:
    """Work out where each song goes. Returns [(entry, destination)] and total bytes."""
    with zipfile.ZipFile(zip_path) as z:
        entries = []
        for info in z.infolist():
            if info.is_dir():
                continue
            parts = _clean_parts(info)
            if not parts:
                continue
            ext = Path(parts[-1]).suffix.lower()
            if ext not in music_ext and ext not in COVER_EXT:
                continue
            entries.append((info, parts))
    if not entries:
        return [], 0
    # One wrapping folder ("Music/Artist/…") keeps its name; otherwise use the zip's name.
    tops = {p[0] for _, p in entries if len(p) > 1}
    loose = any(len(p) == 1 for _, p in entries)
    if len(tops) == 1 and not loose:
        base = config.MUSIC_DIR
    else:
        base = config.MUSIC_DIR / safe_name(Path(zip_name).stem or "Imported")
    out, total = [], 0
    root = config.MUSIC_DIR.resolve()
    for info, parts in entries:
        dest = base.joinpath(*parts)
        if root not in dest.resolve().parents:
            continue
        out.append((info, dest))
        total += info.file_size
    return out, total


def start(zip_path: Path, zip_name: str, music_ext: set[str]) -> dict:
    job = {"id": uuid.uuid4().hex[:8], "url": zip_name, "status": "running", "message": "Opening the zip…",
           "started": dt.datetime.now().isoformat(timespec="seconds"), "files": [], "kind": "zip"}
    with youtube._lock:
        youtube._jobs[job["id"]] = job
    threading.Thread(target=_run, args=(job, zip_path, zip_name, music_ext), daemon=True).start()
    return dict(job)


def _set(job: dict, **kw) -> None:
    with youtube._lock:
        job.update(kw)


def _run(job: dict, zip_path: Path, zip_name: str, music_ext: set[str]) -> None:
    try:
        config.MUSIC_DIR.mkdir(parents=True, exist_ok=True)
        try:
            items, total = plan(zip_path, music_ext, zip_name)
        except zipfile.BadZipFile:
            return _set(job, status="error", message="That file isn't a valid zip")
        songs = [d for _, d in items if d.suffix.lower() in music_ext]
        if not songs:
            return _set(job, status="error", message="No music files found in the zip")
        free = shutil.disk_usage(config.MUSIC_DIR).free
        if total > free - KEEP_FREE:
            return _set(job, status="error",
                        message=f"Not enough space: needs {total / 1e9:.1f} GB, {max(0, free - KEEP_FREE) / 1e9:.1f} GB free")
        added = skipped = 0
        with zipfile.ZipFile(zip_path) as z:
            for i, (info, dest) in enumerate(items, 1):
                if dest.exists() and dest.stat().st_size == info.file_size:
                    skipped += 1  # already have it (e.g. the same zip uploaded twice)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".part")
                with z.open(info) as src, tmp.open("wb") as out:
                    written = 0
                    while chunk := src.read(1024 * 1024):
                        written += len(chunk)
                        if written > info.file_size + 1024:  # lies about its size: refuse
                            raise ValueError(f"{info.filename} is larger than the zip says")
                        out.write(chunk)
                tmp.replace(dest)
                if dest.suffix.lower() in music_ext:
                    added += 1
                if i % 10 == 0:
                    _set(job, message=f"Unpacking… {i} of {len(items)} files")
        music.update_library()
        folders = len({d.parent for d in songs})
        msg = f"Added {added} song(s) in {folders} folder(s) from {zip_name}"
        if skipped:
            msg += f" ({skipped} already there)"
        _set(job, status="done", message=msg)
    except Exception as e:  # report, never crash the web app
        log.exception("zip import")
        _set(job, status="error", message=f"Zip import failed: {e}")
    finally:
        zip_path.unlink(missing_ok=True)
