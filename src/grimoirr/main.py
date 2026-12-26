"""FastAPI application and CLI entrypoints for Grimoirr."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import typer
import uvicorn
from fastapi import FastAPI

from grimoirr import __version__
from grimoirr.api import router as api_router
from grimoirr.config import GrimoirrSettings
from grimoirr.db import GrimoirrRepository, create_session_factory, create_sqlite_engine, init_db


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
        yield
        engine.dispose()

    application = FastAPI(title="Grimoirr", version=__version__, lifespan=lifespan)
    application.include_router(api_router)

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
