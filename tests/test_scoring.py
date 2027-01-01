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


def test_parser_edge_cases() -> None:
    import pytest
    from pydantic import ValidationError

    parser = ReleaseParser()

    # Release group tag extracted even with .cbz suffix
    grouped = parser.parse("Example Manga Vol. 1 (2024) (Digital-Group).cbz")
    assert grouped.release_group == "Digital-Group"

    # Single issue with volume marker must still be rejected as single issue
    vol_single = parser.parse("Batman v3 #001 (2024).cbz")
    assert vol_single.is_single_issue is True
    scorer = QualityScorer()
    res = scorer.score(
        ReleaseCandidate(
            title="Batman v3 #001 (2024).cbz",
            protocol=ReleaseProtocol.USENET,
            size_bytes=20_000_000,
        ),
        _default_profile(allow_singles=False),
    )
    assert res.accepted is False

    # 3-digit ranges and Vol. X - Vol. Y
    long_range = parser.parse("One Piece v098-v102 (2023).cbz")
    assert long_range.volumes == [98, 99, 100, 101, 102]
    vol_dash = parser.parse("Saga Vol. 1 - Vol. 3 (2022).cbz")
    assert vol_dash.volumes == [1, 2, 3]

    # Parenthesized year beats bare year in title
    br = parser.parse("Blade Runner 2019 Vol. 1 (2020).cbz")
    assert br.year == 2020

    # Accented French integrale detected as non-English
    fr = parser.parse("Blacksad Intégrale (2021).cbz")
    assert fr.is_non_english is True

    # Invalid custom format regex raises ValidationError
    with pytest.raises(ValidationError):
        CustomFormatRule(name="bad", pattern="[unclosed", score=10)

    # Volume listing chapter/issue range is NOT a single issue
    vol_ch_range = parser.parse("One Piece Vol. 01 (Ch. 1-8) (Digital).cbz")
    assert vol_ch_range.is_single_issue is False
    assert vol_ch_range.edition_tier == EditionTier.VOLUME

    # Genuine single chapter with volume prefix MUST have SINGLE_ISSUE tier
    single_ch = parser.parse("One Piece v01 ch. 005.cbz")
    assert single_ch.is_single_issue is True
    assert single_ch.edition_tier == EditionTier.SINGLE_ISSUE


def test_live_scoring_regressions_par2_scrape_and_bare_singles() -> None:
    parser = ReleaseParser()
    scorer = QualityScorer(parser)
    comics_profile = _default_profile(allow_singles=False)
    manga_profile = QualityProfile(
        id="manga-test",
        name="Manga Test",
        media_type=MediaType.MANGA,
        allow_singles=False,
    )

    # 1. Raw .par2 / scrape junk must be rejected
    junk = (
        'botscrape scrape 2023.29.10 [2/9] - '
        '"[Homunculus] Bashful Break (x3200).cbz.vol07+08.par2"'
    )
    parsed_junk = parser.parse(junk)
    assert parsed_junk.is_non_comic_media is True
    assert parsed_junk.volumes == []
    res_junk = scorer.score(
        ReleaseCandidate(title=junk, protocol=ReleaseProtocol.USENET, size_bytes=60_000_000),
        manga_profile,
        expected_title="Homunculus",
    )
    assert res_junk.accepted is False

    # 2. Clean omnibus/volume release must pass and match expected_title
    good_title = "Homunculus v09-10 (2024) (Digital) (DigitalGroup)"
    res_good = scorer.score(
        ReleaseCandidate(
            title=good_title,
            protocol=ReleaseProtocol.USENET,
            size_bytes=1_800_000_000,
        ),
        manga_profile,
        expected_title="Homunculus",
    )
    assert res_good.accepted is True

    # 3. Bare 3-digit single issues (without #) must be rejected when allow_singles=False
    for raw in (
        "Murder Falcon 002 (2018) (Digital) (Release-Group)",
        "Murder.Falcon.008.2019.Digital.Release-Group",
    ):
        p = parser.parse(raw)
        assert p.is_single_issue is True, raw
        assert p.edition_tier == EditionTier.SINGLE_ISSUE, raw
        r = scorer.score(
            ReleaseCandidate(title=raw, protocol=ReleaseProtocol.USENET, size_bytes=65_000_000),
            comics_profile,
            expected_title="Murder Falcon",
        )
        assert r.accepted is False, raw

    # 4. Bracketed tag alone must not satisfy expected_title
    unrelated = "[Homunculus] Some Other Work Vol. 1 (2024).cbz"
    res_unrel = scorer.score(
        ReleaseCandidate(title=unrelated, protocol=ReleaseProtocol.USENET, size_bytes=80_000_000),
        manga_profile,
        expected_title="Homunculus",
    )
    assert res_unrel.accepted is False
    assert "title does not match series" in res_unrel.rejection_reasons

    # 5. Non-ASCII expected title must match Unicode tokens, not bypass filter
    cjk_bad = scorer.score(
        ReleaseCandidate(
            title="Random Comic Vol. 1 (2024).cbz",
            protocol=ReleaseProtocol.USENET,
            size_bytes=80_000_000,
        ),
        manga_profile,
        expected_title="ベルセルク",
    )
    assert cjk_bad.accepted is False
    assert "title does not match series" in cjk_bad.rejection_reasons


