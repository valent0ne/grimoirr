"""Offline tests for idempotent AniList and Goodreads TBR export and dedupe."""

import asyncio
import csv
import io
import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from grimoirr.adapters.anilist import AniListClient
from grimoirr.adapters.goodreads import GoodreadsClient
from grimoirr.config import GrimoirrSettings
from grimoirr.db import (
    GrimoirrRepository,
    create_session_factory,
    create_sqlite_engine,
    init_db,
)
from grimoirr.main import create_app
from grimoirr.models import MediaType, SeriesCreate, SeriesStatus
from grimoirr.sync.anilist_export import AniListExportService
from grimoirr.sync.dedupe import (
    authors_overlap,
    extract_goodreads_series_name,
    extract_title_keys,
    normalize_series_title,
)
from grimoirr.sync.goodreads_export import GoodreadsExportService


def _make_repo(tmp_path: Path) -> GrimoirrRepository:
    engine = create_sqlite_engine(tmp_path / "test.db")
    init_db(engine)
    repo = GrimoirrRepository(create_session_factory(engine))
    repo.seed_default_profiles()
    return repo


def test_dedupe_title_normalization_and_editions() -> None:
    assert normalize_series_title("Tokyo Ghost Deluxe Edition") == "tokyo ghost"
    assert normalize_series_title("Saga, Vol. 1") == "saga"
    assert normalize_series_title("Saga (Vol. 1)") == "saga"
    assert normalize_series_title("Black Science (Omnibus 1)") == "black science"
    assert normalize_series_title("Black Science Compendium") == "black science"
    assert normalize_series_title("BIOMEGA - Master Edition (2019)") == "biomega"
    assert normalize_series_title("Carbon & Silicon") == "carbon and silicon"

    assert (
        extract_goodreads_series_name("Tokyo Ghost, Vol. 1: Atomic Garden (Tokyo Ghost, #1)")
        == "tokyo ghost"
    )
    assert extract_goodreads_series_name("Saga: Book One (Saga #1-3)") == "saga"

    keys = extract_title_keys("Tokyo Ghost, Vol. 1: Atomic Garden (Tokyo Ghost, #1)")
    assert "tokyo ghost" in keys
    # Distinct subtitled franchise series must NOT collide on base franchise name
    assert extract_title_keys("Batman: Year One").isdisjoint(
        extract_title_keys("Batman: The Long Halloween")
    )
    assert authors_overlap("Rick Remender, Sean Murphy", "Rick Remender")
    assert not authors_overlap("Rick Remender", "Kieron Gillen")


