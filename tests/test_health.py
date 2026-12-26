from fastapi.testclient import TestClient

from grimoirr import __version__
from grimoirr.main import app


def test_health() -> None:
    client = TestClient(app)
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "version": __version__}
