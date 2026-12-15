"""Draw the 3D jukebox on the media server and send it to the TV as live video.

Some TVs have graphics chips far too weak for the 3D jukebox. With look.stream on, the brain starts a
hidden browser (Edge or Chrome) on this computer that opens the jukebox page in "render" mode: it
draws the 3D on this computer's graphics card and mirrors what's playing, but plays no music. The TV
still plays the music and shows the song info; instead of drawing the 3D itself it shows a video of
it, sent browser to browser (WebRTC) over the home network.

The TV and the hidden browser find each other through the brain: the TV posts an offer, the hidden
browser picks it up and answers.
"""
from __future__ import annotations

import asyncio
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import config

KEY = secrets.token_urlsafe(18)   # the hidden browser's pass; made fresh each time the brain starts

# ---------- the hidden browser ----------
WINDOWS_BROWSERS = [
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
]
OTHER_BROWSERS = ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "microsoft-edge",
                  "/opt/pw-browsers/chromium/chrome-linux/chrome"]


def find_browser() -> str | None:
    own = os.environ.get("JUKEBOX_BROWSER")
    if own and Path(own).exists():
        return own
    if sys.platform == "win32":
        # the jukebox's own Chromium (install-windows.ps1); Edge refuses to run as SYSTEM
        own_dir = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Jukebox" / "browsers"
        mine = sorted(own_dir.glob("chromium-*/chrome-win*/chrome.exe"), reverse=True)
        if mine:
            return str(mine[0])
        for p in WINDOWS_BROWSERS:
            p = os.path.expandvars(p)
            if Path(p).exists():
                return p
        return None
    for name in OTHER_BROWSERS:
        hit = shutil.which(name) or (name if Path(name).exists() else None)
        if hit:
            return hit
    return None


def prefer_gpu(exe: str, fast: bool) -> None:
    """Tell Windows which graphics card the browser gets: 2 = the strong one (GTX 1060), 1 = the built-in Intel one.
    Same as Settings > Display > Graphics; stored for the account the brain runs as (SYSTEM)."""
    if sys.platform != "win32":
        return
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\DirectX\UserGpuPreferences") as k:
            winreg.SetValueEx(k, exe, 0, winreg.REG_SZ, f"GpuPreference={2 if fast else 1};")
    except OSError:
        pass


# ways to reach the graphics card on Windows, tried in turn until the strong card answers
ANGLES = ("d3d11", "vulkan", "gl", "d3d11on12")


def browser_args(exe: str, url: str, size: str, profile: Path, fast: bool = True, angle: str = "d3d11") -> list[str]:
    args = [exe, "--headless=new", "--no-first-run", "--no-default-browser-check", "--mute-audio",
            f"--user-data-dir={profile}", f"--window-size={size.replace('x', ',')}",
            "--autoplay-policy=no-user-gesture-required", "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
            "--ignore-gpu-blocklist", "--enable-gpu-rasterization", "--disable-features=Translate,WebRtcHideLocalIpsWithMdns",
            "--force-webrtc-ip-handling-policy=default"]
    if sys.platform == "win32":
        args += ["--use-gl=angle", f"--use-angle={angle}"]     # a real graphics card, not software drawing
        if angle == "vulkan":
            args.append("--enable-features=Vulkan")
        if fast:
            args.append("--force_high_performance_gpu")   # the GTX 1060 rather than the built-in Intel chip
        args.append("--no-sandbox")          # the brain runs as SYSTEM, where the browser's sandbox won't start;
        #                                      it only ever opens the jukebox's own page on this computer
    else:
        args += ["--no-sandbox", "--enable-unsafe-swiftshader"]
    return args + [url]


backdrop = {"v": 0, "jpg": b""}   # the latest still of the cabinet, for TVs that get only the window as video


