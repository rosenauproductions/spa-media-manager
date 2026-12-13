"""Optimization sets: a copy of each video made for exactly what this Pi plays best, one per
screen resolution in use (e.g. 720p and 1080p). The player picks the copy that matches the TV.

Pi-perfect = H.264 (High, level 4.0), yuv420p, at most the screen size (never scaled up),
30 fps or less, a steady bitrate, keyframe every 2 s, no audio track unless the video's
sound is turned on, "faststart" so it opens instantly.
Encoding uses the Pi's hardware encoder when it can, at the lowest priority.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import re
import shutil
import subprocess
import threading
import time

from . import config, library, media_tools

log = logging.getLogger("spa.optimize")
DEFAULTS = {"auto": True, "sizes": ["1280x720", "1920x1080"], "keep_audio": True}
BITRATE = {720: 4_000_000, 1080: 8_000_000}  # per screen height; others scale by pixels
_wake = threading.Event()
_lock = threading.Lock()
current: dict = {}  # the job running now, for the page
_hw_ok: bool | None = None


def settings() -> dict:
    return {**DEFAULTS, **(config.load_settings().get("optimize") or {})}


def _target_bitrate(w: int, h: int) -> int:
    return int(BITRATE.get(h) or 8_000_000 * (w * h) / (1920 * 1080))


def _hw_encoder() -> bool:
    global _hw_ok
    if _hw_ok is None:
        try:
            out = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20).stdout
            _hw_ok = "h264_v4l2m2m" in out and os.path.exists("/dev/video11")  # the Pi's encoder device
        except (OSError, subprocess.SubprocessError):
            _hw_ok = False
    return _hw_ok


def fits(a: dict, w: int, h: int) -> bool:
    """Is the original already perfect for this screen? Then no copy is needed."""
    return (a.get("codec") == "h264" and (a.get("pix_fmt") or "yuv420p") == "yuv420p"
            and a.get("width") == w and a.get("height") == h
            and 0 < (a.get("fps") or 99) <= 30.5
            and 0 < (a.get("bitrate") or 0) <= _target_bitrate(w, h) * 1.35)


def out_size(a: dict, w: int, h: int) -> tuple[int, int]:
    """Fit inside w×h keeping the shape; never upscale; even numbers."""
    sw, sh = a.get("width") or w, a.get("height") or h
    k = min(w / sw, h / sh, 1.0)
    return max(2, int(sw * k) // 2 * 2), max(2, int(sh * k) // 2 * 2)


def command(src, dest, a: dict, w: int, h: int, hw: bool, keep_audio: bool) -> list[str]:
    ow, oh = out_size(a, w, h)
    fps = a.get("fps") or 30
    vf = [f"scale={ow}:{oh}:flags=lanczos"]
    if fps > 30.5:
        vf.append(f"fps={fps / 2:.3f}" if fps <= 61 else "fps=30")
    vf.append("format=yuv420p")
    br = _target_bitrate(ow, oh)
    gop = str(int(min(fps, 30) * 2))
    cmd = ["nice", "-n", "19", "ffmpeg", "-hide_banner", "-y", "-v", "error", "-progress", "pipe:1", "-nostats",
           "-i", str(src), "-map", "0:v:0", "-vf", ",".join(vf)]
    if hw:
        cmd += ["-c:v", "h264_v4l2m2m", "-b:v", str(br), "-g", gop]
    else:
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-maxrate", str(br), "-bufsize", str(br * 2),
                "-profile:v", "high", "-level", "4.0", "-g", gop, "-threads", "2"]
    if keep_audio and a.get("has_audio"):
        cmd += ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "160k"]
    else:
        cmd += ["-an"]
    cmd += ["-movflags", "+faststart", str(dest)]
    return cmd


def _set_variant(aid: str, size: str, info: dict | None) -> None:
    with library.Store() as d:
        for x in d["assets"]:
            if x["id"] == aid:
                v = dict(x.get("variants") or {})
                if info is None:
                    v.pop(size, None)
                else:
                    v[size] = info
                x["variants"] = v


def _encode(a: dict, size: str) -> None:
    w, h = (int(n) for n in size.split("x"))
    aid = a["id"]
    if fits(a, w, h):
        _set_variant(aid, size, {"file": None, "original": True, "made": dt.datetime.now().isoformat(timespec="seconds")})
        return
    src = library.asset_path(a)
    vdir = library.variants_dir(aid)
    vdir.mkdir(parents=True, exist_ok=True)
    dest = vdir / f"{size}.mp4"
    tmp = vdir / f"{size}.part.mp4"
    free = shutil.disk_usage(vdir).free
    need = int((a.get("length") or 600) * _target_bitrate(w, h) / 8 * 1.2)
    if free - need < 1024**3:
        raise RuntimeError("not enough free space")
    length = float(a.get("length") or 0)
    s = settings()
    tries = [True, False] if _hw_encoder() else [False]
    last_err = ""
    for hw in tries:
        current.update(id=aid, name=a.get("name"), size=size, percent=0, encoder="hardware" if hw else "software",
                       started=time.time())
        cmd = command(src, tmp, a, w, h, hw, bool(s.get("keep_audio")))
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for line in p.stdout:
            m = re.match(r"out_time_us=(\d+)", line)
            if m and length:
                current["percent"] = min(99, int(int(m.group(1)) / 1e6 / length * 100))
        p.wait()
        err = p.stderr.read()[-400:]
        if p.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
            tmp.replace(dest)
            info = media_tools.probe(dest)
            _set_variant(aid, size, {"file": dest.name, "bytes": dest.stat().st_size, "encoder": current["encoder"],
                                     "width": info.get("width"), "height": info.get("height"),
                                     "made": dt.datetime.now().isoformat(timespec="seconds")})
            return
        tmp.unlink(missing_ok=True)
        last_err = err.strip().splitlines()[-1] if err.strip() else f"ffmpeg exit {p.returncode}"
        log.warning("optimize %s %s (%s) failed: %s", aid, size, "hw" if hw else "sw", last_err)
    raise RuntimeError(last_err)


def pending() -> list[tuple[dict, str]]:
    """(asset, size) pairs that still need a copy."""
    s = settings()
    out = []
    for a in library.load()["assets"]:
        if a.get("kind") != "video" or not a.get("codec") or a.get("optimize") is False:
            continue
        if not s["auto"] and not a.get("optimize_requested"):
            continue
        for size in s["sizes"]:
            v = (a.get("variants") or {}).get(size)
            if v and (v.get("original") or (v.get("file") and (library.variants_dir(a["id"]) / v["file"]).exists())):
                continue
            if v and v.get("error") and not a.get("optimize_requested"):
                continue  # failed before: only retry when asked
            out.append((a, size))
    return out


def _loop() -> None:
    time.sleep(20)  # let the Pi finish booting first
    while True:
        try:
            todo = pending()
        except Exception as e:
            log.error("optimize: %s", e)
            todo = []
        if not todo:
            current.clear()
            _wake.wait(300)
            _wake.clear()
            continue
        a, size = todo[0]
        try:
            _encode(a, size)
        except Exception as e:
            _set_variant(a["id"], size, {"error": str(e)[:200], "made": dt.datetime.now().isoformat(timespec="seconds")})
        finally:
            if not any(x[0]["id"] == a["id"] for x in pending()):
                with library.Store() as d:
                    for x in d["assets"]:
                        if x["id"] == a["id"]:
                            x.pop("optimize_requested", None)
            current.clear()


def queue_new(asset_id: str) -> None:
    _wake.set()


def request(ids: list[str] | None = None) -> None:
    """Optimize these videos now (all when None), retrying failed ones."""
    with library.Store() as d:
        for x in d["assets"]:
            if x.get("kind") == "video" and (ids is None or x["id"] in ids):
                x["optimize_requested"] = True
                x["variants"] = {k: v for k, v in (x.get("variants") or {}).items() if not v.get("error")}
    _wake.set()


def remove_all() -> int:
    freed = 0
    root = config.SIGNAGE_DIR / ".optimized"
    if root.exists():
        freed = sum(f.stat().st_size for f in root.rglob("*") if f.is_file())
        shutil.rmtree(root, ignore_errors=True)
    with library.Store() as d:
        for x in d["assets"]:
            x.pop("variants", None)
            x.pop("optimize_requested", None)
    return freed


def status() -> dict:
    s = settings()
    vids = [a for a in library.load()["assets"] if a.get("kind") == "video"]
    per_size = {}
    for size in s["sizes"]:
        ok = sum(1 for a in vids if ((a.get("variants") or {}).get(size) or {}).get("original")
                 or ((a.get("variants") or {}).get(size) or {}).get("file"))
        bad = sum(1 for a in vids if ((a.get("variants") or {}).get(size) or {}).get("error"))
        per_size[size] = {"ready": ok, "failed": bad, "total": len(vids)}
    root = config.SIGNAGE_DIR / ".optimized"
    used = sum(f.stat().st_size for f in root.rglob("*") if f.is_file()) if root.exists() else 0
    return {"settings": s, "sizes": per_size, "current": dict(current), "bytes": used,
            "hardware": _hw_encoder(), "waiting": len(pending())}


def start() -> None:
    threading.Thread(target=_loop, daemon=True, name="optimize").start()
