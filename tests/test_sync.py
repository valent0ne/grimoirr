import asyncio
import zipfile
from pathlib import Path

import httpx

from grimoirr.adapters import AniListClient
from grimoirr.db import GrimoirrRepository, create_session_factory, create_sqlite_engine, init_db
from grimoirr.db.repository import DEFAULT_MANGA_PROFILE_ID
from grimoirr.importer import ArchiveValidator
from grimoirr.models import MediaType, SeriesCreate
from grimoirr.sync import AniListSyncService, KomgaSyncService


def _make_repo(tmp_path: Path) -> GrimoirrRepository:
    engine = create_sqlite_engine(tmp_path / "grimoirr.db")
    init_db(engine)
    repo = GrimoirrRepository(create_session_factory(engine))
    repo.seed_default_profiles()
    return repo


def test_anilist_sync_is_idempotent(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "MediaListCollection": {
                        "lists": [
                            {
                                "entries": [
                                    {
                                        "status": "PLANNING",
                                        "media": {
                                            "id": 777,
                                            "status": "FINISHED",
                                            "volumes": 10,
                                            "title": {"english": "Example Manga", "romaji": ""},
                                            "startDate": {"year": 2021},
                                            "endDate": {"year": 2024},
                                            "description": "<b>Test</b> synopsis.",
                                            "genres": ["Drama", "Mystery"],
                                            "staff": {
                                                "edges": [
                                                    {
                                                        "role": "Story & Art",
                                                        "node": {"name": {"full": "Author One"}},
                                                    }
                                                ]
                                            },
                                            "coverImage": {"large": "https://img.example/m.jpg"},
                                        },
                                    }
                                ]
                            }
                        ]
                    }
                }
            },
        )

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            svc = AniListSyncService(repo, AniListClient("tok", client=http))
            first = await svc.sync_user(user_id=1)
            second = await svc.sync_user(user_id=1)
            assert first.added == ["Example Manga"]
            assert second.added == []
            assert second.existing == ["Example Manga"]
            saved = repo.find_series_by_external_id("anilist", "777")
            assert saved is not None
            assert saved.authors == "Author One"
            assert saved.genres == "Drama, Mystery"
            assert saved.start_year == 2021 and saved.end_year == 2024
            assert saved.synopsis == "Test synopsis."

    asyncio.run(run())


def test_komga_local_scan_records_volumes_idempotently(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="Example Manga",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
        )
    )
    manga_dir = tmp_path / "manga" / "Example Manga"
    manga_dir.mkdir(parents=True)
    with zipfile.ZipFile(manga_dir / "Example Manga v01 (2024).cbz", "w") as zf:
        zf.writestr("001.jpg", b"z" * 200)

    svc = KomgaSyncService(
        repo,
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        validator=ArchiveValidator(min_size_bytes=50),
    )
    first = svc.scan_series(series.id)
    second = svc.scan_series(series.id)
    assert first.discovered == 1 and first.added == 1
    assert second.discovered == 1 and second.added == 0

    # Deleting file on disk prunes it from owned_volumes
    (manga_dir / "Example Manga v01 (2024).cbz").unlink()
    third = svc.scan_series(series.id)
    assert third.discovered == 0
    assert repo.list_owned_volumes(series.id) == []


def test_anilist_sync_updates_total_volumes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    state = {"volumes": 10}

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "MediaListCollection": {
                        "lists": [
                            {
                                "entries": [
                                    {
                                        "status": "CURRENT",
                                        "media": {
                                            "id": 888,
                                            "status": "RELEASING",
                                            "volumes": state["volumes"],
                                            "title": {"english": "Ongoing Manga", "romaji": ""},
                                            "startDate": {"year": 2022},
                                            "coverImage": {"large": "https://img.example/o.jpg"},
                                        },
                                    }
                                ]
                            }
                        ]
                    }
                }
            },
        )

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            svc = AniListSyncService(repo, AniListClient("tok", client=http))
            await svc.sync_user(user_id=1)
            state["volumes"] = 14
            await svc.sync_user(user_id=1)

    asyncio.run(run())
    found = repo.find_series_by_external_id("anilist", "888")
    assert found is not None and found.total_volumes == 14


