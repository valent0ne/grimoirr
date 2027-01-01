"""Deterministic parser extracting edition, format, and volume signals from release titles."""

import html
import re

from grimoirr.models import ArchiveFormat, EditionTier, ParsedRelease

_OMNIBUS_RE = re.compile(r"\b(compendium|omnibus|absolute)\b", re.IGNORECASE)
_DELUXE_RE = re.compile(
    r"\b(deluxe|complete\s+(?:series|collection|cycle)|library\s+edition|perfect\s+edition)\b",
    re.IGNORECASE,
)
MAX_VOLUME_NUMBER = 500
_VOLUME_RE = re.compile(
    r"\b(?:vol(?:ume)?\.?|v|tpb|book|collection|tome)\s*0*(\d{1,4})\b",
    re.IGNORECASE,
)
_RANGE_RE = re.compile(
    r"\b(?:vol(?:ume)?\.?|v|tpb|book|collection|tome)\s*0*(\d{1,4})\s*[-–]\s*"
    r"(?:(?:vol(?:ume)?\.?|v|tpb|book|collection|tome)\s*)?0*(\d{1,4})\b",
    re.IGNORECASE,
)
_EXPLICIT_VOL_PREFIX_RE = re.compile(
    r"\b(?:vol(?:ume)?\.?|tpb|book|collection|tome)\s*0*\d{1,4}\b",
    re.IGNORECASE,
)
_ISSUE_RANGE_RE = re.compile(
    r"(?:(?<!\w)#\s*\d{1,4}(?:\.\d{1,2})?\s*[-–]\s*(?:#\s*)?\d{1,4}(?:\.\d{1,2})?"
    r"|\b(?:issue|ch(?:apter)?\.?)\s*\d{1,4}(?:\.\d{1,2})?\s*[-–]\s*"
    r"(?:(?:issue|ch(?:apter)?\.?|#)\s*)?\d{1,4}(?:\.\d{1,2})?\b)",
    re.IGNORECASE,
)
_SINGLE_ISSUE_RE = re.compile(
    r"(?:(?<!\w)#\s*0*(\d{1,4}(?:\.\d{1,2}(?!\d))?)(?!\d)"
    r"|\b(?:issue|ch(?:apter)?\.?)\s*0*(\d{1,4}(?:\.\d{1,2}(?!\d))?)(?!\d)\b)",
    re.IGNORECASE,
)
_FORMAT_CBZ_RE = re.compile(r"(?:\.cbz\b|\bcbz\b)", re.IGNORECASE)
_FORMAT_CBR_RE = re.compile(r"(?:\.cbr\b|\bcbr\b)", re.IGNORECASE)
_FORMAT_PDF_RE = re.compile(r"(?:\.pdf\b|\bpdf\b)", re.IGNORECASE)
_DIGITAL_RE = re.compile(r"\b(digital|digital-hd|retail|official)\b", re.IGNORECASE)
_PAREN_YEAR_RE = re.compile(r"\(((?:19|20)\d{2})\)")
_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
_LANGUAGE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "fr",
        re.compile(
            r"\b(?:french|int[eé]grale|vff|vostfr|tome\s*\d+)\b"
            r"|(?<![A-Za-z0-9])t0\d{1,2}(?![A-Za-z0-9])"
            r"|(?<=[\[\(])fr(?=[\]\)])"
            r"|(?<=\s[-–]\s)(?:fr|vf)(?=\s|[\[\(\.\-]|$)"
            r"|paprika\+",
            re.IGNORECASE,
        ),
    ),
    (
        "es",
        re.compile(
            r"\b(?:spanish|esp|espa[ñn]ol)\b|(?<=[\[\(])es(?=[\]\)])|(?<=\s[-–]\s)es(?=\s|[\[\(\.\-]|$)",
            re.IGNORECASE,
        ),
    ),
    (
        "de",
        re.compile(
            r"\b(?:german|deu|deutsch)\b|(?<=[\[\(])de(?=[\]\)])|(?<=\s[-–]\s)de(?=\s|[\[\(\.\-]|$)",
            re.IGNORECASE,
        ),
    ),
    (
        "it",
        re.compile(
            r"\b(?:italian|ita|italiano)\b|(?<=[\[\(])it(?=[\]\)])|(?<=\s[-–]\s)it(?=\s|[\[\(\.\-]|$)",
            re.IGNORECASE,
        ),
    ),
    (
        "pt",
        re.compile(
            r"\b(?:portuguese|por)\b|(?<=[\[\(])pt(?=[\]\)])|(?<=\s[-–]\s)pt(?=\s|[\[\(\.\-]|$)",
            re.IGNORECASE,
        ),
    ),
    (
        "ru",
        re.compile(
            r"\b(?:russian|rus)\b|(?<=[\[\(])ru(?=[\]\)])|(?<=\s[-–]\s)ru(?=\s|[\[\(\.\-]|$)",
            re.IGNORECASE,
        ),
    ),
    (
        "pl",
        re.compile(
            r"\b(?:polish|pol)\b|(?<=[\[\(])pl(?=[\]\)])|(?<=\s[-–]\s)pl(?=\s|[\[\(\.\-]|$)",
            re.IGNORECASE,
        ),
    ),
    (
        "ja",
        re.compile(
            r"\b(?:raw|jpn|japanese)\b|(?<=[\[\(])(?:jp|ja)(?=[\]\)])|(?<=\s[-–]\s)(?:jp|ja)(?=\s|[\[\(\.\-]|$)",
            re.IGNORECASE,
        ),
    ),
)
_NON_COMIC_MEDIA_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"1080p|2160p|720p|480p|uhd|ntsc|pal|dvd5|dvd9|dvdr|dvdrip|bluray|bdrip|brrip"
    r"|web-dl|webrip|hdtv|remux|x264|x265|h\.?264|h\.?265|xvid|divx|hevc|ac3|ddp?\.?[25]\.[01]|atmos|truehd"
    r"|flac|mp3|aac|dts-hd|alac|wav|ape|lossless|image\.cue|s\d{2}e\d{2}"
    r"|update\.v\d+\.\d+"
    r")(?![A-Za-z0-9])"
    r"|-(?:rune|codex|skidrow|fitgirl|dodi|elamigos|tenoke|plaza)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_PAR2_BLOCK_RE = re.compile(r"\.vol\d+\+\d+\.par2\b", re.IGNORECASE)
