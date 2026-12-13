"""User accounts and login.

Roles:
  admin  - everything, including system settings, Wi-Fi, remote access, users.
  member - music and screen: play, playlists, uploads, schedules. No system settings.

Requests that arrive through the Cloudflare tunnel (they carry Cloudflare headers) must always
log in. On the local network, login is required unless the admin turns "local_login" off.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time

from . import config

USERS_FILE = config.DATA_DIR / "users.json"
SECRET_FILE = config.DATA_DIR / "secret.key"
COOKIE = "spa_session"
SESSION_DAYS = 30
ROLES = ("admin", "member")

_lock = threading.Lock()
_failures: dict[str, list[float]] = {}


class AuthError(Exception):
    pass


def _secret() -> bytes:
    try:
        return SECRET_FILE.read_bytes()
    except FileNotFoundError:
        SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
        key = secrets.token_bytes(32)
        SECRET_FILE.write_bytes(key)
        SECRET_FILE.chmod(0o600)
        return key


def _hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()


def users() -> list[dict]:
    return config.read_json(USERS_FILE, [])


def public_users() -> list[dict]:
    return [{"username": u["username"], "role": u["role"]} for u in users()]


def _save(us: list[dict]) -> None:
    config.write_json(USERS_FILE, us)
    USERS_FILE.chmod(0o600)


def _check_new(username: str, password: str | None, role: str) -> None:
    if not username or len(username) > 32 or not all(c.isalnum() or c in "._-" for c in username):
        raise AuthError("User names use letters, numbers, . _ - (max 32)")
    if password is not None and len(password) < 8:
        raise AuthError("Passwords need at least 8 characters")
    if role not in ROLES:
        raise AuthError("Role must be admin or member")


def add_user(username: str, password: str, role: str) -> None:
    username = username.strip().lower()
    _check_new(username, password, role)
    with _lock:
        us = users()
        if any(u["username"] == username for u in us):
            raise AuthError("That user already exists")
        salt = secrets.token_bytes(16)
        us.append({"username": username, "role": role, "salt": salt.hex(), "hash": _hash(password, salt),
                   "version": 1})
        _save(us)


def update_user(username: str, password: str | None = None, role: str | None = None) -> None:
    with _lock:
        us = users()
        u = next((x for x in us if x["username"] == username), None)
        if not u:
            raise AuthError("No such user")
        if role:
            _check_new(username, None, role)
            if u["role"] == "admin" and role != "admin" and sum(x["role"] == "admin" for x in us) == 1:
                raise AuthError("Keep at least one admin")
            u["role"] = role
        if password is not None:
            _check_new(username, password, u["role"])
            salt = secrets.token_bytes(16)
            u["salt"], u["hash"] = salt.hex(), _hash(password, salt)
            u["version"] = u.get("version", 1) + 1  # logs out old sessions
        _save(us)


def delete_user(username: str) -> None:
    with _lock:
        us = users()
        u = next((x for x in us if x["username"] == username), None)
        if not u:
            raise AuthError("No such user")
        if u["role"] == "admin" and sum(x["role"] == "admin" for x in us) == 1:
            raise AuthError("Keep at least one admin")
        _save([x for x in us if x["username"] != username])


def _limited(ip: str) -> bool:
    now = time.time()
    recent = [t for t in _failures.get(ip, []) if now - t < 600]
    _failures[ip] = recent
    return len(recent) >= 10


def login(username: str, password: str, ip: str) -> str:
    if _limited(ip):
        raise AuthError("Too many tries. Wait 10 minutes.")
    username = (username or "").strip().lower()
    u = next((x for x in users() if x["username"] == username), None)
    if not u or not hmac.compare_digest(_hash(password or "", bytes.fromhex(u["salt"])), u["hash"]):
        _failures.setdefault(ip, []).append(time.time())
        time.sleep(0.5)
        raise AuthError("Wrong user name or password")
    _failures.pop(ip, None)
    return make_token(u)


def make_token(u: dict) -> str:
    payload = json.dumps({"u": u["username"], "v": u.get("version", 1),
                          "exp": int(time.time()) + SESSION_DAYS * 86400}).encode()
    body = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    sig = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def user_from_token(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    body, sig = token.rsplit(".", 1)
    good = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, good):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError:
        return None
    if data.get("exp", 0) < time.time():
        return None
    u = next((x for x in users() if x["username"] == data.get("u")), None)
    if not u or u.get("version", 1) != data.get("v"):
        return None
    return {"username": u["username"], "role": u["role"]}


def is_remote(headers) -> bool:
    """True when the request came in through the Cloudflare tunnel."""
    return bool(headers.get("cf-connecting-ip") or headers.get("cf-ray"))


def client_ip(request) -> str:
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")


# Paths that anyone may load (no data in them).
PUBLIC_PREFIXES = ("/static/", "/manifest.webmanifest", "/sw.js", "/favicon")
PUBLIC_PATHS = {"/", "/api/login", "/api/logout", "/api/me", "/api/setup"}

# Paths only admins may use.
ADMIN_PREFIXES = (
    "/api/system", "/api/users", "/api/remote", "/api/drive", "/api/backup", "/api/restore",
    "/api/wifi", "/api/spotify", "/api/outputs", "/api/airplay",
)
# ...except these reads, which the player pages need.
MEMBER_READS = {"/api/outputs", "/api/spotify", "/api/airplay"}


def allowed(user: dict | None, method: str, path: str) -> bool:
    if path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES):
        return True
    if user is None:
        return False
    if user["role"] == "admin":
        return True
    if path.startswith(ADMIN_PREFIXES):
        return method == "GET" and path in MEMBER_READS
    return True
