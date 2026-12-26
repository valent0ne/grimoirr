from grimoirr.models import (
    ArchiveFormat,
    CustomFormatRule,
    EditionTier,
    MediaType,
    QualityProfile,
    ReleaseCandidate,
    ReleaseProtocol,
    UpgradeAction,
    UpgradeMode,
)
from grimoirr.scoring import QualityScorer, ReleaseParser


def _default_profile(
    *,
    allow_singles: bool = False,
    upgrade_mode: UpgradeMode = UpgradeMode.AUTO,
    custom_formats: list[CustomFormatRule] | None = None,
) -> QualityProfile:
    return QualityProfile(
        id="test-profile",
        name="Test Profile",
        media_type=MediaType.COMICS,
        allow_singles=allow_singles,
        upgrade_mode=upgrade_mode,
        custom_formats=custom_formats or [],
    )


def test_parser_detects_omnibus_deluxe_volume_and_single() -> None:
    parser = ReleaseParser()

    omni = parser.parse("Example Saga Compendium Vol. 1 (2024) (Digital) (Group-Tag).cbz")
    assert omni.edition_tier == EditionTier.OMNIBUS
    assert omni.archive_format == ArchiveFormat.CBZ
    assert omni.is_digital is True
    assert omni.volumes == [1]
    assert omni.year == 2024

    deluxe = parser.parse("Example Series Deluxe Edition (2023).cbr")
    assert deluxe.edition_tier == EditionTier.DELUXE
    assert deluxe.archive_format == ArchiveFormat.CBR

    vol_range = parser.parse("Example Manga v01-05 (2022) (Digital).cbz")
    assert vol_range.edition_tier == EditionTier.VOLUME
    assert vol_range.volumes == [1, 2, 3, 4, 5]

    single = parser.parse("Example Comic #004 (2024) (Digital).cbz")
    assert single.edition_tier == EditionTier.SINGLE_ISSUE
    assert single.is_single_issue is True


def test_scorer_prefers_omnibus_cbz_usenet_and_rejects_singles_and_noise() -> None:
    scorer = QualityScorer()
    profile = _default_profile()

    candidates = [
        ReleaseCandidate(
            title="Example Series #001 (2024) (Digital).cbz",
            protocol=ReleaseProtocol.USENET,
            size_bytes=20_000_000,
        ),
        ReleaseCandidate(
            title="Example Series S01E01 1080p BluRay x264",
            protocol=ReleaseProtocol.USENET,
            size_bytes=500_000_000,
        ),
        ReleaseCandidate(
            title="Example Series Integrale T01 FRENCH.cbz",
            protocol=ReleaseProtocol.USENET,
            size_bytes=200_000_000,
        ),
        ReleaseCandidate(
            title="Example Series Omnibus (2024) (Digital).cbz",
            protocol=ReleaseProtocol.TORRENT,
            size_bytes=900_000_000,
            seeders=0,
        ),
        ReleaseCandidate(
            title="Example Series Vol. 1 (2024).pdf",
            protocol=ReleaseProtocol.TORRENT,
            size_bytes=150_000_000,
            seeders=5,
        ),
        ReleaseCandidate(
            title="Example Series Omnibus (2024) (Digital).cbz",
            protocol=ReleaseProtocol.USENET,
            size_bytes=900_000_000,
        ),
    ]

    ranked = scorer.rank(candidates, profile)
    assert ranked[0].accepted is True
    assert ranked[0].parsed.edition_tier == EditionTier.OMNIBUS
    assert ranked[0].candidate.protocol == ReleaseProtocol.USENET
    assert ranked[1].accepted is True
    assert ranked[1].parsed.archive_format == ArchiveFormat.PDF

    rejected = [item for item in ranked if not item.accepted]
    assert len(rejected) == 4


def test_scorer_custom_format_rules() -> None:
    profile = _default_profile(
        custom_formats=[
            CustomFormatRule(name="remastered-tag", pattern=r"\bremastered\b", score=100),
            CustomFormatRule(name="lowres-tag", pattern=r"\blowres\b", score=-300),
        ]
    )
    scorer = QualityScorer()
    good = scorer.score(
        ReleaseCandidate(
            title="Example Vol. 1 Remastered.cbz",
            protocol=ReleaseProtocol.USENET,
            size_bytes=50_000_000,
        ),
        profile,
    )
    bad = scorer.score(
        ReleaseCandidate(
            title="Example Vol. 1 lowres.cbz",
            protocol=ReleaseProtocol.USENET,
            size_bytes=50_000_000,
        ),
        profile,
    )
    assert good.matched_formats == ["remastered-tag"]
    assert bad.matched_formats == ["lowres-tag"]
    assert good.score - bad.score == 400


def test_evaluate_upgrade_modes() -> None:
    scorer = QualityScorer()
    assert (
        scorer.evaluate_upgrade(500, 1000, _default_profile(upgrade_mode=UpgradeMode.AUTO))
        == UpgradeAction.UPGRADE
    )
    assert (
        scorer.evaluate_upgrade(500, 1000, _default_profile(upgrade_mode=UpgradeMode.NOTIFY))
        == UpgradeAction.NOTIFY
    )
    assert (
        scorer.evaluate_upgrade(500, 1000, _default_profile(upgrade_mode=UpgradeMode.OFF))
        == UpgradeAction.SKIP
    )
    assert (
        scorer.evaluate_upgrade(1000, 1000, _default_profile(upgrade_mode=UpgradeMode.AUTO))
        == UpgradeAction.SKIP
    )
