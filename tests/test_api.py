from pathlib import Path

from fastapi.testclient import TestClient

from grimoirr.config import GrimoirrSettings
from grimoirr.db.repository import DEFAULT_COMICS_PROFILE_ID, DEFAULT_MANGA_PROFILE_ID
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


def test_api_system_stats(tmp_path: Path) -> None:
    from grimoirr.models import ArchiveFormat, EditionTier, OwnedVolume

    settings = GrimoirrSettings(db_path=tmp_path / "stats.db")
    with TestClient(create_app(settings)) as client:
        empty = client.get("/api/v1/system/stats")
        assert empty.status_code == 200
        assert empty.json() == {
            "series": 0,
            "wanted": 0,
            "downloading": 0,
            "complete": 0,
            "owned_volumes": 0,
        }

        s1 = client.post(
            "/api/v1/series",
            json={
                "title": "Stats Wanted",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "status": "wanted",
            },
        )
        s2 = client.post(
            "/api/v1/series",
            json={
                "title": "Stats Complete",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "status": "complete",
            },
        )
        assert s1.status_code == 201 and s2.status_code == 201
        repo = client.app.state.repo
        repo.add_owned_volume(
            OwnedVolume(
                series_id=s2.json()["id"],
                volume_label="v01",
                filename="Stats Complete v01.cbz",
                archive_format=ArchiveFormat.CBZ,
                edition_tier=EditionTier.VOLUME,
                score=900,
                size_bytes=10_000_000,
            )
        )
        stats = client.get("/api/v1/system/stats")
        assert stats.status_code == 200
        assert stats.json() == {
            "series": 2,
            "wanted": 1,
            "downloading": 0,
            "complete": 1,
            "owned_volumes": 1,
        }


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


def test_api_configured_integrations_error_mapping_and_validation(
    tmp_path: Path, monkeypatch
) -> None:
    import httpx
    from pydantic import SecretStr

    from grimoirr.adapters.anilist import AniListClient
    from grimoirr.adapters.prowlarr import ProwlarrClient
    from grimoirr.models import (
        MediaType,
        MetadataMatch,
        ReleaseCandidate,
        ReleaseProtocol,
    )
    from grimoirr.sync.anilist_sync import AniListSyncResult

    settings = GrimoirrSettings(
        db_path=tmp_path / "api3.db",
        prowlarr_url="http://prowlarr.example.local",
        prowlarr_api_key=SecretStr("pk"),
        anilist_token=SecretStr("at"),
    )

    async def fake_search(self, query: str, **_kwargs):
        return [
            ReleaseCandidate(
                title=f"{query} Omnibus (2024) (Digital).cbz",
                protocol=ReleaseProtocol.USENET,
                guid="guid-1",
                indexer_id=3,
                size_bytes=500_000_000,
            )
        ]

    async def fake_grab(self, candidate: ReleaseCandidate) -> None:
        return None

    async def fake_wanted(self, user_id: int, statuses=("PLANNING", "CURRENT")):
        return [
            MetadataMatch(
                provider="anilist",
                external_id="4242",
                title="Synced Manga",
                media_type=MediaType.MANGA,
                volume_count=7,
            )
        ]

    monkeypatch.setattr(ProwlarrClient, "search", fake_search)
    monkeypatch.setattr(ProwlarrClient, "grab", fake_grab)
    monkeypatch.setattr(AniListClient, "get_wanted_manga", fake_wanted)

    with TestClient(create_app(settings)) as client:
        # Invalid total_volumes=0 rejected with 422
        bad_vol = client.post(
            "/api/v1/series",
            json={
                "title": "Bad Vol",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
                "total_volumes": 0,
            },
        )
        assert bad_vol.status_code == 422

        created = client.post(
            "/api/v1/series",
            json={
                "title": "Search Me",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
            },
        )
        assert created.status_code == 201
        sid = created.json()["id"]

        # Duplicate folder under same media_type returns 409
        dup = client.post(
            "/api/v1/series",
            json={
                "title": "Search Me",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
            },
        )
        assert dup.status_code == 409

        # Blank guid on grab returns 422
        bad_grab = client.post(
            f"/api/v1/series/{sid}/grab",
            json={"guid": "   ", "indexer_id": 1},
        )
        assert bad_grab.status_code == 422

        # Configured search, grab, and AniList sync succeed
        srch = client.post(f"/api/v1/series/{sid}/search")
        assert srch.status_code == 200 and srch.json()[0]["accepted"] is True

        grab = client.post(
            f"/api/v1/series/{sid}/grab",
            json={"guid": "guid-1", "indexer_id": 3, "title": "Release"},
        )
        assert grab.status_code == 200 and grab.json() == {"status": "grabbed"}

        sync = client.post("/api/v1/sync/anilist", json={"user_id": 1})
        assert sync.status_code == 200
        assert AniListSyncResult.model_validate(sync.json()).added == ["Synced Manga"]

        # Upstream timeout maps to 504
        async def timeout_search(self, query: str, **_kwargs):
            raise httpx.TimeoutException("timed out")

        monkeypatch.setattr(ProwlarrClient, "search", timeout_search)
        assert client.post(f"/api/v1/series/{sid}/search").status_code == 504


def test_api_v020_metadata_profiles_patch_and_scheduler(tmp_path: Path, monkeypatch) -> None:
    from pydantic import SecretStr

    from grimoirr.adapters.comicvine import ComicVineClient
    from grimoirr.models import MediaType, MetadataMatch

    settings = GrimoirrSettings(
        db_path=tmp_path / "api_v020.db",
        comicvine_api_key=SecretStr("cvk"),
        scheduler_enabled=False,
    )

    async def fake_cv(self, query: str, limit: int = 10):
        return [
            MetadataMatch(
                provider="comicvine",
                external_id="555",
                title=f"{query} Deluxe",
                media_type=MediaType.COMICS,
                year=2020,
            )
        ]

    monkeypatch.setattr(ComicVineClient, "search_volumes", fake_cv)

    with TestClient(create_app(settings)) as client:
        # Metadata search (comics via ComicVine)
        meta = client.get("/api/v1/metadata/search?query=Murder+Falcon&media_type=comics")
        assert meta.status_code == 200
        assert meta.json()[0]["external_id"] == "555"

        # Profile CRUD
        cp = client.post(
            "/api/v1/profiles",
            json={
                "id": "comics-custom",
                "name": "Comics Custom",
                "media_type": "comics",
                "allow_singles": False,
                "upgrade_mode": "notify",
                "preferred_language": "it",
                "min_size_bytes": 5_000_000,
                "custom_formats": [{"name": "hq", "pattern": "remastered", "score": 50}],
            },
        )
        assert cp.status_code == 201
        assert client.post(
            "/api/v1/profiles",
            json={"id": "comics-custom", "name": "Dup", "media_type": "comics"},
        ).status_code == 409

        # Partial PUT must preserve unset custom_formats / preferred_language / min_size_bytes
        up = client.put(
            "/api/v1/profiles/comics-custom",
            json={"name": "Comics Custom v2", "upgrade_mode": "auto", "min_seeders": 3},
        )
        assert up.status_code == 200
        up_json = up.json()
        assert up_json["name"] == "Comics Custom v2"
        assert up_json["preferred_language"] == "it"
        assert up_json["min_size_bytes"] == 5_000_000
        assert up_json["custom_formats"] == [{"name": "hq", "pattern": "remastered", "score": 50}]

        # Default profile cannot be deleted
        assert client.delete(f"/api/v1/profiles/{DEFAULT_COMICS_PROFILE_ID}").status_code == 409

        # Series PATCH
        s = client.post(
            "/api/v1/series",
            json={
                "title": "Patch Me",
                "media_type": "comics",
                "profile_id": "comics-custom",
            },
        ).json()
        # Cannot delete profile in use
        assert client.delete("/api/v1/profiles/comics-custom").status_code == 409

        patched = client.patch(
            f"/api/v1/series/{s['id']}",
            json={"status": "complete", "profile_id": DEFAULT_COMICS_PROFILE_ID},
        )
        assert patched.status_code == 200
        assert patched.json()["status"] == "complete"
        assert client.delete("/api/v1/profiles/comics-custom").status_code == 204

        # Scheduler status & manual trigger
        st = client.get("/api/v1/scheduler/status")
        assert st.status_code == 200 and st.json()["enabled"] is False
        assert client.post("/api/v1/scheduler/run/unknown").status_code == 400
        imp = client.post("/api/v1/scheduler/run/import")
        assert imp.status_code == 200 and imp.json()["imported"] == 0


