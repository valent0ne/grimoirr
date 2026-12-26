"""FastAPI application and CLI entrypoints for Grimoirr."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import typer
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from grimoirr import __version__
from grimoirr.api import router as api_router
from grimoirr.auth import (
    COOKIE_NAME,
    SESSION_TTL_SECONDS,
    auth_enabled,
    authenticated_user,
    create_session_token,
    verify_credentials,
)
from grimoirr.config import GrimoirrSettings
from grimoirr.db import GrimoirrRepository, create_session_factory, create_sqlite_engine, init_db
from grimoirr.scheduler import AutomationScheduler

_STATIC_DIR = Path(__file__).parent / "static"
_PUBLIC_PATHS = frozenset({"/api/v1/health", "/login", "/api/v1/auth/login", "/api/v1/auth/status"})


class LoginPayload(BaseModel):
    username: str
    password: str


def create_app(settings: GrimoirrSettings | None = None) -> FastAPI:
    """Build and configure the Grimoirr FastAPI application."""
    cfg = settings or GrimoirrSettings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = create_sqlite_engine(cfg.db_path)
        init_db(engine)
        repo = GrimoirrRepository(create_session_factory(engine))
        repo.seed_default_profiles()
        application.state.settings = cfg
        application.state.engine = engine
        application.state.repo = repo
        scheduler = AutomationScheduler(cfg, repo)
        application.state.scheduler = scheduler
        scheduler.start()
        yield
        await scheduler.stop()
        engine.dispose()

    application = FastAPI(title="Grimoirr", version=__version__, lifespan=lifespan)

    @application.middleware("http")
    async def _session_auth_middleware(request: Request, call_next):
        path = request.url.path
        if (
            not auth_enabled(cfg)
            or path in _PUBLIC_PATHS
            or path.startswith("/static/")
        ):
            return await call_next(request)
        if authenticated_user(request, cfg) is not None:
            return await call_next(request)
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
        if not auth_enabled(cfg) or authenticated_user(request, cfg) is not None:
            return RedirectResponse(url="/", status_code=303)
        login_path = _STATIC_DIR / "login.html"
        if not login_path.is_file():
            raise HTTPException(status_code=404, detail="Login page not found.")
        return FileResponse(login_path, headers={"Cache-Control": "no-cache"})

    @application.get("/api/v1/auth/status")
    def auth_status(request: Request) -> dict[str, object]:
        enabled = auth_enabled(cfg)
        user = authenticated_user(request, cfg) if enabled else None
        return {"enabled": enabled, "authenticated": (not enabled) or (user is not None)}

    @application.post("/api/v1/auth/login")
    def auth_login(request: Request, payload: LoginPayload) -> JSONResponse:
        if not auth_enabled(cfg):
            return JSONResponse({"status": "ok", "auth": "disabled"})
        if not verify_credentials(cfg, payload.username, payload.password):
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid username or password."},
            )
        token = create_session_token(cfg, payload.username)
        is_https = (
            request.headers.get("X-Forwarded-Proto", "").lower() == "https"
            or request.url.scheme == "https"
        )
        resp = JSONResponse({"status": "ok", "username": payload.username})
        resp.set_cookie(
            key=COOKIE_NAME,
            value=token,
            max_age=SESSION_TTL_SECONDS,
            path="/",
            httponly=True,
            samesite="lax",
            secure=is_https,
        )
        return resp

    @application.post("/api/v1/auth/logout")
    def auth_logout() -> JSONResponse:
        resp = JSONResponse({"status": "logged_out"})
        resp.delete_cookie(key=COOKIE_NAME, path="/")
        return resp

    @application.get("/", include_in_schema=False)
    def index() -> FileResponse:
        index_path = _STATIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(status_code=404, detail="Web UI asset not found.")
        return FileResponse(index_path, headers={"Cache-Control": "no-cache"})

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
