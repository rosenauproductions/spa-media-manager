"""Web app + JSON API. Run with: python -m spa.web"""
from __future__ import annotations

import base64
import contextlib
import datetime as dt
import io
import json
import logging
import os
import re
import shutil
import subprocess
import time
import uuid
import zipfile
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import airplay, auth, config, drive, library, media_tools, music, sonos, spotify, sysinfo, youtube, zipimport, optimize, artwork, votes, power, autoplay
from . import session, sleep, recovery, appointments, airplay_in, bluetooth_in
from . import player as player_mod
from .outputs import manager as output_manager

STATIC = Path(__file__).parent / "static"
MUSIC_EXT = {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".oga", ".opus", ".wav", ".wma", ".aif", ".aiff", ".webm"}

@contextlib.asynccontextmanager
async def lifespan(_app):
    config.ensure_dirs()
    fixed = config.check_files()  # a damaged setup file (power cut) comes back from its last-good copy
    if fixed:
        logging.getLogger("spa.web").warning("restored after a power cut: %s", ", ".join(fixed))
    if os.environ.get("SPA_NO_BACKGROUND") != "1":
        output_manager.start()
        drive.start()
        spotify.watcher.start()
        optimize.start()
        votes.tracker.start()
        power.watcher.start()
        autoplay.start()
        session.start_thread()
        sleep.start_thread()
        recovery.watchdog.start()
        appointments.start_thread()
        bluetooth_in.watcher.start()
        from . import alwaysplay

        alwaysplay.checker.start()
        from . import backups

        backups.start()
    yield


app = FastAPI(title="SpaCast Music and Video", docs_url="/api/docs", redoc_url=None, lifespan=lifespan)


# ---------------- auth ----------------
@app.middleware("http")
async def auth_gate(request: Request, call_next):
    remote = auth.is_remote(request.headers)
    user = auth.user_from_token(request.cookies.get(auth.COOKIE))
    if user is None and not remote:
        if not auth.users():
            user = {"username": "setup", "role": "admin", "setup": True}  # first run, local only
        elif not config.load_settings().get("local_login", True):
            user = {"username": "local", "role": "admin"}
    request.state.user = user
    request.state.remote = remote
    # CSRF guard: changes must come from our own page (fetch sets this header; other sites can't).
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.url.path.startswith("/api/") \
            and request.headers.get("x-spa") != "1":
        return JSONResponse({"detail": "Missing request header"}, status_code=403)
    if not auth.allowed(user, request.method, request.url.path):
        return JSONResponse({"detail": "Please log in" if user is None else "Admins only"},
                            status_code=401 if user is None else 403)
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Content-Security-Policy",
                            "default-src 'self'; img-src 'self' data: blob: https://*.scdn.co https://*.spotifycdn.com "
                            "https://*.mzstatic.com https://coverartarchive.org https://*.archive.org; media-src 'self' blob:; "
                            "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
    return resp


@app.exception_handler(auth.AuthError)
async def auth_error(_, e):
    return JSONResponse({"detail": str(e)}, status_code=400)


@app.exception_handler(music.MusicError)
async def music_error(_, e):
    return JSONResponse({"detail": str(e)}, status_code=503)


@app.exception_handler(airplay.AirPlayError)
async def airplay_error(_, e):
    return JSONResponse({"detail": str(e)}, status_code=503)


@app.exception_handler(sonos.SonosError)
async def sonos_error(_, e):
    return JSONResponse({"detail": str(e)}, status_code=503)


def bad(msg: str, code: int = 400):
    raise HTTPException(code, msg)


# ---------------- pages ----------------
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---------------- music player ----------------
@app.get("/api/music/status")
def music_status():
    return music.status()


@app.post("/api/music/control")
def music_control(action: str = Body(..., embed=True)):
    from . import alwaysplay

    if action == "toggle":
        try:
            was_playing = music.status()["state"] == "play"
        except music.MusicError:
            was_playing = False
        alwaysplay.user_paused(was_playing)
    elif action in ("pause", "stop", "play"):
        alwaysplay.user_paused(action != "play")
    if action in ("play", "pause", "toggle") and (config.load_settings().get("playback") or {}).get("fade", True):
        music.smooth_control(action)
    else:
        music.control(action)
    return music.status()


@app.post("/api/music/volume")
def music_volume(volume: int = Body(..., embed=True)):
    music.set_volume(volume)
    return {"ok": True}


@app.post("/api/music/seek")
def music_seek(seconds: float = Body(..., embed=True)):
    music.seek(seconds)
    return {"ok": True}


@app.post("/api/music/mode")
def music_mode(body: dict = Body(...)):
    music.set_mode(body.get("random"), body.get("repeat"))
    return {"ok": True}


@app.post("/api/music/shuffle-queue")
def music_shuffle_queue():
    music.shuffle_queue()
    return {"ok": True}


@app.get("/api/music/queue")
def music_queue():
    return music.queue()


@app.post("/api/music/queue/add")
def queue_add(body: dict = Body(...)):
    uris = body.get("uris") or []
    if not uris:
        bad("Nothing to add")
    if body.get("play_now") and len(uris) == 1:
        votes.tracker.chosen()
    music.queue_add(uris, bool(body.get("play_now")))
    return {"ok": True}


# ---------------- massage session timer ----------------
@app.get("/api/session")
def session_get():
    return {**session.public(), "settings": session.settings(), "next": appointments.next_up()}


@app.post("/api/session")
def session_post(body: dict = Body(...)):
    try:
        a = body.get("action")
        if a == "start":
            return session.start(int(body.get("minutes", 60)))
        if a == "extend":
            return session.extend(int(body.get("minutes", 10)))
        if a == "stop":
            return session.stop(fade=body.get("fade", True) is not False)
    except (ValueError, music.MusicError) as e:
        bad(str(e))
    bad("Unknown action")


@app.put("/api/session/settings")
def session_settings(body: dict = Body(...)):
    return session.save_settings(body)


# ---------------- sleep schedule ----------------
@app.get("/api/sleep")
def sleep_get():
    return sleep.public()


@app.put("/api/sleep")
def sleep_put(body: dict = Body(...)):
    try:
        sleep.save_settings(body)
    except (ValueError, TypeError) as e:
        bad(f"Check the times: {e}")
    threading_apply(sleep.apply)
    return sleep.public()


@app.post("/api/sleep/now")
def sleep_now(body: dict = Body(...)):
    threading_apply(lambda: sleep.set_now(bool(body.get("awake"))))
    return {"ok": True}


@app.post("/api/sleep/tv-test")
def sleep_tv_test(body: dict = Body(...)):
    ok = sleep.cec("on" if body.get("on", True) else "off")
    return {"ok": ok}


def threading_apply(fn) -> None:
    import threading

    threading.Thread(target=fn, daemon=True).start()


# ---------------- playback feel + auto recovery ----------------
@app.get("/api/music/playback")
def playback_get():
    pb = config.load_settings().get("playback") or {}
    xf = 0
    try:
        xf = music.status()["crossfade"]
    except music.MusicError:
        pass
    return {"fade": pb.get("fade", True), "crossfade": xf}


@app.put("/api/music/playback")
def playback_put(body: dict = Body(...)):
    if "fade" in body:
        config.save_settings({"playback": {"fade": bool(body["fade"])}})
    if "crossfade" in body:
        music.set_crossfade(int(body["crossfade"]))
    return playback_get()


@app.get("/api/system/recovery")
def system_recovery():
    return {"events": list(reversed(recovery.events()))}


