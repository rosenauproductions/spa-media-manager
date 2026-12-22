from fastapi.testclient import TestClient

from spa import auth, web

H = {"X-Spa": "1"}


def client():
    return TestClient(web.app)


def test_setup_login_roles_and_csrf():
    c = client()
    assert c.get("/api/me").json()["needs_setup"] is True
    # The first admin can't be created through the tunnel.
    assert c.post("/api/setup", json={"username": "x", "password": "12345678"}, headers={**H, "cf-ray": "1"}).status_code == 403
    assert c.post("/api/setup", json={"username": "Chris", "password": "longpassword"}, headers=H).status_code == 200
    assert c.get("/api/users").status_code == 200  # logged in via cookie
    # CSRF: missing header is refused
    assert c.post("/api/users", json={"username": "m", "password": "12345678"}).status_code == 403
    assert c.post("/api/users", json={"username": "mia", "password": "memberpass", "role": "member"}, headers=H).status_code == 200

    anon = client()
    assert anon.get("/api/signage").status_code == 401
    assert anon.get("/").status_code == 200  # page shell is public
    bad = anon.post("/api/login", json={"username": "mia", "password": "nope"}, headers=H)
    assert bad.status_code == 400
    assert anon.post("/api/login", json={"username": "mia", "password": "memberpass"}, headers=H).status_code == 200
    assert anon.get("/api/signage").status_code == 200
    assert anon.get("/api/users").status_code == 403  # members aren't admins
    assert anon.get("/api/outputs").status_code == 200  # but may read speakers
    assert anon.put("/api/outputs", json={"jack": True}, headers=H).status_code == 403

    # Remote requests always need a login, even when local login is off.
    c.post("/api/system/local-login", json={"required": False}, headers=H)
    fresh = client()
    assert fresh.get("/api/signage").status_code == 200
    assert fresh.get("/api/signage", headers={"cf-connecting-ip": "1.2.3.4"}).status_code == 401


def test_password_change_logs_out_old_sessions():
    c = client()
    c.post("/api/login", json={"username": "chris", "password": "longpassword"}, headers=H)
    tok = c.cookies.get(auth.COOKIE)
    auth.update_user("chris", password="newpassword1")
    assert auth.user_from_token(tok) is None


def test_lockout():
    c = client()
    for _ in range(10):
        c.post("/api/login", json={"username": "chris", "password": "wrong"}, headers={**H, "cf-connecting-ip": "9.9.9.9"})
    r = c.post("/api/login", json={"username": "chris", "password": "newpassword1"}, headers={**H, "cf-connecting-ip": "9.9.9.9"})
    assert "Too many" in r.json()["detail"]


def test_shortcuts_and_manifest():
    c = client()
    m = c.get("/manifest.webmanifest").json()
    assert m["short_name"] == "SpaCast"
    assert "[InternetShortcut]" in c.get("/shortcut/windows").text
    assert "<plist" in c.get("/shortcut/mac").text


def test_zip_upload_endpoint(monkeypatch):
    import io
    import time
    import zipfile

    from spa import music, youtube, zipimport

    monkeypatch.setattr(music, "update_library", lambda: None)
    monkeypatch.setattr(zipimport.music, "update_library", lambda: None)
    c = client()
    c.post("/api/login", json={"username": "chris", "password": "longpassword"}, headers=H)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Calm/Artist/Track 1.mp3", b"x" * 50)
    r = c.post("/api/music/upload", files=[("files", ("calm.zip", buf.getvalue(), "application/zip"))], headers=H)
    assert r.status_code == 200, r.text
    job = r.json()["zips"][0]
    for _ in range(100):
        j = next(x for x in youtube.jobs() if x["id"] == job["id"])
        if j["status"] != "running":
            break
        time.sleep(0.05)
    assert j["status"] == "done", j


def test_jukebox_mode_is_off_by_default():
    c = client()
    if c.get("/api/me").json()["needs_setup"]:
        c.post("/api/setup", json={"username": "Chris", "password": "longpassword"}, headers=H)
    else:
        c.post("/api/login", json={"username": "Chris", "password": "longpassword"}, headers=H)
    assert c.get("/api/me").json()["jukebox"] == {"enabled": False, "url": ""}
    r = c.put("/api/system/jukebox", json={"enabled": True, "url": "192.168.68.127:8097"}, headers=H).json()
    assert r == {"enabled": True, "url": "http://192.168.68.127:8097"}
    assert c.get("/api/me").json()["jukebox"]["enabled"] is True
    c.put("/api/system/jukebox", json={"enabled": False, "url": ""}, headers=H)
