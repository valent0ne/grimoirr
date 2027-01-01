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
        async def search(self, query: str, **_kwargs):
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
    from grimoirr.scheduler import AutomationScheduler

    base = tmp_path / "dl"
    base.mkdir()
    outside = tmp_path / "secret.cbz"
    outside.write_bytes(b"secret")
    link = base / "link.cbz"
    link.symlink_to(outside)
    good = base / "ok.cbz"
    good.write_bytes(b"ok")

    assert AutomationScheduler.resolve_under(base, str(outside), "secret.cbz") is None
    assert AutomationScheduler.resolve_under(base, None, "../secret.cbz") is None
    assert AutomationScheduler.resolve_under(base, str(base), ".") is None
    assert AutomationScheduler.resolve_under(base, str(link), "link.cbz") is None
    assert AutomationScheduler.resolve_under(base, str(good), "ok.cbz") == good


def test_match_series_strict_and_watchdog_resets_downloading(tmp_path: Path) -> None:
    from grimoirr.scheduler import AutomationScheduler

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
    assert (
        AutomationScheduler.match_series_for_download("Die Hard Year One.cbz", series_list) is None
    )
    assert (
        AutomationScheduler.match_series_for_download("DIE Vol. 1 (2020).cbz", series_list).id
        == die.id
    )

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
        async def search(self, query: str, **_kwargs):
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
        async def search(self, query: str, **_kwargs):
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


def test_import_sweep_auto_removes_completed_transmission_torrent(tmp_path: Path) -> None:
    import zipfile

    from grimoirr.adapters.transmission import TransmissionTorrent

    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    tx_dir = tmp_path / "tx"
    rel = tx_dir / "AutoDel v01 (2024)"
    rel.mkdir(parents=True)
    with zipfile.ZipFile(rel / "AutoDel v01 (2024).cbz", "w") as zf:
        zf.writestr("001.jpg", b"\xff\xd8\xff\xe0" + b"x" * 1_050_000)

    repo = _make_repo(tmp_path)
    repo.create_series(
        SeriesCreate(
            title="AutoDel",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
            status=SeriesStatus.WANTED,
        )
    )
    removed_calls: list[tuple[list[int], bool]] = []

    class FakeTx:
        async def list_torrents(self):
            return [
                TransmissionTorrent(
                    id=42,
                    name="AutoDel v01 (2024)",
                    percent_done=1.0,
                    download_dir=str(tx_dir),
                    total_size=1_050_000,
                )
            ]

        async def remove_torrents(self, ids: list[int], delete_local_data: bool = False) -> None:
            removed_calls.append((ids, delete_local_data))

    settings = GrimoirrSettings(
        db_path=tmp_path / "autodel.db",
        comics_root=comics,
        manga_root=manga,
        transmission_download_dir=tx_dir,
        scheduler_enabled=False,
        remove_completed_torrents=False,
    )
    sched = AutomationScheduler(settings, repo)
    # Default off -> torrent kept
    asyncio.run(sched.run_import_sweep(tx_client=FakeTx()))
    assert removed_calls == []

    # Enabled -> torrent removed with local data after copy
    sched.set_remove_completed_torrents(True)
    rep = asyncio.run(sched.run_import_sweep(tx_client=FakeTx()))
    assert rep["removed_torrents"] == 1
    assert removed_calls == [([42], True)]


