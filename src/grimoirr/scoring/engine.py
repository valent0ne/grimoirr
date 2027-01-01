"""Volume-first quality scorer and upgrade policy evaluator."""

import html
import re

from grimoirr.models import (
    ArchiveFormat,
    EditionTier,
    QualityProfile,
    ReleaseCandidate,
    ReleaseProtocol,
    ScoredRelease,
    SinglesPolicy,
    UpgradeAction,
    UpgradeMode,
    parse_preferred_languages,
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

LANGUAGE_PRIORITY_STEP = 150


_BRACKET_TAG_RE = re.compile(r"\[[^\]]*\]")
_LEADING_BRACKET_RE = re.compile(r"^(?:\s*\[[^\]]*\])+\s*")
_LEADING_PUBLISHER_RE = re.compile(
    r"^(?:"
    r"(?:image[\s._-]+comics|dc[\s._-]+comics|dark[\s._-]+horse(?:[\s._-]+comics)?"
    r"|marvel[\s._-]+comics|idw[\s._-]+publishing|boom!?[\s._-]+studios"
    r"|dynamite[\s._-]+entertainment|valiant[\s._-]+comics|oni[\s._-]+press"
    r"|aftershock[\s._-]+comics|vault[\s._-]+comics|titan[\s._-]+comics"
    r"|magnetic[\s._-]+press|kodansha[\s._-]+comics|viz[\s._-]+media"
    r"|seven[\s._-]+seas|yen[\s._-]+press)[\s._:–-]+"
    r"|(?:marvel|vertigo|valiant|dynamite|skybound|aftershock|humanoids|idw|kodansha)[\s._]*[-–:]\s*"
    r")",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOP_WORDS = frozenset({"the", "of", "and", "a", "an"})
_BOUNDARY_TOKEN_RE = re.compile(
    r"^(?:v\d+|vol\d*|volume|t0?\d+|ch\d*|bk\d*|hs\d*|tpb|hc|hardcover|omnibus|compendium|"
    r"deluxe|absolute|book|tome|int[eé]grale|complete|digital|issue|chapter|cbz|cbr|pdf|"
    r"retail|hybrid|scan|comic|ebook|c2c|perfect|library|edition|collection|limited|series|"
    r"one|shot|special|annual|by|(?:19|20)\d{2}|\d{1,4})$",
    re.IGNORECASE,
)


_SUBTITLE_DELIM_RE = re.compile(r"^\s*(?:[-–:]|\()")


class TitleMatcher:
    """Matches candidate release titles against an expected series title."""

    @staticmethod
    def has_subtitle_delimiter_after_prefix(stripped: str, expected_tokens: list[str]) -> bool:
        """Return True if a subtitle/edition delimiter (' - ', ': ', ' (') follows prefix."""
        idx = 0
        for tok in expected_tokens:
            match = re.search(
                rf"(?<![\w])(?:{re.escape(tok)})(?![\w])", stripped[idx:], re.IGNORECASE
            )
            if match is None:
                return False
            idx += match.end()
        return bool(_SUBTITLE_DELIM_RE.match(stripped[idx:]))

    @classmethod
    def matches(cls, candidate_title: str, expected_title: str) -> bool:
        """Verify expected_title matches as a contiguous prefix outside leading bracket tags."""
        stripped = _LEADING_BRACKET_RE.sub("", html.unescape(candidate_title).lstrip())
        if _LEADING_PUBLISHER_RE.match(expected_title.strip() + " ") is None:
            stripped = _LEADING_PUBLISHER_RE.sub("", stripped)
        unbracketed = _BRACKET_TAG_RE.sub(" ", stripped).casefold()
        cand_raw = _TOKEN_RE.findall(unbracketed)
        exp_raw = _TOKEN_RE.findall(expected_title.casefold())
        if not exp_raw:
            return False
        expected_tokens = [tok for tok in exp_raw if tok not in _STOP_WORDS] or exp_raw
        cand_tokens = [tok for tok in cand_raw if tok not in _STOP_WORDS] or cand_raw
        n = len(expected_tokens)
        if len(cand_tokens) < n or cand_tokens[:n] != expected_tokens:
            return False
        # Require the token following the matched title prefix to be a volume/edition/format
        # boundary or an explicit subtitle/edition delimiter (prevents prefix false positives).
        if len(cand_tokens) > n:
            if not _BOUNDARY_TOKEN_RE.match(cand_tokens[n]):
                if not cls.has_subtitle_delimiter_after_prefix(stripped, expected_tokens):
                    return False
        return True


title_matches_expected = TitleMatcher.matches


def protocol_neutral_score(scored: ScoredRelease, profile: QualityProfile) -> int:
    """Return release score excluding protocol bonus for fair local-vs-Usenet comparison."""
    bonus = profile.usenet_bonus if scored.candidate.protocol == ReleaseProtocol.USENET else 0
    return scored.score - bonus


class QualityScorer:
    """Scores and ranks release candidates against a QualityProfile."""

    def __init__(self, parser: ReleaseParser | None = None) -> None:
        self._parser = parser or ReleaseParser()

    @property
    def parser(self) -> ReleaseParser:
        """Return the underlying ReleaseParser instance."""
        return self._parser

    def score(
        self,
        candidate: ReleaseCandidate,
        profile: QualityProfile,
        *,
        expected_title: str | None = None,
    ) -> ScoredRelease:
        parsed = self._parser.parse(candidate.title, expected_title=expected_title)
        rejections: list[str] = []

        if expected_title and not title_matches_expected(candidate.title, expected_title):
            rejections.append("title does not match series")
        if parsed.is_non_comic_media:
            rejections.append("non-comic media detected")
        allowed_langs = parse_preferred_languages(profile.preferred_language)
        rel_lang = parsed.detected_language or "en"
        lang_penalty = 0
        if rel_lang in allowed_langs:
            rank = allowed_langs.index(rel_lang)
            if "*" in allowed_langs:
                rank = min(rank, allowed_langs.index("*"))
            lang_penalty = min(rank * LANGUAGE_PRIORITY_STEP, 450)
        elif "*" in allowed_langs:
            lang_penalty = min(allowed_langs.index("*") * LANGUAGE_PRIORITY_STEP, 450)
        else:
            if allowed_langs == ["en"]:
                rejections.append("non-English release")
            else:
                rejections.append(
                    f"language '{rel_lang}' not allowed ({', '.join(allowed_langs)})"
                )
        if profile.singles_policy == SinglesPolicy.OFF and parsed.is_single_issue:
            rejections.append("single issue/chapter rejected by profile")
        if candidate.protocol == ReleaseProtocol.TORRENT:
            seeders = candidate.seeders if candidate.seeders is not None else 0
            if seeders < profile.min_seeders:
                rejections.append(f"insufficient seeders ({seeders} < {profile.min_seeders})")
        if candidate.size_bytes > 0 and candidate.size_bytes < profile.min_size_bytes:
            rejections.append("file size below minimum threshold")

        total = (
            EDITION_SCORES[parsed.edition_tier]
            + FORMAT_SCORES[parsed.archive_format]
            - lang_penalty
        )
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
        if candidate_score <= current_score:
            return UpgradeAction.SKIP
        if profile.upgrade_mode == UpgradeMode.OFF:
            return UpgradeAction.SKIP
        if profile.upgrade_mode == UpgradeMode.NOTIFY:
            return UpgradeAction.NOTIFY
        return UpgradeAction.UPGRADE
