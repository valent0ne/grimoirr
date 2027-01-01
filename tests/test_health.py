import re
import tomllib
from pathlib import Path

from fastapi.testclient import TestClient

from grimoirr import __version__
from grimoirr.main import app


def test_health() -> None:
    client = TestClient(app)
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "version": __version__}


def test_version_and_static_cache_bust_aligned() -> None:
    root = Path(__file__).resolve().parent.parent
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    expected = pyproject["project"]["version"]
    assert __version__ == expected

    for html_name in ("index.html", "login.html"):
        html = (root / "src" / "grimoirr" / "static" / html_name).read_text(encoding="utf-8")
        versions = re.findall(r"/static/[^\s\"'?]+\?v=([^\s\"'&>]+)", html)
        assert versions, f"No cache-busting ?v= assets found in {html_name}"
        assert all(v == expected for v in versions), (
            f"Stale ?v= in {html_name}: {versions} != {expected}"
        )
