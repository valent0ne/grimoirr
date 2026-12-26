from pathlib import Path

from fastapi.testclient import TestClient

from grimoirr.config import GrimoirrSettings
from grimoirr.db.repository import DEFAULT_COMICS_PROFILE_ID
from grimoirr.main import create_app


def test_api_profiles_series_and_scoring_preview(tmp_path: Path) -> None:
    settings = GrimoirrSettings(db_path=tmp_path / "api.db")
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/health").status_code == 200

        profiles = client.get("/api/v1/profiles")
        assert profiles.status_code == 200
        assert len(profiles.json()) == 2

        bad = client.post(
            "/api/v1/series",
            json={
                "title": "Bad",
                "media_type": "comics",
                "profile_id": "nonexistent",
            },
        )
        assert bad.status_code == 404

        created = client.post(
            "/api/v1/series",
            json={
                "title": "Example Comic",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
                "external_provider": "comicvine",
                "external_id": "42",
            },
        )
        assert created.status_code == 201
        sid = created.json()["id"]

        listed = client.get("/api/v1/series")
        assert listed.status_code == 200
        assert len(listed.json()) == 1

        preview = client.post(
            "/api/v1/scoring/preview",
            json={
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
                "candidates": [
                    {
                        "title": "Example Comic #001.cbz",
                        "protocol": "usenet",
                        "size_bytes": 20_000_000,
                    },
                    {
                        "title": "Example Comic Omnibus (2024) (Digital).cbz",
                        "protocol": "usenet",
                        "size_bytes": 900_000_000,
                    },
                ],
            },
        )
        assert preview.status_code == 200
        data = preview.json()
        assert data[0]["accepted"] is True
        assert data[1]["accepted"] is False

        assert client.delete(f"/api/v1/series/{sid}").status_code == 204
        assert client.delete(f"/api/v1/series/{sid}").status_code == 404


def test_webui_serves_index_and_history_endpoints(tmp_path: Path) -> None:
    settings = GrimoirrSettings(db_path=tmp_path / "ui.db")
    with TestClient(create_app(settings)) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "text/html" in page.headers.get("content-type", "")
        assert "Grimoirr" in page.text

        assert client.get("/api/v1/history").json() == []
        assert client.get("/api/v1/blocklist").json() == []
