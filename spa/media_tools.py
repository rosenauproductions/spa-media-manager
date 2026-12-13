"""File helpers: safe names, saving uploads, probing videos, thumbnails, importing from URLs."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import uuid
import datetime as dt
from pathlib import Path

from . import config, library

PI3_FRIENDLY = {"h264", "mjpeg", "png", "jpeg", "gif", "webp", "bmp"}


def safe_name(name: str) -> str:
    name = Path(name).name.strip().replace("\x00", "")
    name = re.sub(r"[^\w\-. ()\[\]&',]+", "_", name)
    return name.strip(". ") or "file"


def unique_path(folder: Path, name: str) -> Path:
    p = folder / safe_name(name)
    stem, suffix, i = p.stem, p.suffix, 2
    while p.exists():
        p = folder / f"{stem} ({i}){suffix}"
        i += 1
    return p


def inside(base: Path, rel: str) -> Path:
    """Resolve rel under base, refusing anything that escapes it."""
    p = (base / rel).resolve()
    if base.resolve() not in p.parents and p != base.resolve():
        raise ValueError("Path is outside the media folder")
    return p


def probe(path: Path) -> dict:
    if not shutil.which("ffprobe"):
        return {}
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=60,
        )
        info = json.loads(r.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    def _fps(r: str) -> float:
        try:
            n, d = (r or "0/1").split("/")
            return round(float(n) / float(d), 3) if float(d) else 0.0
        except ValueError:
            return 0.0

    out = {
        "codec": v.get("codec_name", ""),
        "width": v.get("width"),
        "height": v.get("height"),
        "length": float(info.get("format", {}).get("duration") or 0),
        "fps": _fps(v.get("avg_frame_rate") or v.get("r_frame_rate")),
        "bitrate": int(v.get("bit_rate") or info.get("format", {}).get("bit_rate") or 0),
        "pix_fmt": v.get("pix_fmt", ""),
        "has_audio": any(s.get("codec_type") == "audio" for s in info.get("streams", [])),
    }
    warn = []
    if out["codec"] and out["codec"] not in PI3_FRIENDLY:
        warn.append(f"{out['codec']} video may stutter on a Pi 3; H.264 plays best")
    if (out["height"] or 0) > 1080:
        warn.append("taller than 1080p; may stutter on a Pi 3")
    out["warning"] = "; ".join(warn)
    return out


def make_thumb(path: Path, asset_id: str, kind: str) -> None:
    if not shutil.which("ffmpeg"):
        return
    dest = config.THUMBS_DIR / f"{asset_id}.jpg"
    args = ["ffmpeg", "-y", "-v", "error"]
    if kind == "video":
        args += ["-ss", "2"]
    args += ["-i", str(path), "-frames:v", "1", "-vf", "scale=360:-2", str(dest)]
    try:
        subprocess.run(args, timeout=120, capture_output=True)
        if kind == "video" and not dest.exists():  # very short clip: grab first frame
            args.remove("-ss"), args.remove("2")
            subprocess.run(args, timeout=120, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        pass


def analyse_async(asset_id: str) -> None:
    def work():
        data = library.load()
        a = next((x for x in data["assets"] if x["id"] == asset_id), None)
        if not a:
            return
        path = library.asset_path(a)
        info = probe(path)
        make_thumb(path, asset_id, a["kind"])
        with library.Store() as d:
            for x in d["assets"]:
                if x["id"] == asset_id:
                    x.update({k: v for k, v in info.items() if v not in (None, "")})
                    x["warning"] = info.get("warning", "")
        if a["kind"] == "video":
            from . import optimize

            optimize.queue_new(asset_id)

    threading.Thread(target=work, daemon=True).start()


def register_asset(path: Path, name: str | None = None) -> dict:
    kind = library.kind_for(path.name)
    asset = {
        "id": library.new_id(),
        "name": name or path.stem,
        "filename": path.name,
        "kind": kind,
        "enabled": True,
        "duration": None,  # images: seconds on screen (None = default); videos: optional cap
        "start_date": "",
        "end_date": "",
        "size": path.stat().st_size,
        "added": dt.datetime.now().isoformat(timespec="seconds"),
    }
    with library.Store() as d:
        d["assets"].append(asset)
    analyse_async(asset["id"])
    return asset


# ---- import a video/image from a web link (direct file, YouTube, Vimeo …) ----
_imports: dict[str, dict] = {}


def import_jobs() -> list[dict]:
    return sorted((dict(j) for j in _imports.values()), key=lambda j: j["started"], reverse=True)[:20]


def import_url(url: str, name: str | None = None) -> dict:
    job = {"id": uuid.uuid4().hex[:8], "url": url, "status": "running", "message": "Starting…",
           "started": dt.datetime.now().isoformat(timespec="seconds")}
    _imports[job["id"]] = job

    def work():
        tmp = config.SIGNAGE_DIR / f".import-{job['id']}"
        tmp.mkdir(exist_ok=True)
        cmd = [
            sys.executable, "-m", "yt_dlp", "--newline", "--no-playlist",
            # Prefer H.264 up to 1080p: the Pi 3 can decode it in hardware.
            "-f", "bv*[vcodec^=avc1][height<=1080]+ba/b[vcodec^=avc1][height<=1080]/bv*[height<=1080]+ba/b",
            "--merge-output-format", "mp4",
            "-o", str(tmp / "%(title).80B.%(ext)s"), url,
        ]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
            files = [f for f in tmp.iterdir() if library.kind_for(f.name)]
            if not files:
                raise RuntimeError((p.stderr or p.stdout or "nothing downloaded").strip()[-300:])
            for f in files:
                dest = unique_path(config.SIGNAGE_DIR, f.name)
                f.rename(dest)
                register_asset(dest, name or dest.stem)
            job.update(status="done", message=f"Added {files[0].name}")
        except Exception as e:
            job.update(status="error", message=str(e))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    threading.Thread(target=work, daemon=True).start()
    return dict(job)