_JUNK_FILE_RE = re.compile(
    r"(?:\.par2\b|\bvol\d+\+\d+\b|\bscrape\b|\.(?:nzb|nfo|sfv|exe|srt)\b)",
    re.IGNORECASE,
)
_BARE_SINGLE_ISSUE_RE = re.compile(
    r"(?<=\S)[\s._]+(?<!of\s)(?<!of\.)(?<!of_)(?<![-–]\s)(?<![-–])(?!19\d{2}\b|20\d{2}\b)"
    r"(\d{2,4}(?:\.\d{1,2}(?!\d))?)(?!\d)"
    r"(?=(?:[\s._]+\(?of\s+\d{1,3}\)?)?[\s._]+\(?(?:19|20)\d{2}\)?(?:\b|$))",
    re.IGNORECASE,
)
_RUN_VOL_BARE_ISSUE_RE = re.compile(
    r"\bv0*\d{1,3}[\s._]+(\d{2,4}(?:\.\d{1,2}(?!\d))?)(?!\d)"
    r"(?=(?:[\s._]+\(?of\s+\d{1,3}\)?)?[\s._]+\(?(?:19|20)\d{2}\)?(?:\b|$))",
    re.IGNORECASE,
)
_LEADING_BRACKET_TAG_RE = re.compile(r"^(?:\s*\[[^\]]*\])+\s*")
_COLLECTED_KEYWORD_RE = re.compile(r"\b(tpb|hc|hardcover|trade\s+paperback)\b", re.IGNORECASE)
_EXT_SUFFIX_RE = re.compile(r"\.(cbz|cbr|pdf|zip)$", re.IGNORECASE)
_GROUP_TAG_RE = re.compile(r"(?:\(([^()]*-[^()]*)\)|-([A-Za-z0-9]{2,20}))$")