def test_strict_prefix_title_matching_for_short_titles() -> None:
    from grimoirr.scoring.engine import title_matches_expected

    assert title_matches_expected("DIE Vol. 1 (2020) (Digital).cbz", "DIE") is True
    assert title_matches_expected("Die Hard Year One (2010).cbz", "DIE") is False
    assert title_matches_expected("Saga Compendium One (2019).cbz", "Saga") is True
    assert title_matches_expected("Vinland Saga v01 (2023).cbz", "Saga") is False
    assert title_matches_expected("[DigitalGroup] ORIGIN v01 (2024).cbz", "ORIGIN") is True
    assert title_matches_expected("Wolverine Origin TPB (2014).cbz", "ORIGIN") is False


def test_parser_high_volume_leading_zeros_and_year_guard() -> None:
    parser = ReleaseParser()
    assert parser.parse("Golgo 13 Vol. 200 (2022).cbz").volumes == [200]
    assert parser.parse("Series v0001 (2024).cbz").volumes == [1]
    assert parser.parse("Example Collection 1998 (2024).cbz").volumes == []


def test_parser_extracts_single_issue_numbers_and_decimals() -> None:
    parser = ReleaseParser()

    dec = parser.parse("Choujin X 059.1 (2024) (Digital) (Group).cbz")
    assert dec.is_single_issue is True
    assert dec.issue_number == "59.1"
    assert dec.edition_tier == EditionTier.SINGLE_ISSUE

    hash_dec = parser.parse("Example Comic #012.5 (2024).cbz")
    assert hash_dec.is_single_issue is True
    assert hash_dec.issue_number == "12.5"

    ch = parser.parse("Example Manga Ch. 138 (2024).cbz")
    assert ch.is_single_issue is True
    assert ch.issue_number == "138"

    year_title = parser.parse("Blade Runner 2039 (2025).cbz")
    assert year_title.is_single_issue is False
    assert year_title.issue_number is None


def test_parser_excludes_issue_ranges_and_handles_of_n_and_zeros() -> None:
    parser = ReleaseParser()
    for title in (
        "Example Comic #01-03 (2024).cbz",
        "Example Comic #12-15 (2024).cbz",
        "Example Comic #01 - #03 (2024).cbr",
        "Example Comic Vol. 1 (#01-06) (2024).cbz",
        "Example Comic Vol. 1 (#01-#06) (2024).cbz",
        "Example Manga Vol. 1 (Ch. 1.5-8) (2024).cbz",
        "Example Manga Vol. 1 (Ch. 1 - Ch. 8) (2024).cbz",
        "Saga 001 - 006 (2012).cbz",
        "Saga 001-006 (2012).cbz",
    ):
        parsed = parser.parse(title)
        assert parsed.is_single_issue is False, f"unexpected single issue: {title}"
        assert parsed.issue_number is None, f"unexpected issue_number: {title}"

    of_paren = parser.parse("Dead Man Logan 01 (of 12) (2019) (Digital).cbr")
    assert of_paren.is_single_issue is True
    assert of_paren.issue_number == "1"

    of_bare = parser.parse("Example Series 01 of 04 (2020).cbz")
    assert of_bare.is_single_issue is True
    assert of_bare.issue_number == "1"

    zero = parser.parse("Example Comic #000 (2024).cbz")
    assert zero.is_single_issue is True
    assert zero.issue_number == "0"

    zero_half = parser.parse("Example Comic 000.5 (2024).cbz")
    assert zero_half.is_single_issue is True
    assert zero_half.issue_number == "0.5"