def test_scheduler_skips_processed_download_and_prefilters_complete_wanted(
    tmp_path: Path,
) -> None:
    import zipfile

    from grimoirr.adapters.transmission import TransmissionTorrent
    from grimoirr.models import OwnedVolume, QualityProfile, UpgradeMode

    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    tx_dir = tmp_path / "tx"
    rel = tx_dir / "DoneOnce v01 (2024)"
    rel.mkdir(parents=True)
    with zipfile.ZipFile(rel / "DoneOnce v01 (2024).cbz", "w") as zf:
        zf.writestr("001.jpg", b"\xff\xd8\xff\xe0" + b"x" * 1_050_000)

    repo = _make_repo(tmp_path)
    repo.upsert_profile(
        QualityProfile(
            id="manga-no-upgrade",
            name="Manga No Upgrade",
            media_type=MediaType.MANGA,
            upgrade_mode=UpgradeMode.OFF,
        )
    )
    series = repo.create_series(
        SeriesCreate(
            title="DoneOnce",
            media_type=MediaType.MANGA,
            profile_id="manga-no-upgrade",
            status=SeriesStatus.WANTED,
            total_volumes=1,
        )
    )
    repo.add_owned_volume(
        OwnedVolume(
            series_id=series.id,
            volume_label="v01",
            filename="DoneOnce v01 (2024).cbz",
            size_bytes=1_050_000,
        )
    )

    class FakeTx:
        async def list_torrents(self):
            return [
                TransmissionTorrent(
                    id=77,
                    name="DoneOnce v01 (2024)",
                    percent_done=1.0,
                    download_dir=str(tx_dir),
                    total_size=1_050_000,
                )
            ]

    settings = GrimoirrSettings(
        db_path=tmp_path / "proc.db",
        comics_root=comics,
        manga_root=manga,
        transmission_download_dir=tx_dir,
        scheduler_enabled=False,
        search_delay_seconds=0,
    )
    sched = AutomationScheduler(settings, repo)
    # First sweep processes and marks tx:77 processed
    rep1 = asyncio.run(sched.run_import_sweep(tx_client=FakeTx()))
    assert rep1["imported"] == 1
    # Second sweep skips tx:77 completely (0 imported, 0 skipped)
    rep2 = asyncio.run(sched.run_import_sweep(tx_client=FakeTx()))
    assert rep2["imported"] == 0
    assert rep2["skipped"] == 0

    # Pre-filter skips Prowlarr when all volumes owned and upgrade_mode=OFF
    search_calls: list[str] = []

    class FakeProwlarr:
        async def search(self, query: str, **_kwargs):
            search_calls.append(query)
            return []

    repo.update_series_status(series.id, SeriesStatus.WANTED)
    asyncio.run(sched.run_wanted_search(prowlarr_client=FakeProwlarr()))
    assert search_calls == []

    # notify_download_started immediately wakes both idle events independently
    assert not sched._wake_events["import"].is_set()
    assert not sched._wake_events["watchdog"].is_set()
    sched.notify_download_started()
    assert sched._wake_events["import"].is_set()
    assert sched._wake_events["watchdog"].is_set()
    assert sched._idle_import_mode is False


def test_corrupt_download_blocklists_and_stops_regrab_loop(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="Gantz",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
            status=SeriesStatus.DOWNLOADING,
            total_volumes=37,
        )
    )
    sab_dir = tmp_path / "sab_done"
    rel_dir = sab_dir / "Gantz.v15.(2011).(null-DCP)"
    rel_dir.mkdir(parents=True)
    bad_cbz = rel_dir / "Gantz.v15.(2011).(null-DCP).cbz"
    bad_cbz.write_bytes(b"not a valid archive")

    class FakeSab:
        async def get_history(self, limit: int = 30):
            return [
                SabnzbdItem(
                    nzo_id="n-gantz-15",
                    name="Gantz.v15.(2011).(null-DCP)",
                    status="Completed",
                    storage=str(rel_dir),
                )
            ]

    grabbed: list[ReleaseCandidate] = []

    class FakeProwlarr:
        async def search(self, query: str, **_kwargs):
            return [
                ReleaseCandidate(
                    title="Gantz v15 (2011) (null-DCP)",
                    protocol=ReleaseProtocol.USENET,
                    guid="gantz-v15-bad",
                    indexer_id=1,
                    size_bytes=200_000_000,
                )
            ]

        async def grab(self, candidate: ReleaseCandidate) -> None:
            grabbed.append(candidate)

    settings = GrimoirrSettings(
        db_path=tmp_path / "sched.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        sabnzbd_download_dir=sab_dir,
        scheduler_enabled=False,
        search_delay_seconds=0,
    )
    sched = AutomationScheduler(settings, repo)
    imp = asyncio.run(sched.run_import_sweep(sab_client=FakeSab()))
    assert imp["imported"] == 0
    assert repo.get_series(series.id).status == SeriesStatus.WANTED
    assert repo.is_blocklisted("Gantz v15 (2011) (null-DCP)", series_id=series.id) is True

    res = asyncio.run(sched.run_wanted_search(prowlarr_client=FakeProwlarr()))
    assert res["grabbed"] == []
    assert grabbed == []


