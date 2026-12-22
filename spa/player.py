"""Signage player: drives one long-running mpv on the HDMI screen. Video sound is off unless
turned on (for all videos or one video); then the music pauses while that video plays.

Run with: python -m spa.player
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import queue
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import config, idlescreen, library, nowplaying, splash, sysinfo

log = logging.getLogger("spa.player")
MAX_VIDEO_SECONDS = 6 * 3600
IDLE_IMAGE = config.RUN_DIR / "idle.png"
SPLASH_IMAGE = Path("/dev/shm/spacast-splash.png") if Path("/dev/shm").is_dir() else config.STATE_DIR / "splash.png"
BOOT_DONE = Path("/dev/shm/spacast-boot-shown")
EDGE_TEST = config.RUN_DIR / "edge-test.json"
FADE_ID = 8  # osd-overlay id of the black fade layer
OVERLAY_RAW = config.RUN_DIR / "overlay.bgra"
CORNERS = ("tl", "tr", "bl", "br")


def overlay_bitmap(branding: dict, screen_w: int, screen_h: int, logo_path, dest) -> tuple[int, int, int, int] | None:
    """Draw the logo for the on-screen overlay as raw premultiplied BGRA (what mpv's
    overlay-add wants). Returns (x, y, w, h) in screen pixels, or None if it can't be drawn."""
    from PIL import Image, ImageChops

    try:
        logo = Image.open(logo_path).convert("RGBA")
    except Exception:
        return None
    bbox = logo.getbbox()  # trim transparent edges so the corner lines up
    if bbox:
        logo = logo.crop(bbox)
    h = max(16, int(screen_h * max(3, min(40, float(branding.get("size", 12)))) / 100))
    w = max(1, round(logo.width * h / logo.height))
    if w > screen_w // 2:
        w = screen_w // 2
        h = max(1, round(logo.height * w / logo.width))
    logo = logo.resize((w, h), Image.LANCZOS)
    opacity = max(5, min(100, float(branding.get("opacity", 70)))) / 100
    r, g, b, a = logo.split()
    a = a.point(lambda v: int(v * opacity))
    r, g, b = (ImageChops.multiply(ch, a) for ch in (r, g, b))  # premultiplied alpha
    dest.write_bytes(Image.merge("RGBA", (b, g, r, a)).tobytes())  # byte order B,G,R,A
    m = int(screen_h * max(0, min(15, float(branding.get("margin", 3)))) / 100)
    corner = branding.get("corner", "br")
    x = m if corner in ("tl", "bl") else screen_w - w - m
    y = m if corner in ("tl", "tr") else screen_h - h - m
    return x, y, w, h


class Mpv:
    """Minimal JSON IPC client for mpv."""

    def __init__(self, path: str):
        self.path = path
        self.sock: socket.socket | None = None
        self.events: queue.Queue = queue.Queue()
        self.replies: dict[int, queue.Queue] = {}
        self.req = 0
        self.lock = threading.Lock()

    def connect(self, timeout: float = 15) -> None:
        deadline = time.time() + timeout
        while True:
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.connect(self.path)
                self.sock = s
                break
            except OSError:
                if time.time() > deadline:
                    raise
                time.sleep(0.2)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self) -> None:
        buf = b""
        while True:
            try:
                chunk = self.sock.recv(65536)
            except OSError:
                chunk = b""
            if not chunk:
                self.events.put({"event": "__closed__"})
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                rid = msg.get("request_id")
                if rid in self.replies:
                    self.replies.pop(rid).put(msg)
                elif "event" in msg:
                    self.events.put(msg)

    def command(self, *args, timeout: float = 5):
        with self.lock:
            self.req += 1
            rid = self.req
            q: queue.Queue = queue.Queue()
            self.replies[rid] = q
            self.sock.sendall(json.dumps({"command": list(args), "request_id": rid}).encode() + b"\n")
        try:
            return q.get(timeout=timeout)
        except queue.Empty:
            self.replies.pop(rid, None)
            return {"error": "timeout"}

    def drain(self) -> None:
        while not self.events.empty():
            self.events.get_nowait()

    def wait_event(self, names: set[str], timeout: float):
        deadline = time.time() + timeout
        while True:
            left = deadline - time.time()
            if left <= 0:
                return None
            try:
                ev = self.events.get(timeout=min(left, 1))
            except queue.Empty:
                continue
            if ev.get("event") == "__closed__":
                raise ConnectionError("mpv exited")
            if ev.get("event") in names:
                return ev