def test_anilist_sync_handles_folder_collision_and_zero_volumes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    # Manually pre-added series without external_id
    repo.create_series(
        SeriesCreate(
            title="Existing Manga",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
        )
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "MediaListCollection": {
                        "lists": [
                            {
                                "entries": [
                                    {
                                        "status": "PLANNING",
                                        "media": {
                                            "id": 991,
                                            "status": "RELEASING",
                                            "volumes": 0,
                                            "title": {"english": "Existing Manga", "romaji": ""},
                                            "startDate": {"year": 2023},
                                            "coverImage": {"large": None},
                                        },
                                    },
                                    {
                                        "status": "PLANNING",
                                        "media": {
                                            "id": 992,
                                            "status": "RELEASING",
                                            "volumes": 0,
                                            "title": {"english": "Fresh Zero Vols", "romaji": ""},
                                            "startDate": {"year": 2024},
                                            "coverImage": {"large": None},
                                        },
                                    },
                                ]
                            }
                        ]
                    }
                }
            },
        )

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            svc = AniListSyncService(repo, AniListClient("tok", client=http))
            res = await svc.sync_user(user_id=1)
            assert "Existing Manga" in res.existing
            assert res.added == ["Fresh Zero Vols"]

    asyncio.run(run())
    fresh = repo.find_series_by_external_id("anilist", "992")
    assert fresh is not None and fresh.total_volumes is None


def test_komga_local_scan_updates_size_bytes_when_file_replaced_in_place(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="Example Manga",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
        )
    )
    manga_dir = tmp_path / "manga" / "Example Manga"
    manga_dir.mkdir(parents=True)
    cbz_path = manga_dir / "Example Manga v01 (2024).cbz"
    with zipfile.ZipFile(cbz_path, "w") as zf:
        zf.writestr("001.jpg", b"a" * 200)

    scanner = KomgaSyncService(
        repo,
        tmp_path / "comics",
        tmp_path / "manga",
        validator=ArchiveValidator(min_size_bytes=10),
    )
    first = scanner.scan_series(series.id)
    assert first.discovered == 1 and first.added == 1
    initial_size = cbz_path.stat().st_size
    assert repo.list_owned_volumes(series.id)[0].size_bytes == initial_size

    with zipfile.ZipFile(cbz_path, "w") as zf:
        zf.writestr("001.jpg", b"a" * 200)
        zf.writestr("002.jpg", b"b" * 500)
    new_size = cbz_path.stat().st_size
    assert new_size > initial_size

    second = scanner.scan_series(series.id)
    assert second.discovered == 1 and second.added == 0
    assert repo.list_owned_volumes(series.id)[0].size_bytes == new_size


def test_komga_scan_prunes_when_series_folder_deleted_under_existing_root(tmp_path: Path) -> None:
    import shutil

    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="Vanished Manga",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
        )
    )
    manga_root = tmp_path / "manga"
    manga_dir = manga_root / "Vanished Manga"
    manga_dir.mkdir(parents=True)
    with zipfile.ZipFile(manga_dir / "Vanished Manga v01 (2024).cbz", "w") as zf:
        zf.writestr("001.jpg", b"a" * 200)

    scanner = KomgaSyncService(
        repo,
        tmp_path / "comics",
        manga_root,
        validator=ArchiveValidator(min_size_bytes=10),
    )
    scanner.scan_series(series.id)
    assert len(repo.list_owned_volumes(series.id)) == 1

    shutil.rmtree(manga_dir)
    assert manga_root.is_dir()
    scanner.scan_series(series.id)
    assert repo.list_owned_volumes(series.id) == []