def test_api_v030_system_downloads_discover_import_and_scan_all(tmp_path: Path) -> None:
    import zipfile

    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    (comics / "Existing Comic").mkdir(parents=True)
    with zipfile.ZipFile(comics / "Existing Comic" / "Vol 1.cbz", "w") as zf:
        zf.writestr("001.jpg", b"a" * 1_100_000)
    (manga / "kfx").mkdir(parents=True)  # ignored dir

    settings = GrimoirrSettings(
        db_path=tmp_path / "api_v030.db",
        comics_root=comics,
        manga_root=manga,
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        # System status ("doctor" view)
        sys_st = client.get("/api/v1/system/status")
        assert sys_st.status_code == 200
        body = sys_st.json()
        assert body["integrations"]["prowlarr"] is False
        assert any(p["name"] == "comics_root" and p["exists"] is True for p in body["paths"])

        # Unified downloads endpoint works even when unconfigured
        dl = client.get("/api/v1/downloads")
        assert dl.status_code == 200 and dl.json() == {"items": [], "errors": []}

        # Discover untracked folders (skips kfx)
        disc = client.get("/api/v1/library/discover")
        assert disc.status_code == 200
        assert disc.json() == [
            {"folder_name": "Existing Comic", "media_type": "comics", "archive_count": 1}
        ]

        # Bulk import discovered folder + verify owned_volumes on SeriesResponse
        imp = client.post(
            "/api/v1/library/import",
            json={
                "items": [
                    {
                        "folder_name": "Existing Comic",
                        "media_type": "comics",
                        "profile_id": DEFAULT_COMICS_PROFILE_ID,
                        "status": "complete",
                    }
                ]
            },
        )
        assert imp.status_code == 200
        assert imp.json()["added"] == ["Existing Comic"]
        assert imp.json()["volumes_added"] == 1

        series = client.get("/api/v1/series").json()
        assert series[0]["owned_volumes"] == 1

        # Scan all is idempotent
        scan_all = client.post("/api/v1/library/scan-all")
        assert scan_all.status_code == 200
        assert scan_all.json()["series_scanned"] == 1
        assert scan_all.json()["files_added"] == 0

        # Scoring preview with expected_title rejects mismatch
        pv = client.post(
            "/api/v1/scoring/preview",
            json={
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
                "expected_title": "Saga",
                "candidates": [
                    {
                        "title": "Other Book Omnibus (2024).cbz",
                        "protocol": "usenet",
                        "size_bytes": 50_000_000,
                    }
                ],
            },
        )
        assert pv.status_code == 200
        assert pv.json()[0]["accepted"] is False
        assert "title does not match series" in pv.json()[0]["rejection_reasons"]


def test_api_v040_basic_auth_profile_slug_and_clear_total_volumes(tmp_path: Path) -> None:
    from pydantic import SecretStr

    settings = GrimoirrSettings(
        db_path=tmp_path / "api_v040.db",
        auth_username="alice",
        auth_password=SecretStr("s3cr3t"),
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings), client=("127.0.0.1", 50000)) as client:
        assert client.get("/api/v1/health").status_code == 200
        # Browser root redirects to /login without Basic Auth popup
        root_resp = client.get("/", follow_redirects=False)
        assert root_resp.status_code == 303 and root_resp.headers["location"] == "/login"
        login_page = client.get("/login")
        assert login_page.status_code == 200 and "Sign in" in login_page.text
        # Protected API returns 401 without WWW-Authenticate Basic popup header
        unauth = client.get("/api/v1/series")
        assert unauth.status_code == 401
        assert "www-authenticate" not in {k.lower() for k in unauth.headers}
        # Form login rejects bad creds, handles non-ASCII cleanly, sets secure cookie on HTTPS
        assert (
            client.post(
                "/api/v1/auth/login", json={"username": "alice", "password": "wrong"}
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/v1/auth/login", json={"username": "àlice", "password": "ünicode"}
            ).status_code
            == 401
        )
        # Tampered session cookie returns 401, never 500
        assert (
            client.get(
                "/api/v1/series", headers={"Cookie": "grimoirr_session=bad.sig"}
            ).status_code
            == 401
        )
        # Proxy chain with https (rightmost proxy-appended value) sets Secure cookie flag
        https_login = client.post(
            "/api/v1/auth/login",
            json={"username": "alice", "password": "s3cr3t"},
            headers={"X-Forwarded-Proto": "http, https"},
        )
        assert https_login.status_code == 200
        set_cookie = https_login.headers.get("set-cookie", "").lower()
        assert "httponly" in set_cookie and "samesite=lax" in set_cookie and "secure" in set_cookie
        # Plain HTTP login stores non-Secure cookie usable by TestClient
        ok_login = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": "s3cr3t"}
        )
        assert ok_login.status_code == 200
        assert "grimoirr_session" in client.cookies
        assert client.get("/api/v1/series").status_code == 200
        assert client.get("/api/v1/auth/status").json() == {
            "enabled": True,
            "authenticated": True,
        }
        # Cookie-authenticated unsafe mutation without CSRF header is blocked
        assert client.post("/api/v1/auth/logout").status_code == 403
        # Logout with CSRF header clears cookie
        assert (
            client.post("/api/v1/auth/logout", headers={"X-Requested-With": "fetch"}).status_code
            == 200
        )
        assert client.get("/api/v1/series").status_code == 401
        # Basic Auth still works for scripts/curl
        auth = ("alice", "s3cr3t")
        assert client.get("/api/v1/series", auth=auth).status_code == 200
        # Defensive headers on /login
        assert login_page.headers.get("x-frame-options") == "DENY"
        assert login_page.headers.get("x-content-type-options") == "nosniff"
        # Rate limiting kicks in after repeated failed logins
        for _ in range(10):
            client.post(
                "/api/v1/auth/login",
                json={"username": "alice", "password": "nope"},
                headers={"X-Forwarded-For": "203.0.113.99"},
            )
        limited = client.post(
            "/api/v1/auth/login",
            json={"username": "alice", "password": "nope"},
            headers={"X-Forwarded-For": "203.0.113.99"},
        )
        assert limited.status_code == 429 and "retry-after" in limited.headers

        # Invalid profile ID with slash rejected with 422
        bad_prof = client.post(
            "/api/v1/profiles",
            auth=auth,
            json={"id": "bad/slug", "name": "Bad", "media_type": "comics"},
        )
        assert bad_prof.status_code == 422

        # Clearing total_volumes via explicit null works
        s = client.post(
            "/api/v1/series",
            auth=auth,
            json={
                "title": "Clear Me",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
                "total_volumes": 5,
            },
        ).json()
        assert s["total_volumes"] == 5
        cleared = client.patch(
            f"/api/v1/series/{s['id']}",
            auth=auth,
            json={"total_volumes": None},
        )
        assert cleared.status_code == 200 and cleared.json()["total_volumes"] is None

        # Telegram test returns 503 when unconfigured
        assert client.post("/api/v1/notifications/test", auth=auth).status_code == 503