class Renderer:
    """Keeps the hidden browser running while streaming is on; restarts it if it stops."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.want = False
        self.error = ""
        self.browser = None
        self.started = 0.0
        self.diag: dict = {}
        self.diag_at = 0.0
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.fast = False      # which card the running browser was started on
        self.size = "1280x720"
        self.angle_i = self._saved_angle()   # which of ANGLES this start uses (the one that worked last time)
        self.gave_up = False   # the strong card couldn't be reached: stay on whatever draws
        self.note = ""

    def url(self, size: str = "1280x720") -> str:
        port = int(os.environ.get("JUKEBOX_PORT", "8097"))
        return f"http://127.0.0.1:{port}/tv?render={KEY}&size={size}"

    def sync(self) -> None:
        """Start or stop to match the owner's setting."""
        look = config.load().get("look", {})
        from . import plate   # a carousel video to record needs the hidden 3D browser too
        self.want = bool(look.get("stream")) or plate.pending()
        if self.want and self.proc is not None and (self._fast_wanted(look) != self.fast
                                                    or look.get("stream_size", "1280x720") != self.size):
            self.angle_i, self.gave_up, self.note = self._saved_angle(), False, ""
            self.stop()        # card or size changed: the keeper starts it again with the new one
        if self.want and not (self.thread and self.thread.is_alive()):
            self.thread = threading.Thread(target=self._keep, name="jukebox-render", daemon=True)
            self.thread.start()
        if not self.want:
            self.stop()

    @staticmethod
    def _fast_wanted(look: dict) -> bool:
        """The NVIDIA card when the owner asks for it, and always while recording the carousel video."""
        from . import plate
        return bool(look.get("stream_fast", False)) or plate.pending()

    def _keep(self) -> None:
        fails = 0
        while self.want:
            with self.lock:
                alive = self.proc and self.proc.poll() is None
            # Edge's first process can hand off to others and exit; it's still drawing if it reports in
            alive = alive or (self.proc is not None and time.time() - self.diag_at < 15)
            if not alive and self.proc is not None and time.time() - self.started < 20:
                alive = True   # give a fresh start time to load the 3D before judging it
            if not alive:
                if self.proc is not None:
                    fails += 1
                    self.error = f"The 3D browser stopped (code {self.proc.poll()}) without drawing: {self._log_tail()}"
                    if sys.platform == "win32" and self.fast and not self.gave_up and self.angle_i < len(ANGLES) - 1:
                        self.angle_i += 1      # that way to the NVIDIA card didn't work: try the next
                    elif sys.platform == "win32" and self.fast and not self.gave_up:
                        self.angle_i, self.gave_up = 0, True
                        self.note = "The NVIDIA card couldn't be reached from the background service, so the built-in graphics draw it"
                self._start()
            elif self._wrong_card():
                self.angle_i += 1
                if self.angle_i >= len(ANGLES):
                    self.angle_i, self.gave_up = 0, True
                    self.note = "The NVIDIA card couldn't be reached from the background service, so the built-in graphics draw it"
                self.stop()
            elif time.time() - self.started > 60:
                fails = 0
            time.sleep(min(60, 3 * (1 + fails)))
        self.stop()

    def _wrong_card(self) -> bool:
        """The owner asked for the NVIDIA card, but the browser reports another one."""
        if sys.platform != "win32" or not self.fast or self.gave_up or time.time() - self.diag_at > 10:
            return False
        gpu = str(self.diag.get("gpu", ""))
        if not gpu:
            return False
        if re.search(r"nvidia|geforce|quadro|rtx|gtx", gpu, re.I):
            self._save_angle()
            return False
        return True

    @staticmethod
    def _saved_angle() -> int:
        try:
            return max(0, ANGLES.index((config.STATE_DIR / "render-angle.txt").read_text().strip()))
        except (OSError, ValueError):
            return 0

    def _save_angle(self) -> None:
        if self._saved_angle() != self.angle_i:
            try:
                (config.STATE_DIR / "render-angle.txt").write_text(ANGLES[self.angle_i])
            except OSError:
                pass

    def _start(self) -> None:
        exe = find_browser()
        self.browser = exe
        if not exe:
            self.error = "No Edge or Chrome found on this computer"
            return
        look = config.load().get("look", {})
        size = self.size = look.get("stream_size", "1280x720")
        self.fast = self._fast_wanted(look)
        prefer_gpu(exe, self.fast)
        self.diag, self.diag_at = {}, 0.0   # forget the last start's report (its graphics card)
        self._kill_strays()
        profile = config.STATE_DIR / "render-browser"
        profile.mkdir(parents=True, exist_ok=True)
        log = open(config.STATE_DIR / "render-browser.log", "ab")
        try:
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            with self.lock:
                self.proc = subprocess.Popen(browser_args(exe, self.url(size), size, profile, self.fast,
                                                          ANGLES[self.angle_i] if self.fast else "d3d11"), stdout=log, stderr=log,
                                             stdin=subprocess.DEVNULL, creationflags=flags)
            self.started = time.time()
        except OSError as e:
            self.error = f"Couldn't start {Path(exe).name}: {e}"

    def _log_tail(self) -> str:
        """The browser's last words, so the phone can say why it stopped."""
        try:
            lines = (config.STATE_DIR / "render-browser.log").read_text(errors="replace").splitlines()
        except OSError:
            return "no log"
        useful = [x.strip() for x in lines if x.strip() and "GL Driver Message" not in x]
        return (useful[-1] if useful else "no message")[-300:]

    def stop(self) -> None:
        with self.lock:
            p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
        self._kill_strays()

    @staticmethod
    def _kill_strays() -> None:
        """Every browser process using the jukebox's own profile (Edge spreads over several)."""
        marker = "render-browser"
        try:
            if sys.platform == "win32":
                subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*" + marker + "*' } | "
                                "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                               capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                subprocess.run(["pkill", "-f", marker], capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass

    def status(self) -> dict:
        fresh = time.time() - self.diag_at < 10
        running = bool(self.proc and (self.proc.poll() is None or fresh))
        if fresh:
            self.error = ""
        return {"on": self.want, "running": running, "drawing": running and fresh, "error": self.error,
                "browser": Path(self.browser).name if self.browser else None, "diag": self.diag if fresh else None,
                "viewers": self.diag.get("viewers", 0) if fresh else 0, "note": self.note,
                "angle": ANGLES[self.angle_i] if self.fast else "d3d11"}


