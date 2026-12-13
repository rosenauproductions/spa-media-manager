"""Google Drive drop folder: new videos/images put in a Drive folder are pulled onto the Pi.

Uses rclone with a read-only token. The Pi's own library stays the source of truth:
nothing on the Drive is changed, and (by default) deleting from Drive doesn't delete on the Pi.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import shutil
import subprocess
import threading

from . import config, library, media_tools

log = logging.getLogger("spa.drive")
RCLONE_CONF = config.DATA_DIR / "rclone.conf"
STATE_FILE = config.DATA_DIR / "drive-state.json"
REMOTE = "spadrive"

DEFAULTS = {
    "enabled": False,
    "folder_id": "",
    "interval_minutes": 15,
    "enable_new": True,        # new files start enabled (shown on screen)
    "playlist_id": "",         # optionally also add new files to this video playlist
    "remove_deleted": False,   # delete from the Pi when removed from Drive
}

_status = {"last_run": None, "last_result": "Never run", "running": False}
_wake = threading.Event()


def folder_id_from(link: str) -> str:
    """Accept a Drive folder link or a bare id."""
    m = re.search(r"/folders/([\w-]+)", link) or re.search(r"[?&]id=([\w-]+)", link)
    return m.group(1) if m else link.strip()


def settings() -> dict:
    s = config.load_settings().get("drive") or {}
    return {**DEFAULTS, **s}


def connected() -> bool:
    return RCLONE_CONF.exists() and "token" in RCLONE_CONF.read_text()


def save_token(token: str) -> None:
    token = token.strip()
    # Accept the whole `rclone authorize` output; pull the JSON token out of it.
    m = re.search(r"\{.*\}", token, re.S)
    if not m:
        raise ValueError("That doesn't look like an rclone token (it should contain {…})")
    tok = json.loads(m.group(0))
    if "access_token" not in tok:
        raise ValueError("Token is missing access_token")
    RCLONE_CONF.write_text(
        f"[{REMOTE}]\ntype = drive\nscope = drive.readonly\ntoken = {json.dumps(tok)}\n"
    )
    RCLONE_CONF.chmod(0o600)


def disconnect() -> None:
    RCLONE_CONF.unlink(missing_ok=True)


def status() -> dict:
    return {
        **_status,
        "connected": connected(),
        "rclone_installed": bool(shutil.which("rclone")),
        "settings": settings(),
        "imported": len(_state().get("files", {})),
    }


def _state() -> dict:
    return config.read_json(STATE_FILE, {"files": {}})


def _rclone(*args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    s = settings()
    return subprocess.run(
        ["rclone", "--config", str(RCLONE_CONF), *args, "--drive-root-folder-id", s["folder_id"]],
        capture_output=True, text=True, timeout=timeout,
    )


def sync_once() -> str:
    s = settings()
    if not (s["enabled"] and s["folder_id"] and connected()):
        return "Drive sync is off or not set up"
    if not shutil.which("rclone"):
        return "rclone is not installed"
    r = _rclone("lsjson", f"{REMOTE}:", "--recursive", "--files-only")
    if r.returncode != 0:
        return "Can't reach Google Drive (offline?) " + r.stderr.strip()[-200:]
    remote = {f["Path"]: f for f in json.loads(r.stdout or "[]") if library.kind_for(f["Name"])}
    state = _state()
    seen: dict = state.setdefault("files", {})
    added, failed = 0, 0
    for path, f in remote.items():
        key = f"{path}|{f.get('Size')}|{f.get('ModTime', '')[:19]}"
        if seen.get(path, {}).get("key") == key:
            continue
        dest = media_tools.unique_path(config.SIGNAGE_DIR, f["Name"])
        cp = _rclone("copyto", f"{REMOTE}:{path}", str(dest), timeout=3600)
        if cp.returncode != 0 or not dest.exists():
            failed += 1
            continue
        old = seen.get(path, {}).get("asset_id")
        asset = media_tools.register_asset(dest, dest.stem)
        with library.Store() as d:
            for a in d["assets"]:
                if a["id"] == asset["id"]:
                    a["enabled"] = bool(s["enable_new"])
                    a["source"] = "Google Drive"
            if s["playlist_id"]:
                for p in d["playlists"]:
                    if p["id"] == s["playlist_id"]:
                        p.setdefault("items", []).append({"asset_id": asset["id"]})
        if old:  # file changed on Drive: replace the old copy
            delete_asset(old)
        seen[path] = {"key": key, "asset_id": asset["id"]}
        added += 1
    removed = 0
    if s["remove_deleted"]:
        for path in list(seen):
            if path not in remote:
                delete_asset(seen.pop(path).get("asset_id"))
                removed += 1
    config.write_json(STATE_FILE, state)
    parts = [f"{added} new"] + ([f"{removed} removed"] if removed else []) + ([f"{failed} failed"] if failed else [])
    return f"Checked {len(remote)} files: " + ", ".join(parts)


def delete_asset(asset_id: str | None) -> None:
    if not asset_id:
        return
    with library.Store() as d:
        a = next((x for x in d["assets"] if x["id"] == asset_id), None)
        if not a:
            return
        d["assets"].remove(a)
        for p in d["playlists"]:
            p["items"] = [i for i in p.get("items", []) if i["asset_id"] != asset_id]
    library.asset_path(a).unlink(missing_ok=True)
    (config.THUMBS_DIR / f"{asset_id}.jpg").unlink(missing_ok=True)
    shutil.rmtree(library.variants_dir(asset_id), ignore_errors=True)


def run_now() -> None:
    _wake.set()


def _loop() -> None:
    while True:
        s = settings()
        if s["enabled"]:
            _status["running"] = True
            try:
                _status["last_result"] = sync_once()
            except Exception as e:
                _status["last_result"] = f"Error: {e}"
            _status["running"] = False
            _status["last_run"] = dt.datetime.now().isoformat(timespec="seconds")
        _wake.wait(max(1, int(s["interval_minutes"])) * 60)
        _wake.clear()


def start() -> None:
    threading.Thread(target=_loop, daemon=True, name="drive").start()