def test_empty_and_all_skipped_downloads_are_blocklisted(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="LoopGuard",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
            status=SeriesStatus.DOWNLOADING,
            total_volumes=5,
        )
    )
    sab_dir = tmp_path / "sab_done"
    empty_dir = sab_dir / "LoopGuard.v02.(2024)"
    empty_dir.mkdir(parents=True)
    (empty_dir / "readme.nfo").write_text("no archive here")

    dup_dir = sab_dir / "LoopGuard.v01.(2024)"
    dup_dir.mkdir(parents=True)
    dup_cbz = dup_dir / "LoopGuard v01 (2024).cbz"
    with zipfile.ZipFile(dup_cbz, "w") as zf:
        zf.writestr("001.jpg", b"\xff\xd8\xff\xe0" + b"x" * 1_050_000)

    # Pre-seed identical file in manga library so import skips it
    dest_dir = tmp_path / "manga" / "LoopGuard"
    dest_dir.mkdir(parents=True)
    dest_cbz = dest_dir / "LoopGuard - v01 (2024).cbz"
    dest_cbz.write_bytes(dup_cbz.read_bytes())

    class FakeSab:
        async def get_history(self, limit: int = 30):
            return [
                SabnzbdItem(
                    nzo_id="n-empty",
                    name="LoopGuard.v02.(2024)",
                    status="Completed",
                    storage=str(empty_dir),
                ),
                SabnzbdItem(
                    nzo_id="n-dup",
                    name="LoopGuard.v01.(2024)",
                    status="Completed",
                    storage=str(dup_dir),
                ),
            ]

    settings = GrimoirrSettings(
        db_path=tmp_path / "sched.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        sabnzbd_download_dir=sab_dir,
        scheduler_enabled=False,
        search_delay_seconds=0,
    )
    sched = AutomationScheduler(settings, repo)
    rep = asyncio.run(sched.run_import_sweep(sab_client=FakeSab()))
    assert rep["imported"] == 0
    assert rep["skipped"] == 1
    assert repo.get_series(series.id).status == SeriesStatus.WANTED

    entries = {e.release_title: e.reason for e in repo.list_blocklist()}
    assert entries["LoopGuard.v02.(2024)"] == "no importable archive files found"
    assert entries["LoopGuard.v01.(2024)"] == "all files already owned (skipped)"


def test_scheduler_respects_telegram_notification_toggles(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="QuietHero",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
            status=SeriesStatus.WANTED,
        )
    )

    sab_dir = tmp_path / "sab_tg"
    item_dir = sab_dir / "QuietHero.v01.(2024)"
    item_dir.mkdir(parents=True)
    cbz_path = item_dir / "QuietHero v01 (2024).cbz"
    with zipfile.ZipFile(cbz_path, "w") as zf:
        zf.writestr("001.jpg", b"\xff\xd8\xff\xe0" + b"x" * 1_050_000)

    class FakeSab:
        async def get_history(self, limit: int = 30):
            return [
                SabnzbdItem(
                    nzo_id="n-tg",
                    name="QuietHero.v01.(2024)",
                    status="Completed",
                    storage=str(item_dir),
                )
            ]

    class FakeProwlarr:
        async def search(self, query: str, **_kwargs):
            return [
                ReleaseCandidate(
                    title="QuietHero v01 (2024) (Digital)",
                    protocol=ReleaseProtocol.USENET,
                    guid="qh-v01",
                    indexer_id=1,
                    size_bytes=100_000_000,
                )
            ]

        async def grab(self, candidate: ReleaseCandidate) -> None:
            return None

    events: list[tuple[str, str]] = []

    class FakeNotifier:
        async def notify_grabbed(
            self,
            series_title: str,
            release_title: str,
            score: int,
            *,
            cover_url: str | None = None,
            series_id: int | None = None,
        ) -> None:
            events.append(("grab", series_title))

        async def notify_imported(
            self,
            series_title: str,
            count: int,
            *,
            cover_url: str | None = None,
            series_id: int | None = None,
        ) -> None:
            events.append(("import", series_title))

    # Master switch off: _build_telegram_notifier returns None and explicit notifier skipped
    off_cfg = GrimoirrSettings(
        db_path=tmp_path / "sched.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        sabnzbd_download_dir=sab_dir,
        telegram_bot_token="tok",
        telegram_chat_id="123",
        telegram_enabled=False,
        scheduler_enabled=False,
        search_delay_seconds=0,
    )
    sched_off = AutomationScheduler(off_cfg, repo)
    assert sched_off._build_telegram_notifier() is None
    asyncio.run(
        sched_off.run_wanted_search(prowlarr_client=FakeProwlarr(), notifier=FakeNotifier())
    )
    asyncio.run(sched_off.run_import_sweep(sab_client=FakeSab(), notifier=FakeNotifier()))
    assert events == []

    # Per-event grab toggle off
    repo.update_series_status(series.id, SeriesStatus.WANTED)
    no_grab_cfg = GrimoirrSettings(
        db_path=tmp_path / "sched.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        sabnzbd_download_dir=sab_dir,
        telegram_bot_token="tok",
        telegram_chat_id="123",
        telegram_enabled=True,
        telegram_notify_on_grab=False,
        telegram_notify_on_import=True,
        scheduler_enabled=False,
        search_delay_seconds=0,
    )
    sched_no_grab = AutomationScheduler(no_grab_cfg, repo)
    asyncio.run(
        sched_no_grab.run_wanted_search(prowlarr_client=FakeProwlarr(), notifier=FakeNotifier())
    )
    assert events == []

    # Per-event import toggle off
    no_import_cfg = GrimoirrSettings(
        db_path=tmp_path / "sched.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        sabnzbd_download_dir=sab_dir,
        telegram_bot_token="tok",
        telegram_chat_id="123",
        telegram_enabled=True,
        telegram_notify_on_grab=True,
        telegram_notify_on_import=False,
        scheduler_enabled=False,
        search_delay_seconds=0,
    )
    sched_no_import = AutomationScheduler(no_import_cfg, repo)
    asyncio.run(sched_no_import.run_import_sweep(sab_client=FakeSab(), notifier=FakeNotifier()))
    assert events == []

    # Enabled toggles DO send grab and import notifications
    class FakeProwlarr2:
        async def search(self, query: str, **_kwargs):
            return [
                ReleaseCandidate(
                    title="QuietHero v02 (2024) (Digital)",
                    protocol=ReleaseProtocol.USENET,
                    guid="qh-v02",
                    indexer_id=1,
                    size_bytes=100_000_000,
                )
            ]

        async def grab(self, candidate: ReleaseCandidate) -> None:
            return None

    repo.update_series_status(series.id, SeriesStatus.WANTED)
    on_cfg = GrimoirrSettings(
        db_path=tmp_path / "sched.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        sabnzbd_download_dir=sab_dir,
        telegram_bot_token="tok",
        telegram_chat_id="123",
        telegram_enabled=True,
        telegram_notify_on_grab=True,
        telegram_notify_on_import=True,
        scheduler_enabled=False,
        search_delay_seconds=0,
    )
    sched_on = AutomationScheduler(on_cfg, repo)
    assert sched_on._build_telegram_notifier() is not None
    asyncio.run(
        sched_on.run_wanted_search(prowlarr_client=FakeProwlarr2(), notifier=FakeNotifier())
    )
    assert ("grab", "QuietHero") in events

    item_dir2 = sab_dir / "QuietHero.v02.(2024)"
    item_dir2.mkdir(parents=True)
    with zipfile.ZipFile(item_dir2 / "QuietHero v02 (2024).cbz", "w") as zf:
        zf.writestr("001.jpg", b"\xff\xd8\xff\xe0" + b"x" * 1_050_000)

    class FakeSab2:
        async def get_history(self, limit: int = 30):
            return [
                SabnzbdItem(
                    nzo_id="n-tg-2",
                    name="QuietHero.v02.(2024)",
                    status="Completed",
                    storage=str(item_dir2),
                )
            ]

    asyncio.run(sched_on.run_import_sweep(sab_client=FakeSab2(), notifier=FakeNotifier()))
    assert ("import", "QuietHero") in events