def test_anilist_export_skips_all_statuses_and_related_editions(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    # 1. Directly already on AniList (DROPPED)
    repo.create_series(
        SeriesCreate(
            title="Biomega",
            media_type=MediaType.MANGA,
            profile_id="manga-tankobon-default",
            external_provider="anilist",
            external_id="31409",
            status=SeriesStatus.WANTED,
        )
    )
    # 2. Tracked on AniList via a related Light Novel / alternate edition
    repo.create_series(
        SeriesCreate(
            title="Rebuild World",
            media_type=MediaType.MANGA,
            profile_id="manga-tankobon-default",
            external_provider="anilist",
            external_id="111212",
            status=SeriesStatus.WANTED,
        )
    )
    # 3. Tracked on AniList under alternate title/synonym
    repo.create_series(
        SeriesCreate(
            title="Heart Gear",
            media_type=MediaType.MANGA,
            profile_id="manga-tankobon-default",
            status=SeriesStatus.WANTED,
        )
    )
    # 4. Missing -> should be exported to PLANNING
    repo.create_series(
        SeriesCreate(
            title="Colorless",
            media_type=MediaType.MANGA,
            profile_id="manga-tankobon-default",
            external_provider="anilist",
            external_id="107114",
            status=SeriesStatus.WANTED,
        )
    )

    added_media_ids: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        query = body["query"]
        variables = body.get("variables") or {}
        if "Viewer" in query:
            return httpx.Response(200, json={"data": {"Viewer": {"id": 42}}})
        if "MediaListCollection" in query:
            assert variables["userId"] == 42
            return httpx.Response(
                200,
                json={
                    "data": {
                        "MediaListCollection": {
                            "lists": [
                                {
                                    "entries": [
                                        {
                                            "status": "DROPPED",
                                            "media": {
                                                "id": 31409,
                                                "format": "MANGA",
                                                "title": {
                                                    "english": "Biomega",
                                                    "romaji": "Biomega",
                                                },
                                                "synonyms": [],
                                                "relations": {"edges": []},
                                            },
                                        },
                                        {
                                            "status": "COMPLETED",
                                            "media": {
                                                "id": 999001,
                                                "format": "NOVEL",
                                                "title": {
                                                    "english": "Rebuild World (Light Novel)",
                                                    "romaji": "Rebuild World",
                                                },
                                                "synonyms": [],
                                                "relations": {
                                                    "edges": [
                                                        {
                                                            "relationType": "ADAPTATION",
                                                            "node": {
                                                                "id": 111212,
                                                                "type": "MANGA",
                                                                "format": "MANGA",
                                                                "title": {
                                                                    "english": "Rebuild World",
                                                                },
                                                            },
                                                        }
                                                    ]
                                                },
                                            },
                                        },
                                        {
                                            "status": "PAUSED",
                                            "media": {
                                                "id": 108832,
                                                "format": "MANGA",
                                                "title": {
                                                    "english": "HEART GEAR: Deluxe",
                                                    "romaji": "HEART GEAR",
                                                },
                                                "synonyms": ["Heart Gear"],
                                                "relations": {"edges": []},
                                            },
                                        },
                                    ]
                                }
                            ]
                        }
                    }
                },
            )
        if "SaveMediaListEntry" in query:
            added_media_ids.append(variables["mediaId"])
            return httpx.Response(
                200,
                json={"data": {"SaveMediaListEntry": {"id": 777, "status": "PLANNING"}}},
            )
        return httpx.Response(
            200,
            json={
                "data": {
                    "Page": {
                        "media": [
                            {
                                "id": 208832,
                                "title": {"english": "Heart Gear"},
                                "synonyms": [],
                            }
                        ]
                    }
                }
            },
        )

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
            client = AniListClient(access_token="tok-123", client=hc)
            svc = AniListExportService(repo, client)

            # Dry run makes no mutations
            dry = await svc.export_tbr(dry_run=True)
            assert [it.title for it in dry.added] == ["Colorless"]
            assert len(dry.skipped_existing) == 3
            assert added_media_ids == []

            # Real export adds only Colorless
            res = await svc.export_tbr(dry_run=False)
            assert [it.title for it in res.added] == ["Colorless"]
            assert added_media_ids == [107114]
            assert len(res.skipped_existing) == 3
            reasons = {s.title: s.reason for s in res.skipped_existing}
            assert "DROPPED" in reasons["Biomega"]
            assert "related/alternate" in reasons["Rebuild World"]
            assert "alternate title" in reasons["Heart Gear"]
            assert "PAUSED" in reasons["Heart Gear"]

    asyncio.run(_run())


def test_goodreads_export_csv_dedupe(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    repo.create_series(
        SeriesCreate(
            title="Tokyo Ghost",
            media_type=MediaType.COMICS,
            profile_id="comics-collected-default",
            authors="Rick Remender, Sean Murphy",
            status=SeriesStatus.COMPLETE,
        )
    )
    repo.create_series(
        SeriesCreate(
            title="Low",
            media_type=MediaType.COMICS,
            profile_id="comics-collected-default",
            authors="Rick Remender, Greg Tocchini",
            status=SeriesStatus.WANTED,
        )
    )
    repo.create_series(
        SeriesCreate(
            title="The Wake",
            media_type=MediaType.COMICS,
            profile_id="comics-collected-default",
            authors="Scott Snyder, Sean Murphy",
            publisher="DC Comics",
            start_year=2013,
            status=SeriesStatus.WANTED,
        )
    )

    existing_csv = (
        "Book Id,Title,Author,Exclusive Shelf,Bookshelves\n"
        '101,"Tokyo Ghost, Vol. 1: Atomic Garden (Tokyo Ghost, #1)",Rick Remender,read,read\n'
        '102,"Low",Different Author,dropped,dropped\n'
    )

    svc = GoodreadsExportService(repo)
    res = asyncio.run(svc.export_tbr_csv(existing_csv=existing_csv))
    # Tokyo Ghost skipped (matched via Goodreads series tag).
    # Low NOT skipped because short title "low" has different author.
    exported_titles = sorted(it.title for it in res.exported)
    assert exported_titles == ["Low", "The Wake"]
    assert [s.title for s in res.skipped_existing] == ["Tokyo Ghost"]
    assert res.goodreads_library_count == 2

    rows = list(csv.DictReader(io.StringIO(res.csv_content)))
    assert len(rows) == 2
    wake_row = next(r for r in rows if r["Title"] == "The Wake")
    assert wake_row["Exclusive Shelf"] == "to-read"
    assert wake_row["Author"] == "Scott Snyder"
    assert wake_row["Year Published"] == "2013"


def test_goodreads_parse_export_csv() -> None:
    sample = (
        "Book Id,Title,Author,ISBN,ISBN13,Exclusive Shelf,Bookshelves\n"
        '555,"Punk Rock Jesus Deluxe Edition","Sean Gordon Murphy",="1234567890",="",read,read\n'
    )
    books = GoodreadsClient.parse_export_csv(sample)
    assert len(books) == 1
    assert books[0].shelf == "read"
    assert books[0].isbn == "1234567890"

    # UTF-8 BOM CSV must still parse cleanly
    bom_csv = "\ufeff" + sample
    bom_books = GoodreadsClient.parse_export_csv(bom_csv)
    assert len(bom_books) == 1
    assert bom_books[0].title == "Punk Rock Jesus Deluxe Edition"


def test_anilist_export_no_fuzzy_match_and_viewer_mismatch(tmp_path: Path) -> None:
    import pytest

    repo = _make_repo(tmp_path)
    repo.create_series(
        SeriesCreate(
            title="Obscure Nonexistent Manga",
            media_type=MediaType.MANGA,
            profile_id="manga-tankobon-default",
            status=SeriesStatus.WANTED,
        )
    )
    mutated: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        q = body["query"]
        if "Viewer" in q:
            return httpx.Response(200, json={"data": {"Viewer": {"id": 42}}})
        if "MediaListCollection" in q:
            return httpx.Response(200, json={"data": {"MediaListCollection": {"lists": []}}})
        if "SaveMediaListEntry" in q:
            mutated.append(body["variables"]["mediaId"])
            return httpx.Response(
                200, json={"data": {"SaveMediaListEntry": {"id": 1, "status": "PLANNING"}}}
            )
        return httpx.Response(
            200,
            json={
                "data": {
                    "Page": {
                        "media": [
                            {
                                "id": 9999,
                                "title": {"english": "Completely Different Manga"},
                                "synonyms": [],
                            }
                        ]
                    }
                }
            },
        )

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
            client = AniListClient(access_token="tok", client=hc)
            svc = AniListExportService(repo, client)

            # Fuzzy mismatch must go to unmatched, NOT mutate AniList
            res = await svc.export_tbr(dry_run=False)
            assert res.unmatched == ["Obscure Nonexistent Manga"]
            assert mutated == []

            # Mismatched user_id must be rejected on non-dry-run export
            with pytest.raises(ValueError, match="authenticated token"):
                await svc.export_tbr(user_id=999, dry_run=False)

    asyncio.run(_run())


def test_goodreads_csv_formula_sanitization(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    s = repo.create_series(
        SeriesCreate(
            title="=HYPERLINK(\"http://evil\")",
            media_type=MediaType.COMICS,
            profile_id="comics-collected-default",
            authors="+SUM(1,2)",
            publisher="@cmd",
        )
    )
    csv_out = GoodreadsClient.build_tbr_csv([s])
    rows = list(csv.DictReader(io.StringIO(csv_out)))
    assert rows[0]["Title"].startswith("'")
    assert rows[0]["Author"].startswith("'")
    assert rows[0]["Publisher"].startswith("'")


def test_export_api_routes_and_modal_html(tmp_path: Path) -> None:
    cfg = GrimoirrSettings(
        db_path=tmp_path / "api.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        # Goodreads export without CSV, blank/BOM, missing Title, or no media_types -> 422
        assert client.post("/api/v1/export/goodreads", json={}).status_code == 422
        assert (
            client.post("/api/v1/export/goodreads", json={"existing_csv": "\ufeff   "}).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/export/goodreads",
                json={"existing_csv": "WrongCol,Other\n1,2\n"},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/export/goodreads",
                json={"existing_csv": "Title,Author\n", "media_types": []},
            ).status_code
            == 422
        )

        # Removed Goodreads RSS settings stay absent from config & status
        sys_cfg = client.get("/api/v1/system/config").json()
        assert "goodreads_user_id" not in sys_cfg
        assert "has_goodreads_rss_key" not in sys_cfg
        assert "goodreads" not in client.get("/api/v1/system/status").json()["integrations"]

        # Goodreads export with existing_csv works offline
        repo: GrimoirrRepository = app.state.repo
        repo.create_series(
            SeriesCreate(
                title="Hard Boiled",
                media_type=MediaType.COMICS,
                profile_id="comics-collected-default",
                status=SeriesStatus.WANTED,
            )
        )
        repo.create_series(
            SeriesCreate(
                title="Heavy Liquid",
                media_type=MediaType.COMICS,
                profile_id="comics-collected-default",
                status=SeriesStatus.WANTED,
            )
        )
        csv_in = (
            "Book Id,Title,Author,Exclusive Shelf,Bookshelves\n"
            "1,Hard Boiled,Frank Miller,to-read,to-read\n"
        )
        r = client.post(
            "/api/v1/export/goodreads",
            json={"existing_csv": csv_in, "media_types": ["comics"]},
        )
        assert r.status_code == 200
        data = r.json()
        assert [it["title"] for it in data["exported"]] == ["Heavy Liquid"]
        assert [it["title"] for it in data["skipped_existing"]] == ["Hard Boiled"]

        # AniList export without token -> 503
        r = client.post("/api/v1/export/anilist", json={})
        assert r.status_code == 503

        # UI uses <dialog id="tracker-sync-modal"> instead of inline #anilist-form
        html = client.get("/").text
        assert 'id="tracker-sync-modal"' in html
        assert 'id="anilist-form"' not in html
