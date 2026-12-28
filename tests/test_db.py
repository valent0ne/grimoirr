from pathlib import Path

from grimoirr.db import GrimoirrRepository, create_session_factory, create_sqlite_engine, init_db
from grimoirr.db.repository import DEFAULT_COMICS_PROFILE_ID, DEFAULT_MANGA_PROFILE_ID
from grimoirr.models import (
    ArchiveFormat,
    EditionTier,
    MediaType,
    OwnedVolume,
    ReleaseProtocol,
    SeriesCreate,
)


def _make_repo(tmp_path: Path) -> GrimoirrRepository:
    engine = create_sqlite_engine(tmp_path / "grimoirr.db")
    init_db(engine)
    repo = GrimoirrRepository(create_session_factory(engine))
    repo.seed_default_profiles()
    return repo


def test_seed_default_profiles_idempotent(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    repo.seed_default_profiles()
    profiles = repo.list_profiles()
    assert {p.id for p in profiles} == {DEFAULT_COMICS_PROFILE_ID, DEFAULT_MANGA_PROFILE_ID}
    assert all(p.allow_singles is False for p in profiles)


def test_series_crud_owned_volume_and_blocklist(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    created = repo.create_series(
        SeriesCreate(
            title="Example Epic",
            media_type=MediaType.COMICS,
            profile_id=DEFAULT_COMICS_PROFILE_ID,
            external_provider="comicvine",
            external_id="12345",
            total_volumes=4,
        )
    )
    assert created.id > 0
    assert created.folder_name == "Example Epic"

    listed = repo.list_series(media_type=MediaType.COMICS)
    assert len(listed) == 1
    assert repo.list_series(media_type=MediaType.MANGA) == []

    vol = repo.add_owned_volume(
        OwnedVolume(
            series_id=created.id,
            volume_label="Compendium 1",
            filename="Example Epic Compendium (2024).cbz",
            archive_format=ArchiveFormat.CBZ,
            edition_tier=EditionTier.OMNIBUS,
            score=1650,
            size_bytes=500_000_000,
        )
    )
    assert vol.id is not None

    assert repo.is_blocklisted("Bad Release.cbz", series_id=created.id) is False
    repo.add_blocklist_entry(
        "Bad Release.cbz", ReleaseProtocol.USENET, "incomplete par2", series_id=created.id
    )
    assert repo.is_blocklisted("Bad Release.cbz", series_id=created.id) is True

    assert repo.delete_series(created.id) is True
    assert repo.get_series(created.id) is None


def test_owned_volume_upsert_blocklist_scoping_and_total_volumes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    s1 = repo.create_series(
        SeriesCreate(
            title="Series A",
            media_type=MediaType.COMICS,
            profile_id=DEFAULT_COMICS_PROFILE_ID,
        )
    )
    s2 = repo.create_series(
        SeriesCreate(
            title="Series B",
            media_type=MediaType.COMICS,
            profile_id=DEFAULT_COMICS_PROFILE_ID,
        )
    )

    repo.add_owned_volume(
        OwnedVolume(
            series_id=s1.id,
            volume_label="v01",
            filename="Series A v01.cbz",
            archive_format=ArchiveFormat.CBZ,
            edition_tier=EditionTier.VOLUME,
            score=500,
            size_bytes=100,
        )
    )
    repo.add_owned_volume(
        OwnedVolume(
            series_id=s1.id,
            volume_label="v01",
            filename="Series A v01.cbz",
            archive_format=ArchiveFormat.CBZ,
            edition_tier=EditionTier.DELUXE,
            score=1200,
            size_bytes=200,
        )
    )
    vols = repo.list_owned_volumes(s1.id)
    assert len(vols) == 1
    assert vols[0].score == 1200 and vols[0].size_bytes == 200

    # Series-scoped blocklist must not bleed into another series or global query
    repo.add_blocklist_entry("Only A.cbz", ReleaseProtocol.USENET, "corrupt", series_id=s1.id)
    assert repo.is_blocklisted("Only A.cbz", series_id=s1.id) is True
    assert repo.is_blocklisted("Only A.cbz", series_id=s2.id) is False
    assert repo.is_blocklisted("Only A.cbz") is False

    # Global blocklist matches everywhere
    repo.add_blocklist_entry("Global Bad.cbz", ReleaseProtocol.TORRENT, "dead")
    assert repo.is_blocklisted("Global Bad.cbz") is True
    assert repo.is_blocklisted("Global Bad.cbz", series_id=s2.id) is True

    # update_series_total_volumes
    assert repo.update_series_total_volumes(s1.id, 12) is True
    assert repo.get_series(s1.id).total_volumes == 12
    assert repo.update_series_total_volumes(9999, 5) is False


def test_db_like_wildcard_escape_and_create_profile_integrity(tmp_path: Path) -> None:
    import pytest
    from sqlalchemy.exc import IntegrityError

    from grimoirr.models import QualityProfile

    engine = create_sqlite_engine(tmp_path / "hash#path?.db")
    init_db(engine)
    repo = GrimoirrRepository(create_session_factory(engine))
    repo.seed_default_profiles()

    repo.set_settings_bulk({"a_b.key": "1", "axb.key": "2"})
    assert repo.list_settings(prefix="a_b.") == {"a_b.key": "1"}

    prof = QualityProfile(id="unique-prof", name="Unique", media_type=MediaType.COMICS)
    repo.create_profile(prof)
    with pytest.raises(IntegrityError):
        repo.create_profile(prof)
    engine.dispose()


def test_blocklist_normalized_matching_dedup_and_migration(tmp_path: Path) -> None:
    import sqlite3

    from grimoirr.db.repository import normalize_release_title

    assert (
        normalize_release_title("Gantz v15 (2011) (null-DCP)")
        == normalize_release_title("Gantz.v15.(2011).(null-DCP)")
        == normalize_release_title("_UNPACK_Gantz.v15.(2011).(null-DCP)")
        == normalize_release_title("Gantz.v15.(2011).(null-DCP).nzb")
        == normalize_release_title("Gantz_v15_(2011)_(NULL-DCP).cbz")
        == "gantz v15 2011 null dcp"
    )

    # Simulate legacy DB whose blocklist table lacks normalized_title
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE blocklist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            series_id INTEGER,
            release_title VARCHAR(500) NOT NULL,
            protocol VARCHAR(16) NOT NULL,
            reason VARCHAR(300) NOT NULL,
            created_at DATETIME NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO blocklist (series_id, release_title, protocol, reason, created_at)
        VALUES (NULL, 'Gantz.v15.(2011).(null-DCP)', 'usenet', 'bad magic', '2026-12-28 20:00:00')
        """
    )
    conn.commit()
    conn.close()

    engine = create_sqlite_engine(db_path)
    init_db(engine)
    repo = GrimoirrRepository(create_session_factory(engine))
    repo.seed_default_profiles()

    # Backfilled entry matches variant separators, casing, and extensions
    assert repo.is_blocklisted("Gantz v15 (2011) (null-DCP)") is True
    assert repo.is_blocklisted("gantz_v15_(2011)_(null-dcp).nzb") is True
    assert repo.is_blocklisted("Gantz v16 (2011) (null-DCP)") is False

    # Adding equivalent normalized title in same scope is deduplicated
    repo.add_blocklist_entry(
        "Gantz v15 (2011) (null-DCP)", ReleaseProtocol.USENET, "duplicate"
    )
    assert repo.count_blocklist() == 1

    # Different scope (series-scoped vs global) is kept distinct
    series = repo.create_series(
        SeriesCreate(
            title="Gantz",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_MANGA_PROFILE_ID,
        )
    )
    repo.add_blocklist_entry(
        "Other.Release.(2020).cbz", ReleaseProtocol.USENET, "bad", series_id=series.id
    )
    repo.add_blocklist_entry(
        "Other Release (2020)", ReleaseProtocol.USENET, "dup", series_id=series.id
    )
    assert repo.is_blocklisted("Other_Release_(2020).nzb", series_id=series.id) is True
    assert repo.is_blocklisted("Other Release (2020)") is False
    assert repo.count_blocklist() == 2
    engine.dispose()