def mpv_args(settings: dict) -> list[str]:
    s = settings["signage"]
    args = [
        shutil.which("mpv") or "mpv",
        "--idle=yes",
        f"--input-ipc-server={config.MPV_SOCKET}",
        "--fullscreen",
        # Video sound is off (aid=no) unless turned on for a video; music owns the speakers.
        "--aid=no",
        "--ao=alsa",
        "--audio-device=alsa/spa_out",
        "--no-osc",
        "--no-input-default-bindings",
        "--input-vo-keyboard=no",
        "--osd-level=1",
        "--osd-font-size=40",
        "--no-terminal",
        "--keep-open=no",
        "--image-display-duration=10",
        "--force-window=yes",
        "--cursor-autohide=always",
        f"--hwdec={s.get('hwdec') or 'auto-safe'}",
    ]
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        # Pi OS Lite: draw straight to the HDMI screen with no desktop.
        if s.get("renderer") == "drm":
            args += ["--vo=drm"]
        else:
            # "fast" = cheap scaling, no dithering: much smoother on a Pi 3's small GPU.
            args += ["--vo=gpu", "--gpu-context=drm", "--profile=fast"]
        res = s.get("resolution") or "auto"
        if res != "auto":
            args.append(f"--drm-mode={res}")
    fit = s.get("fit") or "fit"
    if fit == "fill":
        args.append("--panscan=1.0")
    elif fit == "stretch":
        args.append("--keepaspect=no")
    o = config.overscan({"signage": s})
    args += [f"--video-margin-ratio-{k}={v:.4f}" for k, v in o.items() if v]
    args += list(s.get("mpv_extra_args") or [])
    if os.environ.get("SPA_MPV_ARGS"):
        args += os.environ["SPA_MPV_ARGS"].split()
    return args


def write_state(**state) -> None:
    state["updated"] = dt.datetime.now().isoformat(timespec="seconds")
    try:
        config.write_json(config.SIGNAGE_STATE, state)
    except OSError:
        pass


