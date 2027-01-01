"""Offline tests for Prowlarr category filtering, parser noise/French rules, and Komga link."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

from grimoirr.adapters.komga import KomgaLibrary, KomgaSeries
from grimoirr.adapters.prowlarr import ProwlarrClient
from grimoirr.config import GrimoirrSettings
from grimoirr.db import GrimoirrRepository
from grimoirr.main import create_app
from grimoirr.models import (
    MediaType,
    QualityProfile,
    ReleaseCandidate,
    ReleaseProtocol,
    SeriesCreate,
    SeriesStatus,
)
from grimoirr.scoring import QualityScorer


def test_five_real_world_bad_releases_rejected_for_english_profile() -> None:
    scorer = QualityScorer()
    comics_profile = QualityProfile(
        id="comics-en",
        name="Comics EN",
        media_type=MediaType.COMICS,
        preferred_language="en",
    )
    manga_profile = QualityProfile(
        id="manga-en",
        name="Manga EN",
        media_type=MediaType.MANGA,
        preferred_language="en",
    )

    bad_comics = [
        (
            "Hard Boiled",
            "Hard_Boiled_1992_INTERNAL_2160P_UHD_BLURAY_X265-WATCHABLE",
        ),
        (
            "Little Bird",
            "Little.Bird.2023.CAN.NTSC.6xDVD5.DD.2.0-VaLTiEL",
        ),
        (
            "Low",
            "Low-Budget.Repairs.Update.v1.8.31-RUNE",
        ),
        (
            "Carbon & Silicon",
            "Carbon/Silicon - The Last Post - 2007, APE(image.cue), lossless",
        ),
    ]
    for title, release in bad_comics:
        scored = scorer.score(
            ReleaseCandidate(title=release, protocol=ReleaseProtocol.USENET, size_bytes=50_000_000),
            comics_profile,
            expected_title=title,
        )
        assert scored.accepted is False, f"Expected rejection for {release}"
        assert "non-comic media detected" in scored.rejection_reasons

    biomega_fr = scorer.score(
        ReleaseCandidate(
            title="Biomega - Deluxe T01 (Nihei) (2023) [Digital-2532] (TONER-PapriKa+) [CBZ]",
            protocol=ReleaseProtocol.TORRENT,
            seeders=5,
            size_bytes=50_000_000,
        ),
        manga_profile,
        expected_title="Biomega",
    )
    assert biomega_fr.accepted is False
    assert biomega_fr.parsed.detected_language == "fr"
    assert "non-English release" in biomega_fr.rejection_reasons


def test_prowlarr_filters_non_book_only_categories() -> None:
    payload = [
        {
            "title": "Hard_Boiled_1992_INTERNAL_2160P_UHD_BLURAY_X265-WATCHABLE",
            "protocol": "usenet",
            "indexerId": 1,
            "guid": "g1",
            "categories": [{"id": 2045, "name": "Movies/UHD"}],
        },
        {
            "title": "Carbon Silicon - The Last Post",
            "protocol": "torrent",
            "indexerId": 2,
            "guid": "g2",
            "categories": [{"id": 3010, "name": "Audio/MP3"}],
        },
        {
            "title": "Low-Budget.Repairs-RUNE",
            "protocol": "usenet",
            "indexerId": 1,
            "guid": "g3",
            "categories": [{"id": 4050, "name": "PC/Games"}],
        },
        {
            "title": "Little.Bird.2023.S01",
            "protocol": "usenet",
            "indexerId": 1,
            "guid": "g4",
            "categories": [{"id": 5040, "name": "TV/HD"}],
        },
        {
            "title": "Hard Boiled (1990) (Digital)",
            "protocol": "usenet",
            "indexerId": 1,
            "guid": "g5",
            "categories": [{"id": 7030, "name": "Books/Comics"}],
        },
        {
            "title": "Tokyo Ghost Deluxe Edition",
            "protocol": "torrent",
            "indexerId": 3,
            "guid": "g6",
            "categories": [{"id": 8000, "name": "Other"}],
        },
        {
            "title": "The Wake (2013)",
            "protocol": "torrent",
            "indexerId": 3,
            "guid": "g7",
            "categories": [],
        },
    ]

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
            client = ProwlarrClient("http://prowlarr:9696", "key", client=hc)
            results = await client.search("test")
            assert [r.guid for r in results] == ["g5", "g6", "g7"]

    asyncio.run(_run())


def test_series_komga_link_and_external_url_config(tmp_path: Path) -> None:
    cfg = GrimoirrSettings(
        db_path=tmp_path / "komga.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        komga_url="http://host.docker.internal:25600",
        komga_api_key="komga-key",
        scheduler_enabled=False,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        repo: GrimoirrRepository = app.state.repo
        series = repo.create_series(
            SeriesCreate(
                title="Tokyo Ghost",
                media_type=MediaType.COMICS,
                profile_id="comics-collected-default",
                status=SeriesStatus.COMPLETE,
            )
        )

        # Persist public Komga URL via config API
        patch_resp = client.patch(
            "/api/v1/system/config",
            json={"komga_external_url": "https://komga.v0nebox.duckdns.org/"},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["komga_external_url"] == "https://komga.v0nebox.duckdns.org/"

        with (
            patch(
                "grimoirr.api.routes.KomgaClient.list_libraries",
                new=AsyncMock(
                    return_value=[
                        KomgaLibrary(id="lib-comics", name="Comics", root="/data/comics"),
                        KomgaLibrary(id="lib-manga", name="Manga", root="/data/manga"),
                    ]
                ),
            ),
            patch(
                "grimoirr.api.routes.KomgaClient.list_series",
                new=AsyncMock(
                    return_value=[
                        KomgaSeries(
                            id="0ABC123",
                            name="Tokyo Ghost",
                            library_id="lib-comics",
                            books_count=2,
                        )
                    ]
                ),
            ),
        ):
            r = client.get(f"/api/v1/series/{series.id}/komga-link")
            assert r.status_code == 200
            data = r.json()
            assert data["url"] == "https://komga.v0nebox.duckdns.org/series/0ABC123"
            assert data["komga_series_id"] == "0ABC123"
            assert data["komga_series_name"] == "Tokyo Ghost"


def test_brrip_xvid_ac3_rejected_as_non_comic() -> None:
    scorer = QualityScorer()
    profile = QualityProfile(
        id="comics-en",
        name="Comics EN",
        media_type=MediaType.COMICS,
        preferred_language="en",
    )
    scored = scorer.score(
        ReleaseCandidate(
            title="Hard.Boiled.Sweets.2012.BRRip.XviD.AC3.5.1-eXceSs",
            protocol=ReleaseProtocol.USENET,
            size_bytes=700_000_000,
        ),
        profile,
        expected_title="Hard Boiled",
    )
    assert scored.accepted is False
    assert "non-comic media detected" in scored.rejection_reasons


def test_create_series_auto_refreshes_when_search_result_lacks_rich_metadata(
    tmp_path: Path,
) -> None:
    cfg = GrimoirrSettings(
        db_path=tmp_path / "enrich.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        comicvine_api_key="cv-key",
        auto_refresh_metadata=True,
        scheduler_enabled=False,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        mock_refresh = AsyncMock()
        with patch("grimoirr.api.routes.metadata_service.refresh_once", new=mock_refresh):
            mock_refresh.side_effect = lambda repo, _cfg, created, **_kw: (
                created.model_copy(
                    update={
                        "authors": "Sean Gordon Murphy",
                        "synopsis": "Gotham gets a white knight.",
                        "genres": "Superhero, Crime",
                    }
                ),
                False,
            )
            resp = client.post(
                "/api/v1/series",
                json={
                    "title": "Batman: White Knight",
                    "media_type": "comics",
                    "profile_id": "comics-collected-default",
                    "external_provider": "comicvine",
                    "external_id": "104775",
                    "publisher": "DC Comics",
                    "status": "wanted",
                },
            )
            assert resp.status_code == 201
            assert mock_refresh.await_count == 1
            data = resp.json()
            assert data["authors"] == "Sean Gordon Murphy"
            assert data["genres"] == "Superhero, Crime"


def test_modal_close_buttons_are_icon_only(tmp_path: Path) -> None:
    cfg = GrimoirrSettings(
        db_path=tmp_path / "ui.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
    )
    with TestClient(create_app(cfg)) as client:
        html = client.get("/").text
        for btn_id in (
            "close-discover-btn",
            "search-modal-close",
            "settings-modal-close",
            "profile-modal-close",
            "series-edit-modal-close",
            "naming-modal-close",
            "rename-preview-close",
            "tracker-sync-modal-close",
        ):
            assert f'id="{btn_id}"' in html
        assert ">Close<" not in html


def test_publisher_prefix_and_by_boundary_match() -> None:
    scorer = QualityScorer()
    profile = QualityProfile(
        id="comics-en",
        name="Comics EN",
        media_type=MediaType.COMICS,
        preferred_language="en",
    )
    um = scorer.score(
        ReleaseCandidate(
            title="Image.Comics-Ultramega.By.James.Harren.Vol.01.2021.Retail.Comic.eBook-BitBook",
            protocol=ReleaseProtocol.USENET,
            size_bytes=200_000_000,
        ),
        profile,
        expected_title="Ultramega",
    )
    assert um.accepted is True
    assert um.parsed.volumes == [1]

    wake = scorer.score(
        ReleaseCandidate(
            title="DC.Comics.-.The.Wake.Deluxe.Edition.2014.Digital",
            protocol=ReleaseProtocol.USENET,
            size_bytes=250_000_000,
        ),
        profile,
        expected_title="The Wake",
    )
    assert wake.accepted is True

    marvel = scorer.score(
        ReleaseCandidate(
            title="Marvel.Comics.Deluxe.2019.Digital.cbz",
            protocol=ReleaseProtocol.USENET,
            size_bytes=120_000_000,
        ),
        profile,
        expected_title="Marvel Comics",
    )
    assert marvel.accepted is True


def test_post_blocklist_endpoint(tmp_path: Path) -> None:
    cfg = GrimoirrSettings(
        db_path=tmp_path / "blocklist.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        repo: GrimoirrRepository = app.state.repo
        series = repo.create_series(
            SeriesCreate(
                title="Low",
                media_type=MediaType.COMICS,
                profile_id="comics-collected-default",
                status=SeriesStatus.WANTED,
            )
        )

        # Create entry
        r1 = client.post(
            "/api/v1/blocklist",
            json={
                "series_id": series.id,
                "release_title": "Low-code adoption 2024",
                "protocol": "torrent",
                "reason": "Wrong media",
            },
        )
        assert r1.status_code == 201
        created = r1.json()
        assert created["series_id"] == series.id
        assert created["release_title"] == "Low-code adoption 2024"
        assert created["protocol"] == "torrent"
        assert created["reason"] == "Wrong media"

        # Idempotent on normalized duplicate
        r2 = client.post(
            "/api/v1/blocklist",
            json={
                "series_id": series.id,
                "release_title": "LOW_CODE.ADOPTION.2024",
                "protocol": "torrent",
                "reason": "Duplicate",
            },
        )
        assert r2.status_code == 201
        assert r2.json()["id"] == created["id"]
        assert len(client.get("/api/v1/blocklist").json()) == 1

        # Missing series_id -> 404
        r3 = client.post(
            "/api/v1/blocklist",
            json={"series_id": 9999, "release_title": "Missing Series Release"},
        )
        assert r3.status_code == 404

        # Blank title -> 422
        r4 = client.post("/api/v1/blocklist", json={"release_title": "   "})
        assert r4.status_code == 422


def test_prowlarr_search_passes_category_params() -> None:
    assert ProwlarrClient.categories_for_media_type(MediaType.COMICS) == (7030,)
    assert ProwlarrClient.categories_for_media_type(MediaType.MANGA) == (7030, 7000)

    seen_params: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_params.append(request.url.params.get_list("categories"))
        return httpx.Response(200, json=[])

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
            client = ProwlarrClient("http://prowlarr:9696", "key", client=hc)
            await client.search("Low", categories=(7030,))
            await client.search("Biomega", categories=(7030, 7000))

    asyncio.run(_run())
    assert seen_params == [["7030"], ["7030", "7000"]]


def test_audit_regressions_prowlarr_parser_titlematcher_komga() -> None:
    from grimoirr.adapters.prowlarr import _is_non_book_only_categories
    from grimoirr.scoring.engine import title_matches_expected

    # Custom tracker category >=100000 must not bypass Movie/TV exclusion
    assert _is_non_book_only_categories([2000, 100001]) is True
    assert _is_non_book_only_categories([5000, 100005]) is True
    assert _is_non_book_only_categories([7030, 100001]) is False
    assert _is_non_book_only_categories([2045, 7030]) is False

    # Single-word publisher prefix must not strip bare space before unrelated series
    assert title_matches_expected("Marvel Zombies v01.cbz", "Zombies") is False
    assert title_matches_expected("Image Comics: Saga v01.cbz", "Saga") is True
    assert title_matches_expected("Vertigo - The Wake Deluxe.cbz", "The Wake") is True

    # Parser must not falsely reject REPACK, VF/NM grade, or Rune series name
    scorer = QualityScorer()
    profile = QualityProfile(
        id="en", name="EN", media_type=MediaType.COMICS, preferred_language="en"
    )
    for title, release in (
        ("Rune Factory", "Rune Factory v01 (2024) (Digital).cbz"),
        ("Berserk", "Berserk v01 (REPACK) (2024) (Digital).cbz"),
        ("Batman", "Batman (VF/NM) Deluxe (2020) (Digital).cbz"),
    ):
        res = scorer.score(
            ReleaseCandidate(title=release, protocol=ReleaseProtocol.USENET, size_bytes=50_000_000),
            profile,
            expected_title=title,
        )
        assert res.accepted is True, f"Expected accept for {release}, got {res.rejection_reasons}"





