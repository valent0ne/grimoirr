"""FastAPI application and CLI entrypoints for Grimoirr."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import typer
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from grimoirr import __version__
from grimoirr.api import router as api_router
from grimoirr.api.routes import cover_cache
from grimoirr.auth import (
    COOKIE_NAME,
    SESSION_TTL_SECONDS,
    LoginRateLimiter,
    SessionAuthManager,
    TrustedProxyMatcher,
    auth_enabled,
    authenticated_user,
    client_ip,
    create_session_token,
    is_basic_auth,
    verify_credentials,
)
from grimoirr.config import GrimoirrSettings, apply_persisted_settings
from grimoirr.db import GrimoirrRepository, create_session_factory, create_sqlite_engine, init_db
from grimoirr.importer import cleanup_stale_pdf_temps
from grimoirr.scheduler import AutomationScheduler

_STATIC_DIR = Path(__file__).parent / "static"
_PUBLIC_PATHS = frozenset({"/api/v1/health", "/login", "/api/v1/auth/login", "/api/v1/auth/status"})


class LoginPayload(BaseModel):
    username: str
    password: str


def create_app(settings: GrimoirrSettings | None = None) -> FastAPI:
    """Build and configure the Grimoirr FastAPI application."""
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = settings or GrimoirrSettings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = create_sqlite_engine(cfg.db_path)
        init_db(engine)
        repo = GrimoirrRepository(create_session_factory(engine))
        repo.seed_default_profiles()
        apply_persisted_settings(cfg, repo)
        await asyncio.to_thread(
            cleanup_stale_pdf_temps, cfg.comics_root, max_age_seconds=0, recursive=True
        )
        await asyncio.to_thread(
            cleanup_stale_pdf_temps, cfg.manga_root, max_age_seconds=0, recursive=True
        )
        application.state.settings = cfg
        application.state.engine = engine
        application.state.repo = repo
        scheduler = AutomationScheduler(cfg, repo)
        scheduler.set_import_callback(lambda sid: cover_cache.invalidate(cfg, sid))
        application.state.scheduler = scheduler
        application.state.metadata_refresh_task = None
        scheduler.start()
        yield
        refresh_task = getattr(application.state, "metadata_refresh_task", None)
        if refresh_task is not None and not refresh_task.done():
            refresh_task.cancel()
            with suppress(asyncio.CancelledError):
                await refresh_task
        await scheduler.stop()
        engine.dispose()

    application = FastAPI(title="Grimoirr", version=__version__, lifespan=lifespan)
    login_limiter = LoginRateLimiter()
    application.state.login_limiter = login_limiter

    def _is_https(request: Request) -> bool:
        peer = request.client.host if request.client else None
        if TrustedProxyMatcher.is_trusted(peer, cfg.trusted_proxies):
            tokens = [
                t.strip().lower()
                for t in request.headers.get("X-Forwarded-Proto", "").split(",")
                if t.strip()
            ]
            if tokens:
                return tokens[-1] == "https"
        return request.url.scheme == "https"

    def _page_headers() -> dict[str, str]:
        return {
            "Cache-Control": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        }

    @application.middleware("http")
    async def _session_auth_middleware(request: Request, call_next):
        path = request.url.path
        if (
            not auth_enabled(cfg)
            or path in _PUBLIC_PATHS
            or path.startswith("/static/")
        ):
            return await call_next(request)
        auth_result = SessionAuthManager.authenticate(request, cfg, login_limiter)
        if auth_result is not None:
            _user, auth_method = auth_result
            if (
                request.method in {"POST", "PUT", "PATCH", "DELETE"}
                and auth_method != "basic"
                and request.headers.get("X-Requested-With") != "fetch"
            ):
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Missing CSRF header."},
                )
            return await call_next(request)
        if is_basic_auth(request.headers.get("Authorization", "")):
            retry_after = login_limiter.retry_after_seconds(
                client_ip(request, cfg.trusted_proxies)
            )
            if retry_after > 0:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Too many failed login attempts. Try again later."},
                    headers={"Retry-After": str(retry_after)},
                )
        if path.startswith("/api/"):
            return JSONResponse(
                status_code=401,
                content={"detail": "Authentication required."},
            )
        return RedirectResponse(url="/login", status_code=303)

    application.include_router(api_router)
    if _STATIC_DIR.is_dir():
        application.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

    @application.get("/login", include_in_schema=False)
    def login_page(request: Request):
        if not auth_enabled(cfg) or authenticated_user(request, cfg, login_limiter) is not None:
            return RedirectResponse(url="/", status_code=303)
        login_path = _STATIC_DIR / "login.html"
        if not login_path.is_file():
            raise HTTPException(status_code=404, detail="Login page not found.")
        return FileResponse(login_path, headers=_page_headers())

    @application.get("/api/v1/auth/status")
    def auth_status(request: Request) -> dict[str, object]:
        enabled = auth_enabled(cfg)
        user = authenticated_user(request, cfg, login_limiter) if enabled else None
        return {"enabled": enabled, "authenticated": (not enabled) or (user is not None)}

    @application.post("/api/v1/auth/login")
    def auth_login(request: Request, payload: LoginPayload) -> JSONResponse:
        if not auth_enabled(cfg):
            return JSONResponse({"status": "ok", "auth": "disabled"})
        ip = client_ip(request, cfg.trusted_proxies)
        retry_after = login_limiter.retry_after_seconds(ip)
        if retry_after > 0:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many failed login attempts. Try again later."},
                headers={"Retry-After": str(retry_after)},
            )
        if not verify_credentials(cfg, payload.username, payload.password):
            login_limiter.record_failure(ip)
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid username or password."},
            )
        login_limiter.reset(ip)
        token = create_session_token(cfg, payload.username)
        resp = JSONResponse({"status": "ok", "username": payload.username})
        resp.set_cookie(
            key=COOKIE_NAME,
            value=token,
            max_age=SESSION_TTL_SECONDS,
            path="/",
            httponly=True,
            samesite="lax",
            secure=_is_https(request),
        )
        return resp

    @application.post("/api/v1/auth/logout")
    def auth_logout(request: Request) -> JSONResponse:
        resp = JSONResponse({"status": "logged_out"})
        resp.delete_cookie(
            key=COOKIE_NAME,
            path="/",
            httponly=True,
            samesite="lax",
            secure=_is_https(request),
        )
        return resp

    @application.get("/", include_in_schema=False)
    def index() -> FileResponse:
        index_path = _STATIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(status_code=404, detail="Web UI asset not found.")
        return FileResponse(index_path, headers=_page_headers())

    @application.get("/api/v1/health")
    def health() -> dict[str, str]:
        """Return service health status and version."""
        return {"status": "ok", "version": __version__}

    return application


app = create_app()
cli = typer.Typer(help="Grimoirr volume-first comic and manga automation CLI.")


@cli.command()
def serve(host: str = "0.0.0.0", port: int = 8787) -> None:
    """Run the Grimoirr FastAPI server."""
    uvicorn.run("grimoirr.main:app", host=host, port=port)


@cli.command()
def version() -> None:
    """Print the installed Grimoirr version."""
    typer.echo(__version__)


@cli.command()
def doctor() -> None:
    """Print configured paths and integration readiness (never prints secrets)."""
    cfg = GrimoirrSettings()
    if cfg.db_path.is_file():
        engine = create_sqlite_engine(cfg.db_path)
        try:
            repo = GrimoirrRepository(create_session_factory(engine))
            with suppress(SQLAlchemyError):
                apply_persisted_settings(cfg, repo)
        finally:
            engine.dispose()
    checks = {
        "db_path": str(cfg.db_path),
        "comics_root": str(cfg.comics_root),
        "manga_root": str(cfg.manga_root),
        "prowlarr": "configured" if cfg.prowlarr_url and cfg.prowlarr_api_key else "unset",
        "sabnzbd": "configured" if cfg.sabnzbd_url and cfg.sabnzbd_api_key else "unset",
        "transmission": "configured" if cfg.transmission_url else "unset",
        "komga": "configured" if cfg.komga_url and cfg.komga_api_key else "unset",
        "anilist": "configured" if cfg.anilist_token else "unset",
        "comicvine": "configured" if cfg.comicvine_api_key else "unset",
        "telegram": "configured"
        if cfg.telegram_bot_token and cfg.telegram_chat_id
        else "unset",
    }
    for key, val in checks.items():
        typer.echo(f"{key}: {val}")


@cli.command("series-list")
def series_list() -> None:
    """List tracked series from the configured SQLite database."""
    cfg = GrimoirrSettings()
    engine = create_sqlite_engine(cfg.db_path)
    init_db(engine)
    repo = GrimoirrRepository(create_session_factory(engine))
    repo.seed_default_profiles()
    for item in repo.list_series():
        typer.echo(f"[{item.media_type.value}] {item.id}: {item.title} ({item.status.value})")
    engine.dispose()
