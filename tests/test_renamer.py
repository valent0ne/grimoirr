from datetime import UTC, datetime

import pytest

from grimoirr.importer.renamer import (
    DEFAULT_SINGLE_FORMAT,
    DEFAULT_VOLUME_FORMAT,
    ColonReplacement,
    FileRenamer,
    NamingConfig,
    validate_template,
)
from grimoirr.models import ArchiveFormat, MediaType, SeriesResponse, SeriesStatus
from grimoirr.scoring.parser import ReleaseParser


def _series(
    title: str = "Berserk",
    media_type: MediaType = MediaType.MANGA,
    start_year: int | None = 1989,
) -> SeriesResponse:
    now = datetime.now(UTC)
    return SeriesResponse(
        id=1,
        title=title,
        media_type=media_type,
        profile_id="default",
        status=SeriesStatus.WANTED,
        folder_name=title.replace(":", "_"),
        start_year=start_year,
        created_at=now,
        updated_at=now,
    )


def test_default_volume_and_single_formats() -> None:
    renamer = FileRenamer(NamingConfig())

    assert (
        renamer.build_filename(
            _series("Berserk", MediaType.MANGA),
            "Berserk v01 (2019) (Digital) (danke-Empire).cbz",
            archive_format=ArchiveFormat.CBZ,
        )
        == "Berserk - v01 (2019) (Digital).cbz"
    )
    assert (
        renamer.build_filename(
            _series("Invincible", MediaType.COMICS, 2003),
            "Invincible Omnibus v01 (2011) (Digital).cbz",
            archive_format=ArchiveFormat.CBZ,
        )
        == "Invincible - v01 Omnibus (2011) (Digital).cbz"
    )
    assert (
        renamer.build_filename(
            _series("One Piece", MediaType.MANGA),
            "One Piece v01-v03.cbz",
            archive_format=ArchiveFormat.CBZ,
        )
        == "One Piece - v01-v03.cbz"
    )
    assert (
        renamer.build_filename(
            _series("Batman", MediaType.COMICS, 2016),
            "Batman #1 (2024) (Digital)-DCP.cbz",
            archive_format=ArchiveFormat.CBZ,
        )
        == "Batman - #001 (2024) (Digital).cbz"
    )
    assert (
        renamer.build_filename(
            _series("Chainsaw Man", MediaType.MANGA),
            "Chainsaw Man Ch. 1.5.cbz",
            archive_format=ArchiveFormat.CBZ,
        )
        == "Chainsaw Man - #001.5.cbz"
    )


def test_unnumbered_fallback_and_disabled() -> None:
    renamer = FileRenamer(NamingConfig())
    assert (
        renamer.build_filename(
            _series("Akira"),
            "Akira Artbook Special.cbz",
            archive_format=ArchiveFormat.CBZ,
        )
        == "Akira Artbook Special.cbz"
    )

    disabled = FileRenamer(NamingConfig(enabled=False))
    raw = "Berserk v01 (2019) (Digital) (danke-Empire).cbz"
    assert disabled.build_filename(_series("Berserk"), raw, archive_format=ArchiveFormat.CBZ) == raw


