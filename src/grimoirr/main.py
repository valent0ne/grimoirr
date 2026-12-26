"""FastAPI application and CLI entrypoints for Grimoirr."""

import base64
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import typer
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from grimoirr import __version__
from grimoirr.api import router as api_router
from grimoirr.config import GrimoirrSettings
from grimoirr.db import GrimoirrRepository, create_session_factory, create_sqlite_engine, init_db
from grimoirr.scheduler import AutomationScheduler

_STATIC_DIR = Path(__file__).parent / "static"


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
    async def _optional_basic_auth(request: Request, call_next):
        if (
            cfg.auth_username
            and cfg.auth_password
            and request.url.path != "/api/v1/health"
        ):
            auth_hdr = request.headers.get("Authorization", "")
            authorized = False
            if auth_hdr.startswith("Basic "):
                try:
                    decoded = base64.b64decode(auth_hdr[6:].strip()).decode("utf-8")
                    user, sep, pwd = decoded.partition(":")
                    if sep:
                        user_ok = secrets.compare_digest(user, cfg.auth_username)
                        pwd_ok = secrets.compare_digest(
                            pwd, cfg.auth_password.get_secret_value()
                        )
                        authorized = user_ok and pwd_ok
                except Exception:
                    authorized = False
            if not authorized:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Authentication required."},
                    headers={"WWW-Authenticate": 'Basic realm="Grimoirr"'},
                )
        return await call_next(request)

    application.include_router(api_router)
    if _STATIC_DIR.is_dir():
        application.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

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
