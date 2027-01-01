"""Shared title normalization and alternate-edition deduplication helpers."""

import re
import unicodedata

_NON_ASCII_COMBINING = "Mn"
_GOODREADS_SERIES_RE = re.compile(r"\(([^()]+?)(?:,\s*|\s+)#\d+(?:\s*[-–]\s*\d+)?\)\s*$")
_PAREN_META_RE = re.compile(
    r"\s*[\(\[]\s*(?:"
    r"\d{4}"
    r"|[^)\]]*(?:#\d+|deluxe|omnibus|compendium|edition|collection|complete|hardcover|tpb"
    r"|digital|manga|graphic novel|box set|kanzenban|full color|vol\.?|volume|book|tome)"
    r")\s*[\)\]]",
    re.IGNORECASE,
)
_VOLUME_SUFFIX_RE = re.compile(
    r"(?:,\s*|\s+)(?:"
    r"(?:vol(?:ume)?\.?\s*\d+(?:\s*[-–]\s*\d+)?)"
    r"|(?:book\s+(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten))"
    r"|(?:tome\s*\d+)"
    r"|(?:t\d{1,3})"
    r"|(?:part\s*\d+)"
    r"|(?:issues?\s*\d+(?:\s*[-–]\s*\d+)?)"
    r"|(?:#\d+(?:\s*[-–]\s*\d+)?)"
    r")\s*$",
    re.IGNORECASE,
)
_EDITION_SUFFIX_RE = re.compile(
    r"(?:,\s*|\s+)(?:"
    r"the complete series"
    r"|complete collection"
    r"|complete edition"
    r"|collector'?s edition"
    r"|library edition"
    r"|absolute edition"
    r"|deluxe edition"
    r"|master edition"
    r"|deluxe"
    r"|omnibus"
    r"|compendium"
    r"|hardcover"
    r"|tpb"
    r"|box set"
    r"|[23]-in-1"
    r"|kanzenban"
    r"|full color"
    r"|graphic novel"
    r"|manga"
    r")\s*$",
    re.IGNORECASE,
)
_PUNCT_RE = re.compile(r"[^a-z0-9\s]+")
_WS_RE = re.compile(r"\s+")
_SPLIT_BASE_RE = re.compile(r"\s*(?::|\s-\s)\s*")
_AUTHOR_SPLIT_RE = re.compile(r"[,;/]|&|\band\b", re.IGNORECASE)
_TOKEN_RE = re.compile(r"[a-z]{3,}")
_SHORT_TITLE_LEN = 4
_MIN_BASE_TITLE_LEN = 5
_MIN_BASE_TITLE_WORDS = 2


def _strip_accents_lower(raw: str) -> str:
    decomposed = unicodedata.normalize("NFKD", raw)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != _NON_ASCII_COMBINING)
    return stripped.lower().replace("&", " and ")


def extract_goodreads_series_name(raw_title: str) -> str | None:
    """Extract normalized series name from Goodreads notation like '(Tokyo Ghost, #1)'."""
    if not raw_title:
        return None
    match = _GOODREADS_SERIES_RE.search(raw_title.strip())
    if not match:
        return None
    cleaned = _clean_normalized(_strip_accents_lower(match.group(1)))
    return cleaned or None


def _clean_normalized(text: str) -> str:
    prev = None
    cur = text
    while cur != prev:
        prev = cur
        cur = _PAREN_META_RE.sub("", cur).strip()
        cur = _VOLUME_SUFFIX_RE.sub("", cur).strip()
        cur = _EDITION_SUFFIX_RE.sub("", cur).strip()
        cur = cur.rstrip(" ,:-–")
    cur = _PUNCT_RE.sub(" ", cur)
    cur = _WS_RE.sub(" ", cur).strip()
    return cur


def normalize_series_title(raw: str) -> str:
    """Normalize a comic or manga title for alternate-edition matching."""
    if not raw:
        return ""
    return _clean_normalized(_strip_accents_lower(raw))


def extract_title_keys(raw_title: str) -> set[str]:
    """Return normalized match keys for a title including Goodreads series and base subtitle."""
    keys: set[str] = set()
    if not raw_title or not raw_title.strip():
        return keys

    norm_full = normalize_series_title(raw_title)
    if norm_full:
        keys.add(norm_full)

    gr_series = extract_goodreads_series_name(raw_title)
    if gr_series:
        keys.add(gr_series)

    base_parts = _SPLIT_BASE_RE.split(raw_title.strip(), maxsplit=1)
    if len(base_parts) > 1:
        norm_base = normalize_series_title(base_parts[0])
        if norm_base and (
            len(norm_base) >= _MIN_BASE_TITLE_LEN
            or len(norm_base.split()) >= _MIN_BASE_TITLE_WORDS
        ):
            keys.add(norm_base)

    return keys


def is_short_title_key(key: str) -> bool:
    """Return True for very short normalized titles that need extra disambiguation."""
    return len(key) <= _SHORT_TITLE_LEN


def _author_last_names(raw: str | None) -> set[str]:
    if not raw:
        return set()
    last_names: set[str] = set()
    for part in _AUTHOR_SPLIT_RE.split(raw):
        tokens = _TOKEN_RE.findall(_strip_accents_lower(part))
        if tokens:
            last_names.add(tokens[-1])
    return last_names


def authors_overlap(a: str | None, b: str | None) -> bool:
    """Return True when two author strings share at least one normalized last name."""
    a_names = _author_last_names(a)
    b_names = _author_last_names(b)
    if not a_names or not b_names:
        return False
    return bool(a_names & b_names)