def test_watchdog_resets_stale_downloading_and_search_targets_series_ids(
    tmp_path: Path,
) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from grimoirr.db.tables import SeriesTable

    repo = _make_repo(tmp_path)
    stale = repo.create_series(
        SeriesCreate(
            title="StaleSeries",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
            status=SeriesStatus.DOWNLOADING,
        )
    )
    active = repo.create_series(
        SeriesCreate(
            title="ActiveSeries",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
            status=SeriesStatus.DOWNLOADING,
        )
    )
    other = repo.create_series(
        SeriesCreate(
            title="OtherWanted",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
            status=SeriesStatus.WANTED,
        )
    )
    old_ts = datetime.now(UTC) - timedelta(minutes=30)
    with repo._session_factory() as session:
        session.execute(
            update(SeriesTable)
            .where(SeriesTable.id.in_([stale.id, active.id]))
            .values(updated_at=old_ts)
        )
        session.commit()

    class FakeSab:
        async def get_history(self, limit: int = 30):
            return []

        async def get_queue(self):
            return [
                SabnzbdItem(
                    nzo_id="a1",
                    name="ActiveSeries v01 (2024).cbz",
                    status="Downloading",
                )
            ]

    cfg = GrimoirrSettings(
        db_path=tmp_path / "sched.db",
        comics_root=tmp_path / "comics",
        manga_root=tmp_path / "manga",
        scheduler_enabled=False,
        search_delay_seconds=0,
    )
    sched = AutomationScheduler(cfg, repo)
    wd_res = asyncio.run(sched.run_watchdog_sweep(sab_client=FakeSab()))
    assert wd_res["reset_stale"] == ["StaleSeries"]
    assert repo.get_series(stale.id).status == SeriesStatus.WANTED
    assert repo.get_series(active.id).status == SeriesStatus.DOWNLOADING

    searched_queries: list[str] = []

    class FakeProwlarr:
        async def search(self, query: str, **_kwargs):
            searched_queries.append(query)
            return []

        async def grab(self, candidate: ReleaseCandidate) -> None:
            return None

    res = asyncio.run(
        sched.run_wanted_search(prowlarr_client=FakeProwlarr(), series_ids={stale.id})
    )
    assert res["searched"] == 1
    assert any("StaleSeries" in q for q in searched_queries)
    assert not any(other.title in q for q in searched_queries)
