"""Sonarr-style customizable archive filename renderer for Komga-ready libraries."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, field_validator

from grimoirr.models import (
    ArchiveFormat,
    EditionTier,
    MediaType,
    ParsedRelease,
    SeriesResponse,
    SeriesStatus,
)
from grimoirr.scoring.parser import ReleaseParser

DEFAULT_VOLUME_FORMAT = "{Series Title} - {Volume}{ Edition}{ (Year)}{ (Digital)}"
DEFAULT_SINGLE_FORMAT = "{Series Title} - {Issue}{ (Year)}{ (Digital)}"

_FORMAT_TO_SUFFIX: dict[ArchiveFormat, str] = {
    ArchiveFormat.CBZ: ".cbz",
    ArchiveFormat.CBR: ".cbr",
    ArchiveFormat.PDF: ".pdf",
}

_TOKEN_BLOCK_RE = re.compile(r"\{([^{}]*)\}")
_TOKEN_INNER_RE = re.compile(
    r"^(?P<prefix>[^A-Za-z]*)(?P<name>[A-Za-z][A-Za-z ]*?)(?::(?P<pad>0+))?(?P<suffix>[^A-Za-z]*)$"
)
_ILLEGAL_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_CLEAN_PUNCT_RE = re.compile(r"[!?,.'\"()\[\]]+")
_MULTI_SPACE_RE = re.compile(r" {2,}")
_DUP_DASH_RE = re.compile(r"(?: -){2,}")
_EMPTY_PARENS_RE = re.compile(r"\(\s*\)|\[\s*\]")
_MAX_FILENAME_BYTES = 240


class ColonReplacement(StrEnum):
    SMART = "smart"
    DASH = "dash"
    SPACE_DASH = "space_dash"
    DELETE = "delete"


class NamingTokenInfo(BaseModel):
    """Metadata describing a supported filename template token."""

    token: str
    description: str
    example: str


class NamingPreviewItem(BaseModel):
    """Synthetic sample showing how a naming template formats a release."""

    label: str
    source: str
    renamed: str


SUPPORTED_TOKENS: tuple[NamingTokenInfo, ...] = (
    NamingTokenInfo(
        token="{Series Title}",
        description="Series title (illegal characters sanitized).",
        example="Berserk",
    ),
    NamingTokenInfo(
        token="{Series CleanTitle}",
        description="Series title with punctuation stripped.",
        example="Re Zero",
    ),
    NamingTokenInfo(
        token="{Series Year}",
        description="Series start year from metadata, if available.",
        example="1989",
    ),
    NamingTokenInfo(
        token="{Series TitleYear}",
        description="Series title followed by (start year) when known.",
        example="Berserk (1989)",
    ),
    NamingTokenInfo(
        token="{Volume}",
        description="Zero-padded volume or range (supports :000 padding).",
        example="v01 / v01-v03",
    ),
    NamingTokenInfo(
        token="{Issue}",
        description="Zero-padded single issue/chapter number (supports :00 padding).",
        example="#001 / #001.5",
    ),
    NamingTokenInfo(
        token="{ Edition}",
        description="Edition tier when Omnibus or Deluxe (omitted otherwise).",
        example=" Omnibus",
    ),
    NamingTokenInfo(
        token="{ (Year)}",
        description="Release year parsed from filename, if present.",
        example=" (2019)",
    ),
    NamingTokenInfo(
        token="{ (Digital)}",
        description="Included when the release is tagged Digital/Retail/Official.",
        example=" (Digital)",
    ),
    NamingTokenInfo(
        token="{-Release Group}",
        description="Release group tag parsed from the filename, if present.",
        example="-Empire",
    ),
    NamingTokenInfo(
        token="{Original Title}",
        description="Original downloaded filename stem (without extension).",
        example="Berserk v01 (2019) (Digital)",
    ),
    NamingTokenInfo(
        token="{Media Type}",
        description="Media library type (Comics or Manga).",
        example="Manga",
    ),
    NamingTokenInfo(
        token="{Format}",
        description="Uppercase archive format (CBZ, CBR, or PDF).",
        example="CBZ",
    ),
)

_CANONICAL_TOKENS: frozenset[str] = frozenset(
    {
        "series title",
        "series cleantitle",
        "series year",
        "series titleyear",
        "volume",
        "issue",
        "edition",
        "year",
        "digital",
        "release group",
        "original title",
        "media type",
        "format",
    }
)


def _parse_token_block(inner: str) -> tuple[str, str, str | None, str]:
    match = _TOKEN_INNER_RE.match(inner)
    if match is None:
        raise ValueError(f"Invalid naming token syntax: {{{inner}}}")
    prefix = match.group("prefix")
    name = " ".join(match.group("name").split())
    pad = match.group("pad")
    suffix = match.group("suffix")
    key = name.casefold()
    if key not in _CANONICAL_TOKENS:
        raise ValueError(f"Unknown naming token: {{{name}}}")
    if pad is not None and not (1 <= len(pad) <= 6):
        raise ValueError(f"Padding specifier must be 1-6 zeros in token {{{inner}}}")
    return prefix, key, pad, suffix


def validate_template(template: str) -> str:
    """Validate a Sonarr-style filename template and return the stripped string."""
    cleaned = template.strip()
    if not cleaned:
        raise ValueError("Naming template must not be blank.")
    if "/" in cleaned or "\\" in cleaned or "\x00" in cleaned:
        raise ValueError("Naming template must not contain path separators or null bytes.")
    depth = 0
    for ch in cleaned:
        if ch == "{":
            depth += 1
            if depth > 1:
                raise ValueError("Nested braces are not supported in naming templates.")
        elif ch == "}":
            depth -= 1
            if depth < 0:
                raise ValueError("Unbalanced '}' in naming template.")
    if depth != 0:
        raise ValueError("Unbalanced '{' in naming template.")
    for match in _TOKEN_BLOCK_RE.finditer(cleaned):
        _parse_token_block(match.group(1))
    return cleaned


def _apply_colon_replacement(text: str, mode: ColonReplacement) -> str:
    if ":" not in text:
        return text
    if mode == ColonReplacement.SMART:
        return text.replace(": ", " - ").replace(":", "-")
    if mode == ColonReplacement.DASH:
        return text.replace(":", "-")
    if mode == ColonReplacement.SPACE_DASH:
        return text.replace(":", " - ")
    return text.replace(":", "")


def _sanitize_filename_stem(raw: str, colon_replacement: ColonReplacement) -> str:
    text = _apply_colon_replacement(raw, colon_replacement)
    text = _ILLEGAL_CHARS_RE.sub("", text)
    text = _EMPTY_PARENS_RE.sub("", text)
    text = _MULTI_SPACE_RE.sub(" ", text)
    text = _DUP_DASH_RE.sub(" -", text)
    text = text.strip(" ._")
    while text.endswith(" -"):
        text = text[:-2].strip(" ._")
    while text.startswith("- "):
        text = text[2:].strip(" ._")
    return text


def _truncate_utf8_name(stem: str, suffix: str, max_bytes: int = _MAX_FILENAME_BYTES) -> str:
    suffix_bytes = suffix.encode("utf-8")
    budget = max(1, max_bytes - len(suffix_bytes))
    stem_bytes = stem.encode("utf-8")
    if len(stem_bytes) <= budget:
        return f"{stem}{suffix}"
    trimmed = stem_bytes[:budget].decode("utf-8", errors="ignore").rstrip(" ._")
    return f"{trimmed or 'file'}{suffix}"


def _format_volume_token(volumes: list[int], pad_width: int) -> str:
    if not volumes:
        return ""
    if len(volumes) == 1:
        return f"v{volumes[0]:0{pad_width}d}"
    return f"v{volumes[0]:0{pad_width}d}-v{volumes[-1]:0{pad_width}d}"


def _format_issue_token(issue_number: str | None, pad_width: int) -> str:
    if not issue_number:
        return ""
    if "." in issue_number:
        whole, frac = issue_number.split(".", 1)
        return f"#{int(whole):0{pad_width}d}.{frac}"
    return f"#{int(issue_number):0{pad_width}d}"


class NamingConfig(BaseModel):
    """Customizable filename renaming configuration."""

    enabled: bool = True
    volume_format: str = DEFAULT_VOLUME_FORMAT
    single_format: str = DEFAULT_SINGLE_FORMAT
    colon_replacement: ColonReplacement = ColonReplacement.SMART

    @field_validator("volume_format", "single_format")
    @classmethod
    def _validate_format(cls, value: str) -> str:
        return validate_template(value)

    @classmethod
    def from_settings(cls, cfg: Any) -> NamingConfig:
        """Build a validated NamingConfig from GrimoirrSettings, falling back on defaults."""
        raw_colon = str(getattr(cfg, "rename_colon_replacement", ColonReplacement.SMART.value))
        try:
            colon = ColonReplacement(raw_colon)
        except ValueError:
            colon = ColonReplacement.SMART
        raw_vol = getattr(cfg, "rename_volume_format", DEFAULT_VOLUME_FORMAT)
        try:
            vol_fmt = validate_template(str(raw_vol))
        except ValueError:
            vol_fmt = DEFAULT_VOLUME_FORMAT
        raw_single = getattr(cfg, "rename_single_format", DEFAULT_SINGLE_FORMAT)
        try:
            single_fmt = validate_template(str(raw_single))
        except ValueError:
            single_fmt = DEFAULT_SINGLE_FORMAT
        return cls(
            enabled=bool(getattr(cfg, "rename_enabled", True)),
            volume_format=vol_fmt,
            single_format=single_fmt,
            colon_replacement=colon,
        )


def _sample_series(
    title: str,
    media_type: MediaType,
    start_year: int | None,
) -> SeriesResponse:
    now = datetime.now(UTC)
    return SeriesResponse(
        id=0,
        title=title,
        media_type=media_type,
        profile_id="default",
        status=SeriesStatus.WANTED,
        folder_name=title,
        start_year=start_year,
        created_at=now,
        updated_at=now,
    )


class FileRenamer:
    """Renders canonical, cross-platform archive filenames from templates."""

    def __init__(self, config: NamingConfig, parser: ReleaseParser | None = None) -> None:
        self._config = config
        self._parser = parser or ReleaseParser()

    @property
    def config(self) -> NamingConfig:
        return self._config

    def build_filename(
        self,
        series: SeriesResponse,
        original_filename: str,
        *,
        archive_format: ArchiveFormat | None = None,
        parsed: ParsedRelease | None = None,
    ) -> str:
        """Compute the destination filename for an archive belonging to *series*."""
        orig_path = Path(original_filename)
        if archive_format in _FORMAT_TO_SUFFIX:
            suffix = _FORMAT_TO_SUFFIX[archive_format]
        else:
            suffix = orig_path.suffix.lower() or ".cbz"

        if not self._config.enabled:
            if archive_format in _FORMAT_TO_SUFFIX and orig_path.suffix.lower() != suffix:
                return f"{orig_path.stem}{suffix}"
            return orig_path.name

        rel = parsed or self._parser.parse(orig_path.name, expected_title=series.title)
        effective_format = (
            archive_format if archive_format in _FORMAT_TO_SUFFIX else rel.archive_format
        )

        if rel.is_single_issue and rel.issue_number:
            template = self._config.single_format
        elif rel.volumes or rel.edition_tier in {EditionTier.OMNIBUS, EditionTier.DELUXE}:
            template = self._config.volume_format
        else:
            fallback_stem = _sanitize_filename_stem(
                orig_path.stem, self._config.colon_replacement
            )
            return _truncate_utf8_name(fallback_stem or orig_path.stem or "file", suffix)

        rendered = self._render_template(template, series, orig_path.stem, rel, effective_format)
        stem = _sanitize_filename_stem(rendered, self._config.colon_replacement)
        if not stem:
            stem = _sanitize_filename_stem(orig_path.stem, self._config.colon_replacement)
        return _truncate_utf8_name(stem or "file", suffix)

    def _render_template(
        self,
        template: str,
        series: SeriesResponse,
        original_stem: str,
        rel: ParsedRelease,
        archive_format: ArchiveFormat,
    ) -> str:
        clean_title = _MULTI_SPACE_RE.sub(
            " ", _CLEAN_PUNCT_RE.sub(" ", series.title)
        ).strip()
        series_year = str(series.start_year) if series.start_year else ""
        title_year = f"{series.title} ({series.start_year})" if series.start_year else series.title
        edition = (
            "Omnibus"
            if rel.edition_tier == EditionTier.OMNIBUS
            else ("Deluxe" if rel.edition_tier == EditionTier.DELUXE else "")
        )
        fmt_str = archive_format.value.upper() if archive_format in _FORMAT_TO_SUFFIX else ""

        def _replace(match: re.Match[str]) -> str:
            prefix, key, pad, suffix = _parse_token_block(match.group(1))
            if key == "series title":
                value = series.title
            elif key == "series cleantitle":
                value = clean_title
            elif key == "series year":
                value = series_year
            elif key == "series titleyear":
                value = title_year
            elif key == "volume":
                value = _format_volume_token(rel.volumes, len(pad) if pad else 2)
            elif key == "issue":
                value = _format_issue_token(rel.issue_number, len(pad) if pad else 3)
            elif key == "edition":
                value = edition
            elif key == "year":
                value = str(rel.year) if rel.year else ""
            elif key == "digital":
                value = "Digital" if rel.is_digital else ""
            elif key == "release group":
                value = rel.release_group or ""
            elif key == "original title":
                value = original_stem
            elif key == "media type":
                value = "Comics" if series.media_type == MediaType.COMICS else "Manga"
            elif key == "format":
                value = fmt_str
            else:
                value = ""
            if not value:
                return ""
            return f"{prefix}{value}{suffix}"

        return _TOKEN_BLOCK_RE.sub(_replace, template)

    def preview_samples(self) -> list[NamingPreviewItem]:
        """Return representative rename previews for the current configuration."""
        samples = [
            (
                "Manga Volume",
                _sample_series("Berserk", MediaType.MANGA, 1989),
                "Berserk v01 (2019) (Digital) (danke-Empire).cbz",
                ArchiveFormat.CBZ,
            ),
            (
                "Comics Omnibus",
                _sample_series("Invincible: Ultimate Collection", MediaType.COMICS, 2005),
                "Invincible Omnibus v01 (2011) (Digital).cbz",
                ArchiveFormat.CBZ,
            ),
            (
                "Single Issue",
                _sample_series("Batman", MediaType.COMICS, 2016),
                "Batman #001 (2024) (Digital)-DCP.cbz",
                ArchiveFormat.CBZ,
            ),
        ]
        return [
            NamingPreviewItem(
                label=label,
                source=source,
                renamed=self.build_filename(series, source, archive_format=fmt),
            )
            for label, series, source, fmt in samples
        ]


__all__ = [
    "ColonReplacement",
    "DEFAULT_SINGLE_FORMAT",
    "DEFAULT_VOLUME_FORMAT",
    "FileRenamer",
    "NamingConfig",
    "NamingPreviewItem",
    "NamingTokenInfo",
    "SUPPORTED_TOKENS",
    "validate_template",
]
