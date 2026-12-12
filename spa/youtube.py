"""YouTube (and other sites yt-dlp supports) to audio, via yt-dlp.

Note: YouTube's terms don't allow downloading; this is for personal use and breaks
now and then when YouTube changes things. Running ./update.sh refreshes yt-dlp.
"""
from __future__ import annotations

import datetime as dt
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from . import config, music

_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def _ytdlp() -> list[str]:
    return [sys.executable, "-m", "yt_dlp"]


def jobs() -> list[dict]:
    with _lock:
        return sorted((dict(j) for j in _jobs.values()), key=lambda j: j["started"], reverse=True)[:20]


def download(url: str, playlist: bool = False, add_to: str | None = None) -> dict:
    job = {
        "id": uuid.uuid4().hex[:8],
        "url": url,
        "status": "running",
        "message": "Starting…",
        "started": dt.datetime.now().isoformat(timespec="seconds"),
        "files": [],
    }
    with _lock:
        _jobs[job["id"]] = job
    threading.Thread(target=_run, args=(job, playlist, add_to), daemon=True).start()
    return dict(job)


def _run(job: dict, playlist: bool, add_to: str | None) -> None:
    out_dir = config.MUSIC_DIR / "YouTube"
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = _ytdlp() + [
        "--newline",
        "--no-progress",
        "-f", "bestaudio[ext=m4a]/bestaudio",
        "-x",  # audio only, kept in its original format (no slow re-encode on the Pi)
        "--embed-metadata",
        "--yes-playlist" if playlist else "--no-playlist",
        "--max-downloads", "200",
        "-o", str(out_dir / "%(title).90B [%(id)s].%(ext)s"),
        "--print", "after_move:filepath",
        job["url"],
    ]
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        last = ""
        for line in p.stdout:
            line = line.strip()
            if not line:
                continue
            if line.startswith(str(out_dir)):
                job["files"].append(line)
                job["message"] = f"Saved {len(job['files'])} track(s)"
            else:
                last = line
                if line.startswith("[download]") or line.startswith("[ExtractAudio]"):
                    job["message"] = line[:160]
        rc = p.wait()
        if job["files"]:
            music.update_library()
            if add_to:
                _add_after_scan(job, add_to)
            job["status"] = "done"
            job["message"] = f"Saved {len(job['files'])} track(s) to the YouTube folder"
        else:
            job["status"] = "error"
            job["message"] = last[-300:] or f"yt-dlp exited with {rc}"
    except Exception as e:
        job["status"] = "error"
        job["message"] = str(e)


def _add_after_scan(job: dict, playlist: str) -> None:
    rel = [str(Path(f).relative_to(config.MUSIC_DIR)) for f in job["files"]]
    for _ in range(30):  # wait for MPD to finish scanning the new files
        if not music.status()["updating"]:
            break
        time.sleep(1)
    try:
        music.playlist_add(playlist, rel)
    except music.MusicError as e:
        job["message"] = f"Saved, but couldn't add to playlist: {e}"


def stream_url(url: str) -> str:
    """Resolve a direct audio URL for 'play without saving'. Links expire after a few hours."""
    r = subprocess.run(
        _ytdlp() + ["-f", "bestaudio", "-g", "--no-playlist", url],
        capture_output=True, text=True, timeout=60,
    )
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError((r.stderr or "Could not get audio").strip()[-300:])
    return r.stdout.strip().splitlines()[0]
