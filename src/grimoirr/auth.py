"""Signed session-cookie and optional Basic Auth helpers for Grimoirr."""

import base64
import hashlib
import hmac
import secrets
import time

from fastapi import Request

from grimoirr.config import GrimoirrSettings

COOKIE_NAME = "grimoirr_session"
SESSION_TTL_SECONDS = 30 * 24 * 3600


def auth_enabled(cfg: GrimoirrSettings) -> bool:
    """Return True when both auth username and non-empty password are configured."""
    return bool(
        cfg.auth_username
        and cfg.auth_password
        and cfg.auth_password.get_secret_value()
    )


def _signing_key(cfg: GrimoirrSettings) -> bytes:
    raw = f"{cfg.auth_username}:{cfg.auth_password.get_secret_value()}" if cfg.auth_password else ""
    return hashlib.sha256(f"grimoirr-session-v1:{raw}".encode()).digest()


def verify_credentials(cfg: GrimoirrSettings, username: str, password: str) -> bool:
    """Verify username and password using constant-time comparison."""
    if not auth_enabled(cfg):
        return False
    assert cfg.auth_username and cfg.auth_password
    user_ok = secrets.compare_digest(username, cfg.auth_username)
    pwd_ok = secrets.compare_digest(password, cfg.auth_password.get_secret_value())
    return user_ok and pwd_ok


def create_session_token(cfg: GrimoirrSettings, username: str) -> str:
    """Create an HMAC-SHA256 signed session cookie value valid for SESSION_TTL_SECONDS."""
    exp = int(time.time()) + SESSION_TTL_SECONDS
    payload = base64.urlsafe_b64encode(f"{username}:{exp}".encode()).decode("ascii")
    sig = hmac.new(_signing_key(cfg), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_session_token(cfg: GrimoirrSettings, token: str) -> str | None:
    """Return the authenticated username if token signature and expiry are valid."""
    if not auth_enabled(cfg) or not token or "." not in token:
        return None
    payload, _, sig = token.partition(".")
    expected = hmac.new(_signing_key(cfg), payload.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        decoded = base64.urlsafe_b64decode(payload.encode("ascii")).decode("utf-8")
        username, exp_s = decoded.rsplit(":", 1)
        exp = int(exp_s)
    except Exception:
        return None
    if exp <= int(time.time()):
        return None
    assert cfg.auth_username
    if not secrets.compare_digest(username, cfg.auth_username):
        return None
    return username


def authenticated_user(request: Request, cfg: GrimoirrSettings) -> str | None:
    """Return authenticated username from session cookie or Authorization: Basic header."""
    if not auth_enabled(cfg):
        return None
    cookie_token = request.cookies.get(COOKIE_NAME, "")
    if cookie_token:
        user = verify_session_token(cfg, cookie_token)
        if user is not None:
            return user

    auth_hdr = request.headers.get("Authorization", "")
    if auth_hdr.startswith("Basic "):
        try:
            decoded = base64.b64decode(auth_hdr[6:].strip()).decode("utf-8")
            user, sep, pwd = decoded.partition(":")
            if sep and verify_credentials(cfg, user, pwd):
                return user
        except Exception:
            return None
    return None
