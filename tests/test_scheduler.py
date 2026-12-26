import asyncio
import zipfile
from pathlib import Path

from grimoirr.adapters.komga import KomgaLibrary
from grimoirr.adapters.sabnzbd import SabnzbdItem
from grimoirr.config import GrimoirrSettings
from grimoirr.db import GrimoirrRepository, create_session_factory, create_sqlite_engine, init_db
from grimoirr.db.repository import DEFAULT_MANGA_PROFILE_ID
from grimoirr.models import (
    MediaType,
    ReleaseCandidate,
    ReleaseProtocol,
    SeriesCreate,
    SeriesStatus,
)
from grimoirr.scheduler import AutomationScheduler


def _make_repo(tmp_path: Path) -> GrimoirrRepository:
    engine = create_sqlite_engine(tmp_path / "sched.db")
    init_db(engine)
    repo = GrimoirrRepository(create_session_factory(engine))
    repo.seed_default_profiles()
    return repo


def test_scheduler_import_sweep_moves_sab_and_scans_komga(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="Homunculus",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
        )
    )
    sab_dir = tmp_path / "sab_done"
    sab_dir.mkdir()
    cbz = sab_dir / "Homunculus v01 (2024) (Digital).cbz"
    with zipfile.ZipFile(cbz, "w") as zf:
        zf.writestr("001.jpg", b"x" * 2_000_000)

    settings = GrimoirrSettings(
        db_path=tmp_path / "sched.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        sabnzbd_download_dir=sab_dir,
        scheduler_enabled=False,
        puid=1000,
        pgid=100,
    )
    scanned: list[str] = []

    class FakeSab:
        async def get_history(self, limit: int = 30):
            return [
                SabnzbdItem(
                    nzo_id="n1",
                    name="Homunculus v01 (2024) (Digital)",
                    status="Completed",
                    storage=str(cbz),
                )
            ]

    class FakeKomga:
        async def list_libraries(self):
            return [KomgaLibrary(id="lib-m", name="Manga")]

        async def scan_library(self, library_id: str) -> None:
            scanned.append(library_id)

    sched = AutomationScheduler(settings, repo)
    result = asyncio.run(
        sched.run_import_sweep(sab_client=FakeSab(), komga_client=FakeKomga())
    )
    assert result["imported"] == 1
    assert result["scanned_libraries"] == 1
    assert scanned == ["lib-m"]
    assert not cbz.exists()
    assert len(repo.list_owned_volumes(series.id)) == 1


def test_scheduler_wanted_search_grabs_best_and_marks_downloading(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="Homunculus",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
        )
    )
    grabbed: list[ReleaseCandidate] = []

    class FakeProwlarr:
        async def search(self, query: str):
            return [
                ReleaseCandidate(
                    title='botscrape scrape [Homunculus] junk.cbz.vol07+08.par2',
                    protocol=ReleaseProtocol.USENET,
                    guid="bad",
                    indexer_id=1,
                    size_bytes=50_000_000,
                ),
                ReleaseCandidate(
                    title="Homunculus v09-10 (2024) (Digital) (DigitalGroup)",
                    protocol=ReleaseProtocol.USENET,
                    guid="good",
                    indexer_id=2,
                    size_bytes=1_800_000_000,
                ),
            ]

        async def grab(self, candidate: ReleaseCandidate) -> None:
            grabbed.append(candidate)

    settings = GrimoirrSettings(db_path=tmp_path / "sched.db", scheduler_enabled=False)
    sched = AutomationScheduler(settings, repo)
    result = asyncio.run(sched.run_wanted_search(prowlarr_client=FakeProwlarr()))
    assert result["searched"] == 1
    assert result["grabbed"] == ["Homunculus v09-10 (2024) (Digital) (DigitalGroup)"]
    assert grabbed[0].guid == "good"
    assert repo.get_series(series.id).status == SeriesStatus.DOWNLOADING


def test_resolve_under_blocks_traversal_and_symlinks(tmp_path: Path) -> None:
    from grimoirr.scheduler import _resolve_under

    base = tmp_path / "dl"
    base.mkdir()
    outside = tmp_path / "secret.cbz"
    outside.write_bytes(b"secret")
    link = base / "link.cbz"
    link.symlink_to(outside)
    good = base / "ok.cbz"
    good.write_bytes(b"ok")

    assert _resolve_under(base, str(outside), "secret.cbz") is None
    assert _resolve_under(base, None, "../secret.cbz") is None
    assert _resolve_under(base, str(base), ".") is None
    assert _resolve_under(base, str(link), "link.cbz") is None
    assert _resolve_under(base, str(good), "ok.cbz") == good


