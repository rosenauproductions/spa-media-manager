"""The jukebox's brain: what plays next, who picked it, votes, skip votes, the session timer
and open hours. It plays no audio: the TV asks it for the next song and reports progress.

Vote rules match SpaCast (spa/votes.py): favorite → Favorites, less → skipped 2 of 3 times by
shuffle, never → never picked by shuffle. A song a person picks on purpose always plays.
"""
from __future__ import annotations

import datetime as dt
import random
import threading
import time
import uuid

from spa.session import DEFAULTS as SESSION_DEFAULTS, target_volume
from spa.sleep import DEFAULTS as HOURS_DEFAULTS, next_change, scheduled_awake

from . import config, sources

STATE = config.STATE_DIR / "brain.json"
RATINGS = ("favorite", "less", "never")
LESS_SKIP = 2 / 3
KEEP_HISTORY = 300
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
PER_PAGE = 10           # selection cards on one flip page (phone buttons 1-10)
RADIO_ID = "radio-live"
CATEGORY_CACHE = 600    # seconds


class BrainError(Exception):
    pass


# --- jukebox codes: album letters (A..Z, AA..) + song number, e.g. B7 ---
def album_code(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = LETTERS[r] + s
    return s


def album_index(code: str) -> int:
    n = 0
    for ch in code.upper():
        n = n * 26 + LETTERS.index(ch) + 1
    return n - 1


def parse_code(code: str) -> tuple[int, int]:
    code = (code or "").strip().upper().replace(" ", "").replace("-", "")
    letters = "".join(c for c in code if c.isalpha())
    digits = code[len(letters):]
    if not letters or not digits.isdigit() or not code.startswith(letters):
        raise BrainError("Codes look like B7: letters for the album, a number for the song")
    return album_index(letters), int(digits) - 1


def brief(song: dict) -> dict:
    return {k: song.get(k) for k in ("id", "title", "artist", "album", "album_id", "duration", "code")}


class Brain:
    def __init__(self):
        self.lock = threading.RLock()
        self.rand = random.random
        self.st = config.read_json(STATE, {})
        self._cat_cache: dict[str, tuple[float, list]] = {}
        self._cat_total: dict[str, tuple[float, int]] = {}
        self.diag: dict[str, dict] = {}   # TV token -> how fast it draws (memory only)
        for k, v in (("requests", []), ("history", []), ("votes", {}), ("guests", {}), ("picks", {}),
                     ("skip_votes", []), ("commands", []), ("screens", {}), ("pairing", {}),
                     ("session", {}), ("now", None), ("display", {"category": "all", "page": 0, "v": 0})):
            self.st.setdefault(k, v)

    # --- plumbing ---
    def save(self) -> None:
        config.write_json(STATE, self.st)

    def settings(self) -> dict:
        return config.load()

    def source(self):
        return sources.get(self.settings()["source"])

    # --- library with codes ---
    def albums(self) -> list[dict]:
        return [{**a, "code": album_code(i)} for i, a in enumerate(self.source().albums())]

    def album(self, album_id: str) -> dict:
        albums = self.albums()
        a = next((x for x in albums if x["id"] == album_id or x["code"] == album_id.upper()), None)
        if a is None:
            raise BrainError("No such album")
        songs = [{**s, "code": f"{a['code']}{n + 1}"} for n, s in enumerate(self.source().album_songs(a["id"]))]
        return {**a, "songs": songs}

    def by_code(self, code: str) -> dict:
        ai, si = parse_code(code)
        albums = self.source().albums()
        if not 0 <= ai < len(albums):
            raise BrainError(f"There's no album {code.rstrip('0123456789')}")
        songs = self.source().album_songs(albums[ai]["id"])
        if not 0 <= si < len(songs):
            raise BrainError(f"Album {album_code(ai)} has {len(songs)} songs")
        return {**songs[si], "code": f"{album_code(ai)}{si + 1}"}

    def code_of(self, song: dict) -> str | None:
        """B7 for a song, when its album is in the list (search results come without codes)."""
        if song.get("code"):
            return song["code"]
        albums = self.source().albums()
        ai = next((i for i, a in enumerate(albums) if a["id"] == song.get("album_id")), None)
        if ai is None:
            return None
        ids = [s["id"] for s in self.source().album_songs(albums[ai]["id"])]
        return f"{album_code(ai)}{ids.index(song['id']) + 1}" if song["id"] in ids else None

    # --- selection cards: the category shown on the TV, in flip pages of 10 ---
    def categories(self) -> list[dict]:
        base = [{"id": "all", "name": "All songs", "kind": "all"}, {"id": "favorites", "name": "Favorites", "kind": "favorites"}]
        try:
            return base + self.source().categories()
        except sources.SourceError:
            return base

    def category_songs(self, cid: str, now: float | None = None) -> list[dict]:
        now = now or time.time()
        if cid == "favorites":
            return sorted(self.favorites(), key=lambda f: (f.get("artist") or "", f.get("album") or "", f.get("title") or ""))
        hit = self._cat_cache.get(cid)
        if hit and now - hit[0] < CATEGORY_CACHE:
            return hit[1]
        songs = [brief(s) for s in self.source().category_songs(cid)]
        self._cat_cache[cid] = (now, songs)
        return songs

    def _paged(self, cid: str, want: int, now: float) -> tuple[list[dict], int, int] | None:
        """One page of a big category straight from the source (Jellyfin with thousands of songs)."""
        if cid == "favorites" or cid in self._cat_cache:
            return None
        get = getattr(self.source(), "category_page", None)
        if get is None:
            return None
        known = self._cat_total.get(cid)
        p = want % max(1, -(-known[1] // PER_PAGE)) if known and now - known[0] < CATEGORY_CACHE else want
        got = get(cid, p * PER_PAGE, PER_PAGE)
        if got is None:
            return None
        songs, total = got
        self._cat_total[cid] = (now, total)
        pages = max(1, -(-total // PER_PAGE))
        if p >= pages:
            p = want % pages
            songs, total = get(cid, p * PER_PAGE, PER_PAGE)
        return [brief(x) for x in songs], total, p

    def selection(self, page: int | None = None) -> dict:
        d = self.st["display"]
        cid = d.get("category", "all")
        want = d.get("page", 0) if page is None else page
        paged = self._paged(cid, want, time.time())
        if paged:
            songs_page, total, p = paged
            pages = max(1, -(-total // PER_PAGE))
            name = next((c["name"] for c in self.categories() if c["id"] == cid), cid) if cid not in ("all", "favorites") \
                else {"all": "All songs", "favorites": "Favorites"}[cid]
            cards = [{"n": i + 1, "song": s} for i, s in enumerate(songs_page)]
            return {"category": cid, "name": name, "page": p, "pages": pages, "songs": total, "cards": cards,
                    "v": d.get("v", 0)}
        songs = self.category_songs(cid)
        pages = max(1, -(-len(songs) // PER_PAGE))
        p = want % pages
        name = next((c["name"] for c in self.categories() if c["id"] == cid), cid) if cid not in ("all", "favorites") \
            else {"all": "All songs", "favorites": "Favorites"}[cid]
        cards = [{"n": i + 1, "song": s} for i, s in enumerate(songs[p * PER_PAGE:(p + 1) * PER_PAGE])]
        return {"category": cid, "name": name, "page": p, "pages": pages, "songs": len(songs), "cards": cards,
                "v": d.get("v", 0)}

    def flip(self, delta: int = 0, page: int | None = None) -> dict:
        with self.lock:
            d = self.st["display"]
            sel = self.selection()
            d["page"] = ((sel["page"] + delta) if page is None else page) % sel["pages"]
            d["v"] = d.get("v", 0) + 1
            d["dir"] = 1 if (delta or 0) >= 0 else -1
            self.save()
        return self.selection()

    def set_category(self, cid: str) -> dict:
        if cid not in {c["id"] for c in self.categories()}:
            raise BrainError("Unknown category")
        with self.lock:
            self._cat_cache.pop(cid, None)
            self._cat_total.pop(cid, None)
            self.st["display"] = {"category": cid, "page": 0, "v": self.st["display"].get("v", 0) + 1, "dir": 1}
            self.save()
        return self.selection()

    def playlist_changed(self, old: str, new: str | None = None) -> None:
        """The owner edited a playlist: forget its songs; if it was rebuilt under a new id, follow it."""
        with self.lock:
            for k in ("playlist:" + old, "playlist:" + (new or old)):
                self._cat_cache.pop(k, None)
                self._cat_total.pop(k, None)
            d = self.st["display"]
            if new and d.get("category") == "playlist:" + old:
                d["category"] = "playlist:" + new
            d["v"] = d.get("v", 0) + 1
            self.save()

    def card(self, page: int, n: int) -> dict:
        sel = self.selection(page)
        c = next((c for c in sel["cards"] if c["n"] == n), None)
        if c is None:
            raise BrainError(f"Page {sel['page'] + 1} has no card {n}")
        return c["song"]

    # --- guests ---
    def guest(self, gid: str, name: str | None = None) -> dict:
        with self.lock:
            g = self.st["guests"].setdefault(gid, {"name": "", "since": int(time.time())})
            if name is not None:
                g["name"] = name.strip()[:24]
                self.save()
            return g

    def picks_left(self, gid: str, now: float | None = None) -> int | None:
        limit = self.settings()["guests"]["picks_per_hour"]
        if not limit:
            return None
        now = now or time.time()
        recent = [t for t in self.st["picks"].get(gid, []) if now - t < 3600]
        return max(0, limit - len(recent))

    # --- requests (the line) ---
    def request(self, song: dict, gid: str, admin: bool = False, now: float | None = None) -> dict:
        now = now or time.time()
        g = self.settings()["guests"]
        with self.lock:
            if not admin and not g["enabled"]:
                raise BrainError("Song picks are turned off right now")
            if any(r["song"]["id"] == song["id"] for r in self.st["requests"]):
                raise BrainError("That song is already in the line")
            if self.st["now"] and self.st["now"]["song"]["id"] == song["id"]:
                raise BrainError("That song is playing now")
            left = None if admin else self.picks_left(gid, now)
            if left == 0:
                raise BrainError("You've used your picks for this hour")
            r = {"rid": uuid.uuid4().hex[:10], "song": brief(song), "by": gid,
                 "name": "" if admin else self.guest(gid).get("name", ""), "at": now, "votes": [gid]}
            if not r["song"].get("code"):
                r["song"]["code"] = self.code_of(song)
            self.st["requests"].append(r)
            if not admin:
                self.st["picks"].setdefault(gid, []).append(now)
                self.st["picks"][gid] = [t for t in self.st["picks"][gid] if now - t < 3600]
            self.save()
            return r

    def upvote(self, rid: str, gid: str) -> dict:
        with self.lock:
            r = next((x for x in self.st["requests"] if x["rid"] == rid), None)
            if r is None:
                raise BrainError("That song already played or was removed")
            if gid in r["votes"]:
                r["votes"].remove(gid)
            else:
                r["votes"].append(gid)
            self.save()
            return r

    def remove_request(self, rid: str, gid: str | None = None) -> None:
        """Admins remove anything; a guest can take back their own pick."""
        with self.lock:
            r = next((x for x in self.st["requests"] if x["rid"] == rid), None)
            if r is None:
                return
            if gid is not None and r["by"] != gid:
                raise BrainError("You can only remove your own picks")
            self.st["requests"].remove(r)
            self.save()

    def line(self) -> list[dict]:
        reqs = list(self.st["requests"])
        if self.settings()["guests"]["order"] == "votes":
            reqs.sort(key=lambda r: (-len(r["votes"]), r["at"]))
        # picked with the TV remote: plays next, whatever the votes
        return [r for r in reqs if r.get("first")] + [r for r in reqs if not r.get("first")]

    # --- song votes (same as SpaCast) ---
    def rating(self, song_id: str) -> str | None:
        return (self.st["votes"].get(song_id) or {}).get("rating")

    def vote(self, song: dict, value: str | None, gid: str = "") -> dict:
        if value is not None and value not in RATINGS:
            raise BrainError("Unknown vote")
        with self.lock:
            if value is None:
                self.st["votes"].pop(song["id"], None)
            else:
                self.st["votes"][song["id"]] = {**brief(song), "rating": value, "by": gid, "at": int(time.time())}
            now = self.st["now"]
            if value == "never" and now and now["song"]["id"] == song["id"]:
                self.command("skip")
            self.save()
        return {"id": song["id"], "rating": value}

    def favorites(self) -> list[dict]:
        return [v for v in self.st["votes"].values() if v.get("rating") == "favorite"]

    def vote_skip(self, gid: str) -> dict:
        need = self.settings()["guests"]["skip_votes"]
        with self.lock:
            if not need:
                raise BrainError("Skip votes are turned off")
            if not self.st["now"]:
                raise BrainError("Nothing is playing")
            if gid not in self.st["skip_votes"]:
                self.st["skip_votes"].append(gid)
            n = len(self.st["skip_votes"])
            if n >= need:
                self.command("skip")
            self.save()
            return {"votes": n, "needed": need, "skipping": n >= need}

    # --- choosing the next song ---
    def _recent_ids(self, now: float) -> set:
        mins = self.settings()["no_repeat_minutes"]
        return {h["id"] for h in self.st["history"] if now - h.get("at", 0) < mins * 60}

    def _filler(self, now: float) -> tuple[dict | None, str]:
        s = self.settings()
        recent = self._recent_ids(now)
        if s["filler"] == "favorites" and self.favorites():
            pool = [f for f in self.favorites() if f["id"] not in recent] or self.favorites()
            return random.choice(pool), "favorites"
        if s["filler"] == "radio" and s["radio"].get("station"):
            st = next((x for x in s["radio"]["stations"] if x.get("url") == s["radio"]["station"]), {})
            return {"id": RADIO_ID, "title": st.get("name") or "Radio", "artist": "Internet radio", "album": st.get("name") or "Radio",
                    "album_id": RADIO_ID, "duration": 0, "radio": True}, "radio"
        if s["filler"] == "cards":   # a random song from the cards on show (the chosen playlist or genre)
            got = self._from_cards(recent)
            if got:
                return got, "cards"
        try:
            cands = self.source().random_songs(40)
        except sources.SourceError:
            cands = []
        backup = None
        for c in cands:
            r = self.rating(c["id"])
            if r == "never" or c["id"] in recent:
                continue
            if r == "less" and self.rand() < LESS_SKIP:
                backup = backup or c
                continue
            return c, "shuffle"
        if backup:
            return backup, "shuffle"
        pool = [c for c in cands if self.rating(c["id"]) != "never"]
        return (pool[0], "shuffle") if pool else (None, "")

    def _cards_due(self, now: float) -> bool:
        every = self.settings().get("cards_every") or 0
        return every > 0 and now - self.st.get("cards_auto_at", 0) >= every * 60

    def _from_cards(self, recent: set) -> dict | None:
        cid = self.st["display"].get("category", "all")
        if cid == "all":
            return None   # every song: the normal shuffle does that
        ok = lambda c: c and self.rating(c["id"]) != "never" and c["id"] not in recent
        try:
            get = getattr(self.source(), "category_page", None)
            if get is not None and cid != "favorites" and cid not in self._cat_cache:
                first = get(cid, 0, 1)
                total = first[1] if first else 0
                for _ in range(6):   # a few random positions in a big genre or playlist
                    if not total:
                        break
                    page = get(cid, random.randrange(total), 1)
                    if page and page[0] and ok(brief(page[0][0])):
                        return brief(page[0][0])
                if first is not None:
                    return None
            songs = self.category_songs(cid)
        except sources.SourceError:
            return None
        pool = [c for c in songs if ok(c)] or [c for c in songs if self.rating(c["id"]) != "never"]
        return random.choice(pool) if pool else None

    def next_song(self, screen: str = "", now: float | None = None) -> dict | None:
        """Called by the TV when it needs something to play."""
        now = now or time.time()
        with self.lock:
            self._finish_current(now)
            line = self.line()
            if line:
                r = line[0]
                self.st["requests"] = [x for x in self.st["requests"] if x["rid"] != r["rid"]]
                song, why, who = r["song"], "picked", r.get("name") or ""
            elif self._cards_due(now) and (got := self._from_cards(self._recent_ids(now))):
                song, why, who = got, "cards", ""   # every few minutes: a song from the cards on show
                self.st["cards_auto_at"] = now
            else:
                song, why = self._filler(now)
                who = ""
                if song is None:
                    self.st["now"] = None
                    self.save()
                    return None
                song = brief(song)
            self.st["now"] = {"song": song, "why": why, "by": who, "screen": screen, "started": now,
                              "position": 0, "state": "loading", "updated": now}
            self.st["skip_votes"] = []
            self.st["commands"] = [c for c in self.st["commands"] if c["cmd"] not in ("skip",)]
            self.save()
            return self.st["now"]

    def _finish_current(self, now: float) -> None:
        cur = self.st["now"]
        if not cur:
            return
        played = now - cur.get("started", now)
        if played > 20 or cur.get("position", 0) > 20:
            h = self.st["history"]
            h.insert(0, {**cur["song"], "at": int(now), "by": cur.get("by", ""), "why": cur.get("why")})
            del h[KEEP_HISTORY:]
        self.st["now"] = None

    def progress(self, song_id: str, position: float, state: str, now: float | None = None) -> dict:
        """The TV reports where it is (about once a second) and gets back any command and the volume."""
        now = now or time.time()
        with self.lock:
            cur = self.st["now"]
            if cur and cur["song"]["id"] == song_id:
                cur.update(position=round(position, 1), state=state, updated=now)
            cmds = self.st["commands"]
            self.st["commands"] = []
            # the radio has no end: leave it when someone picks a song, or a card song is due
            if cur and cur["song"]["id"] == RADIO_ID and (self.line() or self._cards_due(now)) \
                    and not any(c["cmd"] == "skip" for c in cmds):
                cmds = cmds + [{"cmd": "skip"}]
            self.save()
        out = {"commands": [c["cmd"] for c in cmds], **self.volume_and_hours(now)}
        return out

    def command(self, cmd: str) -> None:
        """skip / pause / play: delivered to the TV on its next report."""
        if cmd not in ("skip", "pause", "play"):
            raise BrainError("Unknown command")
        with self.lock:
            self.st["commands"].append({"cmd": cmd, "at": time.time()})
            self.save()

    # --- session timer (SpaCast's fade curve) and open hours ---
    def session_settings(self) -> dict:
        return {**SESSION_DEFAULTS, **(self.settings().get("session") or {})}

    def hours_settings(self) -> dict:
        return {**HOURS_DEFAULTS, **(self.settings().get("hours") or {})}

    def start_session(self, minutes: int, now: float | None = None) -> dict:
        minutes = int(minutes)
        if not 1 <= minutes <= 480:
            raise BrainError("Pick 1 to 480 minutes")
        now = now or time.time()
        with self.lock:
            self.st["session"] = {"active": True, "started": now, "ends": now + minutes * 60, "minutes": minutes,
                                  "volume": 100, "phase": "fade_in"}
            self.save()
        self.command("play")
        return self.session_public(now)

    def stop_session(self) -> dict:
        with self.lock:
            self.st["session"] = {"active": False}
            self.save()
        return self.session_public()

    def session_public(self, now: float | None = None) -> dict:
        now = now or time.time()
        s = self.st["session"]
        if not s.get("active"):
            return {"active": False}
        return {"active": True, "minutes": s["minutes"], "left": max(0, int(s["ends"] - now)),
                "phase": s.get("phase", "playing")}

    def volume_and_hours(self, now: float | None = None) -> dict:
        """The TV's volume as % of its own setting, and whether we're open."""
        now = now or time.time()
        vol, phase = 100, None
        with self.lock:
            s = self.st["session"]
            if s.get("active"):
                if now >= s["ends"]:
                    self.st["session"] = {"active": False, "last": {"minutes": s["minutes"], "ended": int(now)}}
                    self.st["commands"].append({"cmd": "pause", "at": now})
                    self.save()
                    vol, phase = 100, "ended"
                else:
                    v, phase = target_volume(s, self.session_settings(), now)
                    if phase != s.get("phase"):
                        s["phase"] = phase
                        if phase == "fade_out":
                            s.setdefault("fade_from", now)
                        self.save()
                    vol = 100 if v is None else max(0, min(100, v))
        h = self.hours_settings()
        awake = scheduled_awake(h, dt.datetime.fromtimestamp(now))
        return {"volume": vol, "session_phase": phase, "open": awake}

    def hours_public(self, now: float | None = None) -> dict:
        h = self.hours_settings()
        n = dt.datetime.fromtimestamp(now or time.time())
        nc = next_change(h, n)
        return {**h, "open": scheduled_awake(h, n), "next_change": nc.isoformat(timespec="minutes") if nc else None}

    # --- TV pairing ---
    def pair_start(self, name: str, now: float | None = None) -> dict:
        now = now or time.time()
        with self.lock:
            self.st["pairing"] = {k: v for k, v in self.st["pairing"].items() if now - v["at"] < 900}
            code = f"{random.randint(0, 9999):04d}"
            pid = uuid.uuid4().hex
            p = {"code": code, "name": (name or "TV")[:40], "at": now, "token": None}
            if not self.st["screens"]:  # the first TV is trusted without asking
                p["token"] = self._add_screen(p["name"], now)
            self.st["pairing"][pid] = p
            self.save()
            return {"pair_id": pid, "code": code, "approved": bool(p["token"])}

    def _add_screen(self, name: str, now: float) -> str:
        token = uuid.uuid4().hex + uuid.uuid4().hex
        self.st["screens"][token] = {"name": name, "since": int(now), "seen": int(now)}
        return token

    def pair_approve(self, code: str, now: float | None = None) -> dict:
        now = now or time.time()
        with self.lock:
            p = next((p for p in self.st["pairing"].values() if p["code"] == code and not p["token"]
                      and now - p["at"] < 900), None)
            if p is None:
                raise BrainError("No TV is showing that code")
            p["token"] = self._add_screen(p["name"], now)
            self.save()
            return {"name": p["name"]}

    def pair_check(self, pid: str) -> dict:
        p = self.st["pairing"].get(pid)
        if not p:
            raise BrainError("Pairing expired, start again")
        return {"approved": bool(p["token"]), "token": p["token"]}

    def screen_ok(self, token: str | None) -> bool:
        if token and token in self.st["screens"]:
            self.st["screens"][token]["seen"] = int(time.time())
            return True
        return False

    def forget_screen(self, token_prefix: str) -> None:
        with self.lock:
            for t in [t for t in self.st["screens"] if t.startswith(token_prefix)]:
                del self.st["screens"][t]
            self.save()

    # --- one picture of everything, for the TV and the phones ---
    def public(self, gid: str | None = None) -> dict:
        s = self.settings()
        cur = self.st["now"]
        out = {
            "name": s["name"],
            "source": s["source"]["kind"],
            "now": cur and {**cur, "rating": self.rating(cur["song"]["id"]), "skip_votes": len(self.st["skip_votes"])},
            "line": [{"rid": r["rid"], "song": r["song"], "name": r.get("name", ""), "votes": len(r["votes"]),
                      "mine": r["by"] == gid, "voted": gid in r["votes"]} for r in self.line()],
            "history": self.st["history"][:5],
            "display": {**{k: self.st["display"].get(k) for k in ("category", "page", "v", "dir")}, "cards": s["cards"]},
            "look": s["look"],
            "guests": {k: s["guests"][k] for k in ("enabled", "picks_per_hour", "skip_votes", "order")}
            | {"join_code_needed": bool(s["guests"]["join_code"])},
            "session": self.session_public(),
            "open": self.volume_and_hours()["open"],
        }
        if cur and cur["song"]["id"] == RADIO_ID:
            from . import radio
            st = radio.current()
            out["radio"] = st.playing() if st else None
            out["time"] = time.time()
        if gid:
            out["me"] = {"name": self.guest(gid).get("name", ""), "picks_left": self.picks_left(gid),
                         "skip_voted": gid in self.st["skip_votes"]}
        return out


brain: Brain | None = None


def get() -> Brain:
    global brain
    if brain is None:
        brain = Brain()
    return brain


def reset_for_tests() -> Brain:
    global brain
    brain = Brain()
    return brain
