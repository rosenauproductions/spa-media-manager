"""Settings backups: the Download backup zip, and a weekly automatic copy kept on the Pi (last 4)."""
from __future__ import annotations

import datetime as dt
import io
import json
import logging
import re
import threading
import time
import zipfile
from pathlib import Path

from . import config

log = logging.getLogger("spa.backups")
KEEP = 4
EVERY = 7 * 86400
FILES = ("settings.json", "signage.json", "streams.json")
NAME_RE = re.compile(r"^spacast-backup-\d{4}-\d{2}-\d{2}\.zip$")


def make_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in FILES:
            p = config.DATA_DIR / name
            if p.exists():
                z.write(p, name)
        pl_dir = config.DATA_DIR / "playlists"
        if pl_dir.exists():
            for p in pl_dir.glob("*.m3u"):
                z.write(p, f"playlists/{p.name}")
    return buf.getvalue()


def restore_zip(data: bytes) -> list[str]:
    z = zipfile.ZipFile(io.BytesIO(data))
    restored = []
    for n in z.namelist():
        if n in FILES:
            config.write_json(config.DATA_DIR / n, json.loads(z.read(n)))  # validated, saved safely
            restored.append(n)
        elif n.startswith("playlists/") and n.endswith(".m3u") and "/" not in n[10:]:
            (config.DATA_DIR / "playlists").mkdir(exist_ok=True)
            (config.DATA_DIR / n).write_bytes(z.read(n))
            restored.append(n)
    return restored


def listing() -> list[dict]:
    d = config.BACKUP_DIR
    if not d.is_dir():
        return []
    out = [{"name": p.name, "size": p.stat().st_size, "at": int(p.stat().st_mtime)} for p in d.glob("spacast-backup-*.zip")]
    return sorted(out, key=lambda x: x["at"], reverse=True)


def path_for(name: str) -> Path | None:
    p = config.BACKUP_DIR / name
    return p if NAME_RE.match(name) and p.is_file() else None


def save_now() -> dict:
    """Write today's backup on the Pi (flushed to the card) and keep only the newest few."""
    import os

    d = config.BACKUP_DIR
    d.mkdir(parents=True, exist_ok=True)
    name = f"spacast-backup-{dt.date.today()}.zip"
    tmp = d / (name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(make_zip())
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, d / name)
    for old in listing()[KEEP:]:
        (d / old["name"]).unlink(missing_ok=True)
    log.info("automatic backup saved: %s", name)
    return listing()[0]


def due(now: float | None = None) -> bool:
    items = listing()
    return not items or (now or time.time()) - items[0]["at"] >= EVERY


def _loop() -> None:
    time.sleep(300)  # not during start-up
    while True:
        try:
            if due():
                save_now()
        except Exception as e:
            log.warning("automatic backup: %s", e)
        time.sleep(6 * 3600)


def start() -> None:
    threading.Thread(target=_loop, name="backups", daemon=True).start()