# ---------------- appointments ----------------
@app.get("/api/appointments")
def appointments_get():
    return appointments.public()


@app.put("/api/appointments")
def appointments_put(body: dict = Body(...)):
    try:
        appointments.save_settings(body)
    except ValueError as e:
        bad(str(e))
    threading_apply(appointments.refresh)
    return appointments.public()


@app.post("/api/appointments/refresh")
def appointments_refresh():
    return appointments.refresh()


@app.get("/api/music/autoplay")
def music_autoplay_get():
    return {**autoplay.settings(), "playlists": [p["name"] for p in music.playlists()] if _mpd_ok() else []}


@app.put("/api/music/autoplay")
def music_autoplay_put(body: dict = Body(...)):
    try:
        return autoplay.save(body)
    except ValueError as e:
        bad(str(e))


@app.get("/api/music/always-play")
def always_play_get():
    from . import alwaysplay

    return {**alwaysplay.status(), "playlists": [p["name"] for p in music.playlists()] if _mpd_ok() else []}


@app.put("/api/music/always-play")
def always_play_put(body: dict = Body(...)):
    """Save; when it's (re)turned on, check straight away that music really plays and say so."""
    from . import alwaysplay

    try:
        s = alwaysplay.save(body)
    except ValueError as e:
        bad(str(e))
    if s["enabled"] and body.get("enabled"):
        alwaysplay.user_paused(False)  # turning it on means: play now
    alwaysplay.checker.check()
    return always_play_get()


@app.post("/api/music/always-play/check")
def always_play_check():
    from . import alwaysplay

    alwaysplay.checker.check()
    return always_play_get()


def _mpd_ok() -> bool:
    try:
        music.status()
        return True
    except music.MusicError:
        return False


@app.get("/api/music/history")
def music_history():
    """The song playing now and the few before it, with their votes."""
    v = votes.all_votes()
    items = votes.history(4)
    with contextlib.suppress(Exception):
        st = music.status()
        cur = st["song"]
        if cur and not cur["stream"] and (not items or items[0]["file"] != cur["file"]):
            items = [{**{k: cur.get(k) for k in ("file", "title", "artist", "album", "duration")}, "at": None}] + items[:3]
        if cur and items and items[0]["file"] == cur["file"]:
            items[0]["now"] = True
    return [{**i, "rating": (v.get(i["file"]) or {}).get("rating")} for i in items[:4]]


@app.post("/api/music/vote")
def music_vote(request: Request, body: dict = Body(...)):
    user = (request.state.user or {}).get("username", "")
    try:
        return votes.vote(str(body.get("file") or ""), body.get("rating") or None, user,
                          {k: body[k] for k in ("title", "artist", "album") if body.get(k)})
    except ValueError as e:
        bad(str(e))


@app.get("/api/music/votes")
def music_votes():
    return sorted(({"file": f, **x} for f, x in votes.all_votes().items()), key=lambda x: -x.get("at", 0))


@app.post("/api/music/queue/{op}")
def queue_op(op: str, body: dict = Body(default={})):
    if op == "play":
        votes.tracker.chosen()
        music.queue_play(body["pos"])
    elif op == "remove":
        music.queue_remove(body["pos"])
    elif op == "move":
        music.queue_move(body["from"], body["to"])
    elif op == "clear":
        music.queue_clear()
    else:
        bad("Unknown queue action", 404)
    return {"ok": True}


# ---------------- music library ----------------
@app.get("/api/music/library")
def music_library():
    return music.library()


@app.post("/api/music/rescan")
def music_rescan():
    music.update_library()
    return {"ok": True}


@app.post("/api/music/upload")
async def music_upload(files: list[UploadFile] = File(...)):
    saved = []
    dest_dir = config.MUSIC_DIR / "Uploads"
    dest_dir.mkdir(parents=True, exist_ok=True)
    jobs = []
    for f in files:
        if Path(f.filename or "").suffix.lower() == ".zip":
            # A zip of folders (Artist/Album/Song): unpack in the background, keeping the folders.
            tmp_dir = config.STATE_DIR / "zip-uploads"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            tmp = tmp_dir / f"{uuid.uuid4().hex}.zip"
            with tmp.open("wb") as out:
                while chunk := await f.read(1024 * 1024):
                    out.write(chunk)
            jobs.append(zipimport.start(tmp, Path(f.filename).name, MUSIC_EXT))
            continue
        if Path(f.filename or "").suffix.lower() not in MUSIC_EXT:
            continue
        dest = media_tools.unique_path(dest_dir, f.filename)
        with dest.open("wb") as out:
            while chunk := await f.read(1024 * 1024):
                out.write(chunk)
        saved.append(str(dest.relative_to(config.MUSIC_DIR)))
    if not saved and not jobs:
        bad("No music files found (mp3, m4a, flac, ogg, opus, wav … or a .zip of them)")
    if saved:
        music.update_library()
    return {"saved": saved, "zips": jobs}


# ---------------- album artwork ----------------
@app.get("/api/music/artwork")
def artwork_list():
    return {"albums": artwork.albums(), "job": dict(artwork.job),
            "online": config.load_settings().get("artwork_online", True)}


