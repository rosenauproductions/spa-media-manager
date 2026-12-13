"""System helpers: IPs, version, disk, and the root-only actions done through spa-admin."""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
from pathlib import Path

from . import config


def ip_addresses() -> list[str]:
    try:
        out = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=3).stdout
        ips = [i for i in out.split() if ":" not in i]
        if ips:
            return ips
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return [ip]
    except OSError:
        return []


def ip_for_peer(peer: str) -> str:
    """Our address as seen from a given device on the LAN (e.g. a Sonos speaker)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((peer, 1400))
        return s.getsockname()[0]
    finally:
        s.close()


def _git(*args: str, timeout: int = 20) -> str:
    r = subprocess.run(["git", "-C", str(config.APP_DIR), *args], capture_output=True, text=True, timeout=timeout)
    return r.stdout.strip()


def version() -> dict:
    try:
        return {
            "commit": _git("rev-parse", "--short", "HEAD"),
            "date": _git("log", "-1", "--format=%cd", "--date=short"),
            "message": _git("log", "-1", "--format=%s"),
            "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
        }
    except (OSError, subprocess.SubprocessError):
        return {"commit": "unknown"}


def check_for_update() -> dict:
    """Fetch from GitHub and report how many new commits are waiting (needs internet)."""
    try:
        branch = _git("rev-parse", "--abbrev-ref", "HEAD") or "main"
        r = subprocess.run(
            ["git", "-C", str(config.APP_DIR), "fetch", "--quiet", "origin", branch],
            capture_output=True, text=True, timeout=30,
        )
        if r.returncode != 0:
            return {"ok": False, "error": (r.stderr or "fetch failed").strip()[-300:]}
        behind = _git("rev-list", "--count", f"HEAD..origin/{branch}")
        log = _git("log", "--format=%h %s", f"HEAD..origin/{branch}")
        return {"ok": True, "behind": int(behind or 0), "changes": log.splitlines()[:20]}
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return {"ok": False, "error": str(e)}


def disk() -> dict:
    u = shutil.disk_usage(config.DATA_DIR if config.DATA_DIR.exists() else "/")
    return {"total": u.total, "used": u.used, "free": u.free}


def audio_cards() -> list[dict]:
    """Sound cards from /proc/asound/cards, e.g. Headphones (3.5 mm), vc4hdmi, USB DAC."""
    cards = []
    try:
        text = Path("/proc/asound/cards").read_text()
    except OSError:
        return cards
    for m in re.finditer(r"^\s*(\d+)\s+\[(\S+)\s*\]:\s*(.*?)\s*-\s*(.*)$", text, re.M):
        cid, name = m.group(2), m.group(4)
        if cid == "Headphones":
            label = "3.5 mm headphone jack"
        elif "hdmi" in cid.lower() or "hdmi" in name.lower():
            label = "HDMI (TV speakers)"
        else:
            label = f"{name} (USB / other)"
        cards.append({"index": int(m.group(1)), "id": cid, "driver": m.group(3), "name": name, "label": label})
    return cards


def current_audio_card() -> str:
    try:
        m = re.search(r'pcm\s+"(?:hw|hdmi):CARD=([^,"]+)', Path("/etc/asound.conf").read_text())
        return m.group(1) if m else ""
    except OSError:
        return ""


def service_active(name: str) -> bool:
    r = subprocess.run(["systemctl", "is-active", "--quiet", name], timeout=5)
    return r.returncode == 0


def admin(*args: str, timeout: int = 60, env: dict | None = None) -> dict:
    """Run a whitelisted root action (see bin/spa-admin). Secrets go in env, not on the command line."""
    cmd = ["sudo", "-n"]
    if env:
        cmd += [f"--preserve-env={','.join(env)}"]
    try:
        r = subprocess.run(cmd + [config.ADMIN_CMD, *args], capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, **(env or {})})
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "output": str(e)}
    return {"ok": r.returncode == 0, "output": (r.stdout + r.stderr).strip()[-2000:]}


def hotspot_status() -> dict:
    try:
        out = subprocess.run(
            ["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"],
            capture_output=True, text=True, timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {"active": False, "wifi": None}
    active = any(line.startswith("spa-hotspot:") for line in out.splitlines())
    wifi = next(
        (line.split(":")[0] for line in out.splitlines() if ":802-11-wireless:" in line and not line.startswith("spa-hotspot:")),
        None,
    )
    return {"active": active, "wifi": wifi}


def quick_tunnel_url() -> str | None:
    try:
        out = subprocess.run(["journalctl", "-u", "spa-remote-quick", "-n", "200", "--no-pager", "-o", "cat"],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", out)
    return found[-1] if found else None


def screen_modes() -> dict:
    """HDMI modes the TV offers (from the kernel), best first, and whether a screen is plugged in."""
    import glob

    modes: list[str] = []
    connected = False
    for d in sorted(glob.glob("/sys/class/drm/card*-HDMI-A-*")):
        try:
            if Path(d, "status").read_text().strip() == "connected":
                connected = True
            for m in Path(d, "modes").read_text().split():
                if m not in modes:
                    modes.append(m)
        except OSError:
            continue
    return {"connected": connected, "modes": modes}


THROTTLE_BITS = {
    0: "Power supply too weak (under-voltage)",
    1: "CPU speed capped",
    2: "Slowed down (throttled)",
    3: "Hot: soft temperature limit",
}


def _read(path: str) -> str:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def _throttled() -> int | None:
    raw = _read("/sys/devices/platform/soc/soc:firmware/get_throttled")
    if not raw and shutil.which("vcgencmd"):
        try:
            out = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=3).stdout
            raw = out.strip().split("=")[-1]
        except (OSError, subprocess.SubprocessError):
            raw = ""
    try:
        return int(raw, 16) if raw else None  # "0x80008" or "80008"
    except ValueError:
        return None


def health() -> dict:
    """Live numbers for the Admin → Monitor page."""
    temp = _read("/sys/class/thermal/thermal_zone0/temp")
    freq = _read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")
    fmax = _read("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
    mem = {}
    for line in _read("/proc/meminfo").splitlines():
        k, _, v = line.partition(":")
        if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
            mem[k] = int(v.split()[0]) * 1024
    t = _throttled()
    now = [THROTTLE_BITS[b] for b in THROTTLE_BITS if t is not None and t & (1 << b)]
    past = [THROTTLE_BITS[b] for b in THROTTLE_BITS if t is not None and t & (1 << (b + 16))]
    up = _read("/proc/uptime").split()
    return {
        "temp_c": round(int(temp) / 1000, 1) if temp.isdigit() else None,
        "cpu_mhz": int(freq) // 1000 if freq.isdigit() else None,
        "cpu_max_mhz": int(fmax) // 1000 if fmax.isdigit() else None,
        "load": [round(x, 2) for x in os.getloadavg()],
        "cores": os.cpu_count() or 1,
        "mem_total": mem.get("MemTotal"), "mem_available": mem.get("MemAvailable"),
        "swap_total": mem.get("SwapTotal"), "swap_free": mem.get("SwapFree"),
        "disk": disk(),
        "throttled": f"0x{t:x}" if t is not None else None,
        "throttled_now": now, "throttled_since_boot": past,
        "uptime_s": int(float(up[0])) if up else None,
        "services": {n: service_active(n) for n in ("spa-web", "spa-player", "mpd", "spa-spotify" if os.path.exists("/usr/local/bin/go-librespot") else "raspotify", "owntone", "spa-remote")},
    }
