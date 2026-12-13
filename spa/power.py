"""Watches the Pi's power supply and keeps a log of every under-voltage dip (kept across reboots)."""
from __future__ import annotations

import glob
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import config, sysinfo

LOG = config.STATE_DIR / "power.json"
KEEP = 200


def _alarm_file() -> Path | None:
    """The kernel's rpi_volt sensor: 1 while the supply is too low (Pi 3B+ and newer)."""
    for d in glob.glob("/sys/class/hwmon/hwmon*"):
        if Path(d, "name").exists() and Path(d, "name").read_text().strip() == "rpi_volt":
            f = Path(d, "in0_lcrit_alarm")
            if f.exists():
                return f
    return None


def low_now() -> bool | None:
    f = _alarm_file()
    if f:
        try:
            return f.read_text().strip() == "1"
        except OSError:
            pass
    t = sysinfo._throttled()
    return None if t is None else bool(t & 1)


def core_volts() -> float | None:
    if not shutil.which("vcgencmd"):
        return None
    try:
        out = subprocess.run(["vcgencmd", "measure_volts", "core"], capture_output=True, text=True, timeout=3).stdout
        return round(float(out.strip().split("=")[-1].rstrip("V")), 4)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def events(n: int = 50) -> list[dict]:
    """Newest first: {"start": epoch, "end": epoch|None, "seconds": float|None}."""
    return config.read_json(LOG, [])[:n]


def summary() -> dict:
    ev = config.read_json(LOG, [])
    now = time.time()
    boot = now - float(Path("/proc/uptime").read_text().split()[0]) if Path("/proc/uptime").exists() else 0
    return {
        "low_now": low_now(),
        "volts": core_volts(),
        "last_24h": sum(1 for e in ev if e["start"] > now - 86400),
        "since_boot": sum(1 for e in ev if e["start"] > boot),
        "total": len(ev),
        "events": ev[:20],
    }


class Watcher:
    def __init__(self, interval: float = 1.0):
        self.interval = interval
        self.low_since: float | None = None

    def step(self, low: bool | None, now: float | None = None) -> None:
        now = now or time.time()
        if low and self.low_since is None:
            self.low_since = now
            ev = config.read_json(LOG, [])
            ev.insert(0, {"start": int(now), "end": None, "seconds": None})
            config.write_json(LOG, ev[:KEEP])
        elif not low and self.low_since is not None:
            ev = config.read_json(LOG, [])
            if ev and ev[0]["end"] is None:
                ev[0]["end"] = int(now)
                ev[0]["seconds"] = round(max(now - self.low_since, 0.5), 1)
                config.write_json(LOG, ev)
            self.low_since = None

    def _loop(self):
        # A dip left open by a crash or power cut: close it.
        ev = config.read_json(LOG, [])
        if ev and ev[0]["end"] is None:
            ev[0]["end"] = ev[0]["start"]
            config.write_json(LOG, ev)
        slow = _alarm_file() is None  # vcgencmd fallback: poll less often
        while True:
            try:
                self.step(low_now())
            except Exception:
                pass
            time.sleep(self.interval * (5 if slow else 1))

    def start(self):
        threading.Thread(target=self._loop, name="power", daemon=True).start()


watcher = Watcher()
