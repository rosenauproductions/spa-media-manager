"""Appointments from a calendar feed (the iCal / .ics link that Google Calendar, Square Appointments,
Acuity, Vagaro, MassageBook, Calendly and most booking apps offer). Shows who's next on the phone
(and, if wanted, on the TV) and can start the massage session timer when an appointment begins."""
from __future__ import annotations

import datetime as dt
import logging
import re
import threading
import time
import urllib.request
from zoneinfo import ZoneInfo

from . import config

log = logging.getLogger("spa.appointments")
CACHE = config.STATE_DIR / "appointments.json"
DEFAULTS = {
    "ics_url": "",
    "show": "full",          # full = the appointment's title as written; time = only the time
    "on_tv": False,          # "Next: 3:00 PM" in a corner of the TV in the hour before
    "auto_session": False,   # start the session timer (appointment length) when it begins
}
_lock = threading.Lock()


def settings() -> dict:
    return {**DEFAULTS, **(config.load_settings().get("appointments") or {})}


def save_settings(body: dict) -> dict:
    s = settings()
    if "ics_url" in body:
        url = str(body["ics_url"]).strip()
        if url.startswith("webcal://"):
            url = "https://" + url[len("webcal://"):]
        if url and not re.match(r"https?://", url):
            raise ValueError("Paste the calendar's iCal / .ics link (it starts with https://)")
        s["ics_url"] = url
    if "show" in body and body["show"] in ("full", "time"):
        s["show"] = body["show"]
    for k in ("on_tv", "auto_session"):
        if k in body:
            s[k] = bool(body[k])
    config.save_settings({"appointments": s})
    return s


# ---- reading the feed ----
def _unfold(text: str) -> list[str]:
    out: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        elif line:
            out.append(line)
    return out


def _when(prop: str, value: str, local: ZoneInfo | None) -> tuple[dt.datetime, bool]:
    """Returns (local naive datetime, all_day)."""
    params = dict(p.split("=", 1) for p in prop.split(";")[1:] if "=" in p)
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return dt.datetime.strptime(value[:8], "%Y%m%d"), True
    utc = value.endswith("Z")
    t = dt.datetime.strptime(value.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    if utc:
        t = t.replace(tzinfo=dt.timezone.utc)
    elif params.get("TZID"):
        try:
            t = t.replace(tzinfo=ZoneInfo(params["TZID"].strip('"')))
        except Exception:
            return t, False  # unknown zone name: take the time as written
    else:
        return t, False  # "floating" time: already local
    return t.astimezone(local).replace(tzinfo=None), False


def _text(v: str) -> str:
    return v.replace("\\n", " ").replace("\\N", " ").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\").strip()


def parse(ics: str, local: ZoneInfo | None = None) -> list[dict]:
    events, cur = [], None
    for line in _unfold(ics):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            if cur and "start" in cur and not cur.get("cancelled") and not cur.get("all_day"):
                cur.setdefault("end", cur["start"] + dt.timedelta(hours=1))
                events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            prop, value = line.split(":", 1)
            name = prop.split(";")[0].upper()
            try:
                if name == "DTSTART":
                    cur["start"], cur["all_day"] = _when(prop, value, local)
                elif name == "DTEND":
                    cur["end"], _ = _when(prop, value, local)
                elif name == "DURATION":
                    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?", value.strip())
                    if m and "start" in cur:
                        d, h, mi = (int(x or 0) for x in m.groups())
                        cur["end"] = cur["start"] + dt.timedelta(days=d, hours=h, minutes=mi)
                elif name == "SUMMARY":
                    cur["title"] = _text(value)
                elif name == "UID":
                    cur["uid"] = value.strip()
                elif name == "STATUS" and value.strip().upper() == "CANCELLED":
                    cur["cancelled"] = True
            except ValueError:
                continue
    events.sort(key=lambda e: e["start"])
    return events


def _store(events: list[dict], error: str = "") -> None:
    keep = (config.read_json(CACHE, {}) or {}).get("auto_started", [])
    config.write_json(CACHE, {"fetched": int(time.time()), "error": error, "auto_started": keep,
                              "events": [{"uid": e.get("uid") or e["start"].isoformat(), "title": e.get("title", ""),
                                          "start": e["start"].isoformat(), "end": e["end"].isoformat()} for e in events]})


def refresh() -> dict:
    url = settings()["ics_url"]
    if not url:
        config.write_json(CACHE, {"fetched": 0, "events": [], "error": ""})
        return public()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "SpaCast"})
        with urllib.request.urlopen(req, timeout=20) as r:
            text = r.read(5_000_000).decode("utf-8", "replace")
        if "BEGIN:VCALENDAR" not in text:
            raise ValueError("That link didn't return a calendar (.ics)")
        now = dt.datetime.now()
        events = [e for e in parse(text) if e["end"] > now - dt.timedelta(hours=1) and e["start"] < now + dt.timedelta(days=14)]
        with _lock:
            _store(events)
    except Exception as e:  # offline: keep the last list we had
        old = config.read_json(CACHE, {}) or {}
        old["error"] = str(e)[:200]
        config.write_json(CACHE, old)
        log.info("appointments: %s", e)
    return public()