class ReleaseParser:
    """Parses raw indexer release names into typed ParsedRelease records."""

    def parse(self, raw_title: str, *, expected_title: str | None = None) -> ParsedRelease:
        unescaped_title = html.unescape(raw_title)
        is_junk = bool(_JUNK_FILE_RE.search(unescaped_title))
        cleaned_title = _PAR2_BLOCK_RE.sub("", unescaped_title)
        archive_format = ArchiveFormat.UNKNOWN if is_junk else self._detect_format(cleaned_title)
        volumes = [] if is_junk else self._detect_volumes(cleaned_title)
        has_collected = bool(
            _OMNIBUS_RE.search(cleaned_title)
            or _DELUXE_RE.search(cleaned_title)
            or _COLLECTED_KEYWORD_RE.search(cleaned_title)
        )
        title_no_issue_ranges = _ISSUE_RANGE_RE.sub(" ", cleaned_title)
        single_match = _SINGLE_ISSUE_RE.search(title_no_issue_ranges)
        run_vol_bare_match = (
            _RUN_VOL_BARE_ISSUE_RE.search(title_no_issue_ranges)
            if (
                not is_junk
                and not has_collected
                and not _RANGE_RE.search(cleaned_title)
                and not _EXPLICIT_VOL_PREFIX_RE.search(cleaned_title)
            )
            else None
        )
        if run_vol_bare_match is not None:
            volumes = []
            bare_single_match = run_vol_bare_match
        elif not volumes and not has_collected:
            bare_title = self._strip_expected_title_prefix(title_no_issue_ranges, expected_title)
            bare_single_match = _BARE_SINGLE_ISSUE_RE.search(bare_title)
        else:
            bare_single_match = None
        has_single_marker = bool(single_match)
        has_bare_single = bool(bare_single_match)
        is_single_issue = (has_single_marker and not has_collected) or has_bare_single
        if is_single_issue:
            volumes = []
        issue_number: str | None = None
        if is_single_issue:
            raw_issue = (
                (single_match.group(1) or single_match.group(2))
                if single_match
                else bare_single_match.group(1)
                if bare_single_match
                else None
            )
            if raw_issue is not None:
                issue_number = self._normalize_issue_number(raw_issue)
        edition_tier = self._detect_edition_tier(cleaned_title, volumes, is_single_issue)
        year_match = _PAREN_YEAR_RE.search(cleaned_title) or _YEAR_RE.search(cleaned_title)
        title_no_ext = _EXT_SUFFIX_RE.sub("", cleaned_title.strip())
        group_match = _GROUP_TAG_RE.search(title_no_ext)
        release_group = None
        if group_match:
            release_group = (group_match.group(1) or group_match.group(2) or "").strip() or None

        detected_language = self._detect_language(cleaned_title)
        media_check_title = self._strip_expected_title_prefix(cleaned_title, expected_title)
        return ParsedRelease(
            raw_title=raw_title,
            edition_tier=edition_tier,
            archive_format=archive_format,
            volumes=volumes,
            is_single_issue=is_single_issue,
            issue_number=issue_number,
            is_digital=bool(_DIGITAL_RE.search(cleaned_title)),
            detected_language=detected_language,
            is_non_english=detected_language is not None,
            is_non_comic_media=bool(_NON_COMIC_MEDIA_RE.search(media_check_title)) or is_junk,
            year=int(year_match.group(1)) if year_match else None,
            release_group=release_group,
        )

    @staticmethod
    def _strip_expected_title_prefix(title: str, expected_title: str | None) -> str:
        if not expected_title:
            return title
        tokens = re.findall(r"[^\W_]+", expected_title, re.UNICODE)
        if not tokens:
            return title
        stripped = _LEADING_BRACKET_TAG_RE.sub("", title)
        pattern = r"^" + r"[\s._-]+".join(re.escape(tok) for tok in tokens) + r"(?=$|[^\w])"
        match = re.match(pattern, stripped, re.IGNORECASE)
        if match is not None:
            return f"_{stripped[match.end():]}"
        return title

    @staticmethod
    def _detect_language(title: str) -> str | None:
        for code, pattern in _LANGUAGE_PATTERNS:
            if pattern.search(title):
                return code
        return None

    @staticmethod
    def _normalize_issue_number(raw: str) -> str:
        if "." in raw:
            whole, frac = raw.split(".", 1)
            return f"{int(whole)}.{frac}"
        return str(int(raw))

    @staticmethod
    def _detect_format(title: str) -> ArchiveFormat:
        if _FORMAT_CBZ_RE.search(title):
            return ArchiveFormat.CBZ
        if _FORMAT_CBR_RE.search(title):
            return ArchiveFormat.CBR
        if _FORMAT_PDF_RE.search(title):
            return ArchiveFormat.PDF
        return ArchiveFormat.UNKNOWN

    @staticmethod
    def _detect_volumes(title: str) -> list[int]:
        nums: set[int] = set()
        for start_s, end_s in _RANGE_RE.findall(title):
            start, end = int(start_s), int(end_s)
            if (
                0 <= start <= end <= MAX_VOLUME_NUMBER
                and (end - start) <= 250
                and not (1900 <= start <= 2099 or 1900 <= end <= 2099)
            ):
                nums.update(range(start, end + 1))
        title_no_ranges = _RANGE_RE.sub(" ", title)
        for m in _VOLUME_RE.findall(title_no_ranges):
            val = int(m)
            if 0 <= val <= MAX_VOLUME_NUMBER and not (1900 <= val <= 2099):
                nums.add(val)
        return sorted(nums)

    @staticmethod
    def _detect_edition_tier(
        title: str, volumes: list[int], is_single_issue: bool
    ) -> EditionTier:
        if _OMNIBUS_RE.search(title):
            return EditionTier.OMNIBUS
        if _DELUXE_RE.search(title):
            return EditionTier.DELUXE
        if is_single_issue:
            return EditionTier.SINGLE_ISSUE
        if volumes:
            return EditionTier.VOLUME
        return EditionTier.UNKNOWN