@app.get("/api/music/artwork/image")
def artwork_image(folder: str, file: str = ""):
    try:
        media_tools.inside(config.MUSIC_DIR, folder)
    except ValueError:
        bad("Bad folder")
    found = artwork.best_cover(folder, file or None)
    if not found:
        bad("No artwork", 404)
    kind, src = found
    if isinstance(src, bytes):
        return Response(src, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    return FileResponse(src, headers={"Cache-Control": "no-store"})


@app.post("/api/music/artwork/search")
def artwork_search(body: dict = Body(...)):
    return artwork.candidates(str(body.get("artist", ""))[:120], str(body.get("album", ""))[:120])


@app.post("/api/music/artwork/use")
def artwork_use(body: dict = Body(...)):
    try:
        artwork.save_from_url(str(body.get("folder", "")), str(body.get("url", "")), "picked", body.get("first") or None)
    except Exception as e:
        bad(f"Couldn't use that cover: {e}")
    return {"ok": True}


@app.post("/api/music/artwork/upload")
async def artwork_upload(folder: str = Form(...), file: UploadFile = File(...), first: str = Form("")):
    try:
        artwork.save_upload(folder, await file.read(), first or None)
    except Exception as e:
        bad(f"Couldn't use that picture: {e}")
    return {"ok": True}


@app.post("/api/music/artwork/undo")
def artwork_undo(body: dict = Body(...)):
    try:
        return {"message": artwork.use_local(str(body.get("folder", "")))}
    except ValueError as e:
        bad(str(e))


@app.post("/api/music/artwork/auto")
def artwork_auto():
    if artwork.job.get("status") == "running":
        bad("Already filling in artwork")
    return artwork.auto_fill()


@app.put("/api/music/artwork/settings")
def artwork_settings(body: dict = Body(...)):
    config.save_settings({"artwork_online": bool(body.get("online", True))})
    return {"online": config.load_settings().get("artwork_online", True)}


@app.post("/api/music/delete")
def music_delete(files: list[str] = Body(..., embed=True)):
    removed = 0
    for rel in files:
        try:
            p = media_tools.inside(config.MUSIC_DIR, rel)
        except ValueError:
            continue
        if p.is_file():
            p.unlink()
            removed += 1
    music.update_library()
    return {"removed": removed}


@app.get("/api/music/download")
def music_download(file: str):
    try:
        p = media_tools.inside(config.MUSIC_DIR, file)
    except ValueError:
        bad("Bad path")
    if not p.is_file():
        bad("Not found", 404)
    return FileResponse(p, filename=p.name)


# ---------------- music playlists ----------------
@app.get("/api/music/playlists")
def pl_list():
    return music.playlists()


@app.post("/api/music/playlists")
def pl_create(body: dict = Body(...)):
    name = (body.get("name") or "").strip()
    if not name or "/" in name:
        bad("Give the playlist a name")
    if body.get("from_queue"):
        music.playlist_save_queue(name)
    else:
        music.playlist_create(name, body.get("uris") or [])
    return {"ok": True}


@app.get("/api/music/playlists/{name}")
def pl_get(name: str):
    return music.playlist_tracks(name)


@app.post("/api/music/playlists/{name}/{op}")
def pl_op(name: str, op: str, body: dict = Body(default={})):
    if op == "add":
        music.playlist_add(name, body.get("uris") or [])
    elif op == "remove":
        music.playlist_remove(name, body["pos"])
    elif op == "rename":
        music.playlist_rename(name, body["name"].strip())
    elif op == "play":
        music.playlist_play(name, bool(body.get("shuffle")))
    elif op == "queue":
        for t in music.playlist_tracks(name):
            music.queue_add([t["file"]])
    else:
        bad("Unknown playlist action", 404)
    return {"ok": True}


@app.delete("/api/music/playlists/{name}")
def pl_delete(name: str):
    music.playlist_delete(name)
    return {"ok": True}


# ---------------- web radio streams ----------------
def _streams() -> list[dict]:
    return config.read_json(config.STREAMS_FILE, [])


@app.get("/api/streams")
def streams_list():
    return _streams()


@app.post("/api/streams")
def streams_add(body: dict = Body(...)):
    url = (body.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        bad("Stream link must start with http:// or https://")
    s = _streams()
    item = {"id": library.new_id(), "name": (body.get("name") or url).strip(), "url": url}
    s.append(item)
    config.write_json(config.STREAMS_FILE, s)
    return item


@app.put("/api/streams/{sid}")
def streams_edit(sid: str, body: dict = Body(...)):
    s = _streams()
    for item in s:
        if item["id"] == sid:
            item.update({k: v for k, v in body.items() if k in ("name", "url")})
    config.write_json(config.STREAMS_FILE, s)
    return {"ok": True}


@app.delete("/api/streams/{sid}")
def streams_delete(sid: str):
    config.write_json(config.STREAMS_FILE, [x for x in _streams() if x["id"] != sid])
    return {"ok": True}


@app.post("/api/streams/{sid}/play")
def streams_play(sid: str):
    item = next((x for x in _streams() if x["id"] == sid), None)
    if not item:
        bad("Not found", 404)
    music.queue_add([item["url"]], play_now=True)
    return {"ok": True}


# ---------------- YouTube audio ----------------
@app.post("/api/youtube")
def yt_download(body: dict = Body(...)):
    url = (body.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        bad("Paste a full link")
    return youtube.download(url, bool(body.get("playlist")), body.get("add_to") or None)


@app.get("/api/youtube/jobs")
def yt_jobs():
    return youtube.jobs()


@app.post("/api/youtube/play")
def yt_play(url: str = Body(..., embed=True)):
    try:
        direct = youtube.stream_url(url)
    except Exception as e:
        bad(str(e))
    music.queue_add([direct], play_now=True)
    return {"ok": True}


# ---------------- Spotify ----------------
def _spotify_service() -> str:
    return "spa-spotify" if os.path.exists("/usr/local/bin/go-librespot") else "raspotify"


@app.get("/api/spotify")
def spotify_status():
    svc = _spotify_service()
    return {
        "active": sysinfo.service_active(svc),
        "service": svc,
        "links_supported": svc == "spa-spotify",
        "name": config.load_settings().get("spotify_name", "SpaCast"),
        "fallback": spotify.fallback_settings(),
    }


@app.post("/api/spotify")
def spotify_set(body: dict = Body(...)):
    if "name" in body:
        name = body["name"].strip()
        r = sysinfo.admin("spotify-name", name)
        if not r["ok"]:
            bad(r["output"] or "Could not rename")
        config.save_settings({"spotify_name": name})
    if "enabled" in body:
        r = sysinfo.admin("spotify", "on" if body["enabled"] else "off")
        if not r["ok"]:
            bad(r["output"] or "Could not change Spotify")
    if "fallback" in body:
        fb = body["fallback"] or {}
        src = str(fb.get("source", "queue"))
        if src not in ("queue", "library") and not src.startswith("playlist:"):
            bad("Pick what to play instead")
        config.save_settings({"spotify_fallback": {"enabled": bool(fb.get("enabled", True)), "source": src}})
    if body.get("signout"):
        r = sysinfo.admin("spotify-signout")
        if not r["ok"]:
            bad(r["output"] or "Could not sign out")
    return spotify_status()


# Playing Spotify is for everyone signed in (members too), so it lives under /api/music.
@app.get("/api/music/spotify")
def spotify_view():
    return spotify.view()


@app.post("/api/music/spotify/play")
def spotify_play(body: dict = Body(...)):
    try:
        uri = spotify.parse_link(body.get("link") or body.get("uri") or "")
    except spotify.SpotifyError as e:
        bad(str(e))
    try:
        spotify.play(uri, shuffle=bool(body.get("shuffle")))
        return {"ok": True, "uri": uri}
    except spotify.SpotifyError as e:
        fb = spotify.fallback_settings()
        if body.get("fallback", True) and fb.get("enabled", True):
            try:
                what = spotify.start_local_music(fb.get("source") or "queue")
                return {"ok": False, "fallback": what, "error": str(e)}
            except music.MusicError:
                pass
        bad(str(e))


@app.post("/api/music/spotify/{action}")
def spotify_action(action: str, body: dict = Body(default={})):
    try:
        if action == "volume":
            spotify.set_volume(int(body.get("volume", 50)))
        elif action == "links":
            return spotify.save_link(body.get("link", ""), body.get("name", ""))
        elif action == "unlink":
            spotify.delete_link(body.get("uri", ""))
        else:
            spotify.command(action)
    except spotify.SpotifyError as e:
        bad(str(e))
    return {"ok": True}


@app.get("/api/music/spotify/playlists")
def spotify_playlists():
    try:
        return spotify.my_playlists()
    except spotify.SpotifyError as e:
        bad(str(e))


# ---------------- speakers: jack + Sonos ----------------
@app.get("/api/outputs")
def outputs_get():
    out = config.load_settings()["outputs"]
    return {"jack": out.get("jack", True), "sonos": out.get("sonos", []), "airplay": out.get("airplay", []),
            "card": sysinfo.current_audio_card(), "cards": sysinfo.audio_cards(),
            "last_error": output_manager.last_error}


@app.put("/api/outputs")
def outputs_put(body: dict = Body(...)):
    new = {"jack": bool(body.get("jack", True)), "sonos": list(body.get("sonos") or []),
           "airplay": [str(x) for x in body.get("airplay") or []]}
    if not new["jack"] and not new["sonos"] and not new["airplay"]:
        bad("Pick at least one speaker")
    config.save_settings({"outputs": new})
    output_manager.last_error = ""
    output_manager.poke()
    return new


@app.get("/api/airplay-in")
def airplay_in_get():
    return airplay_in.public()


@app.put("/api/airplay-in")
def airplay_in_put(body: dict = Body(...)):
    try:
        s = airplay_in.save_settings(body)
    except ValueError as e:
        bad(str(e))
    r = sysinfo.admin("airplay-in", s["mode"], s["name"], timeout=60)
    if not r.get("ok"):
        bad(r.get("output") or "Couldn't change the AirPlay receiver")
    return airplay_in.public()


@app.get("/api/bluetooth-in")
def bluetooth_in_get():
    return bluetooth_in.public()


@app.put("/api/bluetooth-in")
def bluetooth_in_put(body: dict = Body(...)):
    before = bluetooth_in.settings()
    s = bluetooth_in.save_settings(body)
    res = {"ok": True, "reboot": False}
    if s["enabled"] != before["enabled"] or s["name"] != before["name"]:
        res = bluetooth_in.apply(s)
        if not res["ok"]:
            bad(res["output"] or "Couldn't change Bluetooth")
    return {**bluetooth_in.public(), "reboot": res["reboot"]}


@app.post("/api/bluetooth-in/pair")
def bluetooth_in_pair():
    try:
        return bluetooth_in.open_pairing()
    except RuntimeError as e:
        bad(str(e))


@app.post("/api/bluetooth-in/forget")
def bluetooth_in_forget(body: dict = Body(...)):
    mac = str(body.get("mac", "")).upper()
    if not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", mac):
        bad("Bad address")
    try:
        bluetooth_in.forget(mac)
    except RuntimeError as e:
        bad(str(e))
    return bluetooth_in.public()


@app.get("/api/airplay")
def airplay_list():
    return airplay.speakers()


@app.post("/api/airplay/{oid}/{op}")
def airplay_op(oid: str, op: str, body: dict = Body(default={})):
    if op == "volume":
        airplay.set_volume(oid, body["volume"])
    elif op == "pin":
        airplay.send_pin(oid, str(body.get("pin", "")))
    else:
        bad("Unknown action", 404)
    return {"ok": True}


@app.get("/api/sonos")
def sonos_list(refresh: bool = False):
    return sonos.discover(force=refresh)


@app.post("/api/sonos/{uid}/{op}")
def sonos_op(uid: str, op: str, body: dict = Body(default={})):
    if op == "play":
        sonos.play(uid)
    elif op == "stop":
        sonos.stop(uid)
    elif op == "volume":
        sonos.set_volume(uid, body["volume"])
    else:
        bad("Unknown action", 404)
    return {"ok": True}


# ---------------- signage (screen) ----------------
def _player_state() -> dict:
    return config.read_json(config.SIGNAGE_STATE, {})


@app.get("/api/signage")
def signage_all():
    data = library.load()
    plan = library.resolve(data)
    return {
        **data,
        "now": {"label": plan["label"], "source": plan["source"], "count": len(plan["items"]),
                "items": [a["id"] for a in plan["items"]]},
        "player": _player_state(),
        "server_time": dt.datetime.now().isoformat(timespec="seconds"),
        "image_seconds": config.load_settings()["signage"]["image_seconds"],
        "video_sound": bool(config.load_settings()["signage"].get("video_sound")),
        "video_volume": config.load_settings()["signage"].get("video_volume", 80),
        "fade": bool(config.load_settings()["signage"].get("fade", True)),
        "fade_seconds": config.load_settings()["signage"].get("fade_seconds", 1.0),
        "imports": media_tools.import_jobs(),
    }


@app.post("/api/signage/upload")
async def signage_upload(files: list[UploadFile] = File(...)):
    added = []
    for f in files:
        if not library.kind_for(f.filename or ""):
            continue
        dest = media_tools.unique_path(config.SIGNAGE_DIR, f.filename)
        with dest.open("wb") as out:
            while chunk := await f.read(1024 * 1024):
                out.write(chunk)
        added.append(media_tools.register_asset(dest))
    if not added:
        bad("No videos or images found (mp4, mov, mkv, jpg, png …)")
    return {"added": added}


@app.post("/api/signage/import-url")
def signage_import(body: dict = Body(...)):
    url = (body.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        bad("Paste a full link")
    return media_tools.import_url(url, body.get("name") or None)


ASSET_FIELDS = {"name", "enabled", "duration", "start_date", "end_date", "sound", "fade"}


@app.put("/api/signage/assets/{aid}")
def asset_edit(aid: str, body: dict = Body(...)):
    with library.Store() as d:
        a = next((x for x in d["assets"] if x["id"] == aid), None)
        if not a:
            bad("Not found", 404)
        for k in ASSET_FIELDS & body.keys():
            a[k] = body[k]
        if a.get("duration") in ("", 0):
            a["duration"] = None
        if a.get("sound") not in (None, True, False):
            a["sound"] = None
        if a.get("fade") not in (None, True, False):
            a["fade"] = None
    return a


@app.post("/api/signage/assets/bulk")
def asset_bulk(body: dict = Body(...)):
    ids, action = set(body.get("ids") or []), body.get("action")
    if action == "delete":
        for aid in ids:
            drive.delete_asset(aid)
        return {"ok": True}
    with library.Store() as d:
        for a in d["assets"]:
            if a["id"] in ids:
                if action == "enable":
                    a["enabled"] = True
                elif action == "disable":
                    a["enabled"] = False
        if action == "add_to_playlist":
            pl = next((p for p in d["playlists"] if p["id"] == body.get("playlist_id")), None)
            if not pl:
                bad("Pick a playlist")
            order = [a["id"] for a in d["assets"] if a["id"] in ids]
            pl.setdefault("items", []).extend({"asset_id": i} for i in order)
    return {"ok": True}


@app.delete("/api/signage/assets/{aid}")
def asset_delete(aid: str):
    drive.delete_asset(aid)
    return {"ok": True}


@app.post("/api/signage/assets/reorder")
def asset_reorder(ids: list[str] = Body(..., embed=True)):
    with library.Store() as d:
        pos = {i: n for n, i in enumerate(ids)}
        d["assets"].sort(key=lambda a: pos.get(a["id"], 10**6))
    return {"ok": True}


@app.get("/api/signage/assets/{aid}/download")
def asset_download(aid: str):
    a = next((x for x in library.load()["assets"] if x["id"] == aid), None)
    if not a or not library.asset_path(a).exists():
        bad("Not found", 404)
    return FileResponse(library.asset_path(a), filename=a["filename"])


@app.get("/api/signage/assets/{aid}/thumb")
def asset_thumb(aid: str):
    p = config.THUMBS_DIR / f"{aid}.jpg"
    if p.exists():
        return FileResponse(p, headers={"Cache-Control": "max-age=3600"})
    a = next((x for x in library.load()["assets"] if x["id"] == aid), None)
    if a and a["kind"] == "image" and library.asset_path(a).exists():
        return FileResponse(library.asset_path(a))
    bad("No thumbnail yet", 404)


def _clean_playlist(body: dict, existing: dict | None = None) -> dict:
    pl = dict(existing or {"id": library.new_id()})
    if "name" in body:
        pl["name"] = (body["name"] or "").strip() or "Untitled"
    if "items" in body:
        pl["items"] = [
            {"asset_id": i["asset_id"], **({"duration": i["duration"]} if i.get("duration") else {})}
            for i in body["items"] if i.get("asset_id")
        ]
    if "shuffle" in body:
        pl["shuffle"] = bool(body["shuffle"])
    pl.setdefault("items", [])
    pl.setdefault("name", "Untitled")
    return pl


@app.post("/api/signage/playlists")
def vpl_create(body: dict = Body(...)):
    pl = _clean_playlist(body)
    with library.Store() as d:
        d["playlists"].append(pl)
    return pl


@app.put("/api/signage/playlists/{pid}")
def vpl_edit(pid: str, body: dict = Body(...)):
    with library.Store() as d:
        for n, p in enumerate(d["playlists"]):
            if p["id"] == pid:
                d["playlists"][n] = _clean_playlist(body, p)
                return d["playlists"][n]
    bad("Not found", 404)


@app.delete("/api/signage/playlists/{pid}")
def vpl_delete(pid: str):
    with library.Store() as d:
        d["playlists"] = [p for p in d["playlists"] if p["id"] != pid]
        d["schedules"] = [s for s in d["schedules"] if s["playlist_id"] != pid]
        if d.get("default_playlist") == pid:
            d["default_playlist"] = library.ALL_ID
    return {"ok": True}


SCHEDULE_FIELDS = {"name", "playlist_id", "days", "start", "end", "enabled", "start_date", "end_date"}


def _clean_schedule(body: dict, existing: dict | None = None) -> dict:
    s = dict(existing or {"id": library.new_id(), "enabled": True, "days": list(range(7)),
                          "start": "09:00", "end": "17:00", "name": ""})
    for k in SCHEDULE_FIELDS & body.keys():
        s[k] = body[k]
    for k in ("start", "end"):
        try:
            library._parse_hm(s[k])
        except (ValueError, AttributeError):
            bad(f"Time must look like 09:30 ({k})")
    s["days"] = sorted({int(x) for x in s.get("days", []) if 0 <= int(x) <= 6})
    if not s.get("playlist_id"):
        bad("Pick a playlist for the schedule")
    return s


@app.post("/api/signage/schedules")
def sched_create(body: dict = Body(...)):
    s = _clean_schedule(body)
    with library.Store() as d:
        d["schedules"].append(s)
    return s


@app.put("/api/signage/schedules/{sid}")
def sched_edit(sid: str, body: dict = Body(...)):
    with library.Store() as d:
        for n, s in enumerate(d["schedules"]):
            if s["id"] == sid:
                d["schedules"][n] = _clean_schedule(body, s)
                return d["schedules"][n]
    bad("Not found", 404)


@app.delete("/api/signage/schedules/{sid}")
def sched_delete(sid: str):
    with library.Store() as d:
        d["schedules"] = [s for s in d["schedules"] if s["id"] != sid]
    return {"ok": True}


@app.post("/api/signage/schedules/reorder")
def sched_reorder(ids: list[str] = Body(..., embed=True)):
    with library.Store() as d:
        pos = {i: n for n, i in enumerate(ids)}
        d["schedules"].sort(key=lambda s: pos.get(s["id"], 10**6))
    return {"ok": True}


@app.put("/api/signage/settings")
def signage_settings(body: dict = Body(...)):
    with library.Store() as d:
        if "default_playlist" in body:
            d["default_playlist"] = body["default_playlist"] or library.ALL_ID
        if "blank" in body:
            d["blank"] = bool(body["blank"])
    if "image_seconds" in body:
        config.save_settings({"signage": {"image_seconds": max(1, int(body["image_seconds"]))}})
    if "video_sound" in body:
        config.save_settings({"signage": {"video_sound": bool(body["video_sound"])}})
    if "video_volume" in body:
        config.save_settings({"signage": {"video_volume": max(0, min(100, int(body["video_volume"])))}})
    if "fade" in body:
        config.save_settings({"signage": {"fade": bool(body["fade"])}})
    if "fade_seconds" in body:
        try:
            config.save_settings({"signage": {"fade_seconds": max(0.2, min(5.0, round(float(body["fade_seconds"]), 1)))}})
        except (TypeError, ValueError):
            bad("Bad fade length")
    display = {}
    if "resolution" in body:
        res = str(body["resolution"])
        if res != "auto" and not re.fullmatch(r"\d{3,4}x\d{3,4}(@\d{2,3})?", res):
            bad("Bad resolution")
        display["resolution"] = res
    if "fit" in body:
        if body["fit"] not in ("fit", "fill", "stretch"):
            bad("Bad fit")
        display["fit"] = body["fit"]
    if "renderer" in body:
        if body["renderer"] not in ("gpu", "drm"):
            bad("Bad renderer")
        display["renderer"] = body["renderer"]
    if "overscan" in body:  # no restart: the player applies it within a couple of seconds
        o = body["overscan"] or {}
        try:
            clean = {k: round(max(0.0, min(15.0, float(o.get(k, 0)))), 1) for k in ("left", "right", "top", "bottom")}
        except (TypeError, ValueError):
            bad("Bad edge value")
        config.save_settings({"signage": {"overscan": clean}})
    if "edge_test" in body:  # seconds to show the edge test picture on the TV (0 = stop)
        secs = max(0, min(600, int(body["edge_test"] or 0)))
        config.write_json(config.RUN_DIR / "edge-test.json", {"until": time.time() + secs if secs else 0})
    if "show_stats" in body:  # no restart needed: the player checks it every 2 s
        config.save_settings({"signage": {"show_stats": bool(body["show_stats"])}})
    if "hwdec" in body:
        if body["hwdec"] not in ("v4l2m2m-copy", "v4l2m2m", "auto-safe", "no"):
            bad("Bad decoder")
        display["hwdec"] = body["hwdec"]
    if display:
        current = config.load_settings()["signage"]
        if any(current.get(k) != v for k, v in display.items()):
            config.save_settings({"signage": display})
            if "resolution" in display and display["resolution"] != current.get("resolution"):
                sysinfo.admin("boot-mode", display["resolution"])  # boot in the same mode: no extra blank
            sysinfo.admin("restart-player")  # the player picks up display changes on start
    return {"ok": True}


@app.get("/api/signage/display")
def signage_display():
    s = config.load_settings()["signage"]
    return {"resolution": s.get("resolution", "auto"), "fit": s.get("fit", "fit"),
            "hwdec": s.get("hwdec", "v4l2m2m-copy"), "renderer": s.get("renderer", "gpu"),
            "show_stats": bool(s.get("show_stats")), "stats": _player_state().get("stats"),
            "overscan": s.get("overscan") or {"left": 0, "right": 0, "top": 0, "bottom": 0},
            **sysinfo.screen_modes()}


@app.get("/api/signage/branding")
def branding_get():
    return config.load_settings()["branding"]


@app.put("/api/signage/branding")
def branding_put(body: dict = Body(...)):
    out = {}
    if "overlay" in body:
        out["overlay"] = bool(body["overlay"])
    if "corner" in body:
        if body["corner"] not in ("tl", "tr", "bl", "br"):
            bad("Pick a corner")
        out["corner"] = body["corner"]
    for key, lo, hi in (("size", 3, 40), ("opacity", 5, 100), ("margin", 0, 15)):
        if key in body:
            try:
                out[key] = max(lo, min(hi, round(float(body[key]), 1)))
            except (TypeError, ValueError):
                bad(f"Bad {key}")
    config.save_settings({"branding": out})  # the player picks this up within a few seconds
    return config.load_settings()["branding"]


@app.get("/api/signage/nowplaying")
def nowplaying_get():
    from . import nowplaying

    return nowplaying.settings()


@app.put("/api/signage/nowplaying")
def nowplaying_put(body: dict = Body(...)):
    from . import nowplaying

    out = {}
    for key in ("enabled", "show_title", "show_artist", "show_album", "show_time", "scroll"):
        if key in body:
            out[key] = bool(body[key])
    if "corner" in body:
        if body["corner"] not in ("tl", "tr", "bl", "br"):
            bad("Pick a corner")
        out["corner"] = body["corner"]
    limits = {"size": (8, 45), "cd_out": (10, 100), "spin_seconds": (0, 600), "rpm": (2, 120),
              "hold_seconds": (-1, 600), "opacity": (10, 100), "backdrop": (0, 100), "fps": (4, 30), "margin": (0, 15)}
    for key, (lo, hi) in limits.items():
        if key in body:
            try:
                out[key] = max(lo, min(hi, round(float(body[key]), 1)))
            except (TypeError, ValueError):
                bad(f"Bad {key}")
    config.save_settings({"nowplaying": out})
    return nowplaying.settings()


@app.post("/api/signage/nowplaying/show")
def nowplaying_show():
    """Play the animation on the TV now (current song, or a demo)."""
    from . import nowplaying

    nowplaying.TRIGGER.parent.mkdir(parents=True, exist_ok=True)
    nowplaying.TRIGGER.write_text(str(dt.datetime.now()))
    return {"ok": True}


@app.get("/api/signage/nowplaying/preview")
def nowplaying_preview(phase: str = "spin", bg: str = ""):
    from PIL import Image

    from . import nowplaying

    back = None
    if bg:
        thumb = config.THUMBS_DIR / f"{re.sub(r'[^A-Za-z0-9_-]', '', bg)}.jpg"
        if thumb.exists():
            back = Image.open(thumb)
    song = nowplaying.current_song()
    data = nowplaying.preview_png(back, phase if phase in ("in", "out", "spin", "back") else "spin", song)
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/signage/optimize")
def optimize_status():
    return optimize.status()


@app.put("/api/signage/optimize")
def optimize_settings(body: dict = Body(...)):
    out = {}
    if "auto" in body:
        out["auto"] = bool(body["auto"])
    if "keep_audio" in body:
        out["keep_audio"] = bool(body["keep_audio"])
    if "sizes" in body:
        sizes = [str(x) for x in body["sizes"] if re.fullmatch(r"\d{3,4}x\d{3,4}", str(x))]
        out["sizes"] = sorted(set(sizes), key=lambda x: int(x.split("x")[1]))[:4]
    config.save_settings({"optimize": out})
    optimize.queue_new("")
    return optimize.status()


@app.post("/api/signage/optimize/run")
def optimize_run(body: dict = Body(default={})):
    optimize.request(body.get("ids"))
    return optimize.status()


@app.post("/api/signage/optimize/remove")
def optimize_remove():
    return {"freed": optimize.remove_all()}


@app.post("/api/signage/play-now")
def play_now(body: dict = Body(...)):
    kind, ident = body.get("kind"), body.get("id")
    if kind not in ("asset", "playlist") or not ident:
        bad("Pick something to play")
    minutes = body.get("minutes")
    until = (dt.datetime.now() + dt.timedelta(minutes=float(minutes))).isoformat(timespec="seconds") if minutes else None
    with library.Store() as d:
        d["override"] = {"kind": kind, "id": ident, "until": until}
        d["blank"] = False
    return {"ok": True}


@app.delete("/api/signage/play-now")
def play_now_stop():
    with library.Store() as d:
        d["override"] = None
    return {"ok": True}


@app.get("/api/signage/idle-preview")
def idle_preview(hotspot: bool = False):
    from . import idlescreen

    info = idlescreen.gather()
    if hotspot:
        info.update(hotspot=True)
    dest = config.RUN_DIR / "idle-preview.png"
    idlescreen.render(info, dest)
    return FileResponse(dest, headers={"Cache-Control": "no-store"})


@app.get("/api/signage/logo")
def logo_get():
    from . import idlescreen

    return FileResponse(idlescreen.logo_path(), headers={"Cache-Control": "no-store"})


@app.post("/api/signage/logo")
async def logo_upload(file: UploadFile = File(...)):
    from PIL import Image

    from . import idlescreen

    data = await file.read()
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        bad("That isn't a picture (use PNG or JPG)")
    img.thumbnail((1024, 1024))
    idlescreen.LOGO_DIR.mkdir(parents=True, exist_ok=True)
    for old in idlescreen.LOGO_DIR.glob("logo.*"):
        old.unlink()
    img.convert("RGBA").save(idlescreen.LOGO_DIR / "logo.png")
    return {"ok": True}


@app.delete("/api/signage/logo")
def logo_reset():
    from . import idlescreen

    for old in idlescreen.LOGO_DIR.glob("logo.*"):
        old.unlink()
    return {"ok": True}


# ---- brand intro: a chosen video with the SpaCast CD animation on top ----
@app.get("/api/signage/intro")
def intro_get():
    from . import intro

    s = intro.settings()
    v = intro.video(s)
    return {**s, "video_name": v["name"] if v else None, "custom_cover": intro.cover_path() != intro.DEFAULT_COVER}


@app.put("/api/signage/intro")
def intro_put(body: dict = Body(...)):
    from . import intro

    try:
        intro.save(body)
    except ValueError as e:
        bad(str(e))
    return intro_get()


@app.post("/api/signage/intro/play")
def intro_play():
    from . import intro

    if not intro.video():
        bad("Pick the intro video first")
    intro.request()
    return {"ok": True}


@app.get("/api/signage/intro/cover")
def intro_cover_get():
    from . import intro

    return FileResponse(intro.cover_path(), headers={"Cache-Control": "no-store"})


@app.post("/api/signage/intro/cover")
async def intro_cover_upload(file: UploadFile = File(...)):
    from . import intro

    try:
        intro.set_cover(await file.read())
    except Exception:
        bad("That isn't a picture (use PNG or JPG)")
    return {"ok": True}


@app.delete("/api/signage/intro/cover")
def intro_cover_reset():
    from . import intro

    intro.reset_cover()
    return {"ok": True}


@app.get("/api/signage/intro/preview")
def intro_preview(t: float = 5.5):
    """A still of the intro animation at t seconds, over the intro video's thumbnail."""
    from PIL import Image

    from . import intro

    s = intro.settings()
    back = None
    v = intro.video(s)
    if v:
        thumb = config.THUMBS_DIR / f"{v['id']}.jpg"
        if thumb.exists():
            back = Image.open(thumb)
    img = intro.Animation(s, 960, 540).preview(max(0.0, min(60.0, t)), back)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return Response(content=buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/signage/skip")
def signage_skip():
    return {"ok": player_mod.skip()}


# ---------------- Google Drive drop folder ----------------
@app.get("/api/drive")
def drive_status():
    return drive.status()


@app.put("/api/drive")
def drive_settings(body: dict = Body(...)):
    s = drive.settings()
    for k in ("enabled", "interval_minutes", "enable_new", "playlist_id", "remove_deleted"):
        if k in body:
            s[k] = body[k]
    if "folder" in body:
        s["folder_id"] = drive.folder_id_from(body["folder"] or "")
    if body.get("token"):
        try:
            drive.save_token(body["token"])
        except (ValueError, json.JSONDecodeError) as e:
            bad(str(e))
    config.save_settings({"drive": s})
    drive.run_now()
    return drive.status()


@app.post("/api/drive/sync")
def drive_sync():
    drive.run_now()
    return {"ok": True}


@app.delete("/api/drive")
def drive_disconnect():
    drive.disconnect()
    s = drive.settings()
    s["enabled"] = False
    config.save_settings({"drive": s})
    return drive.status()


# ---------------- system / admin ----------------
@app.get("/api/system")
def system_info():
    s = config.load_settings()
    return {
        "version": sysinfo.version(),
        "ips": sysinfo.ip_addresses(),
        "disk": sysinfo.disk(),
        "time": dt.datetime.now().isoformat(timespec="seconds"),
        "hotspot": {**s["hotspot"], **sysinfo.hotspot_status()},
        "audio_cards": sysinfo.audio_cards(),
        "audio_card": sysinfo.current_audio_card(),
        "local_login": s.get("local_login", True),
        "services": {n: sysinfo.service_active(n) for n in ("spa-player", "mpd", _spotify_service())},
    }


@app.get("/api/system/health")
def system_health():
    return {**sysinfo.health(), "power": power.summary(), "screen": _player_state().get("stats")}


@app.get("/api/system/tv-profile")
def tv_profile_get():
    from pathlib import Path as _P
    import glob as _g

    cmd = next((_P(c).read_text() for c in ("/boot/firmware/cmdline.txt", "/boot/cmdline.txt") if _P(c).exists()), "")
    conn = next(iter(sorted(_g.glob("/sys/class/drm/card*-HDMI-A-1"))), None)
    raw = b""
    if conn:
        try:
            raw = (_P(conn) / "edid").read_bytes()
        except OSError:
            pass
    from . import edid as _edid
    return {"fixed": "drm.edid_firmware=" in cmd, "tv_readable": _edid.is_valid(raw) and raw != _edid.build()}


@app.put("/api/system/tv-profile")
def tv_profile_put(body: dict = Body(...)):
    r = sysinfo.admin("tv-profile", "on" if body.get("fixed") else "off", timeout=240)
    if not r["ok"]:
        bad(r["output"] or "Couldn't change the TV profile", 500)
    return r


@app.get("/api/system/diagnostics")
def system_diagnostics():
    """One text report of logs and health (secrets masked) to send for troubleshooting."""
    try:
        r = subprocess.run(["sudo", "-n", config.ADMIN_CMD, "diag"], capture_output=True, text=True, timeout=90)
        text = r.stdout or r.stderr
    except (OSError, subprocess.SubprocessError) as e:
        text = f"Couldn't collect the report: {e}"
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    return Response(text, media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="spacast-diagnostics-{stamp}.txt"'})


@app.get("/api/system/update-status")
def system_update_status():
    """Live progress of a running update (same data as the TV's update screen) plus how the last one went."""
    from . import splash

    st = splash.update_status()
    out: dict = {"running": st is not None, "status": st, "stats": splash.system_stats() if st else None,
                 "version": sysinfo.version(), "log": ""}
    if st:
        steps, prog = splash.update_steps(st, out["stats"])
        out.update(progress=prog, steps=steps)
        try:
            r = subprocess.run(["journalctl", "-u", "spa-update", "--since", f"@{int(st.get('started') or 0)}",
                                "-n", "40", "--no-pager", "-o", "cat"], capture_output=True, text=True, timeout=5)
            out["log"] = (r.stdout or "")[-4000:]
        except (OSError, subprocess.SubprocessError):
            pass
    out["last"] = config.read_json(config.STATE_DIR / "last-update.json", None)
    return out


@app.get("/api/system/check-update")
def system_check_update():
    return sysinfo.check_for_update()


@app.post("/api/system/{action}")
def system_action(action: str, body: dict = Body(default={})):
    if action in ("update", "reboot", "shutdown", "restart-player"):
        return sysinfo.admin(action)
    if action == "time":
        epoch = int(body.get("epoch", 0))
        if epoch < 1_700_000_000:
            bad("Bad time")
        return sysinfo.admin("set-time", str(epoch))
    if action == "audio-card":
        card = body.get("card", "")
        if card not in {c["id"] for c in sysinfo.audio_cards()}:
            bad("Unknown sound card")
        return sysinfo.admin("audio-card", card)
    if action == "hotspot":
        hs = config.load_settings()["hotspot"]
        for k in ("enabled", "ssid", "password"):
            if k in body:
                hs[k] = body[k]
        if len(hs["password"]) < 8:
            bad("Hotspot password needs at least 8 characters")
        config.save_settings({"hotspot": hs})
        if body.get("now") in ("start", "stop"):
            return sysinfo.admin("hotspot", body["now"])
        return {"ok": True}
    if action == "local-login":
        config.save_settings({"local_login": bool(body.get("required", True))})
        return {"ok": True}
    bad("Unknown action", 404)


@app.get("/api/system/logs")
def system_logs(service: str = "spa-web"):
    if service not in ("spa-web", "spa-player", "mpd", "raspotify", "spa-spotify", "spa-update", "spa-hotspot"):
        bad("Unknown service")
    r = subprocess.run(["journalctl", "-u", service, "-n", "200", "--no-pager", "-o", "short"],
                       capture_output=True, text=True, timeout=10)
    return {"log": r.stdout or r.stderr}


# ---------------- login & users ----------------
def _set_cookie(resp: Response, request: Request, token: str) -> None:
    resp.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite="lax",
                    secure=request.state.remote)


@app.get("/api/me")
def me(request: Request):
    u = request.state.user
    return {
        "user": u,
        "needs_setup": not auth.users(),
        "remote": request.state.remote,
        "hostname": os.uname().nodename,
        "jukebox": config.load_settings()["jukebox"],
    }


@app.put("/api/system/jukebox")
def jukebox_settings(body: dict = Body(...)):
    """Jukebox mode: off by default. On, SpaCast shows a Jukebox tab that opens the jukebox's phone page."""
    url = str(body.get("url", "")).strip()
    if url and not url.startswith(("http://", "https://")):
        url = "http://" + url
    config.save_settings({"jukebox": {"enabled": bool(body.get("enabled")), "url": url}})
    return config.load_settings()["jukebox"]


@app.post("/api/setup")
def setup(request: Request, body: dict = Body(...)):
    if auth.users():
        bad("Already set up")
    if request.state.remote:
        bad("Create the first admin from the local network", 403)
    auth.add_user(body.get("username", ""), body.get("password", ""), "admin")
    resp = JSONResponse({"ok": True})
    _set_cookie(resp, request, auth.login(body["username"], body["password"], auth.client_ip(request)))
    return resp


@app.post("/api/login")
def do_login(request: Request, body: dict = Body(...)):
    token = auth.login(body.get("username", ""), body.get("password", ""), auth.client_ip(request))
    resp = JSONResponse({"ok": True})
    _set_cookie(resp, request, token)
    return resp


@app.post("/api/logout")
def do_logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE)
    return resp


@app.post("/api/me/password")
def change_own_password(request: Request, body: dict = Body(...)):
    u = request.state.user
    if not u or u["username"] in ("local", "setup"):
        bad("Log in first")
    auth.login(u["username"], body.get("current", ""), auth.client_ip(request))  # verify
    auth.update_user(u["username"], password=body.get("password", ""))
    return {"ok": True}


@app.get("/api/users")
def users_list():
    return auth.public_users()


@app.post("/api/users")
def users_add(body: dict = Body(...)):
    auth.add_user(body.get("username", ""), body.get("password", ""), body.get("role", "member"))
    return auth.public_users()


@app.put("/api/users/{username}")
def users_edit(username: str, body: dict = Body(...)):
    auth.update_user(username, password=body.get("password") or None, role=body.get("role"))
    return auth.public_users()


@app.delete("/api/users/{username}")
def users_delete(username: str, request: Request):
    if request.state.user and request.state.user["username"] == username:
        bad("You can't delete yourself")
    auth.delete_user(username)
    return auth.public_users()


# ---------------- Wi-Fi ----------------
@app.get("/api/wifi")
def wifi_scan():
    r = sysinfo.admin("wifi-scan", timeout=30)
    nets: dict[str, dict] = {}
    for line in r["output"].splitlines():
        parts = line.replace("\\:", "\x00").split(":")
        if len(parts) < 4:
            continue
        in_use, ssid, signal, security = [p.replace("\x00", ":") for p in parts[:4]]
        if not ssid:
            continue
        cur = nets.get(ssid)
        if not cur or int(signal or 0) > cur["signal"]:
            nets[ssid] = {"ssid": ssid, "signal": int(signal or 0), "secure": bool(security.strip()),
                          "connected": in_use.strip() == "*"}
    saved = sysinfo.admin("wifi-saved")["output"].splitlines()
    return {"networks": sorted(nets.values(), key=lambda n: -n["signal"]), "saved": saved,
            **sysinfo.hotspot_status()}


@app.post("/api/wifi/join")
def wifi_join(body: dict = Body(...)):
    ssid = (body.get("ssid") or "").strip()
    if not ssid:
        bad("Pick a network")
    env = {"WIFI_PSK": body.get("password") or ""}
    return sysinfo.admin("wifi-join", ssid, env=env)


@app.post("/api/wifi/forget")
def wifi_forget(name: str = Body(..., embed=True)):
    return sysinfo.admin("wifi-forget", name)


# ---------------- remote access (Cloudflare tunnel) ----------------
@app.get("/api/remote")
def remote_status():
    named = sysinfo.service_active("spa-remote")
    quick = sysinfo.service_active("spa-remote-quick")
    url = config.load_settings().get("remote_url", "")
    if quick:
        url = sysinfo.quick_tunnel_url() or ""
    return {"mode": "token" if named else "quick" if quick else "off", "url": url,
            "installed": bool(shutil.which("cloudflared"))}


@app.post("/api/remote")
def remote_set(body: dict = Body(...)):
    mode = body.get("mode")
    if mode == "token":
        if body.get("url"):
            config.save_settings({"remote_url": body["url"].strip()})
        tok = (body.get("token") or "").strip()
        if tok.startswith("cloudflared"):  # they pasted the whole install command
            tok = tok.split()[-1]
        r = sysinfo.admin("remote-token", env={"SPA_TOKEN": tok})
    elif mode == "quick":
        r = sysinfo.admin("remote-quick")
    elif mode == "off":
        r = sysinfo.admin("remote-off")
    else:
        bad("mode must be token, quick or off")
    if not r["ok"]:
        bad(r["output"] or "Failed")
    return r


# ---------------- installable app (PWA) + shortcut files ----------------
@app.get("/manifest.webmanifest")
def manifest():
    name = "SpaCast"
    return JSONResponse({
        "name": "SpaCast Music and Video", "short_name": name, "start_url": "/", "scope": "/",
        "display": "standalone", "background_color": "#0f1a1c", "theme_color": "#0f1a1c",
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "/static/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"},
        ],
    }, media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(STATIC / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/favicon.ico")
def favicon():
    return FileResponse(STATIC / "icons" / "icon-192.png")


def _base_url(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}/"


@app.get("/shortcut/{platform}")
def shortcut(platform: str, request: Request):
    url = _base_url(request)
    name = "SpaCast"
    if platform == "windows":
        icon = url + "favicon.ico"
        body = f"[InternetShortcut]\r\nURL={url}\r\nIconFile={icon}\r\nIconIndex=0\r\n"
        return Response(body, media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="SpaCast Music and Video.url"'})
    if platform == "mac":
        body = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict><key>URL</key>'
                f'<string>{url}</string></dict></plist>\n')
        return Response(body, media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="SpaCast Music and Video.webloc"'})
    if platform == "ios":
        icon = base64.b64encode((STATIC / "icons" / "icon-180.png").read_bytes()).decode()
        uid = str(uuid.uuid5(uuid.NAMESPACE_URL, url)).upper()
        body = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>PayloadContent</key><array><dict>
<key>FullScreen</key><true/><key>IsRemovable</key><true/>
<key>Icon</key><data>{icon}</data>
<key>Label</key><string>{name}</string>
<key>URL</key><string>{url}</string>
<key>PayloadType</key><string>com.apple.webClip.managed</string>
<key>PayloadVersion</key><integer>1</integer>
<key>PayloadIdentifier</key><string>spa.webclip.{uid}</string>
<key>PayloadUUID</key><string>{uid}</string>
<key>PayloadDisplayName</key><string>SpaCast Music and Video</string>
</dict></array>
<key>PayloadDisplayName</key><string>SpaCast Music and Video app icon</string>
<key>PayloadDescription</key><string>Adds a home screen icon that opens {url}</string>
<key>PayloadIdentifier</key><string>spa.profile.{uid}</string>
<key>PayloadType</key><string>Configuration</string>
<key>PayloadUUID</key><string>{str(uuid.uuid5(uuid.NAMESPACE_DNS, url)).upper()}</string>
<key>PayloadVersion</key><integer>1</integer>
<key>PayloadRemovalDisallowed</key><false/>
</dict></plist>
"""
        return Response(body, media_type="application/x-apple-aspen-config",
                        headers={"Content-Disposition": f'attachment; filename="{name}.mobileconfig"'})
    bad("Unknown platform", 404)


# ---------------- backup / restore of settings (not media) ----------------
@app.get("/api/backup")
def backup():
    from . import backups

    name = f"spa-backup-{dt.date.today()}.zip"
    return Response(content=backups.make_zip(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/restore")
async def restore(file: UploadFile = File(...)):
    from . import backups

    try:
        return {"restored": backups.restore_zip(await file.read())}
    except (zipfile.BadZipFile, ValueError):
        bad("That isn't a SpaCast backup zip")


@app.get("/api/backups")
def backups_list():
    from . import backups

    return {"items": backups.listing(), "keep": backups.KEEP}


@app.post("/api/backups")
def backups_save_now():
    from . import backups

    backups.save_now()
    return backups_list()


@app.get("/api/backups/{name}")
def backups_download(name: str):
    from . import backups

    p = backups.path_for(name)
    if not p:
        bad("Not found", 404)
    return FileResponse(p, filename=p.name, media_type="application/zip")


@app.post("/api/backups/{name}/restore")
def backups_restore(name: str):
    from . import backups

    p = backups.path_for(name)
    if not p:
        bad("Not found", 404)
    return {"restored": backups.restore_zip(p.read_bytes())}


class _QuietPolls:
    """Keep the journal readable (and the SD card happy): skip the every-2-seconds status polls."""
    NOISY = ("/api/music/status", "/api/system/health", "/api/music/history", "/api/signage/display", "/api/system/update-status", "/api/session")

    def filter(self, record) -> bool:
        msg = record.getMessage()
        return not (" 200" in msg and any(f'"GET {p}' in msg for p in self.NOISY))


def main():
    import logging

    import uvicorn

    logging.getLogger("uvicorn.access").addFilter(_QuietPolls())
    logging.getLogger("mpd").setLevel(logging.WARNING)

    uvicorn.run(app, host=os.environ.get("SPA_HOST", "0.0.0.0"), port=int(os.environ.get("SPA_PORT", "80")),
                log_level="info")


if __name__ == "__main__":
    main()
