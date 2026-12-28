import zipfile
from pathlib import Path

from grimoirr.db import GrimoirrRepository, create_session_factory, create_sqlite_engine, init_db
from grimoirr.db.repository import DEFAULT_COMICS_PROFILE_ID
from grimoirr.importer import ArchiveImporter, ArchiveValidator, ImportMode
from grimoirr.models import ArchiveFormat, MediaType, SeriesCreate


def _make_repo(tmp_path: Path) -> GrimoirrRepository:
    engine = create_sqlite_engine(tmp_path / "grimoirr.db")
    init_db(engine)
    repo = GrimoirrRepository(create_session_factory(engine))
    repo.seed_default_profiles()
    return repo


def _write_fake_cbz(path: Path, payload: bytes = b"page-bytes") -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("001.jpg", payload)


def test_validator_checks_magic_size_and_rejects_html(tmp_path: Path) -> None:
    validator = ArchiveValidator(min_size_bytes=50, verify_zip_crc=True)

    valid_cbz = tmp_path / "valid.cbz"
    _write_fake_cbz(valid_cbz, b"x" * 200)
    res = validator.validate(valid_cbz)
    assert res.valid is True
    assert res.archive_format == ArchiveFormat.CBZ

    fake_html = tmp_path / "fake.cbz"
    fake_html.write_bytes(b"<!doctype html><html>error</html>" + b" " * 100)
    res_html = validator.validate(fake_html)
    assert res_html.valid is False

    tiny_rar = tmp_path / "tiny.cbr"
    tiny_rar.write_bytes(b"Rar!short")
    res_tiny = validator.validate(tiny_rar)
    assert res_tiny.valid is False

    valid_pdf = tmp_path / "book.pdf"
    valid_pdf.write_bytes(b"%PDF-1.7\n" + b"0" * 100 + b"\n%%EOF\n")
    res_pdf = validator.validate(valid_pdf)
    assert res_pdf.valid is True
    assert res_pdf.archive_format == ArchiveFormat.PDF

    truncated_pdf = tmp_path / "trunc.pdf"
    truncated_pdf.write_bytes(b"%PDF-1.7\n" + b"0" * 100)
    assert validator.validate(truncated_pdf).valid is False

    empty_cbz = tmp_path / "empty.cbz"
    with zipfile.ZipFile(empty_cbz, "w"):
        pass
    assert validator.validate(empty_cbz).valid is False


def test_importer_flattens_and_extracts_wrapper_zip(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="Example Comic",
            media_type=MediaType.COMICS,
            profile_id=DEFAULT_COMICS_PROFILE_ID,
        )
    )
    dl_dir = tmp_path / "downloads"
    (dl_dir / "nested").mkdir(parents=True)
    (dl_dir / "Covers").mkdir(parents=True)

    # Valid standalone CBZ
    _write_fake_cbz(dl_dir / "nested" / "Example Comic v01.cbz", b"a" * 200)
    # Junk cover folder should be ignored
    _write_fake_cbz(dl_dir / "Covers" / "ignored.cbz", b"a" * 200)
    # Fake HTML disguised as CBZ should be rejected
    (dl_dir / "bad.cbz").write_bytes(b"<!doctype html>" + b" " * 100)

    # Wrapper ZIP containing a CBZ inside
    inner_cbz = tmp_path / "Example Comic v02.cbz"
    _write_fake_cbz(inner_cbz, b"b" * 200)
    wrapper = dl_dir / "pack.zip"
    with zipfile.ZipFile(wrapper, "w") as zf:
        zf.write(inner_cbz, arcname="sub/Example Comic v02.cbz")

    comics_root = tmp_path / "media" / "comics"
    manga_root = tmp_path / "media" / "manga"
    importer = ArchiveImporter(
        repo,
        comics_root,
        manga_root,
        validator=ArchiveValidator(min_size_bytes=50, verify_zip_crc=True),
    )

    report = importer.import_path(series.id, dl_dir, mode=ImportMode.COPY, score=1000)
    assert sorted(report.imported_files) == ["Example Comic v01.cbz", "Example Comic v02.cbz"]
    assert len(report.rejected_files) == 1
    assert report.rejected_files[0][0] == "bad.cbz"
    assert len(repo.list_owned_volumes(series.id)) == 2
    assert len(repo.list_import_history()) == 2


