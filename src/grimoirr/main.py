"""FastAPI application and CLI entrypoints for Grimoirr."""

import typer
import uvicorn
from fastapi import FastAPI

from grimoirr import __version__

app = FastAPI(title="Grimoirr", version=__version__)
cli = typer.Typer(help="Grimoirr volume-first comic and manga automation CLI.")


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    """Return service health status and version."""
    return {"status": "ok", "version": __version__}


@cli.command()
def serve(host: str = "0.0.0.0", port: int = 8787) -> None:
    """Run the Grimoirr FastAPI server."""
    uvicorn.run("grimoirr.main:app", host=host, port=port)


@cli.command()
def version() -> None:
    """Print the installed Grimoirr version."""
    typer.echo(__version__)