class Player:
    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.mpv: Mpv | None = None
        self.stopping = False
        self.last_ips: list[str] | None = None
        self.idle_sig = ""
        self.last_ip_check = 0.0
        self.overlay_sig = ""
        self.overlay_check = 0.0
        self.stats_on = False
        self.paused_for_video: dict | None = None  # what music we paused for a video with sound
        self.nowplaying = nowplaying.Overlay(self)
        self.nowplaying.start_thread()
        self.stats_check = 0.0
        self.stats_base: tuple[float, int] | None = None
        self.last_alive = 0.0
        from . import intro

        self.intro_due = intro.Due()
        self.intro_cache: tuple[str, object] | None = None
        self.session_check = 0.0
        self.session_text = ""

    def announce(self) -> None:
        """Briefly show how to reach the admin page at boot and whenever the network changes.
        It's a small overlay for 15 s; playback is never interrupted."""
        if time.time() - self.last_ip_check < 30:
            return
        self.last_ip_check = time.time()
        ips = sysinfo.ip_addresses()
        if ips == self.last_ips:
            return
        self.last_ips = ips
        hs = sysinfo.hotspot_status()
        if hs.get("active"):
            ssid = config.load_settings()["hotspot"]["ssid"]
            text = f"Admin: join Wi-Fi '{ssid}', then open http://10.42.0.1"
        elif ips:
            text = f"Admin: http://{socket.gethostname()}.local  or  http://{ips[0]}"
        else:
            text = "No network yet. The SpaCast hotspot starts in about 2 minutes."
        try:
            self.mpv.command("show-text", text, 15000)
        except Exception:
            pass

    # --- process management ---
    def start_mpv(self) -> None:
        settings = config.load_settings()
        if config.MPV_SOCKET.exists():
            config.MPV_SOCKET.unlink()
        args = mpv_args(settings)
        log.info("starting %s", " ".join(args))
        self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL)
        self.mpv = Mpv(str(config.MPV_SOCKET))
        self.mpv.connect()
        self.overlay_sig = ""  # a new mpv has no overlay yet
        self.cover_level = 0.0

    def ensure_mpv(self) -> None:
        if self.proc is not None and self.proc.poll() is not None:
            log.warning("mpv exited (code %s): the TV goes black while it restarts", self.proc.returncode)
        if self.proc is None or self.proc.poll() is not None:
            self.start_mpv()

    def shutdown(self, *_):
        self.stopping = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        sys.exit(0)

    # --- logo overlay ---
    def clear_overlay(self) -> None:
        if self.overlay_sig:
            try:
                self.mpv.command("overlay-remove", 0)
            except Exception:
                pass
            self.overlay_sig = ""

    def update_overlay(self, force: bool = False) -> None:
        """Keep the logo overlay in step with the Branding settings (checked every few seconds)."""
        if not force and time.time() - self.overlay_check < 3:
            return
        self.overlay_check = time.time()
        branding = config.load_settings().get("branding", {})
        if not branding.get("overlay"):
            self.clear_overlay()
            return
        try:
            sw = int(self.mpv.command("get_property", "osd-width").get("data") or 0)
            sh = int(self.mpv.command("get_property", "osd-height").get("data") or 0)
        except (Exception,):
            return
        if sw < 64 or sh < 64:
            return  # no picture size yet; try again soon
        logo = idlescreen.logo_path()
        sig = json.dumps([branding, sw, sh, config.overscan(), str(logo), logo.stat().st_mtime if logo.exists() else 0], sort_keys=True)
        if sig == self.overlay_sig:
            return
        ax, ay, aw, ah = config.safe_area(sw, sh)
        box = overlay_bitmap(branding, aw, ah, logo, OVERLAY_RAW)
        if not box:
            self.clear_overlay()
            return
        x, y, w, h = box
        x, y = x + ax, y + ay
        try:
            r = self.mpv.command("overlay-add", 0, x, y, str(OVERLAY_RAW), 0, "bgra", w, h, w * 4)
            if r.get("error") not in (None, "success"):
                raise RuntimeError(r.get("error"))
            self.overlay_sig = sig
        except Exception as e:
            log.warning("logo overlay: %s", e)

    # --- video sound ---
    def wants_sound(self, item: dict) -> bool:
        if item.get("kind") != "video" or not item.get("has_audio", True):
            return False
        if item.get("sound") is not None:
            return bool(item["sound"])
        return bool(config.load_settings()["signage"].get("video_sound"))

    def pause_music(self) -> None:
        """A video with sound is starting: pause SpaCast music and Spotify, remember which."""
        if self.paused_for_video is not None:
            return
        from . import music, spotify

        paused = {"mpd": False, "spotify": False}
        try:
            if music.status().get("state") == "play":
                music.control("pause")
                paused["mpd"] = True
        except Exception:
            pass
        try:
            st = spotify.status()
            if st and st.get("track") and not st.get("paused") and not st.get("stopped"):
                spotify._call("POST", "/player/pause", timeout=3)
                paused["spotify"] = True
        except Exception:
            pass
        self.paused_for_video = paused
        if paused["mpd"] or paused["spotify"]:
            from . import alwaysplay

            try:  # tells Always play the music is paused on purpose
                alwaysplay.VIDEO_SOUND_FLAG.touch()
            except OSError:
                pass

    def resume_music(self) -> None:
        if not self.paused_for_video:
            self.paused_for_video = None
            return
        from . import music, spotify

        p, self.paused_for_video = self.paused_for_video, None
        from . import alwaysplay

        alwaysplay.VIDEO_SOUND_FLAG.unlink(missing_ok=True)
        try:
            if p.get("mpd") and music.status().get("state") == "pause":
                music.control("play")
        except Exception:
            pass
        try:
            if p.get("spotify"):
                spotify._call("POST", "/player/resume", timeout=3)
        except Exception:
            pass

    def screen_size(self) -> str | None:
        """The TV's resolution as "1280x720", to pick the matching optimized copy."""
        res = (config.load_settings()["signage"].get("resolution") or "auto").split("@")[0]
        if res != "auto":
            return res
        w, h = self.prop("osd-width"), self.prop("osd-height")
        return f"{w}x{h}" if w and h else None

    # --- startup screen (drawn by mpv, so it's always the right size and colours) ---
    def show_splash(self, img) -> None:
        img.save(SPLASH_IMAGE)
        self.mpv.command("set_property", "image-display-duration", "inf")
        self.mpv.command("set_property", "loop-file", "no")
        self.mpv.command("loadfile", str(SPLASH_IMAGE), "replace")

    def startup_screen(self, limit: float = 45) -> None:
        """First start after power-on: logo + progress + what's starting, until the essentials
        are up. Any later start (update, settings change): a moment of the plain splash."""
        size = self.screen_size() or "1920x1080"
        w, h = (int(x) for x in size.split("x"))
        if splash.update_status():
            return  # restarted by an update: the run loop shows the update screen
        if BOOT_DONE.exists() or splash._uptime() > 300:
            self.show_splash(splash.render(w, h, "Starting…"))
            return
        t0, shown = time.time(), 0.0
        while not self.stopping:
            elapsed = time.time() - t0
            steps, prog, done = splash.boot_steps(elapsed)
            shown = max(shown, prog)
            finished = (done and elapsed > 3) or elapsed > limit
            if finished:
                steps = [(("ok" if t == "Screen" else s), t) for s, t in steps]
                shown = 1.0
            self.show_splash(splash.render(w, h, steps=steps, progress=shown))
            self.alive()
            if finished:
                break
            time.sleep(1)
        try:
            BOOT_DONE.touch()
        except OSError:
            pass
        time.sleep(1.5)

    def update_screen(self) -> bool:
        """While an update runs: logo, progress, the step it's on and how the Pi is doing.
        Returns True if it was shown (the caller then picks up where the schedule is now)."""
        if not splash.update_status():
            return False
        log.info("update running: showing the update screen")
        self.clear_overlay()
        self.fade_clear()
        self.idle_sig = "update"  # the now-playing overlay steps aside too
        self.nowplaying.hide()
        size = self.screen_size() or "1920x1080"
        w, h = (int(x) for x in size.split("x"))
        while not self.stopping:
            st = splash.update_status()
            if st is None:
                break
            steps, prog = splash.update_steps(st, splash.system_stats())
            self.show_splash(splash.render(w, h, steps=steps, progress=prog,
                                           subtitle="Updating… keep it plugged in"))
            self.alive()
            time.sleep(2)
        self.idle_sig = ""
        return True

    # --- TV overscan: keep everything inside what the TV really shows (changes apply live) ---
    def apply_overscan(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - getattr(self, "overscan_check", 0.0) < 2:
            return
        self.overscan_check = now
        o = config.overscan()
        if o == getattr(self, "overscan_applied", None):
            return
        for k, v in o.items():
            self.mpv.command("set_property", f"video-margin-ratio-{k}", v)
        # "Admin: …" messages (show-text) stay inside too
        self.mpv.command("set_property", "osd-margin-x", int(25 + 720 * max(o["left"], o["right"])))
        self.mpv.command("set_property", "osd-margin-y", int(22 + 720 * max(o["top"], o["bottom"])))
        self.overscan_applied = o
        self.overlay_sig = ""  # put the logo back in the right place
        self.session_text = ""
        self.appt_text = ""

    def edge_test_screen(self) -> bool:
        """While TV edges are being adjusted in the web app, show the edge test picture."""
        if config.read_json(EDGE_TEST, {}).get("until", 0) < time.time():
            return False
        self.clear_overlay()
        self.fade_clear()
        self.idle_sig = "airplay"  # (the now-playing overlay steps aside, as for AirPlay)
        self.nowplaying.hide()
        size = self.screen_size() or "1920x1080"
        w, h = (int(x) for x in size.split("x"))
        self.show_splash(splash.render_edges(w, h))
        while not self.stopping and config.read_json(EDGE_TEST, {}).get("until", 0) >= time.time():
            self.apply_overscan(force=True)
            self.alive()
            time.sleep(0.4)
        self.idle_sig = ""
        return True

    # --- AirPlay screen mirroring: UxPlay sends the phone's screen here over local RTP ---
    def airplay_screen(self) -> bool:
        """While a phone mirrors its screen to SpaCast, show it full screen. Returns True if it did."""
        from . import airplay_in

        if not airplay_in.screen_active():
            return False
        log.info("AirPlay screen mirroring from %s", airplay_in.state().get("client", "?"))
        self.clear_overlay()
        self.fade_clear()
        self.idle_sig = "airplay"
        self.nowplaying.hide()
        m = self.mpv
        sdp = airplay_in.write_sdp()
        m.command("set_property", "demuxer-lavf-o", {"protocol_whitelist": "file,udp,rtp", "fflags": "nobuffer"})
        m.command("set_property", "untimed", True)
        m.command("set_property", "cache", "no")
        m.command("set_property", "loop-file", "no")
        m.command("set_property", "aid", "no")  # UxPlay plays the sound itself
        write_state(state="airplay", label="AirPlay from " + (airplay_in.state().get("client") or "a phone"), asset=None)
        m.command("loadfile", str(sdp), "replace")
        try:
            while not self.stopping and airplay_in.screen_active():
                time.sleep(1)
                if self.prop("idle-active") is True:  # the stream began late or restarted: open it again
                    m.command("loadfile", str(sdp), "replace")
                self.alive()
        finally:
            m.command("stop")
            m.command("set_property", "demuxer-lavf-o", {})
            m.command("set_property", "untimed", False)
            m.command("set_property", "cache", "auto")
            self.idle_sig = ""
            log.info("AirPlay screen mirroring ended")
        return True

    # --- brand intro: a chosen video with the SpaCast CD animation on top ---
    def intro_animation(self, s: dict, w: int, h: int):
        """Build (or re-use) the intro animation; drawing the CD takes a few seconds on a Pi 3."""
        from . import intro

        cover = intro.cover_path()
        key = json.dumps([s, w, h, config.overscan(), str(cover), cover.stat().st_mtime if cover.exists() else 0], sort_keys=True, default=str)
        if self.intro_cache and self.intro_cache[0] == key:
            return self.intro_cache[1]
        anim = intro.Animation(s, w, h, cover)
        self.intro_cache = (key, anim)
        return anim

    def intro_screen(self) -> bool:
        """Play the brand intro if it's due (asked for, power-on, or every N minutes). True if it played."""
        from . import airplay_in, intro

        why = self.intro_due.why()
        if not why:
            return False
        self.intro_due.played()
        s = intro.settings()
        item = intro.video(s)
        if not item:
            log.info("brand intro: no video chosen")
            return False
        if self.plan()["label"] == "Screen blanked":
            return False  # closed hours / screen blanked: no intro
        path = library.play_path(item, self.screen_size())
        if not path.exists():
            log.warning("brand intro: missing file %s", path)
            return False
        log.info("brand intro (%s): %s", why, item["name"])
        self.clear_overlay()
        self.fade_clear()
        self.idle_sig = "intro"
        self.nowplaying.hide()
        m = self.mpv
        sound = bool(s.get("sound")) and item.get("has_audio", True)
        if sound:
            self.pause_music()
            m.command("set_property", "volume", float(config.load_settings()["signage"].get("video_volume", 80)))
        else:
            self.resume_music()
        m.command("set_property", "loop-file", "no")
        m.command("set_property", "aid", "auto" if sound else "no")
        # Draw the CD while the video starts.
        box: dict = {}

        def build():
            try:
                size = self.screen_size() or "1920x1080"
                w, h = (int(x) for x in size.split("x"))
                sw = int(self.prop("osd-width") or 0) or w
                sh = int(self.prop("osd-height") or 0) or h
                box["anim"] = self.intro_animation(s, sw, sh)
            except Exception as e:
                log.warning("brand intro animation: %s", e)
                box["anim"] = None

        m.drain()
        m.command("loadfile", str(path), "replace")
        anim = None
        try:
            if not m.wait_event({"start-file"}, 10):
                return True
            write_state(state="intro", asset=item["id"], name=item["name"], kind="video", label="Brand intro")
            m.wait_event({"playback-restart", "video-reconfig"}, 4)
            builder = threading.Thread(target=build, daemon=True)
            builder.start()
            t0 = None
            idle_seen = 0
            handed_back = False
            while not self.stopping:
                self.alive()
                if t0 is None and not builder.is_alive():
                    anim = box.get("anim")
                    t0 = time.monotonic()
                delay = 0.25
                if anim is not None and not anim.done(time.monotonic() - t0):
                    delay = anim.step(m, time.monotonic() - t0)
                elif t0 is not None and not handed_back:
                    # The animation is over: the video plays on with the normal screen on top
                    # (the now-playing CD for the song, and the logo if it's on).
                    if anim is not None:
                        anim.clear(m)
                        anim = None
                    handed_back = True
                    self.idle_sig = "intro-video"
                    self.overlay_sig = ""
                if handed_back:
                    self.update_overlay()
                    self.session_osd()
                ev = m.wait_event({"end-file"}, delay)
                if ev:
                    break
                if splash.update_status() or airplay_in.screen_active() or self.intro_due.requested():
                    break
                idle_seen = idle_seen + 1 if delay >= 0.25 and self.prop("idle-active") is True else 0
                if idle_seen >= 3:
                    break
        finally:
            if anim is not None:
                anim.clear(m)
            self.idle_sig = ""
            self.overlay_sig = ""
            log.info("brand intro finished")
        return True

    # --- auto recovery: tell systemd we're alive (WatchdogSec restarts a frozen player) ---
    def alive(self) -> None:
        now = time.monotonic()
        if now - getattr(self, "last_alive", 0.0) < 5:
            return
        self.last_alive = now
        addr = os.environ.get("NOTIFY_SOCKET")
        if not addr:
            return
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            s.sendto(b"WATCHDOG=1", "\0" + addr[1:] if addr.startswith("@") else addr)
            s.close()
        except OSError:
            pass

    # --- massage session: small "time left" in the corner, if turned on ---
    def session_osd(self) -> None:
        now = time.time()
        if now - getattr(self, "session_check", 0.0) < 3:
            return
        self.session_check = now
        try:
            from . import session

            p = session.public()
            text = ""
            if p.get("active") and p.get("show_on_tv") and self.idle_sig != "blank":
                m = max(0, p["left"]) // 60
                text = config.ass_pos(3) + "{\\fs26}{\\bord2}{\\alpha&H40&}" + (f"{m} min" if m >= 1 else "<1 min")
            if text != getattr(self, "session_text", ""):
                self.session_text = text
                self.mpv.command("osd-overlay", 3, "ass-events" if text else "none", text)
            from . import appointments

            nxt = appointments.tv_text() if self.idle_sig != "blank" else ""
            nxt = config.ass_pos(9) + "{\\fs24}{\\bord2}{\\alpha&H30&}" + nxt.replace("{", "(").replace("}", ")") if nxt else ""
            if nxt != getattr(self, "appt_text", ""):
                self.appt_text = nxt
                self.mpv.command("osd-overlay", 4, "ass-events" if nxt else "none", nxt)
        except Exception as e:
            log.debug("session osd: %s", e)

    # --- FPS meter ---
    def prop(self, name: str):
        try:
            return self.mpv.command("get_property", name, timeout=1).get("data")
        except Exception:
            return None

    def update_stats(self, item: dict | None = None) -> None:
        """Every 2 s: measure playback (fps, dropped frames) for the web page, and draw the
        meter on the TV when it's switched on."""
        now = time.time()
        if now - self.stats_check < 2:
            return
        self.stats_check = now
        show = bool(config.load_settings()["signage"].get("show_stats"))
        drops = sum(int(self.prop(n) or 0) for n in ("frame-drop-count", "decoder-frame-drop-count"))
        fps = self.prop("estimated-vf-fps")
        target = self.prop("container-fps")
        w, h = self.prop("width"), self.prop("height")
        hw = self.prop("hwdec-current")
        recent = 0
        if self.stats_base and self.stats_base[1] <= drops:
            recent = drops - self.stats_base[1]
        self.stats_base = (now, drops)
        stats = {
            "fps": round(fps, 1) if isinstance(fps, (int, float)) else None,
            "target_fps": round(target, 2) if isinstance(target, (int, float)) else None,
            "dropped": drops, "dropped_recent": recent,
            "video": f"{self.prop('video-codec') or '?'}".split(" ")[0] + (f" {w}×{h}" if w and h else ""),
            "hwdec": hw if hw and hw != "no" else "software",
            "screen": f"{self.prop('osd-width')}×{self.prop('osd-height')}",
            "load": round(os.getloadavg()[0], 2),
            "at": int(now),
        }
        try:
            st = config.read_json(config.SIGNAGE_STATE, {})
            st["stats"] = stats
            config.write_json(config.SIGNAGE_STATE, st)
        except OSError:
            pass
        if show:
            ok = "{\\c&H66FF66&}" if recent == 0 else "{\\c&H4040FF&}"
            text = (config.ass_pos(7) + f"{{\\fs22}}{{\\bord2}}{ok}{stats['fps'] or '–'} fps{{\\c&HFFFFFF&}}"
                    f" / {stats['target_fps'] or '?'}\\N"
                    f"dropped {recent} (2 s) · {drops} total\\N"
                    f"{stats['video']} · {stats['hwdec']}\\N"
                    f"screen {stats['screen']} · load {stats['load']}")
            self.mpv.command("osd-overlay", 1, "ass-events", text)
            self.stats_on = True
        elif self.stats_on:
            self.mpv.command("osd-overlay", 1, "none", "")
            self.stats_on = False

    # --- playback ---
    def show_message(self, text: str, seconds: int = 6) -> None:
        self.mpv.command("show-text", text, seconds * 1000)

    def idle_screen(self, label: str) -> None:
        """Nothing to play: show the SpaCast logo with how to connect (or black when blanked)."""
        self.clear_overlay()
        self.fade_clear()
        self.resume_music()  # a video with sound may have paused the music
        if label == "Screen blanked":
            if self.idle_sig != "blank":
                self.mpv.command("stop")
                self.idle_sig = "blank"
                write_state(state="idle", label=label, asset=None)
            return
        info = idlescreen.gather("" if label.startswith("Default") else label)
        logo = idlescreen.logo_path()
        sig = json.dumps([info, str(logo), logo.stat().st_mtime if logo.exists() else 0], default=str)
        if sig == self.idle_sig:
            return
        self.idle_sig = sig
        try:
            idlescreen.render(info, IDLE_IMAGE)
        except Exception as e:  # never let a drawing problem blank the screen
            log.error("idle screen: %s", e)
            self.show_message("SpaCast Music and Video", 10)
            return
        self.mpv.command("set_property", "loop-file", "no")
        self.mpv.command("set_property", "image-display-duration", "inf")
        self.mpv.command("loadfile", str(IDLE_IMAGE), "replace")
        self.last_ips = info["ips"]  # the picture already shows the address
        write_state(state="idle", label=label, asset=None)

    # --- fades: a black layer on top of the picture (cheap ASS drawing, the video stays hardware decoded) ---
    def wants_fade(self, item: dict) -> bool:
        if item.get("fade") is not None:
            return bool(item["fade"])
        return bool(config.load_settings()["signage"].get("fade", True))

    def set_cover(self, level: float) -> None:
        """Cover the screen with black: 0 = clear, 1 = fully black."""
        level = round(max(0.0, min(1.0, level)), 2)
        if level == getattr(self, "cover_level", 0.0):
            return
        self.cover_level = level
        if level <= 0:
            self.mpv.command("osd-overlay", FADE_ID, "none", "")
            return
        a = "&H%02X&" % round((1 - level) * 255)
        self.mpv.command("osd-overlay", FADE_ID, "ass-events",
                         "{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H000000&\\1a" + a + "\\p1}m -20 -20 l 1320 -20 1320 740 -20 740{\\p0}")

    def fade_clear(self) -> None:
        try:
            self.set_cover(0)
        except Exception:
            pass

    def fade_in(self, seconds: float, volume: float | None) -> None:
        """Lift the black layer (and bring the video's sound up) over `seconds`."""
        start = time.monotonic()
        while True:
            k = min(1.0, (time.monotonic() - start) / seconds)
            e = k * k * (3 - 2 * k)
            self.set_cover(1 - e)
            if volume is not None:
                self.mpv.command("set_property", "volume", volume * e)
            if k >= 1:
                return
            self.alive()
            time.sleep(1 / 20)

    def time_left(self, item: dict, is_image: bool, seconds: float, started: float) -> float | None:
        """Seconds until this item ends, or None if unknown."""
        if is_image:
            return seconds - (time.time() - started) if seconds else None
        dur, pos = self.prop("duration"), self.prop("time-pos")
        left = (float(dur) - float(pos)) if isinstance(dur, (int, float)) and isinstance(pos, (int, float)) else None
        if seconds:  # a "stop after" time on the video
            cap = seconds - (time.time() - started)
            left = cap if left is None else min(left, cap)
        return left

    def play_item(self, item: dict, plan_sig: str, single: bool) -> str:
        """Play one asset. Returns 'done', 'changed' (schedule changed) or 'error'."""
        path = library.play_path(item, self.screen_size())
        if not path.exists():
            log.warning("missing file %s", path)
            return "error"
        is_image = item["kind"] == "image"
        settings = config.load_settings()
        seconds = float(item.get("duration") or settings["signage"]["image_seconds"]) if is_image else 0
        m = self.mpv
        m.command("set_property", "loop-file", "inf" if (single and not is_image) else "no")
        if is_image:
            m.command("set_property", "image-display-duration", "inf" if single else seconds)
        elif item.get("duration"):
            seconds = float(item["duration"])  # optional cap on how long a video plays
        sound = self.wants_sound(item)
        fade = self.wants_fade(item)
        fade_s = max(0.2, min(5.0, float(settings["signage"].get("fade_seconds", 1.0))))
        volume = float(settings["signage"].get("video_volume", 80))
        if sound:
            self.pause_music()
            m.command("set_property", "volume", 0.0 if fade else volume)
        else:
            self.resume_music()
        m.command("set_property", "aid", "auto" if sound else "no")
        self.set_cover(1 if fade else 0)  # start from black (it already is after a fade-out)
        m.drain()
        m.command("loadfile", str(path), "replace")
        if not m.wait_event({"start-file"}, 10):
            return "error"
        write_state(state="playing", asset=item["id"], name=item["name"], kind=item["kind"])
        limit = seconds if seconds else MAX_VIDEO_SECONDS
        started = time.time()
        # The picture is re-set up for each video; put the overlays back the moment it's ready.
        ev = m.wait_event({"playback-restart", "video-reconfig", "end-file"}, 4)
        if ev and ev.get("event") == "end-file":
            return "error" if ev.get("reason") == "error" else "done"
        self.overlay_sig = ""
        self.update_overlay(force=True)
        self.nowplaying.redraw()
        if fade:
            self.fade_in(fade_s, volume if sound else None)
        self.stats_base = None
        idle_seen = 0
        fading_out = False
        while True:
            self.alive()
            self.session_osd()
            if splash.update_status():
                return "changed"
            from . import airplay_in

            if airplay_in.screen_active() or config.read_json(EDGE_TEST, {}).get("until", 0) >= time.time():
                return "changed"
            if self.intro_due.requested():
                return "changed"
            self.apply_overscan()
            # mpv has nothing loaded (a lost end-file, or the screen dropped out): move on, don't sit
            # on a stale picture forever
            idle_seen = idle_seen + 1 if self.prop("idle-active") is True else 0
            if idle_seen >= 3:
                log.warning("mpv went idle during %s; moving on", item["name"])
                return "error"
            self.announce()
            self.update_overlay()
            if not is_image:
                self.update_stats()
            wait = 1.0
            if fade and not single:
                left = self.time_left(item, is_image, seconds, started)
                if left is not None and left <= fade_s:
                    fading_out = True
                    e = max(0.0, left) / fade_s
                    self.set_cover(1 - e * e * (3 - 2 * e))
                    if sound:
                        m.command("set_property", "volume", volume * e)
                    wait = 1 / 20
                elif left is not None:
                    wait = max(1 / 20, min(1.0, left - fade_s))
            ev = m.wait_event({"end-file"}, wait)
            if ev:
                if fading_out:
                    self.set_cover(1)  # end on black; the next item fades in from it
                elif not fade:
                    self.set_cover(0)
                return "error" if ev.get("reason") == "error" else "done"
            if self.plan_signature() != plan_sig:
                return "changed"
            # Images end on their own; the extra 15 s is only a safety net.
            if not single and time.time() - started > limit + (15 if is_image else 0):
                if fading_out:
                    self.set_cover(1)
                return "done"

    def plan(self) -> dict:
        return library.resolve(library.load())

    def plan_signature(self) -> str:
        p = self.plan()
        return json.dumps(
            [p["source"], p.get("playlist_id"), sorted(a["id"] + str(a.get("duration")) for a in p["items"])],
        )

    def run(self) -> None:
        config.ensure_dirs()
        signal.signal(signal.SIGTERM, self.shutdown)
        signal.signal(signal.SIGINT, self.shutdown)
        failures: dict[str, int] = {}
        try:
            self.ensure_mpv()
            self.startup_screen()
        except Exception as e:  # never block playback on the startup screen
            log.warning("startup screen: %s", e)
        while not self.stopping:
            try:
                self.alive()
                self.ensure_mpv()
                self.apply_overscan()
                if self.update_screen() or self.airplay_screen() or self.edge_test_screen() or self.intro_screen():
                    continue
                plan = self.plan()
                sig = self.plan_signature()
                items = [i for i in plan["items"] if failures.get(i["id"], 0) < 3]
                if not items:
                    self.idle_screen(plan["label"])
                    for _ in range(5):
                        self.alive()
                        self.session_osd()
                        time.sleep(1)
                        from . import airplay_in

                        self.apply_overscan()
                        if (self.plan_signature() != sig or splash.update_status() or airplay_in.screen_active()
                                or config.read_json(EDGE_TEST, {}).get("until", 0) >= time.time()
                                or self.intro_due.why()):
                            break
                    continue
                self.idle_sig = ""
                single = len(items) == 1
                for item in items:
                    result = self.play_item(item, sig, single)
                    if result == "error":
                        failures[item["id"]] = failures.get(item["id"], 0) + 1
                        time.sleep(0.5)
                    else:
                        failures.pop(item["id"], None)
                    if result == "changed":
                        failures.clear()
                        break
                    if self.intro_due.why():  # every-N-minutes intro: between videos
                        break
            except (ConnectionError, OSError) as e:
                log.error("player problem: %s; restarting mpv", e)
                if self.proc and self.proc.poll() is None:
                    self.proc.kill()
                self.proc = None
                time.sleep(2)


def skip() -> bool:
    """Ask the running player to move to the next item (used by the web app)."""
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(str(config.MPV_SOCKET))
        s.sendall(b'{"command":["playlist-next","force"]}\n{"command":["stop"]}\n')
        s.close()
        return True
    except OSError:
        return False


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("mpd").setLevel(logging.WARNING)  # python-mpd2 logs every connect at INFO
    Player().run()


if __name__ == "__main__":
    main()