def test_importer_blocks_symlinks_and_preserves_existing_on_bad_wrapper_member(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="Safe Series",
            media_type=MediaType.COMICS,
            profile_id=DEFAULT_COMICS_PROFILE_ID,
        )
    )
    comics_root = tmp_path / "media" / "comics"
    manga_root = tmp_path / "media" / "manga"
    dest_dir = comics_root / "Safe Series"
    dest_dir.mkdir(parents=True)

    # Pre-existing valid file
    existing = dest_dir / "Vol1.cbz"
    _write_fake_cbz(existing, b"good" * 50)
    original_bytes = existing.read_bytes()

    dl_dir = tmp_path / "downloads"
    dl_dir.mkdir()

    # Wrapper ZIP with corrupt/fake file sharing same name as existing
    wrapper = dl_dir / "bad_pack.zip"
    with zipfile.ZipFile(wrapper, "w") as zf:
        zf.writestr("..\\evil\\Vol1.cbz", b"<!doctype html>" + b" " * 100)

    # Symlink to outside file must be skipped
    outside = tmp_path / "outside.cbz"
    _write_fake_cbz(outside, b"x" * 100)
    link = dl_dir / "linked.cbz"
    link.symlink_to(outside)

    importer = ArchiveImporter(
        repo,
        comics_root,
        manga_root,
        validator=ArchiveValidator(min_size_bytes=50, verify_zip_crc=True),
    )
    report = importer.import_path(series.id, dl_dir, mode=ImportMode.MOVE)
    assert existing.read_bytes() == original_bytes
    assert wrapper.exists()  # Must not be deleted when 0 members succeeded
    assert "linked.cbz" not in report.imported_files
    assert len(report.rejected_files) == 1


def test_importer_auto_scores_and_normalizes_zip_to_cbz(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="Auto Score",
            media_type=MediaType.COMICS,
            profile_id=DEFAULT_COMICS_PROFILE_ID,
        )
    )
    dl_dir = tmp_path / "downloads"
    dl_dir.mkdir()
    plain_zip = dl_dir / "Auto Score Omnibus (2024) (Digital).zip"
    _write_fake_cbz(plain_zip, b"p" * 150)

    importer = ArchiveImporter(
        repo,
        tmp_path / "media" / "comics",
        tmp_path / "media" / "manga",
        validator=ArchiveValidator(min_size_bytes=50),
    )
    report = importer.import_path(series.id, dl_dir, mode=ImportMode.COPY)
    assert report.imported_files == ["Auto Score Omnibus (2024) (Digital).cbz"]
    owned = repo.list_owned_volumes(series.id)
    assert len(owned) == 1 and owned[0].score > 0


def test_validator_encrypted_zip_rar4_rar5_and_unreadable(tmp_path: Path) -> None:
    validator = ArchiveValidator(min_size_bytes=50)

    rar4 = tmp_path / "r4.cbr"
    rar4.write_bytes(b"Rar!\x1a\x07\x00" + b"0" * 100)
    res4 = validator.validate(rar4)
    assert res4.valid is True and res4.archive_format == ArchiveFormat.CBR

    rar5 = tmp_path / "r5.cbr"
    rar5.write_bytes(b"Rar!\x1a\x07\x01\x00" + b"0" * 100)
    res5 = validator.validate(rar5)
    assert res5.valid is True and res5.archive_format == ArchiveFormat.CBR

    enc = tmp_path / "enc.cbz"
    with zipfile.ZipFile(enc, "w") as zf:
        zf.writestr("001.jpg", b"x" * 200)
    # zipfile.writestr clears flag bit 0 when writing unencrypted data; set it in binary headers.
    raw = bytearray(enc.read_bytes())
    raw[6] |= 0x1  # local file header general-purpose bit flag
    cd_offset = raw.find(b"PK\x01\x02")
    raw[cd_offset + 8] |= 0x1  # central directory general-purpose bit flag
    enc.write_bytes(bytes(raw))
    res_enc = validator.validate(enc)
    assert res_enc.valid is False and "encrypted" in (res_enc.reason or "")