renderer = Renderer()


# ---------- the meeting point: TVs offer, the hidden browser answers ----------
class Hub:
    def __init__(self):
        self.offers: dict[str, dict] = {}
        self.new = asyncio.Event()

    async def offer(self, sdp: str, timeout: float = 20) -> str:
        oid = secrets.token_hex(6)
        fut = asyncio.get_running_loop().create_future()
        self.offers[oid] = {"sdp": sdp, "future": fut, "taken": False, "at": time.time()}
        self.new.set()
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self.offers.pop(oid, None)

    async def wait(self, timeout: float = 20) -> list[dict]:
        """The hidden browser asks for TVs waiting to watch (waits a while if there are none)."""
        end = time.time() + timeout
        while True:
            ready = [(k, v) for k, v in self.offers.items() if not v["taken"]]
            if ready:
                for _, v in ready:
                    v["taken"] = True
                return [{"id": k, "sdp": v["sdp"]} for k, v in ready]
            left = end - time.time()
            if left <= 0:
                return []
            self.new.clear()
            try:
                await asyncio.wait_for(self.new.wait(), left)
            except asyncio.TimeoutError:
                return []

    def answer(self, oid: str, sdp: str) -> bool:
        o = self.offers.get(oid)
        if not o or o["future"].done():
            return False
        o["future"].set_result(sdp)
        return True


hub = Hub()