def test_match_series_strict_and_watchdog_resets_downloading(tmp_path: Path) -> None:
    from grimoirr.scheduler import _match_series_for_download

    repo = _make_repo(tmp_path)
    die = repo.create_series(
        SeriesCreate(
            title="DIE",
            media_type=MediaType.COMICS,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
            status=SeriesStatus.DOWNLOADING,
        )
    )
    series_list = [die]
    assert _match_series_for_download("Die Hard Year One.cbz", series_list) is None
    assert _match_series_for_download("DIE Vol. 1 (2020).cbz", series_list).id == die.id

    # Missing volume 2 must still be grabbed even when volume 1 is already owned
    from grimoirr.models import ArchiveFormat, EditionTier, OwnedVolume

    manga = repo.create_series(
        SeriesCreate(
            title="Homunculus",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
            status=SeriesStatus.WANTED,
        )
    )
    repo.add_owned_volume(
        OwnedVolume(
            series_id=manga.id,
            volume_label="v01",
            filename="Homunculus v01 (2023).cbz",
            archive_format=ArchiveFormat.CBZ,
            edition_tier=EditionTier.VOLUME,
            score=950,
            size_bytes=500_000_000,
        )
    )
    grabbed: list[ReleaseCandidate] = []

    class FakeProwlarr:
        async def search(self, query: str):
            return [
                ReleaseCandidate(
                    title="Homunculus v02 (2023) (Digital).cbz",
                    protocol=ReleaseProtocol.TORRENT,
                    seeders=5,
                    guid="g2",
                    indexer_id=1,
                    size_bytes=500_000_000,
                )
            ]

        async def grab(self, candidate: ReleaseCandidate) -> None:
            grabbed.append(candidate)

    settings = GrimoirrSettings(
        db_path=tmp_path / "sched.db", scheduler_enabled=False, search_delay_seconds=0
    )
    sched = AutomationScheduler(settings, repo)
    asyncio.run(sched.run_wanted_search(prowlarr_client=FakeProwlarr()))
    assert [c.guid for c in grabbed] == ["g2"]


def test_wanted_search_respects_per_volume_monitoring(tmp_path: Path) -> None:
    from grimoirr.models import ArchiveFormat, EditionTier, OwnedVolume

    repo = _make_repo(tmp_path)
    manga = repo.create_series(
        SeriesCreate(
            title="MonTest",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
            status=SeriesStatus.WANTED,
            total_volumes=3,
        )
    )
    repo.add_owned_volume(
        OwnedVolume(
            series_id=manga.id,
            volume_label="v01",
            filename="MonTest v01 (2024).cbz",
            archive_format=ArchiveFormat.CBZ,
            edition_tier=EditionTier.VOLUME,
            score=900,
            size_bytes=500_000_000,
        )
    )
    # Explicitly unmonitor missing volume 2; volume 3 remains monitored
    repo.set_volume_monitored(manga.id, 2, False)

    grabbed: list[ReleaseCandidate] = []

    class FakeProwlarr:
        async def search(self, query: str):
            return [
                ReleaseCandidate(
                    title="MonTest v02 (2024) (Digital).cbz",
                    protocol=ReleaseProtocol.USENET,
                    guid="skip-v2",
                    indexer_id=1,
                    size_bytes=500_000_000,
                ),
                ReleaseCandidate(
                    title="MonTest v03 (2024) (Digital).cbz",
                    protocol=ReleaseProtocol.TORRENT,
                    seeders=5,
                    guid="grab-v3",
                    indexer_id=1,
                    size_bytes=500_000_000,
                ),
            ]

        async def grab(self, candidate: ReleaseCandidate) -> None:
            grabbed.append(candidate)

    settings = GrimoirrSettings(
        db_path=tmp_path / "mon.db", scheduler_enabled=False, search_delay_seconds=0
    )
    sched = AutomationScheduler(settings, repo)
    asyncio.run(sched.run_wanted_search(prowlarr_client=FakeProwlarr()))
    assert [c.guid for c in grabbed] == ["grab-v3"]