def test_importer_zip_bomb_cap_move_self_guard_and_pdf_wrapper(tmp_path: Path) -> None:
    import pytest
    from pydantic import ValidationError

    from grimoirr.models import sanitize_folder_name

    assert sanitize_folder_name("../escape") == ".._escape"
    with pytest.raises(ValueError):
        sanitize_folder_name("..")
    with pytest.raises(ValidationError):
        SeriesCreate(
            title="..",
            media_type=MediaType.COMICS,
            profile_id=DEFAULT_COMICS_PROFILE_ID,
        )

    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="Bomb Test",
            media_type=MediaType.COMICS,
            profile_id=DEFAULT_COMICS_PROFILE_ID,
        )
    )
    comics_root = tmp_path / "media" / "comics"
    dest_dir = comics_root / "Bomb Test"
    dest_dir.mkdir(parents=True)

    # MOVE self-guard: file already in dest_dir must NOT be deleted
    in_place = dest_dir / "Existing v01.cbz"
    _write_fake_cbz(in_place, b"k" * 150)

    importer = ArchiveImporter(
        repo,
        comics_root,
        tmp_path / "media" / "manga",
        validator=ArchiveValidator(min_size_bytes=50),
        max_member_bytes=120,
        max_total_bytes=200,
    )
    r_self = importer.import_path(series.id, in_place, mode=ImportMode.MOVE)
    assert in_place.exists()
    assert r_self.skipped_files == ["Existing v01.cbz"]

    # Wrapper ZIP member exceeding max_member_bytes is rejected and leaves no .tmp behind
    big_inner = tmp_path / "Big.cbz"
    _write_fake_cbz(big_inner, b"z" * 400)
    bomb_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w") as zf:
        zf.write(big_inner, arcname="Big.cbz")
    r_bomb = importer.import_path(series.id, bomb_zip, mode=ImportMode.COPY)
    assert len(r_bomb.rejected_files) == 1
    assert "size limit" in r_bomb.rejected_files[0][1]
    assert list(dest_dir.glob("*.grimoirr.tmp")) == []

    # Wrapper ZIP containing a PDF extracts as .pdf (not forced to .cbz)
    pdf_inner = tmp_path / "Book.pdf"
    pdf_inner.write_bytes(b"%PDF-1.7\n" + b"0" * 80 + b"\n%%EOF\n")
    pdf_zip = tmp_path / "pdfpack.zip"
    with zipfile.ZipFile(pdf_zip, "w") as zf:
        zf.write(pdf_inner, arcname="Book.pdf")
    importer_big = ArchiveImporter(
        repo,
        comics_root,
        tmp_path / "media" / "manga",
        validator=ArchiveValidator(min_size_bytes=50),
    )
    r_pdf = importer_big.import_path(series.id, pdf_zip, mode=ImportMode.COPY)
    assert r_pdf.imported_files == ["Book.pdf"]
    assert ((dest_dir / "Book.pdf").stat().st_mode & 0o777) == 0o644


def test_importer_skips_dest_mkdir_when_nothing_imported(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="EmptyImport",
            media_type=MediaType.COMICS,
            profile_id=DEFAULT_COMICS_PROFILE_ID,
        )
    )
    comics_root = tmp_path / "media" / "comics"
    empty_src = tmp_path / "empty_src"
    empty_src.mkdir()
    importer = ArchiveImporter(
        repo,
        comics_root,
        tmp_path / "media" / "manga",
        validator=ArchiveValidator(min_size_bytes=50),
    )
    report = importer.import_path(series.id, empty_src, mode=ImportMode.COPY)
    assert report.imported_files == []
    assert not (comics_root / "EmptyImport").exists()


def test_importer_disambiguates_colliding_basenames_and_caps_validator_crc(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="CollisionTest",
            media_type=MediaType.COMICS,
            profile_id=DEFAULT_COMICS_PROFILE_ID,
        )
    )
    comics_root = tmp_path / "media" / "comics"
    src_root = tmp_path / "src"
    (src_root / "Vol 01").mkdir(parents=True)
    (src_root / "Vol 02").mkdir(parents=True)
    _write_fake_cbz(src_root / "Vol 01" / "01.cbz", b"a" * 120)
    _write_fake_cbz(src_root / "Vol 02" / "01.cbz", b"b" * 120)

    importer = ArchiveImporter(
        repo,
        comics_root,
        tmp_path / "media" / "manga",
        validator=ArchiveValidator(min_size_bytes=50),
    )
    report = importer.import_path(series.id, src_root, mode=ImportMode.MOVE)
    assert len(report.imported_files) == 2
    assert len(set(report.imported_files)) == 2
    assert len(list((comics_root / "CollisionTest").glob("*.cbz"))) == 2

    # ArchiveValidator with verify_zip_crc enforces max_uncompressed_bytes
    big_cbz = tmp_path / "big_crc.cbz"
    _write_fake_cbz(big_cbz, b"z" * 2048)
    strict_val = ArchiveValidator(
        min_size_bytes=10, verify_zip_crc=True, max_uncompressed_bytes=512
    )
    res = strict_val.validate(big_cbz)
    assert res.valid is False
    assert "exceeds limit" in (res.reason or "")

    # Rejects Windows drive-relative member names inside wrapper zip
    drive_zip = tmp_path / "drive.zip"
    inner = tmp_path / "evil.cbz"
    _write_fake_cbz(inner, b"x" * 100)
    with zipfile.ZipFile(drive_zip, "w") as zf:
        zf.write(inner, arcname="C:evil.cbz")
    r_drive = importer.import_path(series.id, drive_zip, mode=ImportMode.COPY)
    assert any("invalid member filename" in reason for _, reason in r_drive.rejected_files)