def test_scorer_respects_singles_policy() -> None:
    from grimoirr.models import SinglesPolicy

    scorer = QualityScorer()
    cand = ReleaseCandidate(
        title="Example Comic #001 (2024) (Digital).cbz",
        protocol=ReleaseProtocol.USENET,
        size_bytes=20_000_000,
    )
    off = _default_profile().model_copy(update={"singles_policy": SinglesPolicy.OFF})
    manual = _default_profile().model_copy(update={"singles_policy": SinglesPolicy.MANUAL})
    auto = _default_profile().model_copy(update={"singles_policy": SinglesPolicy.AUTO})

    assert scorer.score(cand, off).accepted is False
    assert scorer.score(cand, manual).accepted is True
    assert scorer.score(cand, auto).accepted is True


def test_language_priority_detection_and_scoring() -> None:
    parser = ReleaseParser()
    scorer = QualityScorer(parser)

    ita_parsed = parser.parse("Gantz [Manga Ita Cbr] vol. 01-37.cbr")
    assert ita_parsed.detected_language == "it"
    assert ita_parsed.is_non_english is True

    en_cand = ReleaseCandidate(
        title="Gantz vol. 01-37.cbr",
        protocol=ReleaseProtocol.TORRENT,
        seeders=5,
        size_bytes=2_000_000_000,
    )
    it_cand = ReleaseCandidate(
        title="Gantz [Manga Ita Cbr] vol. 01-37.cbr",
        protocol=ReleaseProtocol.TORRENT,
        seeders=5,
        size_bytes=2_000_000_000,
    )
    fr_cand = ReleaseCandidate(
        title="Gantz [French] vol. 01-37.cbr",
        protocol=ReleaseProtocol.TORRENT,
        seeders=5,
        size_bytes=2_000_000_000,
    )

    en_it = _default_profile().model_copy(update={"preferred_language": "en, it"})
    res_en = scorer.score(en_cand, en_it)
    res_it = scorer.score(it_cand, en_it)
    res_fr = scorer.score(fr_cand, en_it)
    assert res_en.accepted is True
    assert res_it.accepted is True
    assert res_en.score - res_it.score == 150
    assert res_fr.accepted is False
    assert res_fr.rejection_reasons == ["language 'fr' not allowed (en, it)"]

    any_lang = _default_profile().model_copy(update={"preferred_language": "*"})
    assert scorer.score(fr_cand, any_lang).accepted is True
    assert scorer.score(it_cand, any_lang).score == scorer.score(en_cand, any_lang).score

    # Wildcard fallback preserves ordered priority for earlier languages
    en_it_any = _default_profile().model_copy(update={"preferred_language": "en, it, *"})
    r_en = scorer.score(en_cand, en_it_any)
    r_it = scorer.score(it_cand, en_it_any)
    r_fr = scorer.score(fr_cand, en_it_any)
    assert r_en.accepted is True and r_it.accepted is True and r_fr.accepted is True
    assert r_en.score - r_it.score == 150
    assert r_en.score - r_fr.score == 300


def test_parser_recognizes_volume_zero() -> None:
    from grimoirr.models import format_volume_label

    parser = ReleaseParser()

    v00_name = "Transmetropolitan v00 - Tales of Human Waste (2004).cbz"
    v00 = parser.parse(v00_name)
    assert v00.volumes == [0]
    assert v00.edition_tier == EditionTier.VOLUME
    assert format_volume_label(v00.volumes, v00_name) == "v00"

    v00_range = parser.parse("Example Series v00-v02 (2024).cbz")
    assert v00_range.volumes == [0, 1, 2]
    assert v00_range.edition_tier == EditionTier.VOLUME

    par2 = parser.parse("Example.vol00+01.par2")
    assert par2.volumes == []
    assert par2.is_non_comic_media is True


