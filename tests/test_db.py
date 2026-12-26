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