def test_custom_tokens_padding_and_colon_replacement() -> None:
    series = _series("Re:Zero: Starting Life!", MediaType.MANGA, 2014)
    for mode, expected_prefix in (
        (ColonReplacement.SMART, "Re-Zero - Starting Life!"),
        (ColonReplacement.DASH, "Re-Zero- Starting Life!"),
        (ColonReplacement.SPACE_DASH, "Re - Zero -  Starting Life!"),
        (ColonReplacement.DELETE, "ReZero Starting Life!"),
    ):
        cfg = NamingConfig(
            volume_format="{Series Title} - {Volume:000}",
            colon_replacement=mode,
        )
        out = FileRenamer(cfg).build_filename(series, "Re Zero v2.cbz")
        expected = expected_prefix.replace("  ", " ")
        assert out == f"{expected} - v002.cbz"

    cfg_clean = NamingConfig(
        volume_format="{Series TitleYear} - {Volume}{ (Year)}{-Release Group} [{Format}]",
        single_format="{Series CleanTitle} {Issue:00} [{Media Type}]",
    )
    renamer = FileRenamer(cfg_clean)
    assert (
        renamer.build_filename(
            _series("Berserk", MediaType.MANGA, 1989),
            "Berserk v05 (2020)-Empire.cbz",
            archive_format=ArchiveFormat.CBZ,
        )
        == "Berserk (1989) - v05 (2020)-Empire [CBZ].cbz"
    )
    assert (
        renamer.build_filename(
            _series("Wait... What?!", MediaType.COMICS, 2020),
            "Wait What #7.cbr",
            archive_format=ArchiveFormat.CBR,
        )
        == "Wait What #07 [Comics].cbr"
    )


def test_validate_template_rejections() -> None:
    assert validate_template(DEFAULT_VOLUME_FORMAT) == DEFAULT_VOLUME_FORMAT
    assert validate_template(DEFAULT_SINGLE_FORMAT) == DEFAULT_SINGLE_FORMAT
    for bad in (
        "",
        "   ",
        "sub/{Series Title}",
        "sub\\{Series Title}",
        "{Series Title",
        "Series Title}",
        "{{Series Title}}",
        "{Unknown Token}",
        "{Volume:0000000}",
    ):
        with pytest.raises(ValueError):
            validate_template(bad)


def test_round_trip_parser_compatibility() -> None:
    parser = ReleaseParser()
    renamer = FileRenamer(NamingConfig())

    cases = [
        (_series("Berserk", MediaType.MANGA), "Berserk v01 (2019) (Digital).cbz"),
        (_series("Invincible", MediaType.COMICS), "Invincible Omnibus v02 (2012) (Digital).cbz"),
        (_series("Batman", MediaType.COMICS), "Batman #042 (2024) (Digital).cbz"),
    ]
    for s, src in cases:
        orig_parsed = parser.parse(src, expected_title=s.title)
        renamed = renamer.build_filename(s, src, archive_format=ArchiveFormat.CBZ)
        new_parsed = parser.parse(renamed, expected_title=s.title)
        assert new_parsed.volumes == orig_parsed.volumes
        assert new_parsed.issue_number == orig_parsed.issue_number
        assert new_parsed.edition_tier == orig_parsed.edition_tier
        assert new_parsed.year == orig_parsed.year
        assert new_parsed.is_digital == orig_parsed.is_digital


def test_preview_samples_and_utf8_truncation() -> None:
    renamer = FileRenamer(NamingConfig())
    samples = renamer.preview_samples()
    assert len(samples) == 3
    assert all(item.renamed.endswith(".cbz") for item in samples)

    long_series = _series("A" * 300, MediaType.COMICS)
    out = renamer.build_filename(long_series, "AAAA v01.cbz", archive_format=ArchiveFormat.CBZ)
    assert len(out.encode("utf-8")) <= 240
    assert out.endswith(".cbz")


def test_template_max_length_redos_and_unsanitized_fallback() -> None:
    import time

    from grimoirr.importer.renamer import MAX_TEMPLATE_LENGTH

    with pytest.raises(ValueError, match="maximum length"):
        validate_template("{Series Title}" + "a" * MAX_TEMPLATE_LENGTH)

    # Non-backtracking regex rejects pathological whitespace token quickly
    t0 = time.monotonic()
    with pytest.raises(ValueError):
        validate_template("{a" + " " * 200 + "a}")
    assert (time.monotonic() - t0) < 0.2

    # Unsanitized fallback stem strips illegal chars and falls back to "file.cbz"
    renamer = FileRenamer(NamingConfig())
    assert renamer.build_filename(_series("Akira"), "<>?.cbz") == "file.cbz"
    assert renamer.build_filename(_series("Akira"), ":::.cbz") == "---.cbz"