def test_parser_and_scorer_swarm_review_regressions() -> None:
    from grimoirr.scoring.engine import title_matches_expected

    parser = ReleaseParser()
    scorer = QualityScorer(parser)

    # Run-volume + bare issue is a single issue, not a collected volume
    run_single = parser.parse("Amazing Spider-Man v5 001 (2018) (Digital).cbz")
    assert run_single.is_single_issue is True
    assert run_single.issue_number == "1"
    assert run_single.edition_tier == EditionTier.SINGLE_ISSUE
    assert run_single.volumes == []

    # Book / TPB multi-volume ranges preserve all covered volumes
    assert parser.parse("Saga Book 01-03 (Digital).cbz").volumes == [1, 2, 3]
    assert parser.parse("Saga TPB 01-03.cbz").volumes == [1, 2, 3]

    # Numeric series titles before (Year) are not misclassified as single issues
    assert parser.parse("300 (1998) (Digital).cbz").is_single_issue is False
    assert (
        parser.parse("Mob Psycho 100 (2018) (Digital).cbz", expected_title="Mob Psycho 100")
        .is_single_issue
        is False
    )
    assert (
        parser.parse("Mob.Psycho.100.(2018).(Digital).cbz", expected_title="Mob Psycho 100")
        .is_single_issue
        is False
    )

    # Bracketed / parenthesized 2-letter language codes detected (without bare-word false hits)
    assert parser.parse("Berserk v01 [IT].cbz").detected_language == "it"
    assert parser.parse("One Piece v01 [JP].cbz").detected_language == "ja"
    assert parser.parse("Batman v01 (DE).cbz").detected_language == "de"
    assert parser.parse("Bring It On v01.cbz").detected_language is None

    # Short/single-word titles allow explicit subtitle/edition delimiters
    assert title_matches_expected("Hellboy - Seed of Destruction (TPB).cbz", "Hellboy") is True
    assert (
        title_matches_expected("The Sandman - Preludes and Nocturnes v01.cbz", "The Sandman")
        is True
    )
    assert title_matches_expected("Vagabond (VIZBIG Edition) v01.cbz", "Vagabond") is True
    assert title_matches_expected("Die Hard Year One (2010).cbz", "DIE") is False

    # HTML entities unescaped, multi-word prefix false positives rejected, dash-delimited FR caught
    assert (
        title_matches_expected(
            "Star Wars - Darth Vader - Black, White &amp; Red 004 (2023).cbz",
            "Star Wars: Darth Vader - Black, White & Red",
        )
        is True
    )
    assert (
        title_matches_expected(
            "Yen.Press-Hard.Boiled.Stories.From.The.Cat.Bar.2022.Hybrid.Comic.eBook-BitBook",
            "Hard Boiled",
        )
        is False
    )
    assert (
        parser.parse(
            "Warhammer 40,000 - Marneus Calgar - One Shot - Marvel-Panini - FR [CBZ PDF]"
        ).detected_language
        == "fr"
    )
    # English subtitles containing words like It / Pt. / De must NOT be flagged non-English
    assert parser.parse("Batman - It Came from Beneath (2020).cbz").detected_language is None
    assert parser.parse("Watchmen - Pt. 1 (1987).cbz").detected_language is None
    assert parser.parse("Batman - De Profundis (2015).cbz").detected_language is None
    # Volume/issue format edge cases after universal TitleMatcher boundary check
    assert title_matches_expected("Berserk Vol01 (2019).cbz", "Berserk") is True
    assert title_matches_expected("Action Comics 1000 (2018).cbz", "Action Comics") is True
    assert title_matches_expected("Naruto T01 (2010).cbz", "Naruto") is True

    # Scoring with expected_title still rejects numeric title as non-single
    res = scorer.score(
        ReleaseCandidate(
            title="Mob Psycho 100 (2018) (Digital).cbz",
            protocol=ReleaseProtocol.USENET,
            size_bytes=200_000_000,
        ),
        _default_profile(allow_singles=False),
        expected_title="Mob Psycho 100",
    )
    assert res.accepted is True