def test_importer_renamer_standalone_zip_wrapper_and_scoring(tmp_path: Path) -> None:
    from grimoirr.importer import FileRenamer, NamingConfig

    repo = _make_repo(tmp_path)
    series = repo.create_series(
        SeriesCreate(
            title="Berserk",
            media_type=MediaType.MANGA,
            profile_id=DEFAULT_COMICS_PROFILE_ID,
        )
    )
    comics_root = tmp_path / "media" / "comics"
    manga_root = tmp_path / "media" / "manga"
    dl_dir = tmp_path / "downloads"
    dl_dir.mkdir()

    # Standalone CBZ
    _write_fake_cbz(dl_dir / "Berserk v01 (2019) (Digital) (group).cbz", b"a" * 150)
    # Single-volume ZIP
    _write_fake_cbz(dl_dir / "Berserk v02 (2020) (Digital).zip", b"b" * 150)
    # Wrapper ZIP containing v03
    inner_v3 = tmp_path / "Berserk v03 (2021) (Digital).cbz"
    _write_fake_cbz(inner_v3, b"c" * 150)
    wrapper = dl_dir / "pack.zip"
    with zipfile.ZipFile(wrapper, "w") as zf:
        zf.write(inner_v3, arcname="sub/Berserk v03 (2021) (Digital).cbz")

    # Custom template drops (Digital), but scoring must still see it via original filename
    renamer = FileRenamer(NamingConfig(volume_format="{Series Title} - {Volume}"))
    importer = ArchiveImporter(
        repo,
        comics_root,
        manga_root,
        validator=ArchiveValidator(min_size_bytes=50),
        renamer=renamer,
    )
    report = importer.import_path(series.id, dl_dir, mode=ImportMode.COPY)
    assert sorted(report.imported_files) == [
        "Berserk - v01.cbz",
        "Berserk - v02.cbz",
        "Berserk - v03.cbz",
    ]
    # Re-import skips already-renamed files cleanly
    second = importer.import_path(series.id, dl_dir, mode=ImportMode.COPY)
    assert second.imported_files == []
    assert len(second.skipped_files) == 3

    # Scoring used raw release name including (Digital) (+150 digital bonus)
    owned = repo.list_owned_volumes(series.id)
    assert len(owned) == 3
    profile = repo.get_profile(series.profile_id)
    assert profile is not None
    # Use a size above min_size_bytes so QualityScorer awards format/digital bonuses
    no_digital = importer._resolve_score(
        "Berserk - v01.cbz", profile.min_size_bytes + 1, None, profile
    )
    with_digital = importer._resolve_score(
        "Berserk v01 (2019) (Digital) (group).cbz", profile.min_size_bytes + 1, None, profile
    )
    assert with_digital > no_digital
    assert with_digital - no_digital == profile.digital_bonus

    # Disabled renamer keeps original filenames
    disabled_importer = ArchiveImporter(
        repo,
        comics_root,
        manga_root,
        validator=ArchiveValidator(min_size_bytes=50),
        renamer=FileRenamer(NamingConfig(enabled=False)),
    )
    raw_dir = tmp_path / "raw_dl"
    raw_dir.mkdir()
    _write_fake_cbz(raw_dir / "Berserk v04 (Raw).cbz", b"d" * 150)
    r_disabled = disabled_importer.import_path(series.id, raw_dir, mode=ImportMode.COPY)
    assert r_disabled.imported_files == ["Berserk v04 (Raw).cbz"]
