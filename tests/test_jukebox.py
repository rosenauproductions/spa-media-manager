import os
import tempfile

os.environ.setdefault("JUKEBOX_DATA", tempfile.mkdtemp(prefix="jukebox-test-"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from jukebox import brain as brain_mod, config, sources  # noqa: E402
from jukebox.sources.base import Source  # noqa: E402
from jukebox.sources.jellyfin import Jellyfin, album_from, song_from  # noqa: E402


class Fake(Source):
    kind = "fake"

    def __init__(self):
        super().__init__()
        self.data = {f"al{a}": [{"id": f"s{a}{n}", "title": f"Song {a}{n}", "artist": "X", "album": f"Album {a}",
                                 "album_id": f"al{a}", "duration": 200, "track": n + 1} for n in range(5)]
                     for a in range(3)}

    def _load_albums(self):
        return [{"id": k, "title": k, "artist": "X", "year": None, "songs": 5} for k in self.data]

    def album_songs(self, album_id):
        return self.data.get(album_id, [])

    def song(self, song_id):
        return next((s for v in self.data.values() for s in v if s["id"] == song_id), None)

    def search(self, q, limit=30):
        return {"songs": [s for v in self.data.values() for s in v if q in s["title"]], "albums": []}

    def stream_url(self, song_id):
        return f"http://jf/Audio/{song_id}"


@pytest.fixture
def b(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(config, "ART_CACHE", tmp_path / "art")
    monkeypatch.setattr(brain_mod, "STATE", tmp_path / "state" / "brain.json")
    sources.set_for_tests(Fake())
    yield brain_mod.reset_for_tests()
    sources.set_for_tests(None)


def test_codes():
    assert [brain_mod.album_code(i) for i in (0, 1, 25, 26, 27)] == ["A", "B", "Z", "AA", "AB"]
    assert brain_mod.album_index("AB") == 27
    assert brain_mod.parse_code("b7") == (1, 6)
    with pytest.raises(brain_mod.BrainError):
        brain_mod.parse_code("7B")


def test_by_code_and_album(b):
    assert b.by_code("B3")["id"] == "s12"
    assert b.album("C")["songs"][0]["code"] == "C1"
    with pytest.raises(brain_mod.BrainError):
        b.by_code("B9")


def test_line_order_votes_and_limits(b):
    config.save({"guests": {"picks_per_hour": 2}})
    r1 = b.request(b.by_code("A1"), "g1", now=1000)
    r2 = b.request(b.by_code("A2"), "g2", now=1001)
    b.upvote(r2["rid"], "g3")
    assert [r["rid"] for r in b.line()] == [r2["rid"], r1["rid"]]
    b.request(b.by_code("A3"), "g1", now=1002)
    with pytest.raises(brain_mod.BrainError, match="picks"):
        b.request(b.by_code("A4"), "g1", now=1003)
    assert b.picks_left("g1", now=1003 + 3600) == 2
    with pytest.raises(brain_mod.BrainError, match="already"):
        b.request(b.by_code("A1"), "g9")
    n = b.next_song()
    assert n["song"]["id"] == "s01" and n["why"] == "picked"


def test_filler_skips_never_and_recent(b):
    for a in b.source().data.values():
        for s in a:
            if s["id"] != "s24":
                b.vote(s, "never")
    assert b.next_song()["song"]["id"] == "s24"


def test_progress_commands_and_skip_votes(b):
    config.save({"guests": {"skip_votes": 2}})
    cur = b.next_song()
    assert b.vote_skip("g1")["skipping"] is False
    assert b.vote_skip("g2")["skipping"] is True
    out = b.progress(cur["song"]["id"], 30, "play")
    assert out["commands"] == ["skip"] and out["volume"] == 100
    assert b.progress(cur["song"]["id"], 31, "play")["commands"] == []


def test_history_records_played_songs(b):
    cur = b.next_song(now=100)
    b.progress(cur["song"]["id"], 50, "play", now=150)
    b.next_song(now=151)
    assert b.st["history"][0]["id"] == cur["song"]["id"]


def test_session_uses_spacast_fade(b):
    b.start_session(30, now=1000)
    assert b.volume_and_hours(now=1000)["volume"] == 0          # eases in from silence
    assert b.volume_and_hours(now=1000 + 600)["volume"] == 100
    late = b.volume_and_hours(now=1000 + 30 * 60 - 10)
    assert late["volume"] < 60 and late["session_phase"] == "fade_out"
    b.volume_and_hours(now=1000 + 30 * 60 + 1)
    assert not b.session_public()["active"]
    assert any(c["cmd"] == "pause" for c in b.st["commands"])


def test_pairing(b):
    first = b.pair_start("Living room")
    assert first["approved"]
    second = b.pair_start("Bedroom")
    assert not second["approved"]
    b.pair_approve(second["code"])
    tok = b.pair_check(second["pair_id"])["token"]
    assert b.screen_ok(tok) and not b.screen_ok("nope")


def test_api_flow(b):
    c = TestClient(__import__("jukebox.server", fromlist=["app"]).app)
    assert c.get("/api/state").json()["now"] is None
    pid = c.post("/api/screen/pair", json={"name": "Fire TV"}).json()["pair_id"]
    tok = c.get(f"/api/screen/pair/{pid}").json()["token"]
    h = {"X-Screen-Token": tok}
    assert c.post("/api/screen/next").status_code == 401
    assert c.post("/api/pick", json={"code": "B2"}).status_code == 200
    nxt = c.post("/api/screen/next", headers=h).json()
    assert nxt["now"]["song"]["id"] == "s11" and nxt["now"]["url"] == "http://jf/Audio/s11"
    assert c.post("/api/screen/progress", headers=h, json={"id": "s11", "position": 3}).json()["open"] is True
    # owner PIN: first login sets it, settings need it
    assert c.get("/api/admin/settings").status_code == 401
    assert c.post("/api/admin/login", json={"pin": "12"}).status_code == 400
    assert c.post("/api/admin/login", json={"pin": "4321"}).status_code == 200
    s = c.post("/api/admin/settings", json={"guests": {"join_code": "77"}, "source": {"jellyfin_api_key": "abcdef123"}})
    assert s.json()["source"]["jellyfin_api_key"] == "••••f123"
    other = TestClient(c.app)
    assert other.post("/api/pick", json={"code": "A1"}).status_code == 403
    assert other.post("/api/me", json={"join_code": "77", "name": "Sam"}).json()["joined"]
    assert other.post("/api/pick", json={"code": "A1"}).json()["name"] == "Sam"


def test_jellyfin_mapping_and_url():
    s = song_from({"Id": "1", "Name": "T", "Artists": ["A", "B"], "Album": "Al", "AlbumId": "9",
                   "RunTimeTicks": 2_000_000_000, "IndexNumber": 3})
    assert s["artist"] == "A, B" and s["duration"] == 200 and s["track"] == 3
    a = album_from({"Id": "9", "Name": "Al", "AlbumArtist": "A", "ImageTags": {"Primary": "x"}})
    assert a["has_art"]
    j = Jellyfin("http://jf:8096/", "KEY")
    j._uid = "U"
    url = j.stream_url("abc")
    assert url.startswith("http://jf:8096/Audio/abc/universal?") and "api_key=KEY" in url and "UserId=U" in url
    with pytest.raises(sources.SourceError):
        Jellyfin("", "")._get("/Users")


def test_selection_pages_and_cards(b):
    sel = b.selection()
    assert sel["songs"] == 15 and sel["pages"] == 2 and len(sel["cards"]) == 10 and sel["cards"][0]["n"] == 1
    assert b.flip(1)["page"] == 1 and len(b.selection()["cards"]) == 5
    assert b.flip(1)["page"] == 0          # wraps around
    assert b.flip(-1)["page"] == 1
    assert b.card(1, 2)["id"] == "s21"     # page 2, card 2 = 12th song
    with pytest.raises(brain_mod.BrainError):
        b.card(1, 7)
    b.vote(b.by_code("C5"), "favorite")
    fav = b.set_category("favorites")
    assert fav["songs"] == 1 and fav["page"] == 0 and fav["cards"][0]["song"]["id"] == "s24"
    with pytest.raises(brain_mod.BrainError):
        b.set_category("genre:Nope")


def test_pick_by_page_and_number_api(b):
    c = TestClient(__import__("jukebox.server", fromlist=["app"]).app)
    assert c.post("/api/selection/flip", json={"delta": 1}).json()["page"] == 1
    r = c.post("/api/pick", json={"page": 1, "n": 3}).json()
    assert r["song"]["id"] == "s22"


def test_demo_library_has_labels_and_tunes(tmp_path, monkeypatch):
    from jukebox import config as jcfg
    from jukebox.sources.demo import Demo

    monkeypatch.setattr(jcfg, "DATA_DIR", tmp_path)
    d = Demo()
    albums = d.albums()
    assert len(albums) == 320
    art, kind = d.art(albums[0]["id"], 128)
    assert kind == "image/png" and art[:4] == b"\x89PNG"
    song = d.album_songs(albums[0]["id"])[0]
    assert d.file(song["id"]).read_bytes()[:4] == b"RIFF"
    assert d.category_songs("genre:Christmas")


def test_share_names_from_folders():
    from jukebox.sources.remote import parse_name

    n = parse_name("Elvis Presley/Elvis Is Back!/03 - Fever.mp3")
    assert (n["artist"], n["album"], n["track"], n["title"]) == ("Elvis Presley", "Elvis Is Back!", 3, "Fever")
    n = parse_name("Compilations/Christmas Hits/07 Bing Crosby - White Christmas.flac")
    assert n["artist"] == "Bing Crosby" and n["title"] == "White Christmas"
    n = parse_name("Ray Charles - Genius/01 What'd I Say.m4a")
    assert n["album_artist"] == "Ray Charles" and n["album"] == "Genius"


def test_remote_source_lists_and_streams(tmp_path, monkeypatch):
    import shutil
    import urllib.request

    import pytest

    if not shutil.which("rclone"):
        pytest.skip("rclone not installed")
    from jukebox import config as jcfg
    from jukebox.sources.remote import Remote

    monkeypatch.setattr(jcfg, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(jcfg, "STATE_DIR", tmp_path / "data" / "state")
    lib = tmp_path / "share" / "Music" / "Etta James" / "At Last!"
    lib.mkdir(parents=True)
    (lib / "01 - At Last.mp3").write_bytes(b"ID3" + bytes(range(256)) * 40)
    (lib / "02 - Trust In Me.mp3").write_bytes(b"ID3" + b"x" * 500)
    (lib / "folder.jpg").write_bytes(b"\xff\xd8 cover")
    r = Remote("test share", {"type": "local"}, str(tmp_path / "share" / "Music"))
    try:
        albums = r.albums()
        assert [(a["artist"], a["title"], a["songs"], a["has_art"]) for a in albums] == [("Etta James", "At Last!", 2, True)]
        songs = r.album_songs(albums[0]["id"])
        assert [s["title"] for s in songs] == ["At Last", "Trust In Me"]
        assert r.art(albums[0]["id"])[0] == b"\xff\xd8 cover"
        req = urllib.request.Request(r.song_proxy(songs[0]["id"]), headers={"Range": "bytes=3-6"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.status == 206 and resp.read() == bytes([0, 1, 2, 3])
    finally:
        r.close()


def test_local_art_first_then_found_cover(tmp_path, monkeypatch):
    from jukebox import art, config as jcfg
    from jukebox.sources.folder import Folder

    monkeypatch.setattr(jcfg, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(jcfg, "ART_CACHE", tmp_path / "art")
    monkeypatch.setattr(art, "COVERS", tmp_path / "covers")
    monkeypatch.setattr(art, "STATE", tmp_path / "state" / "covers.json")
    monkeypatch.setattr(jcfg, "load", lambda: {"art_online": False})
    a1 = tmp_path / "music" / "Artist" / "With Art"
    a2 = tmp_path / "music" / "Artist" / "No Art"
    a1.mkdir(parents=True), a2.mkdir(parents=True)
    (a1 / "01 One.mp3").write_bytes(b"x")
    (a1 / "scan.jpg").write_bytes(b"own picture")
    (a2 / "01 Two.mp3").write_bytes(b"x")
    src = Folder(str(tmp_path / "music"))
    by = {a["title"]: a for a in src.albums()}
    assert art.get(src, by["With Art"], by["With Art"]["id"], 200)[0] == b"own picture"
    assert art.get(src, by["No Art"], by["No Art"]["id"], 200) is None
    art.COVERS.mkdir()
    art.ours(by["No Art"]["id"]).write_bytes(b"found")
    assert art.get(src, by["No Art"], by["No Art"]["id"], 200)[0] == b"found"
    art.use_local(by["No Art"]["id"])
    assert art.get(src, by["No Art"], by["No Art"]["id"], 200) is None


def test_tv_own_music(b, monkeypatch):
    from jukebox.sources.tvlocal import TVLocal

    sources.set_for_tests(TVLocal())
    c = TestClient(__import__("jukebox.server", fromlist=["app"]).app)
    pid = c.post("/api/screen/pair", json={"name": "Fire TV"}).json()["pair_id"]
    h = {"X-Screen-Token": c.get(f"/api/screen/pair/{pid}").json()["token"]}
    songs = [{"id": f"tv{n}", "title": f"Song {n}", "artist": "Ray", "album": "Genius", "album_id": "tva5",
              "duration": 180, "track": n} for n in (2, 1)] + [{"id": "x1", "album_id": "nope"}]
    r = c.post("/api/screen/library", headers=h, json={"songs": songs}).json()
    assert r == {"songs": 2, "albums": 1, "need_art": ["tva5"]}
    assert c.post("/api/screen/art/tva5", headers=h, content=b"\xff\xd8jpeg").json()["ok"]
    assert c.get("/api/art/tva5").content == b"\xff\xd8jpeg"
    assert [s["id"] for s in c.get("/api/albums/A").json()["songs"]] == ["tv1", "tv2"]
    c.post("/api/pick", json={"code": "A2"})
    assert c.post("/api/screen/next", headers=h).json()["now"]["url"] == "local:tv2"


def test_big_library_cards_come_one_page_at_a_time(b):
    """Jellyfin with thousands of songs: the TV's cards ask for one page, never the whole library."""
    asked = []

    class Big(Fake):
        def category_page(self, cid, start, n):
            asked.append((cid, start, n))
            return [{"id": f"x{i}", "title": f"T{i}", "artist": "A", "album": "B", "album_id": "al0"}
                    for i in range(start, min(start + n, 12345))], 12345

        def category_songs(self, cid):
            raise AssertionError("fetched the whole library")

    sources.set_for_tests(Big())
    sel = b.selection()
    assert sel["songs"] == 12345 and sel["pages"] == 1235 and sel["cards"][0]["song"]["id"] == "x0"
    assert b.flip(-1)["page"] == 1234 and b.selection()["cards"][0]["song"]["id"] == "x12340"
    assert b.card(3, 2)["id"] == "x31"
    assert all(n == 10 for _, _, n in asked)


def test_tv_speed_and_quality(b):
    from jukebox import server
    c = TestClient(server.app)
    pid = c.post("/api/screen/pair", json={"name": "TCL"}).json()["pair_id"]
    h = {"X-Screen-Token": c.get(f"/api/screen/pair/{pid}").json()["token"]}
    c.post("/api/screen/progress", headers=h, json={"id": "", "position": 0, "diag": {"fps": 24, "quality": "low", "pick": "auto", "gpu": "Mali-G52", "x": [1]}})
    assert c.post("/api/admin/login", json={"pin": "4321"}).status_code == 200
    s = c.get("/api/admin/settings").json()
    assert s["look"]["follow"] is False and s["look"]["quality"] == "auto"
    assert s["screens"][0]["diag"] == {"fps": 24, "quality": "low", "pick": "auto", "gpu": "Mali-G52"}
    assert c.post("/api/admin/settings", json={"look": {"quality": "low"}}).json()["look"]["quality"] == "low"
    assert c.post("/api/admin/settings", json={"look": {"quality": "ultra"}}).json()["look"]["quality"] == "low"


def test_stream_meeting_point(b):
    from jukebox import server, stream
    c = TestClient(server.app)
    pid = c.post("/api/screen/pair", json={"name": "TCL"}).json()["pair_id"]
    h = {"X-Screen-Token": c.get(f"/api/screen/pair/{pid}").json()["token"]}
    assert c.post("/api/stream/offer", headers=h, json={"sdp": "x"}).status_code == 503   # not drawing
    assert c.get("/api/stream/wait", headers=h).status_code == 401                        # TVs can't answer
    k = {"X-Screen-Token": stream.KEY}
    assert c.get("/api/screen/albums", headers=k).status_code == 200                      # the 3D browser may look
    assert c.post("/api/stream/diag", headers=k, json={"diag": {"fps": 30, "viewers": 1}}).json()["ok"]
    assert stream.renderer.diag == {"fps": 30, "viewers": 1}


def test_stream_hub_pairs_offer_and_answer():
    import asyncio
    from jukebox import stream

    async def go():
        hub = stream.Hub()
        tv = asyncio.create_task(hub.offer("offer-sdp", timeout=5))
        got = await hub.wait(timeout=5)
        assert got[0]["sdp"] == "offer-sdp"
        assert hub.answer(got[0]["id"], "answer-sdp")
        assert await tv == "answer-sdp"
        assert await hub.wait(timeout=0.1) == []
    asyncio.run(go())


def test_filler_plays_from_the_cards_on_show(b, monkeypatch):
    config.save({"filler": "cards"})
    b.st["display"]["category"] = "playlist:xmas"
    xmas = [{"id": "s20", "title": "Song 20", "artist": "X", "album": "Album 2", "album_id": "al2"},
            {"id": "s21", "title": "Song 21", "artist": "X", "album": "Album 2", "album_id": "al2"}]
    monkeypatch.setattr(b, "category_songs", lambda cid, now=None: xmas if cid == "playlist:xmas" else [])
    got = {b._filler(0)[0]["id"] for _ in range(20)}
    assert got <= {"s20", "s21"} and b._filler(0)[1] == "cards"


def test_radio_relays_late_and_reads_song_titles(tmp_path, monkeypatch):
    import http.server
    import threading
    import time as _t
    from jukebox import radio
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(radio, "DELAY", 0.6)
    monkeypatch.setattr(radio, "find_cover", lambda a, t: b"JPEG" if t == "Song B" else None)
    EVERY = 64

    class Icy(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("icy-metaint", str(EVERY))
            self.send_header("icy-name", "Test FM")
            self.end_headers()
            for n, title in enumerate(["Artist A - Song A"] * 4 + ["Artist B - Song B"] * 40):
                meta = f"StreamTitle='{title}';".encode()
                meta += b"\0" * (-len(meta) % 16)
                try:
                    self.wfile.write(bytes([n % 256]) * EVERY + bytes([len(meta) // 16]) + meta)
                    self.wfile.flush()
                except OSError:
                    return
                _t.sleep(0.05)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Icy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    st = radio.tune(f"http://127.0.0.1:{srv.server_address[1]}/live")
    got = b""
    for chunk in st.stream():
        got += chunk
        if len(got) >= EVERY * 8:
            break
    assert b"StreamTitle" not in got and set(got[:EVERY]) == {0}     # sound only, metadata taken out
    _t.sleep(1.5)
    p = st.playing()
    assert p["station"] == "Test FM" and p["track"]["title"] == "Song B" and p["track"]["artist"] == "Artist B"
    assert (radio.covers_dir() / f"{p['track']['id']}.jpg").read_bytes() == b"JPEG"
    st.stop = True
    srv.shutdown()


def test_radio_is_the_filler_and_a_pick_interrupts_it(b):
    config.save({"filler": "radio", "radio": {"stations": [{"name": "KEXP", "url": "http://x/kexp"}], "station": "http://x/kexp"}})
    now = b.next_song()
    assert now["song"]["id"] == "radio-live" and now["why"] == "radio"
    assert b.progress("radio-live", 30, "play")["commands"] == []
    b.request(b.by_code("A1"), "g1", admin=True)
    assert b.progress("radio-live", 31, "play")["commands"] == ["skip"]       # a pick ends the radio
    assert b.next_song()["song"]["id"] == "s00"   # A1


class FakeJF(Fake):
    """A Jellyfin-like source with one playlist that has repeats."""

    def __init__(self):
        super().__init__()
        self.pl = [("e1", "s00"), ("e2", "s01"), ("e3", "s00"), ("e4", "s11"), ("e5", "s01")]
        self.n = 5

    def playlists(self):
        return [{"id": "p1", "name": "Party", "count": len(self.pl)}]

    def playlist_items(self, pid):
        return [{**self.song(sid), "entry": e} for e, sid in self.pl]

    def playlist_remove(self, pid, entries):
        self.pl = [x for x in self.pl if x[0] not in entries]

    def playlist_add(self, pid, ids):
        for i in ids:
            self.n += 1
            self.pl.append((f"e{self.n}", i))

    def playlist_move(self, pid, entry, index):
        x = next(p for p in self.pl if p[0] == entry)
        self.pl.remove(x)
        self.pl.insert(index, x)


def test_playlist_editor_dedupe_and_restore(b):
    jf = FakeJF()
    sources.set_for_tests(jf)
    c = TestClient(__import__("jukebox.server", fromlist=["app"]).app)
    assert c.post("/api/admin/login", json={"pin": "4321"}).status_code == 200
    assert c.get("/api/admin/playlists").json()["playlists"][0]["name"] == "Party"
    r = c.get("/api/admin/playlists/p1").json()
    assert r["dups"] == 2 and [i["dup"] for i in r["items"]] == [False, False, True, False, True]
    d = c.post("/api/admin/playlists/p1/edit", json={"op": "dedupe"}).json()
    assert d["removed"] == 2 and d["left"] == 3 and [e for e, _ in jf.pl] == ["e1", "e2", "e4"]
    c.post("/api/admin/playlists/p1/edit", json={"op": "move", "entry": "e4", "index": 0})
    assert [e for e, _ in jf.pl] == ["e4", "e1", "e2"]
    stamp = c.get("/api/admin/playlists/p1").json()["backups"][0]["stamp"]
    assert c.post("/api/admin/playlists/p1/edit", json={"op": "restore", "stamp": stamp}).json()["restored"] == 5
    assert [s for _, s in jf.pl] == ["s00", "s01", "s00", "s11", "s01"]


def test_playlist_loose_repeats():
    from jukebox.playlists import duplicates
    items = [{"id": "a", "title": "Hey Jude (Remastered)", "artist": "The Beatles"}, {"id": "b", "title": "Hey Jude", "artist": "The Beatles"}]
    assert duplicates(items) == [] and [i["id"] for i in duplicates(items, loose=True)] == ["b"]


def test_playlist_editor_needs_jellyfin(b):
    c = TestClient(__import__("jukebox.server", fromlist=["app"]).app)
    c.post("/api/admin/login", json={"pin": "4321"})
    r = c.get("/api/admin/playlists")
    assert r.status_code >= 400 and "Jellyfin" in r.text


def test_playlist_rebuilt_when_jellyfin_refuses(b):
    from jukebox.sources.jellyfin import Forbidden

    class Locked(FakeJF):
        def playlist_remove(self, pid, entries):
            raise Forbidden("no")

        def playlist_replace(self, pid, name, ids):
            self.pl = [(f"n{k}", i) for k, i in enumerate(ids)]
            return "p2"

        def playlists(self):
            return [{"id": "p1", "name": "Party", "count": 5}]

    jf = Locked()
    sources.set_for_tests(jf)
    c = TestClient(__import__("jukebox.server", fromlist=["app"]).app)
    c.post("/api/admin/login", json={"pin": "4321"})
    r = c.post("/api/admin/playlists/p1/edit", json={"op": "dedupe"}).json()
    assert r["id"] == "p2" and [s for _, s in jf.pl] == ["s00", "s01", "s11"]


def test_recorded_carousel_flow(b):
    from jukebox import stream
    c = TestClient(__import__("jukebox.server", fromlist=["app"]).app)
    c.post("/api/admin/login", json={"pin": "4321"})
    job = c.post("/api/admin/plate/make").json()["job"]
    assert c.get("/api/plate/job").status_code == 401   # only the media server's 3D browser
    h = {"X-Screen-Token": stream.KEY}
    assert c.get("/api/plate/job", headers=h).json()["job"]["id"] == job
    c.post("/api/plate/progress", json={"job": job, "text": "still wheel 40%"}, headers=h)
    assert c.get("/api/plate").json()["progress"] == "still wheel 40%"
    vid = b"\0" * 4000
    for kind in ("idle", "turn"):
        r = c.post(f"/api/plate/upload?job={job}&kind={kind}&length=25&v=8", content=vid, headers={**h, "Content-Type": "video/mp4"})
        assert r.status_code == 200
    info = c.get("/api/plate").json()
    assert not info["making"] and info["files"]["idle"].endswith(".mp4") and info["discs_per_s"] == 8
    assert c.get(info["files"]["turn"]).content == vid
    assert c.get("/plate/../config.json").status_code == 404
    c.post("/api/admin/settings", json={"look": {"tilt": 11, "vplate": True}})
    assert c.get("/api/plate").json()["stale"]


def test_recording_uses_the_strong_card_and_can_stop(b):
    from jukebox import stream
    c = TestClient(__import__("jukebox.server", fromlist=["app"]).app)
    c.post("/api/admin/login", json={"pin": "4321"})
    c.post("/api/admin/plate/stop")   # (an earlier test may have left one asked for)
    assert not stream.Renderer._fast_wanted({})
    job = c.post("/api/admin/plate/make").json()["job"]
    assert stream.Renderer._fast_wanted({})
    h = {"X-Screen-Token": stream.KEY}
    assert c.post("/api/plate/progress", json={"job": job, "text": "x"}, headers=h).json()["current"]
    assert c.post("/api/admin/plate/stop").json()["stopped"]
    assert not c.post("/api/plate/progress", json={"job": job, "text": "x"}, headers=h).json()["current"]
    assert not c.get("/api/plate").json()["making"] and not stream.Renderer._fast_wanted({})
