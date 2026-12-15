"""The brain's web server: the phone page (/), the TV page (/tv) and the JSON API.

Run:  python -m jukebox            (or the Docker image; see jukebox/README.md)
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import threading
from pathlib import Path

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import art as art_mod, brain as brain_mod, config, radio, sources, stream
from .brain import BrainError

STATIC = Path(__file__).resolve().parent / "static"
app = FastAPI(title="Jukebox brain")


@app.exception_handler(BrainError)
def _brain_error(_req, e: BrainError):
    return JSONResponse({"detail": str(e)}, status_code=400)


@app.exception_handler(sources.SourceError)
def _source_error(_req, e: sources.SourceError):
    return JSONResponse({"detail": str(e)}, status_code=502)


def B():
    return brain_mod.get()


# --- who is asking ---
def _sign(value: str) -> str:
    return hmac.new(config.secret("cookie").encode(), value.encode(), hashlib.sha256).hexdigest()


def guest_id(request: Request, response: Response) -> str:
    gid = request.cookies.get("jbguest", "")
    if not (len(gid) == 16 and gid.isalnum()):
        gid = secrets.token_hex(8)
        response.set_cookie("jbguest", gid, max_age=10 * 365 * 86400, samesite="lax", httponly=True)
    return gid


def is_admin(request: Request) -> bool:
    return hmac.compare_digest(request.cookies.get("jbadmin", ""), _sign("admin:" + config.load()["admin_pin"]))


def admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(401, "Owner PIN needed")


def joined_guest(request: Request, response: Response) -> str:
    gid = guest_id(request, response)
    code = config.load()["guests"]["join_code"]
    if code and not is_admin(request) and not B().guest(gid).get("joined") == code:
        raise HTTPException(403, "Enter the join code shown on the TV")
    return gid


def screen(request: Request) -> str:
    token = request.headers.get("X-Screen-Token") or request.query_params.get("t")
    if token and hmac.compare_digest(token, stream.KEY):   # the media server's hidden 3D browser
        return token
    if not B().screen_ok(token):
        if is_admin(request):   # the owner's editor previewing the TV
            return "preview"
        raise HTTPException(401, "This TV isn't paired yet")
    return token


# --- pages ---
@app.get("/")
def phone_page():
    return FileResponse(STATIC / "remote.html")


@app.get("/editor")
def editor_page():
    return FileResponse(STATIC / "editor.html")


@app.get("/tv")
def tv_page(look: str = ""):
    """The 3D jukebox; /tv?look=classic is the flat carousel (used when WebGL isn't there)."""
    return FileResponse(STATIC / ("tv.html" if look == "classic" else "jukebox3d.html"))


APK_URL = "https://github.com/rosenauproductions/spa-media-manager/releases/download/jukebox-latest/jukebox-tv.apk"


@app.get("/apk")
def apk():
    """The TV app, for Downloader on a Fire TV: put jukebox-tv.apk in the brain's data folder."""
    for p in (config.DATA_DIR / "jukebox-tv.apk", STATIC.parent / "dist" / "jukebox-tv.apk"):
        if p.exists():
            return FileResponse(p, media_type="application/vnd.android.package-archive", filename="jukebox-tv.apk")
    from fastapi.responses import RedirectResponse

    return RedirectResponse(APK_URL)   # the latest build from GitHub


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def fresh_pages(request: Request, call_next):
    """Pages and scripts are checked every time, so the TV picks up an update when the app reopens."""
    r = await call_next(request)
    p = request.url.path
    if p in ("/", "/tv") or p.endswith((".js", ".css", ".html")):
        r.headers["Cache-Control"] = "no-cache"
    return r


# --- everyone ---
@app.get("/api/state")
def state(request: Request, response: Response):
    gid = guest_id(request, response)
    return {**B().public(gid), "admin": is_admin(request), "admin_pin_set": bool(config.load()["admin_pin"])}


@app.post("/api/me")
def me(request: Request, response: Response, body: dict = Body(...)):
    gid = guest_id(request, response)
    b = B()
    g = b.guest(gid, body.get("name")) if "name" in body else b.guest(gid)
    code = config.load()["guests"]["join_code"]
    if "join_code" in body:
        if code and str(body["join_code"]).strip() != code:
            raise HTTPException(403, "That code doesn't match the TV")
        g["joined"] = code
        b.save()
    return {"name": g.get("name", ""), "joined": not code or g.get("joined") == code}


@app.get("/api/albums")
def albums():
    return B().albums()


@app.get("/api/albums/{album_id}")
def album(album_id: str):
    return B().album(album_id)


@app.get("/api/code/{code}")
def by_code(code: str):
    return B().by_code(code)


@app.get("/api/search")
def search(q: str):
    if len(q.strip()) < 2:
        return {"songs": [], "albums": []}
    b = B()
    res = b.source().search(q.strip())
    codes = {a["id"]: a["code"] for a in b.albums()}
    res["albums"] = [{**a, "code": codes.get(a["id"])} for a in res["albums"]]
    return res


@app.get("/api/art/{item_id}")
def art(item_id: str, size: int = 500):
    if item_id.startswith("radio-"):   # a radio song's cover, found while the song was still ahead
        f = radio.covers_dir() / (("".join(c for c in item_id if c.isalnum() or c == "-"))[:40] + ".jpg")
        if not f.exists():
            raise HTTPException(404, "No picture")
        return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
    f = _art_file(item_id, size)
    t = f.with_suffix(".type")
    return FileResponse(f, media_type=t.read_text() if t.exists() else "image/jpeg",
                        headers={"Cache-Control": "public, max-age=604800"})


def _art_file(item_id: str, size: int):
    size = max(64, min(1000, size))
    safe = "".join(c for c in item_id if c.isalnum() or c in "-_")[:64]
    f = config.ART_CACHE / f"{safe}_{size}"
    if not f.exists():
        src = B().source()
        album = next((a for a in src.albums() if a["id"] == item_id), None)
        if album is None:
            try:
                song = src.song(item_id)
            except Exception:
                song = None
            album = next((a for a in src.albums() if song and a["id"] == song.get("album_id")), None)
        got = art_mod.get(src, album, album["id"] if album else item_id, size)
        if not got:
            raise HTTPException(404, "No picture")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(got[0])
        f.with_suffix(".type").write_text(got[1])
    return f


# --- every disc's picture on one sheet, so the TV loads one image instead of a thousand ---
_atlas = {"building": None, "done": 0, "total": 0}
_atlas_lock = threading.Lock()


def _atlas_plan(albums: list[dict]):
    import hashlib as _h
    import math
    grid = max(1, math.ceil(math.sqrt(len(albums))))
    cell = max(16, min(64, 2048 // grid))   # the same sizes the TV uses
    key = _h.sha1(("|".join(a["id"] for a in albums) + f"/{cell}").encode()).hexdigest()[:16]
    return grid, cell, config.DATA_DIR / "atlas" / f"{key}.jpg"


def _build_atlas(albums: list[dict]) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from PIL import Image
    grid, cell, out = _atlas_plan(albums)
    sheet = Image.new("RGB", (grid * cell, grid * cell), (201, 206, 214))
    _atlas.update(done=0, total=len(albums))

    def one(i_a):
        i, a = i_a
        try:
            if a.get("has_art") is not False:
                with Image.open(_art_file(a["id"], 64)) as im:
                    pic = im.convert("RGB").resize((cell, cell))
                with _atlas_lock:
                    sheet.paste(pic, ((i % grid) * cell, (i // grid) * cell))
        except Exception:
            pass   # no picture: the disc keeps its plain label
        _atlas["done"] += 1

    try:
        with ThreadPoolExecutor(6) as pool:
            list(pool.map(one, enumerate(albums)))
        out.parent.mkdir(parents=True, exist_ok=True)
        for old in out.parent.glob("*.jpg"):
            old.unlink(missing_ok=True)
        tmp = out.with_suffix(".part")
        sheet.save(tmp, "JPEG", quality=85)
        tmp.replace(out)
    finally:
        _atlas["building"] = None


def atlas_warm() -> dict:
    """Start making the sheet if it's missing (the brain does this on start, ahead of any TV)."""
    try:
        albums = B().albums()
    except Exception:
        return {"ready": False}
    if not albums:
        return {"ready": False}
    _, _, out = _atlas_plan(albums)
    if out.exists():
        return {"ready": True, "file": out}
    if not _atlas["building"]:
        _atlas["building"] = threading.Thread(target=_build_atlas, args=(albums,), daemon=True)
        _atlas["building"].start()
    return {"ready": False, "done": _atlas["done"], "total": _atlas["total"]}


@app.get("/api/screen/atlas")
def screen_atlas(token: str = Depends(screen)):
    a = atlas_warm()
    if a["ready"]:
        return FileResponse(a["file"], media_type="image/jpeg", headers={"Cache-Control": "no-cache"})
    return JSONResponse({"progress": a.get("done", 0), "total": a.get("total", 0)}, status_code=202)


@app.get("/api/qr")
def qr(text: str):
    import io

    import qrcode

    buf = io.BytesIO()
    qrcode.make(text[:300], border=1, box_size=8).save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/selection")
def selection(page: int | None = None):
    return B().selection(page)


@app.post("/api/selection/flip")
def flip(request: Request, response: Response, body: dict = Body(...)):
    """Turn the selection pages on the TV (anyone, like a real jukebox)."""
    joined_guest(request, response)
    if "page" in body:
        return B().flip(page=int(body["page"]))
    return B().flip(delta=1 if int(body.get("delta", 1)) >= 0 else -1)


@app.get("/api/categories")
def categories():
    return B().categories()


@app.post("/api/admin/category", dependencies=[Depends(admin)])
def set_category(body: dict = Body(...)):
    return B().set_category(str(body.get("category", "all")))


def _song(b, body: dict) -> dict:
    if body.get("page") is not None and body.get("n") is not None:
        return b.card(int(body["page"]), int(body["n"]))
    if body.get("code"):
        return b.by_code(body["code"])
    s = b.source().song(str(body.get("id", "")))
    if not s:
        raise BrainError("Song not found")
    return s


@app.post("/api/pick")
def pick(request: Request, response: Response, body: dict = Body(...)):
    gid = joined_guest(request, response)
    b = B()
    return b.request(_song(b, body), gid, admin=is_admin(request))


@app.post("/api/line/{rid}/vote")
def line_vote(rid: str, request: Request, response: Response):
    return B().upvote(rid, joined_guest(request, response))


@app.delete("/api/line/{rid}")
def line_remove(rid: str, request: Request, response: Response):
    gid = guest_id(request, response)
    B().remove_request(rid, None if is_admin(request) else gid)
    return {"ok": True}


@app.post("/api/vote")
def vote(request: Request, response: Response, body: dict = Body(...)):
    gid = joined_guest(request, response)
    b = B()
    return b.vote(_song(b, body), body.get("rating"), gid)


@app.post("/api/skipvote")
def skipvote(request: Request, response: Response):
    gid = joined_guest(request, response)
    if is_admin(request):
        B().command("skip")
        return {"skipping": True}
    return B().vote_skip(gid)


# --- the owner ---
@app.post("/api/admin/login")
def login(response: Response, body: dict = Body(...)):
    pin = str(body.get("pin", "")).strip()
    s = config.load()
    if not s["admin_pin"]:
        if len(pin) < 4 or not pin.isdigit():
            raise HTTPException(400, "Choose a PIN of at least 4 numbers")
        config.save({"admin_pin": pin})
    elif not hmac.compare_digest(pin, s["admin_pin"]):
        raise HTTPException(403, "Wrong PIN")
    response.set_cookie("jbadmin", _sign("admin:" + pin), max_age=365 * 86400, samesite="lax", httponly=True)
    return {"ok": True}


@app.post("/api/admin/logout")
def logout(response: Response):
    response.delete_cookie("jbadmin")
    return {"ok": True}


OFF_FX = ("scene", "wheel", "show", "bubbles", "glow", "lights", "shadows", "shine", "spin", "snow")
PLACES = ("cards", "now", "next", "join", "window", "front")   # cards, Now playing, Up next, QR box, streamed window, cabinet still
QUALITIES = ("auto", "high", "medium", "game", "low", "still")
LIGHTS = ("classic", "bubbler", "christmas", "neon", "dim")
SECRET_KEYS = ("jellyfin_api_key", "kodi_pass", "share_pass", "drive_token")


def _public_settings() -> dict:
    s = config.load()
    src = dict(s["source"])
    for k in SECRET_KEYS:
        src[k] = ("••••" + src[k][-4:] if k == "jellyfin_api_key" else "•••• (saved)") if src.get(k) else ""
    b = B()
    return {"name": s["name"], "source": src, "guests": s["guests"], "filler": s["filler"], "cards": s["cards"], "look": s["look"],
            "cards_every": s["cards_every"], "radio": s["radio"],
            "stream": stream.renderer.status(),
            "category": b.st["display"].get("category", "all"),
            "no_repeat_minutes": s["no_repeat_minutes"], "session": b.session_settings(), "hours": b.hours_public(),
            "screens": [{"id": t[:8], **v, "diag": b.diag.get(t)} for t, v in b.st["screens"].items()]}


@app.get("/api/admin/settings", dependencies=[Depends(admin)])
def get_settings():
    return _public_settings()


@app.post("/api/admin/settings", dependencies=[Depends(admin)])
def set_settings(body: dict = Body(...)):
    changes: dict = {}
    if "name" in body:
        changes["name"] = str(body["name"])[:40] or "Jukebox"
    if "source" in body:
        src = {k: str(v).strip() for k, v in body["source"].items() if k in config.DEFAULTS["source"]}
        if src.get("kind") not in (None, "jellyfin", "folder", "demo", "kodi", "smb", "gdrive", "tv"):
            raise HTTPException(400, "Unknown source")
        for k in SECRET_KEYS:
            if src.get(k, "").startswith("••••"):
                src.pop(k)
        changes["source"] = src
    if "guests" in body:
        g = body["guests"]
        out = {}
        for k in ("enabled",):
            if k in g:
                out[k] = bool(g[k])
        for k, hi in (("picks_per_hour", 50), ("skip_votes", 50)):
            if k in g:
                out[k] = max(0, min(hi, int(g[k])))
        if "join_code" in g:
            out["join_code"] = str(g["join_code"]).strip()[:12]
        if g.get("order") in ("votes", "fifo"):
            out["order"] = g["order"]
        changes["guests"] = out
    if "look" in body:
        lk, out = body["look"] or {}, {}
        if lk.get("lights") in LIGHTS:
            out["lights"] = lk["lights"]
        for k, lo, hi in (("tilt", 0, 40), ("side", -35, 35), ("zoom", 0.6, 1.6), ("lift", -0.2, 0.2)):
            if k in lk:
                out[k] = round(max(lo, min(hi, float(lk[k]))), 3)
        for k in ("follow", "snow", "body", "portal", "vplate"):
            if k in lk:
                out[k] = bool(lk[k])
        if isinstance(lk.get("off"), dict):   # heavy effects switched off on a TV that draws itself
            out["off"] = {k: bool(lk["off"].get(k)) for k in OFF_FX}
        if isinstance(lk.get("bezel"), dict):   # flat frame round the screen
            bz = lk["bezel"]
            o = {"on": bool(bz.get("on"))}
            for k, lo, hi, d in (("side", 0, 20, 3), ("top", 0, 30, 12), ("bottom", 0, 40, 17), ("tabw", 0, 80, 38), ("tabd", 0, 25, 8), ("round", 0, 10, 2), ("line", 0, 20, 4)):
                o[k] = round(max(lo, min(hi, float(bz.get(k, d)))), 2)
            for k in ("color", "edge"):
                if isinstance(bz.get(k), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", bz[k]):
                    o[k] = bz[k]
            # the owner's own window shape: corner points in a 1920x1080 picture, each with its rounding
            pts = bz.get("shape")
            if isinstance(pts, list) and len(pts) >= 3:
                o["shape"] = [{"x": round(max(0, min(1920, float(q.get("x", 0)))), 1), "y": round(max(0, min(1080, float(q.get("y", 0)))), 1),
                               "r": round(max(0, min(400, float(q.get("r", 0)))), 1)} for q in pts[:60] if isinstance(q, dict)]
            else:
                o["shape"] = []
            # a picture to fill the frame with (uploaded below), darkened toward the frame colour by tint %
            img = bz.get("image")
            o["image"] = img if isinstance(img, str) and re.fullmatch(r"/bezel-image/[0-9a-f]{12}\.(png|jpg|webp)", img) else ""
            o["tint"] = round(max(0, min(100, float(bz.get("tint", 0)))), 1)
            out["bezel"] = o
        if isinstance(lk.get("title"), dict):   # the jukebox title as a flat overlay
            tt = lk["title"]
            o = {"on": bool(tt.get("on")), "text": str(tt.get("text") or "")[:40],
                 "size": round(max(2, min(20, float(tt.get("size", 6)))), 2),
                 "x": round(max(-50, min(50, float(tt.get("x", 0)))), 2), "y": round(max(-20, min(100, float(tt.get("y", 0)))), 2)}
            if isinstance(tt.get("color"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", tt["color"]):
                o["color"] = tt["color"]
            out["title"] = o
        if isinstance(lk.get("rig"), dict):   # size and place of the whole changer
            rg = lk["rig"]
            out["rig"] = {"s": round(max(0.4, min(1.6, float(rg.get("s", 1)))), 3),
                          "w": round(max(0.6, min(1.2, float(rg.get("w", 1)))), 3), "sink": round(max(0, min(0.12, float(rg.get("sink", 0)))), 3),
                          "back": round(max(0, min(0.15, float(rg.get("back", 0)))), 3),
                          **{k: round(max(-0.3, min(0.3, float(rg.get(k, 0)))), 3) for k in ("x", "y", "z")}}
        if lk.get("changer") in ("v1", "v2"):   # track loop, or the vertical wheel
            out["changer"] = lk["changer"]
        if lk.get("quality") in QUALITIES:
            out["quality"] = lk["quality"]
        if "stream" in lk:
            out["stream"] = bool(lk["stream"])
        if "stream_fast" in lk:
            out["stream_fast"] = bool(lk["stream_fast"])
        if isinstance(lk.get("place"), dict):   # nudges for what the TV draws itself
            pl = {}
            for item, v in lk["place"].items():
                if item in PLACES and isinstance(v, dict):
                    pl[item] = {"x": round(max(-100, min(100, float(v.get("x", 0)))), 1),
                                "y": round(max(-100, min(100, float(v.get("y", 0)))), 1),
                                "s": round(max(0.4, min(2.5, float(v.get("s", 1)))), 2)}
            out["place"] = pl
        if isinstance(lk.get("ov"), dict):   # selection cards as a tilted overlay
            o = lk["ov"]
            out["ov"] = {"on": bool(o.get("on")), "flat": bool(o.get("flat")), "tilt": round(max(-60, min(60, float(o.get("tilt", 25)))), 1),
                         "turn": round(max(-60, min(60, float(o.get("turn", 0)))), 1),
                         "depth": round(max(200, min(3000, float(o.get("depth", 900)))))}
        if isinstance(lk.get("light"), dict):   # lighting
            li = {}
            for k, lo, hi in (("bright", 0.3, 2.5), ("room", 0, 3), ("lamp", 0, 3), ("color", 0, 3), ("glow", 0, 4), ("speed", 0, 5)):
                if k in lk["light"]:
                    li[k] = round(max(lo, min(hi, float(lk["light"][k]))), 3)
            out["light"] = li
        if isinstance(lk.get("tube"), dict):   # bubble tube shape and bubbles
            tb = {}
            for k, lo, hi in (("size", 0.3, 3), ("inset", 0, 0.12), ("low", -0.1, 0.15), ("back", 0, 1), ("lean", -20, 20),
                              ("bubbles", 0, 150), ("bsize", 0.3, 3), ("bspeed", 0.2, 4), ("arch", 0, 100), ("athick", 0.3, 3)):
                if k in lk["tube"]:
                    tb[k] = round(max(lo, min(hi, float(lk["tube"][k]))), 3)
            out["tube"] = tb
        if lk.get("stream_size") in ("1280x720", "1920x1080"):
            out["stream_size"] = lk["stream_size"]
        changes["look"] = out
    if "cards" in body:
        changes["cards"] = bool(body["cards"])
    if body.get("filler") in ("shuffle", "favorites", "cards", "radio"):
        changes["filler"] = body["filler"]
    if "cards_every" in body:
        changes["cards_every"] = max(0, min(240, int(body["cards_every"] or 0)))
    if "radio" in body:
        rb, out = body["radio"] or {}, {}
        if isinstance(rb.get("stations"), list):
            out["stations"] = [{"name": str(x.get("name", ""))[:60], "url": str(x.get("url", "")).strip()[:500]}
                               for x in rb["stations"][:30]
                               if isinstance(x, dict) and str(x.get("url", "")).strip().startswith(("http://", "https://"))]
        if "station" in rb:
            out["station"] = str(rb["station"] or "").strip()[:500]
        changes["radio"] = out
    if "no_repeat_minutes" in body:
        changes["no_repeat_minutes"] = max(0, min(1440, int(body["no_repeat_minutes"])))
    if "session" in body:
        changes["session"] = {k: body["session"][k] for k in ("fade_in", "wind_down", "wind_to", "fade_out", "show_on_tv")
                              if k in body["session"]}
    if "hours" in body:
        h = body["hours"]
        changes["hours"] = {k: h[k] for k in ("enabled", "days", "wake", "sleep") if k in h}
    config.save(changes)
    if "look" in changes:
        from . import plate
        plate.maybe_auto(config.load().get("look", {}))
        stream.renderer.sync()
    return _public_settings()


# --- the 3D drawn on this computer and sent to the TV as video (stream.py) ---
def _render_key(request: Request) -> None:
    k = request.headers.get("X-Screen-Token") or request.query_params.get("key") or ""
    if not hmac.compare_digest(k, stream.KEY):
        raise HTTPException(401, "Only the media server's 3D browser")


@app.post("/api/stream/offer")
async def stream_offer(body: dict = Body(...), token: str = Depends(screen)):
    if not stream.renderer.status()["running"]:
        raise HTTPException(503, "The media server isn't drawing the jukebox right now")
    try:
        return {"sdp": await stream.hub.offer(str(body.get("sdp", "")))}
    except TimeoutError:
        raise HTTPException(504, "The media server's 3D browser didn't answer")


@app.get("/api/stream/wait", dependencies=[Depends(_render_key)])
async def stream_wait():
    return {"offers": await stream.hub.wait()}


@app.post("/api/stream/answer", dependencies=[Depends(_render_key)])
def stream_answer(body: dict = Body(...)):
    return {"ok": stream.hub.answer(str(body.get("id", "")), str(body.get("sdp", "")))}


# ---------- recorded carousel videos (plate.py) ----------
@app.get("/api/plate/job", dependencies=[Depends(_render_key)])
def plate_job():
    from . import plate
    return {"job": plate.job()}


@app.post("/api/plate/upload", dependencies=[Depends(_render_key)])
async def plate_upload(request: Request, job: str, kind: str, length: float, v: float):
    from . import plate
    data = await request.body()
    if len(data) < 1000:
        raise BrainError("The recording is empty")
    r = plate.save(job, kind, data, request.headers.get("content-type", "video/webm"), length, v)
    if r.get("done"):
        stream.renderer.sync()   # stop the hidden browser again if only the recording needed it
    return r


@app.post("/api/plate/progress", dependencies=[Depends(_render_key)])
def plate_progress(body: dict = Body(...)):
    from . import plate
    return {"ok": True, "current": plate.progress(str(body.get("job") or ""), str(body.get("text") or ""))}


@app.post("/api/plate/fail", dependencies=[Depends(_render_key)])
def plate_fail(body: dict = Body(...)):
    from . import plate
    plate.fail(str(body.get("job") or ""), str(body.get("why") or "failed"))
    stream.renderer.sync()
    return {"ok": True}


@app.get("/api/plate")
def plate_info():
    from . import plate
    i = plate.info()
    r = stream.renderer
    if i.pop("waiting", False):   # nobody has picked the job up: say why, if the 3D browser knows
        alive = bool(r.proc and r.proc.poll() is None)
        i["progress"] = ("the media server's hidden 3D browser is still loading the 3D (can take a minute or two)" if alive
                         else "the media server's hidden 3D browser isn't running") + (f": {r.error}" if r.error else (f" ({r.note})" if r.note else ""))
    if i.pop("quiet", False):     # picked up, then nothing: what the 3D browser last said
        d = r.diag or {}
        i["progress"] = (i.get("progress") or "picked up") + f" … then no news for a while (3D browser: {'running' if r.proc and r.proc.poll() is None else 'not running'}"
        i["progress"] += (f", {d.get('detail')}" if d.get("detail") else "") + (f", {r.error}" if r.error else "") + ")"
    return i


@app.post("/api/admin/plate/make", dependencies=[Depends(admin)])
def plate_make():
    from . import plate
    j = plate.want()
    stream.renderer.sync()
    return {"job": j["id"]}


@app.post("/api/admin/bezel/image", dependencies=[Depends(admin)])
async def bezel_image(request: Request):
    """A picture for the frame (raw body). Kept under its content's hash, so the TV can keep it forever."""
    import hashlib
    data = await request.body()
    if not data or len(data) > 15 * 1024 * 1024:
        raise BrainError("The picture must be under 15 MB")
    ext = "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "jpg" if data[:3] == b"\xff\xd8\xff" else "webp" if data[8:12] == b"WEBP" else ""
    if not ext:
        raise BrainError("Use a PNG, JPEG or WebP picture")
    d = config.DATA_DIR / "bezel"
    d.mkdir(parents=True, exist_ok=True)
    name = f"{hashlib.sha1(data).hexdigest()[:12]}.{ext}"
    (d / name).write_bytes(data)
    return {"url": f"/bezel-image/{name}"}


@app.get("/bezel-image/{name}")
def bezel_image_file(name: str):
    f = config.DATA_DIR / "bezel" / name
    if not re.fullmatch(r"[0-9a-f]{12}\.(png|jpg|webp)", name) or not f.exists():
        raise HTTPException(404, "No such picture")
    return FileResponse(f, headers={"Cache-Control": "public, max-age=31536000"})


@app.post("/api/admin/plate/stop", dependencies=[Depends(admin)])
def plate_stop():
    from . import plate
    had = plate.stop()
    stream.renderer.sync()   # back to the owner's own card (or off, if nothing else needs it)
    return {"stopped": had}


@app.get("/plate/{name}")
def plate_file(name: str):
    from . import plate
    if not re.fullmatch(r"(idle|turn)-\d+\.(mp4|webm)", name):
        raise HTTPException(404, "No such video")
    f = plate.folder() / name
    if not f.exists():
        raise HTTPException(404, "No such video")
    return FileResponse(f, media_type="video/mp4" if name.endswith("mp4") else "video/webm", headers={"Cache-Control": "public, max-age=31536000"})


_seated = {"id": None}   # the song whose disc the media server's arm has set on the turntable


@app.post("/api/stream/seated", dependencies=[Depends(_render_key)])
def stream_seated(body: dict = Body(...)):
    _seated["id"] = str(body.get("id") or "")
    return {"ok": True}


@app.get("/api/stream/seated")
def stream_seated_get():
    return _seated


@app.post("/api/stream/diag", dependencies=[Depends(_render_key)])
def stream_diag(body: dict = Body(...)):
    import time as _t
    d = body.get("diag") or {}
    stream.renderer.diag = {k: d[k] for k in ("fps", "gpu", "size", "viewers", "detail") if k in d and isinstance(d[k], (int, float, str))}
    stream.renderer.diag_at = _t.time()
    return {"ok": True}


@app.post("/api/stream/backdrop", dependencies=[Depends(_render_key)])
async def stream_backdrop_put(request: Request):
    """The cabinet around the window, drawn now and then; the TV shows it behind the window video."""
    data = await request.body()
    kind = ("image/jpeg" if data.startswith(b"\xff\xd8") else "image/png" if data.startswith(b"\x89PNG")
            else "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else "")
    if not kind or len(data) > 12_000_000:
        raise HTTPException(400, "Expected a picture")
    stream.backdrop["jpg"], stream.backdrop["type"] = data, kind
    stream.backdrop["v"] += 1
    return {"v": stream.backdrop["v"]}


@app.get("/api/stream/backdrop.json")
def stream_backdrop_info():
    return {"v": stream.backdrop["v"]}


@app.get("/api/stream/backdrop.jpg")
def stream_backdrop_get():
    if not stream.backdrop["jpg"]:
        raise HTTPException(404, "Not drawn yet")
    return Response(stream.backdrop["jpg"], media_type=stream.backdrop.get("type", "image/jpeg"), headers={"Cache-Control": "no-store"})


@app.on_event("startup")
def _start_stream():
    from . import plate
    plate.maybe_auto(config.load().get("look", {}), delay=20)   # a recording cut short by a restart starts again
    stream.renderer.sync()
    threading.Thread(target=atlas_warm, daemon=True).start()   # disc pictures ready before the TV asks


@app.on_event("shutdown")
def _stop_stream():
    stream.renderer.want = False
    stream.renderer.stop()


@app.get("/api/admin/source/test", dependencies=[Depends(admin)])
def test_source():
    return B().source().status()


@app.post("/api/admin/command", dependencies=[Depends(admin)])
def command(body: dict = Body(...)):
    B().command(body.get("cmd", ""))
    return {"ok": True}


@app.post("/api/admin/session", dependencies=[Depends(admin)])
def session_start(body: dict = Body(...)):
    return B().start_session(int(body.get("minutes", 60)))


@app.delete("/api/admin/session", dependencies=[Depends(admin)])
def session_stop():
    return B().stop_session()


@app.post("/api/admin/pair", dependencies=[Depends(admin)])
def pair_approve(body: dict = Body(...)):
    return B().pair_approve(str(body.get("code", "")).strip())


@app.delete("/api/admin/screens/{sid}", dependencies=[Depends(admin)])
def forget_screen(sid: str):
    if len(sid) < 8:
        raise HTTPException(400, "Bad id")
    B().forget_screen(sid)
    return {"ok": True}


# --- the TV ---
@app.post("/api/screen/pair")
def pair_start(body: dict = Body(default={})):
    return B().pair_start(str(body.get("name", "TV")))


@app.get("/api/screen/pair/{pid}")
def pair_check(pid: str):
    return B().pair_check(pid)


def _with_url(b, cur: dict | None, token: str) -> dict | None:
    if not cur:
        return None
    if cur["song"]["id"] == brain_mod.RADIO_ID:   # the brain passes the station on, a little late
        return {**cur, "url": f"/radio/stream?t={token}", "art": ""}
    url = b.source().stream_url(cur["song"]["id"])
    if url.startswith("/"):
        url += f"?t={token}"
    return {**cur, "url": url, "art": f"/api/art/{cur['song'].get('album_id') or cur['song']['id']}"}


@app.post("/api/screen/next")
def screen_next(token: str = Depends(screen)):
    b = B()
    return {"now": _with_url(b, b.next_song(screen=token[:8]), token), **b.volume_and_hours()}


@app.post("/api/screen/progress")
def screen_progress(body: dict = Body(...), token: str = Depends(screen)):
    d = body.get("diag")
    if isinstance(d, dict):   # how fast the TV draws: shown to the owner under TVs
        B().diag[token] = {k: d[k] for k in ("fps", "quality", "pick", "gpu", "size", "stream") if k in d and isinstance(d[k], (int, float, str))}
    return B().progress(str(body.get("id", "")), float(body.get("position", 0)), str(body.get("state", "play")))


@app.get("/api/screen/albums")
def screen_albums(token: str = Depends(screen)):
    return B().albums()


@app.post("/api/screen/flip")
def screen_flip(body: dict = Body(...), token: str = Depends(screen)):
    return B().flip(delta=1 if int(body.get("delta", 1)) >= 0 else -1)


@app.post("/api/screen/pick")
def screen_pick(body: dict = Body(...), token: str = Depends(screen)):
    """Someone picked a song with the TV remote: it goes to the front of the line."""
    b = B()
    r = b.request(_song(b, body), "tv-" + token[:8], admin=True)
    with b.lock:
        b.st["requests"].remove(r)
        b.st["requests"].insert(0, r)
        r["first"] = True  # stays first when the line is sorted by votes
        r["name"] = "the TV"
        b.save()
    if body.get("now"):
        b.command("skip")
    return r


@app.post("/api/screen/library")
def screen_library(body: dict = Body(...), token: str = Depends(screen)):
    """The TV's own music (device storage / USB stick), sent by the TV app."""
    src = B().source()
    if src.kind != "tv":
        return {"ignored": True}
    return src.save_library(list(body.get("songs") or []), token[:8])


@app.post("/api/screen/art/{album_id}")
async def screen_art(album_id: str, request: Request, token: str = Depends(screen)):
    src = B().source()
    if src.kind != "tv":
        return {"ignored": True}
    try:
        src.save_art(album_id, await request.body())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.get("/radio/stream")
def radio_stream(token: str = Depends(screen)):
    r = config.load()["radio"]
    url = r.get("station")
    if not url:
        raise HTTPException(404, "No radio station chosen")
    name = next((x.get("name", "") for x in r.get("stations", []) if x.get("url") == url), "")
    st = radio.tune(url, name)
    import time as _t
    for _ in range(100):   # wait for the first sound so the right kind of audio is announced
        if st.chunks or st.error:
            break
        _t.sleep(0.1)
    return StreamingResponse(st.stream(), media_type=st.content_type, headers={"Cache-Control": "no-store"})


@app.get("/media/{song_id}")
def media(song_id: str, request: Request, token: str = Depends(screen)):
    src = B().source()
    up = src.song_proxy(song_id) if hasattr(src, "song_proxy") else None
    if up:
        return _proxy(up, request.headers.get("range"))
    p = src.file(song_id) if hasattr(src, "file") else None
    if not p or not p.exists():
        raise HTTPException(404, "Not found")
    return FileResponse(p)


def _proxy(url: str, rng: str | None):
    """Pass a song on from a share/Drive/Kodi, keeping byte ranges so the TV can seek."""
    import urllib.request

    req = urllib.request.Request(url)
    if rng:
        req.add_header("Range", rng)
    try:
        r = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        raise HTTPException(e.code if e.code in (404, 416) else 502, "Can't read the song")
    except Exception:
        raise HTTPException(502, "Can't reach the music")
    headers = {k: r.headers[k] for k in ("Content-Length", "Content-Range", "Accept-Ranges", "Last-Modified") if r.headers.get(k)}
    headers.setdefault("Accept-Ranges", "bytes")

    def body():
        try:
            while chunk := r.read(256 * 1024):
                yield chunk
        finally:
            r.close()
    return StreamingResponse(body(), status_code=r.status, headers=headers,
                             media_type=r.headers.get("Content-Type") or "audio/mpeg")


@app.get("/api/admin/art/{album_id}", dependencies=[Depends(admin)])
def art_options(album_id: str):
    a = B().album(album_id)
    try:
        found = art_mod.find(a.get("artist", ""), a.get("title", ""))
    except Exception:
        found = []
    return {**art_mod.info(a["id"]), "candidates": found}


@app.post("/api/admin/art/{album_id}", dependencies=[Depends(admin)])
def art_pick(album_id: str, body: dict = Body(...)):
    a = B().album(album_id)
    try:
        art_mod.save_url(a["id"], str(body.get("url", "")))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return art_mod.info(a["id"])


@app.delete("/api/admin/art/{album_id}", dependencies=[Depends(admin)])
def art_use_local(album_id: str):
    a = B().album(album_id)
    art_mod.use_local(a["id"])
    return art_mod.info(a["id"])


# ---------- playlist editor (Jellyfin playlists) ----------
def _pl():
    from . import playlists as pl_mod
    return pl_mod, pl_mod.editor(B().source())


@app.get("/api/admin/playlists", dependencies=[Depends(admin)])
def pl_list():
    _, src = _pl()
    return {"playlists": src.playlists()}


@app.get("/api/admin/playlists/{pid}", dependencies=[Depends(admin)])
def pl_items(pid: str, loose: bool = False):
    m, src = _pl()
    items = src.playlist_items(pid)
    dup = {d["entry"] for d in m.duplicates(items, loose)}
    return {"items": [{**i, "dup": i["entry"] in dup} for i in items], "dups": len(dup), "backups": m.backups(pid)}


@app.post("/api/admin/playlists", dependencies=[Depends(admin)])
def pl_create(body: dict = Body(...)):
    _, src = _pl()
    name = str(body.get("name") or "").strip()[:100]
    if not name:
        raise BrainError("Give the playlist a name")
    return {"id": src.playlist_create(name, [str(i) for i in body.get("ids") or []])}


@app.post("/api/admin/playlists/{pid}/edit", dependencies=[Depends(admin)])
def pl_edit(pid: str, body: dict = Body(...)):
    """One change: rename, add songs, remove entries, move an entry, remove repeats, or put back a saved copy."""
    m, src = _pl()
    op, new, out = body.get("op"), pid, {}
    if op == "rename":
        src.playlist_rename(pid, str(body.get("name") or "").strip()[:100])
    elif op == "add":
        src.playlist_add(pid, [str(i) for i in body.get("ids") or []])
    elif op == "remove":
        new = m.remove(src, pid, [str(e) for e in body.get("entries") or []])
    elif op == "move":
        new = m.move(src, pid, str(body.get("entry")), int(body.get("index", 0)))
    elif op == "dedupe":
        out = m.remove_duplicates(src, pid, bool(body.get("loose")))
        new = out["id"]
    elif op == "restore":
        out["restored"], new = m.restore(src, pid, str(body.get("stamp") or ""))
    else:
        raise BrainError("Unknown change")
    B().playlist_changed(pid, new if new != pid else None)
    return {"ok": True, **out, "id": new}


@app.post("/api/admin/source/rescan", dependencies=[Depends(admin)])
def rescan_source():
    src = B().source()
    n = src.rescan() if hasattr(src, "rescan") else len(src.albums(refresh=True))
    return {"albums": n}


def main() -> None:
    import uvicorn

    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    uvicorn.run(app, host=os.environ.get("JUKEBOX_HOST", "0.0.0.0"), port=int(os.environ.get("JUKEBOX_PORT", "8097")))
