"""Signed session-cookie, rate-limited login, and optional Basic Auth helpers for Grimoirr."""

import base64
import hashlib
import hmac
import ipaddress
import threading
import time
from collections import defaultdict, deque
from functools import lru_cache

from fastapi import Request

from grimoirr.config import GrimoirrSettings

COOKIE_NAME = "grimoirr_session"
SESSION_TTL_SECONDS = 30 * 24 * 3600
_PBKDF2_ITERATIONS = 100_000
_PBKDF2_SALT = b"grimoirr-session-v1"


def auth_enabled(cfg: GrimoirrSettings) -> bool:
    """Return True when both auth username and non-empty password are configured."""
    return bool(
        cfg.auth_username
        and cfg.auth_password
        and cfg.auth_password.get_secret_value()
    )


def _ct_equal(a: str, b: str) -> bool:
    """Constant-time equality safe for arbitrary Unicode strings."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


@lru_cache(maxsize=4)
def _derive_signing_key(username: str, password: str) -> bytes:
    raw = f"{username}:{password}".encode()
    return hashlib.pbkdf2_hmac("sha256", raw, _PBKDF2_SALT, _PBKDF2_ITERATIONS)


def _signing_key(cfg: GrimoirrSettings) -> bytes:
    pwd = cfg.auth_password.get_secret_value() if cfg.auth_password else ""
    return _derive_signing_key(cfg.auth_username or "", pwd)


def verify_credentials(cfg: GrimoirrSettings, username: str, password: str) -> bool:
    """Verify username and password using constant-time UTF-8 comparison."""
    if not auth_enabled(cfg):
        return False
    assert cfg.auth_username and cfg.auth_password
    user_ok = _ct_equal(username, cfg.auth_username)
    pwd_ok = _ct_equal(password, cfg.auth_password.get_secret_value())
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
    try:
        payload, _, sig = token.partition(".")
        payload_bytes = payload.encode("ascii")
        expected = hmac.new(_signing_key(cfg), payload_bytes, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig.encode("utf-8"), expected.encode("utf-8")):
            return None
        decoded = base64.urlsafe_b64decode(payload_bytes).decode("utf-8")
        username, exp_s = decoded.rsplit(":", 1)
        exp = int(exp_s)
    except Exception:
        return None
    if exp <= int(time.time()):
        return None
    assert cfg.auth_username
    if not _ct_equal(username, cfg.auth_username):
        return None
    return username


def is_basic_auth(header: str) -> bool:
    """Return True if an Authorization header uses the HTTP Basic scheme (case-insensitive)."""
    return header[:6].lower() == "basic "


def authenticated_user(
    request: Request,
    cfg: GrimoirrSettings,
    limiter: "LoginRateLimiter | None" = None,
) -> str | None:
    """Return authenticated username from session cookie or Authorization: Basic header."""
    if not auth_enabled(cfg):
        return None
    cookie_token = request.cookies.get(COOKIE_NAME, "")
    if cookie_token:
        user = verify_session_token(cfg, cookie_token)
        if user is not None:
            return user

    auth_hdr = request.headers.get("Authorization", "")
    if is_basic_auth(auth_hdr):
        ip = client_ip(request, cfg.trusted_proxies)
        if limiter is not None and limiter.retry_after_seconds(ip) > 0:
            return None
        try:
            decoded = base64.b64decode(auth_hdr[6:].strip()).decode("utf-8")
            user, sep, pwd = decoded.partition(":")
            if sep and verify_credentials(cfg, user, pwd):
                if limiter is not None:
                    limiter.reset(ip)
                return user
        except Exception:
            pass
        if limiter is not None:
            limiter.record_failure(ip)
    return None


def _unwrap_ip(host: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not host:
        return None
    try:
        addr = ipaddress.ip_address(host.strip())
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def _is_trusted_proxy(host: str | None, trusted_proxies: str) -> bool:
    if not host or not trusted_proxies:
        return False
    addr = _unwrap_ip(host)
    if addr is None:
        return False
    for entry in trusted_proxies.split(","):
        token = entry.strip()
        if not token:
            continue
        try:
            if "/" in token:
                if addr in ipaddress.ip_network(token, strict=False):
                    return True
            else:
                target = _unwrap_ip(token)
                if target is not None and addr == target:
                    return True
        except ValueError:
            continue
    return False


def client_ip(request: Request, trusted_proxies: str = "127.0.0.1,::1,172.16.0.0/12") -> str:
    """Extract client IP, trusting proxy headers only when socket peer is allowlisted."""
    peer = request.client.host if request.client else None
    if not _is_trusted_proxy(peer, trusted_proxies):
        return peer or "unknown"
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        hops = [h.strip() for h in xff.split(",") if h.strip()]
        for hop in reversed(hops):
            if _unwrap_ip(hop) is None:
                continue
            if not _is_trusted_proxy(hop, trusted_proxies):
                return hop
        for hop in hops:
            if _unwrap_ip(hop) is not None:
                return hop
    real_ip = request.headers.get("X-Real-IP", "").strip()
    if real_ip and _unwrap_ip(real_ip) is not None:
        return real_ip
    return peer or "unknown"


class LoginRateLimiter:
    """Simple per-IP sliding-window limiter for failed login attempts."""

    def __init__(
        self,
        *,
        max_attempts: int = 10,
        window_seconds: int = 900,
        max_keys: int = 1024,
    ) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._max_keys = max_keys
        self._lock = threading.Lock()
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str, now: float) -> deque[float]:
        bucket = self._failures[key]
        cutoff = now - self._window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if not bucket:
            self._failures.pop(key, None)
        return bucket

    def retry_after_seconds(self, key: str) -> int:
        with self._lock:
            if key not in self._failures:
                return 0
            now = time.monotonic()
            bucket = self._prune(key, now)
            if len(bucket) < self._max_attempts:
                return 0
            return max(1, int(self._window_seconds - (now - bucket[0])))

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            if key not in self._failures and len(self._failures) >= self._max_keys:
                # Drop expired entries first; evict oldest key if still full.
                cutoff = now - self._window_seconds
                expired = [k for k, dq in self._failures.items() if not dq or dq[-1] <= cutoff]
                for k in expired:
                    self._failures.pop(k, None)
                if len(self._failures) >= self._max_keys:
                    oldest = next(iter(self._failures), None)
                    if oldest is not None:
                        self._failures.pop(oldest, None)
            bucket = self._prune(key, now)
            bucket.append(now)
            self._failures[key] = bucket

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