def _events() -> list[dict]:
    out = []
    for e in (config.read_json(CACHE, {}) or {}).get("events", []):
        try:
            out.append({**e, "start": dt.datetime.fromisoformat(e["start"]), "end": dt.datetime.fromisoformat(e["end"])})
        except (KeyError, ValueError):
            continue
    return out


def _label(e: dict, s: dict) -> str:
    when = e["start"].strftime("%-I:%M %p")
    return when if s["show"] == "time" or not e.get("title") else f"{when} · {e['title']}"


def next_up(now: dt.datetime | None = None) -> dict | None:
    """The appointment happening now, or the next one today/tomorrow."""
    now = now or dt.datetime.now()
    s = settings()
    if not s["ics_url"]:
        return None
    for e in _events():
        if e["end"] <= now:
            continue
        mins = int((e["end"] - e["start"]).total_seconds() // 60)
        return {"label": _label(e, s), "start": e["start"].isoformat(timespec="minutes"),
                "minutes": mins, "in_progress": e["start"] <= now, "starts_in": int((e["start"] - now).total_seconds() // 60)}
    return None


def public() -> dict:
    c = config.read_json(CACHE, {}) or {}
    s = settings()
    now = dt.datetime.now()
    upcoming = [{"label": _label(e, s), "start": e["start"].isoformat(timespec="minutes"),
                 "minutes": int((e["end"] - e["start"]).total_seconds() // 60)}
                for e in _events() if e["end"] > now][:8]
    return {**s, "ics_set": bool(s["ics_url"]), "ics_url": s["ics_url"], "next": next_up(now), "upcoming": upcoming,
            "fetched": c.get("fetched", 0), "error": c.get("error", "")}


def tv_text(now: dt.datetime | None = None) -> str:
    """For the TV corner: only in the hour before an appointment, never during one."""
    s = settings()
    if not s["on_tv"]:
        return ""
    n = next_up(now)
    if not n or n["in_progress"] or n["starts_in"] > 60:
        return ""
    return "Next: " + n["label"]


def auto_session_tick(now: dt.datetime | None = None) -> str | None:
    """Start the session timer when an appointment begins (once per appointment)."""
    s = settings()
    if not s["auto_session"] or not s["ics_url"]:
        return None
    now = now or dt.datetime.now()
    from . import session

    for e in _events():
        if e["start"] <= now < e["start"] + dt.timedelta(minutes=3):
            st = config.read_json(CACHE, {}) or {}
            if e["uid"] in st.get("auto_started", []):
                return None
            if session.public().get("active"):
                return None
            st.setdefault("auto_started", []).append(e["uid"])
            st["auto_started"] = st["auto_started"][-50:]
            config.write_json(CACHE, st)
            minutes = max(5, int((e["end"] - now).total_seconds() // 60))
            session.start(minutes)
            log.info("appointments: started a %s min session for %s", minutes, e.get("title", ""))
            return e["uid"]
    return None


def _loop() -> None:
    last = 0.0
    while True:
        try:
            if time.time() - last > 600:
                last = time.time()
                refresh()
            auto_session_tick()
        except Exception as e:
            log.warning("appointments: %s", e)
        time.sleep(30)


def start_thread() -> None:
    threading.Thread(target=_loop, name="appointments", daemon=True).start()
