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
        assert page.headers.get("cache-control") == "no-cache"
        assert "Grimoirr" in page.text

        assert client.get("/api/v1/history").json() == []
        assert client.get("/api/v1/blocklist").json() == []
        assert client.get("/api/v1/history?limit=0").status_code == 422


def test_api_profile_mismatch_scan_blocklist_and_unconfigured_integrations(tmp_path: Path) -> None:
    from grimoirr.models import ReleaseProtocol

    settings = GrimoirrSettings(
        db_path=tmp_path / "api2.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
    )
    with TestClient(create_app(settings)) as client:
        # Profile media_type mismatch rejected with 422
        mismatch = client.post(
            "/api/v1/series",
            json={
                "title": "Mismatch",
                "media_type": "manga",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
            },
        )
        assert mismatch.status_code == 422

        # Create valid comics series and scan empty folder
        created = client.post(
            "/api/v1/series",
            json={
                "title": "Scan Me",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
            },
        )
        assert created.status_code == 201
        sid = created.json()["id"]

        scan = client.post(f"/api/v1/series/{sid}/scan")
        assert scan.status_code == 200
        assert scan.json()["scanned_files"] == 0

        # Unconfigured integrations return 503
        assert client.post(f"/api/v1/series/{sid}/search").status_code == 503
        assert (
            client.post(
                f"/api/v1/series/{sid}/grab",
                json={"guid": "g1", "indexer_id": 1},
            ).status_code
            == 503
        )
        assert client.post("/api/v1/sync/anilist", json={"user_id": 1}).status_code == 503

        # Blocklist deletion
        client.app.state.repo.add_blocklist_entry(
            "Bad Release", ReleaseProtocol.USENET, "corrupt"
        )
        entries = client.get("/api/v1/blocklist").json()
        assert len(entries) == 1
        assert client.delete(f"/api/v1/blocklist/{entries[0]['id']}").status_code == 204
        assert client.delete(f"/api/v1/blocklist/{entries[0]['id']}").status_code == 404


def test_cli_version_and_doctor() -> None:
    from typer.testing import CliRunner

    from grimoirr import __version__
    from grimoirr.main import cli

    runner = CliRunner()
    ver = runner.invoke(cli, ["version"])
    assert ver.exit_code == 0
    assert __version__ in ver.stdout

    doc = runner.invoke(cli, ["doctor"])
    assert doc.exit_code == 0
    assert "db_path:" in doc.stdout
