"""Recorded carousel videos ("plates"). The media server's hidden 3D browser records the jukebox without
the arm, turntable and carried disc, twice: the wheel standing still, and the wheel turning. Both loop
seamlessly and are the same length, so a TV can play them in step and switch between them while it draws
only the arm, the turntable and one disc itself."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time

from . import config

# settings that don't change the recorded picture (the TV draws these on top)
NOT_IN_VIDEO = {"body", "place", "ov", "title", "bezel", "off", "quality", "stream", "stream_fast", "stream_size", "portal", "vplate", "follow"}
KINDS = ("idle", "turn")
_lock = threading.Lock()
_job: dict | None = None


def folder():
    d = config.DATA_DIR / "plate"
    d.mkdir(parents=True, exist_ok=True)
    return d


def look_hash(look: dict) -> str:
    keep = {k: v for k, v in (look or {}).items() if k not in NOT_IN_VIDEO}
    return hashlib.sha1(json.dumps(keep, sort_keys=True).encode()).hexdigest()[:12]


def meta() -> dict:
    try:
        return json.loads((folder() / "meta.json").read_text())
    except (OSError, ValueError):
        return {}


def info() -> dict:
    m, look = meta(), config.load().get("look", {})
    with _lock:
        making = _job is not None
        progress = _job.get("progress", "") if _job else ""
        waiting = bool(_job) and "taken" not in _job and time.time() - _job["at"] > 30
        quiet = bool(_job) and "taken" in _job and time.time() - max(_job["taken"], _job.get("said", 0)) > 45
    return {**m, "stale": bool(m.get("hash")) and m.get("hash") != look_hash(look), "making": making, "progress": progress, "waiting": waiting, "quiet": quiet,
            "files": {k: f"/plate/{m[k]}" for k in KINDS if m.get(k)}}


def want(delay: float = 0.0) -> dict:
    """Ask for new videos (after delay seconds, so a run of slider moves makes one recording)."""
    global _job
    with _lock:
        _job = {"id": str(int(time.time() * 1000)), "at": time.time() + delay, "hash": look_hash(config.load().get("look", {})), "got": {}}
        return dict(_job)


def pending() -> bool:
    with _lock:
        return _job is not None


def job() -> dict | None:
    with _lock:
        if _job and time.time() >= _job["at"]:
            _job.setdefault("taken", time.time())
            return {k: _job[k] for k in ("id", "hash")}
    return None


def maybe_auto(look: dict, delay: float = 12) -> None:
    """With the video carousel on, a change that shows in the video makes new ones."""
    if (look or {}).get("vplate") and meta().get("hash") != look_hash(look):
        want(delay=delay)


def save(job_id: str, kind: str, data: bytes, mime: str, length: float, discs_per_s: float) -> dict:
    global _job
    if kind not in KINDS:
        raise ValueError("unknown kind")
    ext = "mp4" if "mp4" in mime else "webm"
    name = f"{kind}-{re.sub(r'[^0-9]', '', job_id)}.{ext}"
    (folder() / name).write_bytes(data)
    with _lock:
        if not _job or _job["id"] != job_id:
            return {"ok": True, "late": True}
        _job["got"][kind] = name
        done = all(k in _job["got"] for k in KINDS)
        if done:
            m = {"v": job_id, "hash": _job["hash"], "length": length, "discs_per_s": discs_per_s, "mime": mime, **_job["got"], "at": time.time()}
            (folder() / "meta.json").write_text(json.dumps(m))
            for f in folder().iterdir():   # older recordings (and halves of failed ones) are no longer needed
                if f.suffix in (".mp4", ".webm") and f.name not in (m["idle"], m["turn"]):
                    try:
                        f.unlink()
                    except OSError:
                        pass
            _job = None
    return {"ok": True, "done": done}


def progress(job_id: str, text: str) -> bool:
    """Note how far it is; False tells the 3D browser this recording was replaced (stop it)."""
    with _lock:
        if _job and _job["id"] == job_id:
            _job["progress"] = str(text)[:120]
            _job["said"] = time.time()
            return True
    return False


def stop() -> bool:
    """The owner stops the recording (the 3D browser hears it's no longer wanted and stops)."""
    global _job
    with _lock:
        had, _job = _job is not None, None
    return had


def fail(job_id: str, why: str) -> None:
    global _job
    with _lock:
        if _job and _job["id"] == job_id:
            _job = None
    m = meta()
    m["error"] = str(why)[:300]
    (folder() / "meta.json").write_text(json.dumps(m))