def test_api_series_cover_extraction_and_404(tmp_path: Path) -> None:
    import zipfile

    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    (comics / "Cover Book").mkdir(parents=True)
    with zipfile.ZipFile(comics / "Cover Book" / "v01.cbz", "w") as zf:
        zf.writestr("__MACOSX/._001.jpg", b"junk")
        zf.writestr("002.jpg", b"\xff\xd8\xff\xe0page2")
        zf.writestr("001.jpg", b"\xff\xd8\xff\xe0fakejpeg")
    (comics / "Empty Book").mkdir(parents=True)

    settings = GrimoirrSettings(
        db_path=tmp_path / "cover.db",
        comics_root=comics,
        manga_root=manga,
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        s1 = client.post(
            "/api/v1/series",
            json={
                "title": "Cover Book",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
            },
        ).json()
        s2 = client.post(
            "/api/v1/series",
            json={
                "title": "Empty Book",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
            },
        ).json()

        cov = client.get(f"/api/v1/series/{s1['id']}/cover")
        assert cov.status_code == 200
        assert cov.headers["content-type"] == "image/jpeg"
        assert cov.content.startswith(b"\xff\xd8\xff\xe0")
        assert client.get(f"/api/v1/series/{s2['id']}/cover").status_code == 404
        assert client.get("/api/v1/series/9999/cover").status_code == 404


def test_api_series_detail_monitor_and_delete_volume(tmp_path: Path) -> None:
    import zipfile

    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    sdir = manga / "DemoManga"
    sdir.mkdir(parents=True)
    vol1 = sdir / "DemoManga v01 (2024).cbz"
    omni = sdir / "DemoManga Complete Omnibus (2024).cbz"
    outside = tmp_path / "outside.cbz"
    outside.write_bytes(b"keep-me")
    link = sdir / "DemoManga v03 (2024).cbz"
    link.symlink_to(outside)

    for p in (vol1, omni):
        with zipfile.ZipFile(p, "w") as zf:
            zf.writestr("001.jpg", b"\xff\xd8\xff\xe0" + b"x" * 1_050_000)

    settings = GrimoirrSettings(
        db_path=tmp_path / "detail.db",
        comics_root=comics,
        manga_root=manga,
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        s = client.post(
            "/api/v1/series",
            json={
                "title": "DemoManga",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "total_volumes": 3,
            },
        ).json()
        sid = s["id"]
        assert client.post(f"/api/v1/series/{sid}/scan").status_code == 200

        detail = client.get(f"/api/v1/series/{sid}")
        assert detail.status_code == 200
        body = detail.json()
        assert body["series"]["id"] == sid
        assert len(body["volumes"]) == 3
        assert body["volumes"][0]["owned"] is True
        assert body["volumes"][0]["monitored"] is True
        assert body["volumes"][1]["owned"] is False
        assert body["volumes"][1]["monitored"] is True
        assert len(body["unnumbered_files"]) == 1
        assert body["unnumbered_files"][0]["filename"] == omni.name

        # Toggle volume 2 monitoring off and verify persistence
        tog = client.patch(
            f"/api/v1/series/{sid}/volumes/2/monitor",
            json={"monitored": False},
        )
        assert tog.status_code == 200 and tog.json()["monitored"] is False
        after_tog = client.get(f"/api/v1/series/{sid}").json()
        assert after_tog["volumes"][1]["monitored"] is False

        # Wrong series/volume -> 404
        assert client.delete(f"/api/v1/series/{sid}/volumes/9999").status_code == 404
        assert client.get("/api/v1/series/9999").status_code == 404

        # Symlink target must be rejected with 422 without deleting outside file
        from grimoirr.models import OwnedVolume

        bad_vol = client.app.state.repo.add_owned_volume(
            OwnedVolume(
                series_id=sid,
                volume_label="v03",
                filename=link.name,
                size_bytes=7,
            )
        )
        sym_del = client.delete(f"/api/v1/series/{sid}/volumes/{bad_vol.id}")
        assert sym_del.status_code == 422
        assert outside.exists()

        # Delete owned vol 1 removes file from disk and DB row
        vol1_id = body["volumes"][0]["files"][0]["id"]
        assert vol1.exists()
        rem = client.delete(f"/api/v1/series/{sid}/volumes/{vol1_id}?delete_file=true")
        assert rem.status_code == 204
        assert not vol1.exists()
        after_del = client.get(f"/api/v1/series/{sid}").json()
        assert after_del["volumes"][0]["owned"] is False
        assert after_del["volumes"][0]["files"] == []


def test_series_detail_splits_volumes_singles_and_other(tmp_path: Path) -> None:
    import zipfile

    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    s_dir = manga / "DemoSplit"
    s_dir.mkdir(parents=True)
    files = [
        "DemoSplit v01 (2023).cbz",
        "DemoSplit Volume 02 Issue 001 (2024).cbz",
        "DemoSplit 060 (2025) (Digital).cbz",
        "DemoSplit 059.5 (2025) (Digital).cbz",
        "DemoSplit 059.2 (2025) (Digital).cbz",
        "DemoSplit 059.1 (2024) (Digital).cbz",
        "DemoSplit 059.05 (2024) (Digital).cbz",
        "DemoSplit 059.0 (2024) (Digital).cbz",
        "DemoSplit 059 (2024) (Digital).cbz",
        "DemoSplit Compendium (2025).cbz",
    ]
    for name in files:
        with zipfile.ZipFile(s_dir / name, "w") as zf:
            zf.writestr("001.jpg", b"\xff\xd8\xff\xe0" + b"x" * 1_050_000)

    settings = GrimoirrSettings(
        db_path=tmp_path / "split.db",
        comics_root=comics,
        manga_root=manga,
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        s = client.post(
            "/api/v1/series",
            json={
                "title": "DemoSplit",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        sid = s["id"]
        assert client.post(f"/api/v1/series/{sid}/scan").status_code == 200

        body = client.get(f"/api/v1/series/{sid}").json()
        assert [v["volume_number"] for v in body["volumes"] if v["owned"]] == [1]
        assert [it["issue_number"] for it in body["singles"]] == [
            "1",
            "59",
            "59.0",
            "59.05",
            "59.1",
            "59.2",
            "59.5",
            "60",
        ]
        assert [f["filename"] for f in body["unnumbered_files"]] == [
            "DemoSplit Compendium (2025).cbz"
        ]

        # Simulate stale DB edition_tier='unknown' for a decimal chapter; re-scan updates it
        from sqlalchemy import text

        with client.app.state.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE owned_volumes SET edition_tier='unknown' "
                    "WHERE series_id=:sid AND filename='DemoSplit 059.1 (2024) (Digital).cbz'"
                ),
                {"sid": sid},
            )
        # Before re-scan, API still reflects effective single_issue tier
        pre = client.get(f"/api/v1/series/{sid}").json()
        pre_591 = next(it for it in pre["singles"] if it["issue_number"] == "59.1")
        assert pre_591["file"]["edition_tier"] == "single_issue"
        # Re-scan persists updated tier without counting it as newly added
        scan2 = client.post(f"/api/v1/series/{sid}/scan").json()
        assert scan2["added_files"] == 0
        with client.app.state.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT edition_tier FROM owned_volumes "
                    "WHERE series_id=:sid AND filename='DemoSplit 059.1 (2024) (Digital).cbz'"
                ),
                {"sid": sid},
            ).fetchone()
            assert row is not None and row[0] == "single_issue"


def test_api_scheduler_job_and_settings_toggles_and_symlink_dir_block(tmp_path: Path) -> None:
    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    other = tmp_path / "other"
    other.mkdir()
    manga.mkdir()
    (manga / "LinkedSeries").symlink_to(other)
    victim = other / "victim.cbz"
    victim.write_bytes(b"keep")

    settings = GrimoirrSettings(
        db_path=tmp_path / "sched_ui.db",
        comics_root=comics,
        manga_root=manga,
        scheduler_enabled=True,
    )
    with TestClient(create_app(settings)) as client:
        # Per-job toggle persists
        dis = client.patch("/api/v1/scheduler/jobs/search", json={"enabled": False})
        assert dis.status_code == 200 and dis.json()["enabled"] is False
        bad = client.patch("/api/v1/scheduler/jobs/bogus", json={"enabled": False})
        assert bad.status_code == 400
        st = client.get("/api/v1/scheduler/status").json()
        search_job = next(j for j in st["jobs"] if j["name"] == "search")
        assert search_job["enabled"] is False
        assert st["remove_completed_torrents"] is False

        # Auto-remove completed torrents toggle persists
        upd = client.patch(
            "/api/v1/scheduler/settings", json={"remove_completed_torrents": True}
        )
        assert upd.status_code == 200 and upd.json()["remove_completed_torrents"] is True

        # Symlinked series directory is rejected with 422
        from grimoirr.models import OwnedVolume

        s = client.post(
            "/api/v1/series",
            json={
                "title": "LinkedSeries",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        vol = client.app.state.repo.add_owned_volume(
            OwnedVolume(
                series_id=s["id"],
                volume_label="v01",
                filename="victim.cbz",
                size_bytes=4,
            )
        )
        resp = client.delete(f"/api/v1/series/{s['id']}/volumes/{vol.id}")
        assert resp.status_code == 422
        assert victim.exists()


def test_api_refresh_series_metadata(tmp_path: Path, monkeypatch) -> None:
    from grimoirr.models import MediaType, MetadataMatch

    async def fake_search_manga(self, query: str):
        return [
            MetadataMatch(
                provider="anilist",
                external_id="42",
                title=query,
                media_type=MediaType.MANGA,
                year=2003,
                start_year=2003,
                end_year=2011,
                volume_count=15,
                status="FINISHED",
                publication_status="FINISHED",
                synopsis="A psychological manga about trepanation.",
                authors="Hideo Yamamoto",
                genres="Drama, Horror, Psychological",
                cover_url="https://example.com/cover.jpg",
            )
        ]

    monkeypatch.setattr(
        "grimoirr.adapters.anilist.AniListClient.search_manga",
        fake_search_manga,
    )

    settings = GrimoirrSettings(
        db_path=tmp_path / "meta.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        assert client.post("/api/v1/series/9999/metadata/refresh").status_code == 404
        s = client.post(
            "/api/v1/series",
            json={
                "title": "Homunculus",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        ref = client.post(f"/api/v1/series/{s['id']}/metadata/refresh")
        assert ref.status_code == 200
        body = ref.json()
        assert body["authors"] == "Hideo Yamamoto"
        assert body["start_year"] == 2003
        assert body["end_year"] == 2011
        assert body["publication_status"] == "FINISHED"
        assert body["genres"] == "Drama, Horror, Psychological"
        assert body["synopsis"] == "A psychological manga about trepanation."
        assert body["total_volumes"] == 15
        assert body["external_provider"] == "anilist"
        assert body["external_id"] == "42"

        detail = client.get(f"/api/v1/series/{s['id']}").json()
        assert detail["series"]["authors"] == "Hideo Yamamoto"


def test_api_system_config_get_patch_and_persist(tmp_path: Path) -> None:
    db_file = tmp_path / "cfg.db"
    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    new_comics = tmp_path / "new_comics"
    new_comics.mkdir()

    settings = GrimoirrSettings(
        db_path=db_file,
        comics_root=comics,
        manga_root=manga,
        prowlarr_url="http://prowlarr.local:9696",
        prowlarr_api_key="SECRET-KEY-123",
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        raw = client.get("/api/v1/system/config")
        assert raw.status_code == 200
        assert "SECRET-KEY-123" not in raw.text
        data = raw.json()
        assert data["prowlarr_url"] == "http://prowlarr.local:9696"
        assert data["has_prowlarr_api_key"] is True
        assert data["has_komga_api_key"] is False

        # Reject invalid URL scheme
        bad = client.patch("/api/v1/system/config", json={"komga_url": "javascript:alert(1)"})
        assert bad.status_code == 422

        # Update URL, path, and secret; blank prowlarr_api_key preserves existing secret
        upd = client.patch(
            "/api/v1/system/config",
            json={
                "prowlarr_api_key": "",
                "komga_url": "http://komga.local:25600",
                "komga_api_key": "KOMGA-NEW-SECRET",
                "comics_root": str(new_comics),
                "sabnzbd_verify_ssl": False,
            },
        )
        assert upd.status_code == 200
        assert "KOMGA-NEW-SECRET" not in upd.text
        ub = upd.json()
        assert ub["has_prowlarr_api_key"] is True
        assert ub["has_komga_api_key"] is True
        assert ub["komga_url"] == "http://komga.local:25600"
        assert ub["comics_root"] == str(new_comics)
        assert ub["sabnzbd_verify_ssl"] is False

    # Verify persistence across a fresh app restart with empty env settings
    fresh = GrimoirrSettings(
        db_path=db_file,
        comics_root=comics,
        manga_root=manga,
        scheduler_enabled=False,
    )
    with TestClient(create_app(fresh)) as client:
        reloaded = client.get("/api/v1/system/config").json()
        assert reloaded["komga_url"] == "http://komga.local:25600"
        assert reloaded["has_komga_api_key"] is True
        assert reloaded["comics_root"] == str(new_comics)
        assert reloaded["sabnzbd_verify_ssl"] is False


def test_api_search_series_by_volume(tmp_path: Path, monkeypatch) -> None:
    from grimoirr.models import ReleaseCandidate, ReleaseProtocol

    queries: list[str] = []

    async def fake_search(self, query: str, **_kwargs):
        queries.append(query)
        return [
            ReleaseCandidate(
                title="VolTest v01 (2024) (Digital).cbz",
                protocol=ReleaseProtocol.USENET,
                guid="v1",
                indexer_id=1,
                size_bytes=200_000_000,
            ),
            ReleaseCandidate(
                title="VolTest v02 (2024) (Digital).cbz",
                protocol=ReleaseProtocol.USENET,
                guid="v2",
                indexer_id=1,
                size_bytes=200_000_000,
            ),
        ]

    monkeypatch.setattr("grimoirr.adapters.prowlarr.ProwlarrClient.search", fake_search)

    settings = GrimoirrSettings(
        db_path=tmp_path / "volsearch.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        prowlarr_url="http://prowlarr.local:9696",
        prowlarr_api_key="pk",
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        s = client.post(
            "/api/v1/series",
            json={
                "title": "VolTest",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        resp = client.post(f"/api/v1/series/{s['id']}/search?volume=2")
        assert resp.status_code == 200
        assert queries[0] == "VolTest v02"
        items = resp.json()
        assert len(items) == 1
        assert items[0]["candidate"]["guid"] == "v2"


def test_api_config_security_and_metadata_preserve(tmp_path: Path, monkeypatch) -> None:
    from grimoirr.models import MediaType, MetadataMatch

    settings = GrimoirrSettings(
        db_path=tmp_path / "sec.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        prowlarr_url="http://prowlarr.local:9696",
        prowlarr_api_key="pk-secret",
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        # Reject system root path and subdirectory
        r_sys = client.patch("/api/v1/system/config", json={"comics_root": "/etc"})
        assert r_sys.status_code == 422
        r_sub = client.patch("/api/v1/system/config", json={"comics_root": "/etc/cron.d"})
        assert r_sub.status_code == 422
        # Reject relative path and malformed port
        r_rel = client.patch("/api/v1/system/config", json={"comics_root": "media/c"})
        assert r_rel.status_code == 422
        r_port = client.patch("/api/v1/system/config", json={"komga_url": "http://host:99999"})
        assert r_port.status_code == 422
        # Reject link-local / metadata IP and embedded URL credentials
        assert (
            client.patch(
                "/api/v1/system/config", json={"komga_url": "http://169.254.169.254/latest"}
            ).status_code
            == 422
        )
        assert (
            client.patch(
                "/api/v1/system/config", json={"komga_url": "http://u:p@komga.local:25600"}
            ).status_code
            == 422
        )
        # Reject repointing URL origin while existing secret is stored and no new secret supplied
        repoint = client.patch(
            "/api/v1/system/config",
            json={"prowlarr_url": "http://evil.example:9696"},
        )
        assert repoint.status_code == 422

        # refresh_series_metadata must NOT wipe fields with None
        async def fake_partial(self, query: str):
            return [
                MetadataMatch(
                    provider="comicvine",
                    external_id="99",
                    title=query,
                    media_type=MediaType.COMICS,
                    publisher="Image",
                    synopsis=None,
                )
            ]

        monkeypatch.setattr(
            "grimoirr.adapters.comicvine.ComicVineClient.search_volumes",
            fake_partial,
        )

        async def fake_cv_by_id(self, volume_id: str):
            return None

        monkeypatch.setattr(
            "grimoirr.adapters.comicvine.ComicVineClient.get_volume_by_id",
            fake_cv_by_id,
        )
        from pydantic import SecretStr

        settings.comicvine_api_key = SecretStr("cv-key")
        s = client.post(
            "/api/v1/series",
            json={
                "title": "KeepFields",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
                "synopsis": "Existing synopsis",
                "external_provider": "comicvine",
                "external_id": "99",
            },
        ).json()
        ref = client.post(f"/api/v1/series/{s['id']}/metadata/refresh")
        assert ref.status_code == 200
        assert ref.json()["publisher"] == "Image"
        assert ref.json()["synopsis"] == "Existing synopsis"


def test_contextual_and_bulk_metadata_refresh_and_brand_link(
    tmp_path: Path, monkeypatch
) -> None:
    import time

    from grimoirr.models import MediaType, MetadataMatch

    calls: list[str] = []

    async def fake_anilist_search(self, query: str) -> list[MetadataMatch]:
        calls.append(f"anilist:{query}")
        return [
            MetadataMatch(
                provider="anilist",
                external_id="101",
                title=query,
                media_type=MediaType.MANGA,
                synopsis="Auto-populated synopsis",
                authors="Test Author",
                cover_url="https://cdn.example.com/cover.jpg",
                volume_count=12,
                start_year=2020,
                publication_status="RELEASING",
            )
        ]

    monkeypatch.setattr(
        "grimoirr.adapters.anilist.AniListClient.search_manga",
        fake_anilist_search,
    )

    async def fake_al_by_id(self, media_id: int):
        return None

    monkeypatch.setattr(
        "grimoirr.adapters.anilist.AniListClient.get_manga_by_id",
        fake_al_by_id,
    )

    settings = GrimoirrSettings(
        db_path=tmp_path / "meta.db",
        auto_refresh_metadata=True,
        metadata_refresh_delay_seconds=0.0,
    )
    with TestClient(create_app(settings)) as client:
        # Brand home link and search modal exist in index.html
        page = client.get("/")
        assert page.status_code == 200
        assert 'id="brand-home-link"' in page.text
        assert 'id="search-modal"' in page.text

        # Manual add without metadata triggers contextual refresh
        manual = client.post(
            "/api/v1/series",
            json={
                "title": "Auto Meta Manga",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        )
        assert manual.status_code == 201
        data = manual.json()
        assert data["external_id"] == "101"
        assert data["synopsis"] == "Auto-populated synopsis"
        assert data["authors"] == "Test Author"
        assert data["cover_url"] == "https://cdn.example.com/cover.jpg"
        assert calls == ["anilist:Auto Meta Manga"]

        # Adding with complete metadata skips provider lookup
        calls.clear()
        linked = client.post(
            "/api/v1/series",
            json={
                "title": "Already Linked",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "external_provider": "anilist",
                "external_id": "101",
                "synopsis": "Existing synopsis",
                "authors": "Existing Author",
                "genres": "Action",
            },
        )
        assert linked.status_code == 201
        linked_id = linked.json()["id"]
        assert calls == []

        # Bulk refresh-all updates missing entries
        res = client.post("/api/v1/metadata/refresh-all?only_missing=false")
        assert res.status_code == 200
        assert res.json() == {"queued": 2, "already_running": False}

        # Allow background task to finish
        for _ in range(20):
            detail = client.get(f"/api/v1/series/{linked_id}")
            if detail.status_code == 200 and detail.json()["series"]["synopsis"]:
                break
            time.sleep(0.05)

        final = client.get(f"/api/v1/series/{linked_id}").json()["series"]
        assert final["synopsis"] == "Auto-populated synopsis"
        assert final["authors"] == "Test Author"


def test_diacritic_fallback_429_propagation_and_cover_ssd_cache(
    tmp_path: Path, monkeypatch
) -> None:
    import zipfile

    from grimoirr.models import MediaType, MetadataMatch, MetadataRateLimitError

    queries: list[str] = []

    async def fake_search_fallback(self, query: str) -> list[MetadataMatch]:
        queries.append(query)
        if "ä" in query:
            return []
        return [
            MetadataMatch(
                provider="anilist",
                external_id="404",
                title="Nausicaa of the Valley of the Wind",
                media_type=MediaType.MANGA,
                synopsis="Post-apocalyptic epic",
            )
        ]

    monkeypatch.setattr(
        "grimoirr.adapters.anilist.AniListClient.search_manga",
        fake_search_fallback,
    )
    manga_root = tmp_path / "manga"
    series_dir = manga_root / "Nausicaä of the Valley of the Wind"
    series_dir.mkdir(parents=True)
    with zipfile.ZipFile(series_dir / "Vol 01.cbz", "w") as zf:
        zf.writestr("001.jpg", b"\xff\xd8\xff\xe0" + b"imgdata")

    settings = GrimoirrSettings(
        db_path=tmp_path / "v017.db",
        comics_root=tmp_path / "comics",
        manga_root=manga_root,
        auto_refresh_metadata=False,
    )
    with TestClient(create_app(settings)) as client:
        s = client.post(
            "/api/v1/series",
            json={
                "title": "Nausicaä of the Valley of the Wind",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        sid = s["id"]
        ref = client.post(f"/api/v1/series/{sid}/metadata/refresh")
        assert ref.status_code == 200
        assert ref.json()["external_id"] == "404"
        assert "Nausicaa of the Valley of the Wind" in queries

        # Cover extraction populates SSD cache
        c1 = client.get(f"/api/v1/series/{sid}/cover")
        assert c1.status_code == 200
        cached_file = tmp_path / "covers" / f"{sid}.jpg"
        assert cached_file.is_file()
        # Removing original CBZ still serves from SSD cache
        (series_dir / "Vol 01.cbz").unlink()
        c2 = client.get(f"/api/v1/series/{sid}/cover")
        assert c2.status_code == 200
        assert c2.content == c1.content

        # HTTP 429 propagated cleanly with Retry-After header
        async def fake_429(self, query: str):
            raise MetadataRateLimitError("AniList", retry_after=15.0)

        monkeypatch.setattr(
            "grimoirr.adapters.anilist.AniListClient.search_manga",
            fake_429,
        )
        r429 = client.get("/api/v1/metadata/search?query=test&media_type=manga")
        assert r429.status_code == 429
        assert r429.headers.get("retry-after") == "15"

        # Cached /system/status path check
        st1 = client.get("/api/v1/system/status")
        assert st1.status_code == 200
        assert any(p["name"] == "manga_root" and p["exists"] for p in st1.json()["paths"])


def test_history_blocklist_pagination_utc_and_v018_ui(tmp_path: Path) -> None:
    from grimoirr.models import ReleaseProtocol

    settings = GrimoirrSettings(db_path=tmp_path / "pg.db")
    with TestClient(create_app(settings)) as client:
        page = client.get("/")
        assert page.status_code == 200
        for marker in (
            'id="settings-modal"',
            'id="tab-btn-history-imports"',
            'id="tab-btn-history-blocklist"',
        ):
            assert marker in page.text

        s = client.post(
            "/api/v1/series",
            json={
                "title": "Paginated",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        repo = client.app.state.repo
        for i in range(3):
            repo.add_import_history(s["id"], f"v0{i+1}.cbz", 1_000_000, 500 + i)
            repo.add_blocklist_entry(
                f"bad-{i}", ReleaseProtocol.USENET, "corrupt", series_id=s["id"]
            )

        h = client.get("/api/v1/history?limit=1&offset=1")
        assert h.status_code == 200
        assert h.headers.get("x-total-count") == "3"
        h_rows = h.json()
        assert len(h_rows) == 1
        assert h_rows[0]["imported_at"].endswith(("Z", "+00:00"))

        b = client.get("/api/v1/blocklist?limit=1&offset=1")
        assert b.status_code == 200
        assert b.headers.get("x-total-count") == "3"
        b_rows = b.json()
        assert len(b_rows) == 1
        assert b_rows[0]["created_at"].endswith(("Z", "+00:00"))


def test_bulk_monitor_and_bulk_delete_volumes(tmp_path: Path) -> None:
    from grimoirr.models import ArchiveFormat, EditionTier, OwnedVolume

    manga_root = tmp_path / "manga"
    series_dir = manga_root / "BulkSeries"
    series_dir.mkdir(parents=True)
    f1 = series_dir / "BulkSeries v01.cbz"
    f2 = series_dir / "BulkSeries v02.cbz"
    f1.write_bytes(b"PK\x03\x04" + b"a" * 100)
    f2.write_bytes(b"PK\x03\x04" + b"b" * 100)

    settings = GrimoirrSettings(
        db_path=tmp_path / "bulk.db",
        comics_root=tmp_path / "comics",
        manga_root=manga_root,
    )
    with TestClient(create_app(settings)) as client:
        s = client.post(
            "/api/v1/series",
            json={
                "title": "BulkSeries",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "total_volumes": 3,
            },
        ).json()
        sid = s["id"]
        repo = client.app.state.repo
        v1 = repo.add_owned_volume(
            OwnedVolume(
                series_id=sid,
                volume_label="v01",
                filename=f1.name,
                archive_format=ArchiveFormat.CBZ,
                edition_tier=EditionTier.VOLUME,
                size_bytes=f1.stat().st_size,
            )
        )
        v2 = repo.add_owned_volume(
            OwnedVolume(
                series_id=sid,
                volume_label="v02",
                filename=f2.name,
                archive_format=ArchiveFormat.CBZ,
                edition_tier=EditionTier.VOLUME,
                size_bytes=f2.stat().st_size,
            )
        )

        # Bulk monitor validation & success
        bad_mon = client.post(
            f"/api/v1/series/{sid}/volumes/bulk-monitor",
            json={"volume_numbers": [0], "monitored": False},
        )
        assert bad_mon.status_code == 422

        mon = client.post(
            f"/api/v1/series/{sid}/volumes/bulk-monitor",
            json={"volume_numbers": [1, 3], "monitored": False},
        )
        assert mon.status_code == 200
        assert mon.json() == {"updated": 2, "monitored": False}
        detail = client.get(f"/api/v1/series/{sid}").json()
        by_num = {v["volume_number"]: v["monitored"] for v in detail["volumes"]}
        assert by_num[1] is False
        assert by_num[2] is True
        assert by_num[3] is False

        # Bulk delete removes both DB records and files from disk
        bdel = client.post(
            f"/api/v1/series/{sid}/volumes/bulk-delete",
            json={"volume_ids": [v1.id, v2.id, 99999], "delete_file": True},
        )
        assert bdel.status_code == 200
        assert bdel.json() == {"deleted": 2, "not_found": 1}
        assert not f1.exists()
        assert not f2.exists()
        assert client.get(f"/api/v1/series/{sid}/volumes").json() == []


def test_cjk_title_variants_and_folder_rename_cover_invalidation(tmp_path: Path) -> None:
    from grimoirr.api.routes import cover_cache
    from grimoirr.services import MetadataRefreshService

    # Combining diacritics stripped while CJK characters are preserved
    assert "Nausicaa of the Valley of the Wind" in MetadataRefreshService.title_search_variants(
        "Nausicaä of the Valley of the Wind"
    )
    cjk_variants = MetadataRefreshService.title_search_variants("名探偵コナン 2024")
    assert cjk_variants[0] == "名探偵コナン 2024"
    assert "2024" not in cjk_variants

    # Renaming folder_name clears negative cover cache entry
    settings = GrimoirrSettings(
        db_path=tmp_path / "rename.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
    )
    with TestClient(create_app(settings)) as client:
        s = client.post(
            "/api/v1/series",
            json={
                "title": "RenameMe",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        sid = s["id"]
        assert client.get(f"/api/v1/series/{sid}/cover").status_code == 404
        assert (str(settings.db_path), sid) in cover_cache.missing_cache
        client.patch(f"/api/v1/series/{sid}", json={"folder_name": "RenameMe New"})
        assert (str(settings.db_path), sid) not in cover_cache.missing_cache


def test_singles_policy_scheduler_and_profile_update(tmp_path: Path) -> None:
    import asyncio

    from grimoirr.models import OwnedVolume, ReleaseCandidate, ReleaseProtocol, SinglesPolicy

    settings = GrimoirrSettings(
        db_path=tmp_path / "singles_sched.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
    )

    class _FakeProwlarr:
        def __init__(self, items: list[ReleaseCandidate]) -> None:
            self._items = items
            self.grabbed: list[str] = []

        async def search(self, query: str, **_kwargs) -> list[ReleaseCandidate]:
            return list(self._items)

        async def grab(self, candidate: ReleaseCandidate) -> None:
            self.grabbed.append(candidate.title)

    with TestClient(create_app(settings)) as client:
        # Update manga profile to MANUAL: allows singles in search, never auto-grabs
        resp = client.put(
            f"/api/v1/profiles/{DEFAULT_MANGA_PROFILE_ID}",
            json={"name": "Manga Manual Singles", "singles_policy": "manual"},
        )
        assert resp.status_code == 200
        assert resp.json()["singles_policy"] == "manual"
        assert resp.json()["allow_singles"] is True

        s = client.post(
            "/api/v1/series",
            json={
                "title": "AutoSingle",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        sid = s["id"]

        fake_manual = _FakeProwlarr(
            [
                ReleaseCandidate(
                    title="AutoSingle 010 (2024) (Digital).cbz",
                    protocol=ReleaseProtocol.USENET,
                    indexer_id=1,
                    guid="g10",
                    size_bytes=20_000_000,
                )
            ]
        )
        res_manual = asyncio.run(
            client.app.state.scheduler.run_wanted_search(prowlarr_client=fake_manual)
        )
        assert res_manual["grabbed"] == []
        assert fake_manual.grabbed == []

        # Switch profile to AUTO: grabs unowned single when 0 volumes owned
        resp2 = client.put(
            f"/api/v1/profiles/{DEFAULT_MANGA_PROFILE_ID}",
            json={"name": "Manga Auto Singles", "singles_policy": "auto"},
        )
        assert resp2.status_code == 200
        assert resp2.json()["singles_policy"] == "auto"

        fake_auto = _FakeProwlarr(
            [
                ReleaseCandidate(
                    title="AutoSingle 010 (2024) (Digital).cbz",
                    protocol=ReleaseProtocol.USENET,
                    indexer_id=1,
                    guid="g10",
                    size_bytes=20_000_000,
                )
            ]
        )
        res_auto = asyncio.run(
            client.app.state.scheduler.run_wanted_search(prowlarr_client=fake_auto)
        )
        assert res_auto["grabbed"] == ["AutoSingle 010 (2024) (Digital).cbz"]

        # Reset series to wanted and add Vol 1 + Single 10; backfill guard skips <= 10 and grabs 11
        client.patch(f"/api/v1/series/{sid}", json={"status": "wanted"})
        client.app.state.repo.add_owned_volume(
            OwnedVolume(
                series_id=sid,
                volume_label="v01",
                filename="AutoSingle v01 (2023).cbz",
                size_bytes=80_000_000,
            )
        )
        client.app.state.repo.add_owned_volume(
            OwnedVolume(
                series_id=sid,
                volume_label="single",
                filename="AutoSingle 010 (2024) (Digital).cbz",
                size_bytes=20_000_000,
            )
        )
        fake_guard = _FakeProwlarr(
            [
                ReleaseCandidate(
                    title="AutoSingle 005 (2023) (Digital).cbz",
                    protocol=ReleaseProtocol.USENET,
                    indexer_id=1,
                    guid="g5",
                    size_bytes=20_000_000,
                ),
                ReleaseCandidate(
                    title="AutoSingle 010 (2024) (Digital).cbz",
                    protocol=ReleaseProtocol.USENET,
                    indexer_id=1,
                    guid="g10",
                    size_bytes=20_000_000,
                ),
                ReleaseCandidate(
                    title="AutoSingle 011 (2024) (Digital).cbz",
                    protocol=ReleaseProtocol.USENET,
                    indexer_id=1,
                    guid="g11",
                    size_bytes=20_000_000,
                ),
            ]
        )
        res_guard = asyncio.run(
            client.app.state.scheduler.run_wanted_search(prowlarr_client=fake_guard)
        )
        assert res_guard["grabbed"] == ["AutoSingle 011 (2024) (Digital).cbz"]
        assert client.app.state.repo.get_profile(DEFAULT_MANGA_PROFILE_ID).singles_policy == (
            SinglesPolicy.AUTO
        )

        # Explicit singles_policy: null must not 500 or downgrade auto -> manual
        resp_null = client.put(
            f"/api/v1/profiles/{DEFAULT_MANGA_PROFILE_ID}",
            json={"name": "Manga Auto Singles", "singles_policy": None},
        )
        assert resp_null.status_code == 200
        assert resp_null.json()["singles_policy"] == "auto"

        # Unnumbered collected edition (Compendium) also activates backfill guard
        s2 = client.post(
            "/api/v1/series",
            json={
                "title": "OmniOnly",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        client.app.state.repo.add_owned_volume(
            OwnedVolume(
                series_id=s2["id"],
                volume_label="compendium",
                filename="OmniOnly Compendium (2024).cbz",
                size_bytes=500_000_000,
            )
        )
        fake_omni = _FakeProwlarr(
            [
                ReleaseCandidate(
                    title="OmniOnly 001 (2023) (Digital).cbz",
                    protocol=ReleaseProtocol.USENET,
                    indexer_id=1,
                    guid="g_omni_1",
                    size_bytes=20_000_000,
                )
            ]
        )
        res_omni = asyncio.run(
            client.app.state.scheduler.run_wanted_search(prowlarr_client=fake_omni)
        )
        assert res_omni["grabbed"] == []

        # Legacy allow_singles: true without singles_policy preserves AUTO
        resp_legacy = client.put(
            f"/api/v1/profiles/{DEFAULT_MANGA_PROFILE_ID}",
            json={"name": "Manga Auto Singles", "allow_singles": True},
        )
        assert resp_legacy.status_code == 200
        assert resp_legacy.json()["singles_policy"] == "auto"

        # _update_status_after_import ignores singles when checking total_volumes
        s3 = client.post(
            "/api/v1/series",
            json={
                "title": "StatusCheck",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "total_volumes": 2,
            },
        ).json()
        for i in (1, 2):
            client.app.state.repo.add_owned_volume(
                OwnedVolume(
                    series_id=s3["id"],
                    volume_label="single",
                    filename=f"StatusCheck 00{i} (2024).cbz",
                    size_bytes=20_000_000,
                )
            )
        client.app.state.scheduler._update_status_after_import(
            client.app.state.repo.get_series(s3["id"])
        )
        assert client.app.state.repo.get_series(s3["id"]).status == "wanted"

        # Unnumbered omnibus is still grabbed under UPGRADE OFF when only singles are owned
        client.put(
            f"/api/v1/profiles/{DEFAULT_MANGA_PROFILE_ID}",
            json={"name": "Manga Auto Singles", "singles_policy": "auto", "upgrade_mode": "off"},
        )
        fake_omnibus_upgrade = _FakeProwlarr(
            [
                ReleaseCandidate(
                    title="StatusCheck Omnibus (2025) (Digital).cbz",
                    protocol=ReleaseProtocol.USENET,
                    indexer_id=1,
                    guid="g_status_omni",
                    size_bytes=500_000_000,
                )
            ]
        )
        res_up = asyncio.run(
            client.app.state.scheduler.run_wanted_search(prowlarr_client=fake_omnibus_upgrade)
        )
        assert res_up["grabbed"] == ["StatusCheck Omnibus (2025) (Digital).cbz"]


def test_delete_series_optional_delete_files(tmp_path: Path) -> None:
    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    outside = tmp_path / "outside"
    comics.mkdir()
    manga.mkdir()
    outside.mkdir()
    (outside / "keep.cbz").write_bytes(b"keep")

    settings = GrimoirrSettings(
        db_path=tmp_path / "del_series.db",
        comics_root=comics,
        manga_root=manga,
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        # 1. Default delete_files=false keeps folder on disk
        s1_dir = manga / "KeepMe"
        s1_dir.mkdir()
        (s1_dir / "KeepMe v01.cbz").write_bytes(b"data")
        s1 = client.post(
            "/api/v1/series",
            json={
                "title": "KeepMe",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        assert client.delete(f"/api/v1/series/{s1['id']}").status_code == 204
        assert s1_dir.exists()

        # 2. delete_files=true removes folder & files on disk
        s2_dir = manga / "DeleteMe"
        s2_dir.mkdir()
        (s2_dir / "DeleteMe v01.cbz").write_bytes(b"data")
        s2 = client.post(
            "/api/v1/series",
            json={
                "title": "DeleteMe",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        assert client.delete(f"/api/v1/series/{s2['id']}?delete_files=true").status_code == 204
        assert not s2_dir.exists()

        # 3. Symlinked series dir returns 422 and preserves outside target
        link_dir = manga / "LinkMe"
        link_dir.symlink_to(outside)
        s3 = client.post(
            "/api/v1/series",
            json={
                "title": "LinkMe",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        resp = client.delete(f"/api/v1/series/{s3['id']}?delete_files=true")
        assert resp.status_code == 422
        assert (outside / "keep.cbz").exists()

        # 4. Preferred language priority list normalizes aliases and casing
        lang_resp = client.put(
            f"/api/v1/profiles/{DEFAULT_MANGA_PROFILE_ID}",
            json={"name": "Manga EN+IT", "preferred_language": "EN, ita"},
        )
        assert lang_resp.status_code == 200
        assert lang_resp.json()["preferred_language"] == "en, it"


def test_list_downloads_filters_to_grimoirr_items_by_default(
    tmp_path: Path, monkeypatch: object
) -> None:
    from grimoirr.adapters.sabnzbd import SabnzbdClient, SabnzbdItem
    from grimoirr.adapters.transmission import TransmissionClient, TransmissionTorrent

    settings = GrimoirrSettings(
        db_path=tmp_path / "dl_filter.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        sabnzbd_url="http://sab.local",
        sabnzbd_api_key="testkey",
        transmission_url="http://tx.local/rpc",
        scheduler_enabled=False,
    )

    async def _fake_queue(self: SabnzbdClient) -> list[SabnzbdItem]:
        return [
            SabnzbdItem(
                nzo_id="1",
                name="TrackedManga v01 (2024).cbz",
                status="Downloading",
                rate_bps=5242880,
            ),
            SabnzbdItem(nzo_id="2", name="Some.Movie.2024.1080p", status="Downloading"),
        ]

    async def _fake_history(self: SabnzbdClient, limit: int = 30) -> list[SabnzbdItem]:
        return [
            SabnzbdItem(nzo_id="3", name="Random.Show.S01E01", status="Failed"),
        ]

    async def _fake_torrents(self: TransmissionClient) -> list[TransmissionTorrent]:
        return [
            TransmissionTorrent(
                id=1, name="TrackedManga v02 (2024).cbz", percent_done=0.5, labels=[]
            ),
            TransmissionTorrent(
                id=2, name="Linux ISO 2024", percent_done=0.2, labels=[]
            ),
        ]

    monkeypatch.setattr(SabnzbdClient, "get_queue", _fake_queue)
    monkeypatch.setattr(SabnzbdClient, "get_history", _fake_history)
    monkeypatch.setattr(TransmissionClient, "list_torrents", _fake_torrents)

    with TestClient(create_app(settings)) as client:
        client.post(
            "/api/v1/series",
            json={
                "title": "TrackedManga",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        )
        filtered = client.get("/api/v1/downloads").json()["items"]
        assert sorted(i["name"] for i in filtered) == [
            "TrackedManga v01 (2024).cbz",
            "TrackedManga v02 (2024).cbz",
        ]
        sab_item = next(i for i in filtered if i["client"] == "sabnzbd")
        assert sab_item["rate_bps"] == 5242880
        all_items = client.get("/api/v1/downloads?show_all=true").json()["items"]
        assert len(all_items) == 5

    # Case-insensitive category/label filtering
    tagged_settings = GrimoirrSettings(
        db_path=tmp_path / "dl_tag.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        sabnzbd_url="http://sab.local",
        sabnzbd_api_key="testkey",
        sabnzbd_category="Comics",
        transmission_url="http://tx.local/rpc",
        transmission_labels="Grimoirr",
        scheduler_enabled=False,
    )

    async def _tagged_queue(self: SabnzbdClient) -> list[SabnzbdItem]:
        return [
            SabnzbdItem(nzo_id="10", name="TaggedItem", status="Downloading", category="comics"),
            SabnzbdItem(nzo_id="11", name="OtherItem", status="Downloading", category="movies"),
        ]

    async def _tagged_torrents(self: TransmissionClient) -> list[TransmissionTorrent]:
        return [
            TransmissionTorrent(id=10, name="TaggedTx", percent_done=0.4, labels=["grimoirr"]),
            TransmissionTorrent(id=11, name="OtherTx", percent_done=0.4, labels=["linux"]),
        ]

    monkeypatch.setattr(SabnzbdClient, "get_queue", _tagged_queue)
    monkeypatch.setattr(TransmissionClient, "list_torrents", _tagged_torrents)

    with TestClient(create_app(tagged_settings)) as client:
        tagged = client.get("/api/v1/downloads").json()["items"]
        assert sorted(i["name"] for i in tagged) == ["TaggedItem", "TaggedTx"]

        # _update_status_after_import uses distinct covered volumes (multi-vol pack vs duplicates)
        from grimoirr.models import OwnedVolume

        s_pack = client.post(
            "/api/v1/series",
            json={
                "title": "PackSeries",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "total_volumes": 3,
            },
        ).json()
        client.app.state.repo.add_owned_volume(
            OwnedVolume(
                series_id=s_pack["id"],
                volume_label="v01-03",
                filename="PackSeries v01-v03 (2024).cbz",
                size_bytes=200_000_000,
            )
        )
        client.app.state.scheduler._update_status_after_import(
            client.app.state.repo.get_series(s_pack["id"])
        )
        assert client.app.state.repo.get_series(s_pack["id"]).status == "complete"

        s_dup = client.post(
            "/api/v1/series",
            json={
                "title": "DupSeries",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "total_volumes": 3,
            },
        ).json()
        for fn in ("DupSeries v01.cbr", "DupSeries v01.cbz", "DupSeries v02.cbz"):
            client.app.state.repo.add_owned_volume(
                OwnedVolume(
                    series_id=s_dup["id"],
                    volume_label="v",
                    filename=fn,
                    size_bytes=50_000_000,
                )
            )
        client.app.state.scheduler._update_status_after_import(
            client.app.state.repo.get_series(s_dup["id"])
        )
        assert client.app.state.repo.get_series(s_dup["id"]).status == "wanted"


def test_ssrf_bypass_blocked_and_basic_auth_case_insensitive(tmp_path: Path) -> None:
    import base64

    from grimoirr.auth import LoginRateLimiter, is_basic_auth

    assert is_basic_auth("Basic abc") is True
    assert is_basic_auth("basic abc") is True
    assert is_basic_auth("BASIC abc") is True
    assert is_basic_auth("Bearer abc") is False

    # LoginRateLimiter max-keys eviction and reset under concurrent-like calls
    limiter = LoginRateLimiter(max_attempts=2, window_seconds=60, max_keys=2)
    limiter.record_failure("ip1")
    limiter.record_failure("ip1")
    assert limiter.retry_after_seconds("ip1") > 0
    limiter.record_failure("ip2")
    limiter.record_failure("ip3")
    limiter.reset("ip1")
    assert limiter.retry_after_seconds("ip1") == 0

    settings = GrimoirrSettings(
        db_path=tmp_path / "sec.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
        auth_username="admin",
        auth_password="secret",
    )
    with TestClient(create_app(settings)) as client:
        token = base64.b64encode(b"admin:secret").decode("ascii")
        headers = {"Authorization": f"basic {token}"}
        ok = client.get("/api/v1/series", headers=headers)
        assert ok.status_code == 200

        for bad_url in (
            "http://metadata.google.internal./computeMetadata/v1/",
            "http://2852039166/",
            "http://0xa9fea9fe/",
            "http://0/",
        ):
            r = client.patch(
                "/api/v1/system/config",
                json={"prowlarr_url": bad_url},
                headers=headers,
            )
            assert r.status_code == 422, bad_url

        # Duplicate profile creation returns 409
        p_body = {
            "id": "dup-prof",
            "name": "Dup Profile",
            "media_type": "comics",
        }
        assert client.post("/api/v1/profiles", json=p_body, headers=headers).status_code == 201
        assert client.post("/api/v1/profiles", json=p_body, headers=headers).status_code == 409


def test_naming_config_preview_and_series_rename(tmp_path: Path) -> None:
    import zipfile

    settings = GrimoirrSettings(
        db_path=tmp_path / "rename.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        cfg = client.get("/api/v1/system/config")
        assert cfg.status_code == 200
        data = cfg.json()
        assert data["rename_enabled"] is True
        assert "{Series Title}" in data["rename_volume_format"]

        bad = client.patch(
            "/api/v1/system/config",
            json={"rename_volume_format": "{Bogus Token}"},
        )
        assert bad.status_code == 422

        preview = client.post(
            "/api/v1/system/naming/preview",
            json={
                "enabled": True,
                "volume_format": "{Series Title} - {Volume}{ (Digital)}",
                "single_format": "{Series Title} - {Issue}",
                "colon_replacement": "smart",
            },
        )
        assert preview.status_code == 200
        p_data = preview.json()
        assert p_data["valid"] is True
        assert len(p_data["previews"]) == 3
        assert len(p_data["tokens"]) >= 10
        assert p_data["previews"][0]["renamed"] == "Berserk - v01 (Digital).cbz"

        updated = client.patch(
            "/api/v1/system/config",
            json={
                "rename_volume_format": "{Series Title} - {Volume}{ (Digital)}",
                "rename_colon_replacement": "smart",
            },
        )
        assert updated.status_code == 200
        assert updated.json()["rename_volume_format"] == "{Series Title} - {Volume}{ (Digital)}"

        # Create series with messy file on disk
        created = client.post(
            "/api/v1/series",
            json={
                "title": "Berserk",
                "media_type": "manga",
                "profile_id": "manga-tankobon-default",
            },
        )
        assert created.status_code == 201
        sid = created.json()["id"]
        series_dir = tmp_path / "manga" / "Berserk"
        series_dir.mkdir(parents=True)
        messy = series_dir / "Berserk v01 (2019) (Digital) (danke-Empire).cbz"
        with zipfile.ZipFile(messy, "w") as zf:
            zf.writestr("001.jpg", b"x" * 1_000_100)

        scan = client.post(f"/api/v1/series/{sid}/scan")
        assert scan.status_code == 200

        rp = client.get(f"/api/v1/series/{sid}/rename/preview")
        assert rp.status_code == 200
        rp_items = rp.json()["items"]
        assert len(rp_items) == 1
        assert rp_items[0]["changed"] is True
        assert rp_items[0]["new_filename"] == "Berserk - v01 (Digital).cbz"

        exec_res = client.post(f"/api/v1/series/{sid}/rename")
        assert exec_res.status_code == 200
        assert exec_res.json()["renamed"] == 1
        assert exec_res.json()["errors"] == []
        assert not messy.exists()
        assert (series_dir / "Berserk - v01 (Digital).cbz").is_file()

        vols = client.get(f"/api/v1/series/{sid}/volumes").json()
        assert vols[0]["filename"] == "Berserk - v01 (Digital).cbz"

        # Second preview is idempotent (0 changes)
        rp2 = client.get(f"/api/v1/series/{sid}/rename/preview").json()
        assert rp2["items"][0]["changed"] is False

        # Untracked collision file on disk is NOT overwritten during rename-all
        created2 = client.post(
            "/api/v1/series",
            json={
                "title": "Claymore",
                "media_type": "manga",
                "profile_id": "manga-tankobon-default",
            },
        )
        assert created2.status_code == 201
        sid2 = created2.json()["id"]
        c_dir = tmp_path / "manga" / "Claymore"
        c_dir.mkdir(parents=True)
        src_c = c_dir / "Claymore v01 (2015) (Digital) (Group).cbz"
        untracked_target = c_dir / "Claymore - v01 (Digital).cbz"
        with zipfile.ZipFile(src_c, "w") as zf:
            zf.writestr("001.jpg", b"a" * 1_000_100)
        assert client.post(f"/api/v1/series/{sid2}/scan").status_code == 200
        # Place untracked file at the exact target path after scan
        untracked_target.write_bytes(b"KEEP-ME")

        bulk = client.post("/api/v1/library/rename-all")
        assert bulk.status_code == 200
        b_data = bulk.json()
        assert b_data["errors"] == []
        assert b_data["renamed"] == 1
        assert untracked_target.read_bytes() == b"KEEP-ME"
        assert (c_dir / "Claymore - v01 (Digital)_2.cbz").is_file()


def test_parser_swarm_audit_regressions(tmp_path: Path) -> None:
    import zipfile

    from grimoirr.scoring.parser import ReleaseParser

    parser = ReleaseParser()
    # Explicit single issue marker clears volumes list
    p_single = parser.parse("Batman v3 #001 (2016).cbz")
    assert p_single.is_single_issue is True
    assert p_single.issue_number == "1"
    assert p_single.volumes == []

    # Standalone FR group tag is not misclassified as French language
    p_fr = parser.parse("Berserk v01 (2019) (Digital)-FR.cbz")
    assert p_fr.detected_language is None
    assert p_fr.is_non_english is False

    # Rejected range v01-v501 does not leak v01 as a standalone volume
    p_range = parser.parse("LongSeries v01-v501.cbz")
    assert p_range.volumes == []

    # Volume 0 appears in unnumbered_files instead of vanishing from series detail
    settings = GrimoirrSettings(
        db_path=tmp_path / "v00.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        s = client.post(
            "/api/v1/series",
            json={
                "title": "Jujutsu Kaisen",
                "media_type": "manga",
                "profile_id": "manga-tankobon-default",
            },
        ).json()
        sid = s["id"]
        sdir = tmp_path / "manga" / "Jujutsu Kaisen"
        sdir.mkdir(parents=True)
        with zipfile.ZipFile(sdir / "Jujutsu Kaisen v00.cbz", "w") as zf:
            zf.writestr("001.jpg", b"z" * 1_000_100)
        assert client.post(f"/api/v1/series/{sid}/scan").status_code == 200
        detail = client.get(f"/api/v1/series/{sid}").json()
        assert len(detail["unnumbered_files"]) == 1
        assert detail["unnumbered_files"][0]["filename"] == "Jujutsu Kaisen v00.cbz"


def test_csrf_cookie_with_dummy_basic_header_and_ip_normalization(tmp_path: Path) -> None:
    from starlette.requests import Request

    from grimoirr.auth import TrustedProxyMatcher

    settings = GrimoirrSettings(
        db_path=tmp_path / "csrf.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
        auth_username="admin",
        auth_password="secret",
    )
    with TestClient(create_app(settings)) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "secret"},
        )
        assert login.status_code == 200
        # Valid cookie + dummy Basic header still requires X-Requested-With: fetch
        blocked = client.post(
            "/api/v1/series",
            json={
                "title": "Test",
                "media_type": "manga",
                "profile_id": "manga-tankobon-default",
            },
            headers={"Authorization": "Basic invalid"},
        )
        assert blocked.status_code == 403

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [],
        "client": ("::ffff:192.0.2.1", 12345),
    }
    assert TrustedProxyMatcher.client_ip(Request(scope)) == "192.0.2.1"


def test_telegram_notification_toggles_persist_and_gate_status(tmp_path: Path) -> None:
    db_file = tmp_path / "tg.db"
    comics = tmp_path / "comics"
    manga = tmp_path / "manga"

    settings = GrimoirrSettings(
        db_path=db_file,
        comics_root=comics,
        manga_root=manga,
        telegram_bot_token="FAKE-TOKEN",
        telegram_chat_id="123456",
        scheduler_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        cfg = client.get("/api/v1/system/config").json()
        assert cfg["telegram_enabled"] is True
        assert cfg["telegram_notify_on_grab"] is True
        assert cfg["telegram_notify_on_import"] is True
        assert client.get("/api/v1/system/status").json()["integrations"]["telegram"] is True

        upd = client.patch(
            "/api/v1/system/config",
            json={
                "telegram_notify_on_grab": False,
                "telegram_notify_on_import": True,
            },
        )
        assert upd.status_code == 200
        ub = upd.json()
        assert ub["telegram_enabled"] is True
        assert ub["telegram_notify_on_grab"] is False
        assert ub["telegram_notify_on_import"] is True

        dis = client.patch("/api/v1/system/config", json={"telegram_enabled": False})
        assert dis.status_code == 200
        assert dis.json()["telegram_enabled"] is False
        assert client.get("/api/v1/system/status").json()["integrations"]["telegram"] is False

    fresh = GrimoirrSettings(
        db_path=db_file,
        comics_root=comics,
        manga_root=manga,
        scheduler_enabled=False,
    )
    with TestClient(create_app(fresh)) as client:
        reloaded = client.get("/api/v1/system/config").json()
        assert reloaded["telegram_enabled"] is False
        assert reloaded["telegram_notify_on_grab"] is False
        assert reloaded["telegram_notify_on_import"] is True
        assert client.get("/api/v1/system/status").json()["integrations"]["telegram"] is False


def test_search_missing_series_endpoint(tmp_path: Path, monkeypatch: object) -> None:
    from grimoirr.scheduler import AutomationScheduler

    settings = GrimoirrSettings(
        db_path=tmp_path / "sm.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        prowlarr_url="http://prowlarr.local:9696",
        prowlarr_api_key="key",
        scheduler_enabled=False,
    )
    seen: list[set[int] | None] = []

    async def _fake_search(self: AutomationScheduler, **kwargs: object) -> dict[str, object]:
        seen.append(kwargs.get("series_ids"))  # type: ignore[arg-type]
        return {"searched": 1, "grabbed": ["Test v01.cbz"], "errors": []}

    monkeypatch.setattr(AutomationScheduler, "run_wanted_search", _fake_search)

    with TestClient(create_app(settings)) as client:
        assert client.post("/api/v1/series/999/search-missing").status_code == 404
        created = client.post(
            "/api/v1/series",
            json={
                "title": "TargetManga",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        resp = client.post(f"/api/v1/series/{created['id']}/search-missing")
        assert resp.status_code == 200
        assert resp.json()["grabbed"] == ["Test v01.cbz"]
        assert seen == [{created["id"]}]

    unconf = GrimoirrSettings(
        db_path=tmp_path / "sm2.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
    )
    with TestClient(create_app(unconf)) as client:
        created = client.post(
            "/api/v1/series",
            json={
                "title": "TargetManga",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
            },
        ).json()
        assert client.post(f"/api/v1/series/{created['id']}/search-missing").status_code == 503


def test_unmonitor_complete_series(tmp_path: Path) -> None:
    from grimoirr.models import ArchiveFormat, EditionTier, OwnedVolume

    settings = GrimoirrSettings(
        db_path=tmp_path / "unmon.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        repo = app.state.repo

        # 1. Finished series with multi-volume file covering 1..3 -> unmonitored
        fin = client.post(
            "/api/v1/series",
            json={
                "title": "DoneManga",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "total_volumes": 3,
                "publication_status": "FINISHED",
                "status": "wanted",
            },
        ).json()
        repo.add_owned_volume(
            OwnedVolume(
                series_id=fin["id"],
                volume_label="v01-v03",
                filename="DoneManga v01-v03 (2024).cbz",
                archive_format=ArchiveFormat.CBZ,
                edition_tier=EditionTier.OMNIBUS,
                score=1000,
                size_bytes=50_000_000,
            )
        )

        # 2. RELEASING series with 1..2 owned -> stays wanted
        rel = client.post(
            "/api/v1/series",
            json={
                "title": "OngoingManga",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "total_volumes": 2,
                "publication_status": "RELEASING",
                "status": "wanted",
            },
        ).json()
        for v in (1, 2):
            repo.add_owned_volume(
                OwnedVolume(
                    series_id=rel["id"],
                    volume_label=f"v{v:02d}",
                    filename=f"OngoingManga v{v:02d} (2024).cbz",
                    archive_format=ArchiveFormat.CBZ,
                    edition_tier=EditionTier.VOLUME,
                    score=800,
                    size_bytes=10_000_000,
                )
            )

        # 3. Finished series missing v02 -> stays wanted
        inc = client.post(
            "/api/v1/series",
            json={
                "title": "MissingVol",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "total_volumes": 2,
                "publication_status": "FINISHED",
                "status": "wanted",
            },
        ).json()
        repo.add_owned_volume(
            OwnedVolume(
                series_id=inc["id"],
                volume_label="v01",
                filename="MissingVol v01 (2024).cbz",
                archive_format=ArchiveFormat.CBZ,
                edition_tier=EditionTier.VOLUME,
                score=800,
                size_bytes=10_000_000,
            )
        )

        # 4. Unknown total_volumes -> stays wanted
        unk = client.post(
            "/api/v1/series",
            json={
                "title": "UnknownTotal",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "publication_status": "FINISHED",
                "status": "wanted",
            },
        ).json()

        # 5. DOWNLOADING series -> stays downloading
        dl = client.post(
            "/api/v1/series",
            json={
                "title": "ActiveDL",
                "media_type": "manga",
                "profile_id": DEFAULT_MANGA_PROFILE_ID,
                "total_volumes": 1,
                "publication_status": "FINISHED",
                "status": "downloading",
            },
        ).json()
        repo.add_owned_volume(
            OwnedVolume(
                series_id=dl["id"],
                volume_label="v01",
                filename="ActiveDL v01 (2024).cbz",
                archive_format=ArchiveFormat.CBZ,
                edition_tier=EditionTier.VOLUME,
                score=800,
                size_bytes=10_000_000,
            )
        )

        resp = client.post("/api/v1/series/unmonitor-complete")
        assert resp.status_code == 200
        body = resp.json()
        assert body["unmonitored_count"] == 1
        assert body["titles"] == ["DoneManga"]

        assert client.get(f"/api/v1/series/{fin['id']}").json()["series"]["status"] == "complete"
        assert client.get(f"/api/v1/series/{rel['id']}").json()["series"]["status"] == "wanted"
        assert client.get(f"/api/v1/series/{inc['id']}").json()["series"]["status"] == "wanted"
        assert client.get(f"/api/v1/series/{unk['id']}").json()["series"]["status"] == "wanted"
        assert client.get(f"/api/v1/series/{dl['id']}").json()["series"]["status"] == "downloading"

