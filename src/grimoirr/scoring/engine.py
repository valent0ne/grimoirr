"""Volume-first quality scorer and upgrade policy evaluator."""

import re

from grimoirr.models import (
    ArchiveFormat,
    EditionTier,
    QualityProfile,
    ReleaseCandidate,
    ReleaseProtocol,
    ScoredRelease,
    UpgradeAction,
)
from grimoirr.scoring.parser import ReleaseParser

EDITION_SCORES: dict[EditionTier, int] = {
    EditionTier.OMNIBUS: 1000,
    EditionTier.DELUXE: 800,
    EditionTier.VOLUME: 500,
    EditionTier.UNKNOWN: 200,
    EditionTier.SINGLE_ISSUE: -1000,
}

FORMAT_SCORES: dict[ArchiveFormat, int] = {
    ArchiveFormat.CBZ: 300,
    ArchiveFormat.CBR: 200,
    ArchiveFormat.UNKNOWN: 100,
    ArchiveFormat.PDF: 50,
}


_BRACKET_TAG_RE = re.compile(r"\[[^\]]*\]")
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOP_WORDS = frozenset({"the", "of", "and", "a", "an"})


def _title_matches_expected(candidate_title: str, expected_title: str) -> bool:
    """Verify significant tokens of expected_title appear outside bracketed tags."""
    unbracketed = _BRACKET_TAG_RE.sub(" ", candidate_title).casefold()
    candidate_tokens = set(_TOKEN_RE.findall(unbracketed))
    raw_expected = _TOKEN_RE.findall(expected_title.casefold())
    expected_tokens = [tok for tok in raw_expected if tok not in _STOP_WORDS] or raw_expected
    if not expected_tokens:
        return False
    return all(tok in candidate_tokens for tok in expected_tokens)


class QualityScorer:
    """Scores and ranks release candidates against a QualityProfile."""

    def __init__(self, parser: ReleaseParser | None = None) -> None:
        self._parser = parser or ReleaseParser()

    def score(
        self,
        candidate: ReleaseCandidate,
        profile: QualityProfile,
        *,
        expected_title: str | None = None,
    ) -> ScoredRelease:
        parsed = self._parser.parse(candidate.title)
        rejections: list[str] = []

        if expected_title and not _title_matches_expected(candidate.title, expected_title):
            rejections.append("title does not match series")
        if parsed.is_non_comic_media:
            rejections.append("non-comic media detected")
        if profile.preferred_language.lower() == "en" and parsed.is_non_english:
            rejections.append("non-English release")
        if not profile.allow_singles and parsed.is_single_issue:
            rejections.append("single issue/chapter rejected by profile")
        if candidate.protocol == ReleaseProtocol.TORRENT:
            seeders = candidate.seeders if candidate.seeders is not None else 0
            if seeders < profile.min_seeders:
                rejections.append(f"insufficient seeders ({seeders} < {profile.min_seeders})")
        if candidate.size_bytes > 0 and candidate.size_bytes < profile.min_size_bytes:
            rejections.append("file size below minimum threshold")

        total = EDITION_SCORES[parsed.edition_tier] + FORMAT_SCORES[parsed.archive_format]
        if candidate.protocol == ReleaseProtocol.USENET:
            total += profile.usenet_bonus
        if parsed.is_digital:
            total += profile.digital_bonus

        matched_formats: list[str] = []
        for rule in profile.custom_formats:
            if re.search(rule.pattern, candidate.title, re.IGNORECASE):
                total += rule.score
                matched_formats.append(rule.name)

        return ScoredRelease(
            candidate=candidate,
            parsed=parsed,
            accepted=len(rejections) == 0,
            score=total,
            rejection_reasons=rejections,
            matched_formats=matched_formats,
        )

    def rank(
        self,
        candidates: list[ReleaseCandidate],
        profile: QualityProfile,
        *,
        expected_title: str | None = None,
    ) -> list[ScoredRelease]:
        """Score all candidates, placing accepted releases first ordered by score desc."""
        scored = [self.score(c, profile, expected_title=expected_title) for c in candidates]
        scored.sort(key=lambda item: (item.accepted, item.score), reverse=True)
        return scored

    @staticmethod
    def evaluate_upgrade(
        current_score: int, candidate_score: int, profile: QualityProfile
    ) -> UpgradeAction:
        """Determine upgrade action according to profile.upgrade_mode."""
        from grimoirr.models import UpgradeMode

        if candidate_score <= current_score:
            return UpgradeAction.SKIP
        if profile.upgrade_mode == UpgradeMode.OFF:
            return UpgradeAction.SKIP
        if profile.upgrade_mode == UpgradeMode.NOTIFY:
            return UpgradeAction.NOTIFY
        return UpgradeAction.UPGRADE
