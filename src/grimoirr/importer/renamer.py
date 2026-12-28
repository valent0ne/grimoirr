"""Sonarr-style customizable archive filename renderer and library renamer service."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import stat
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any

import httpx
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import SQLAlchemyError

from grimoirr.adapters.komga import KomgaClient
from grimoirr.models import (
    FORMAT_TO_SUFFIX,
    ArchiveFormat,
    EditionTier,
    MediaType,
    OwnedVolume,
    ParsedRelease,
    SeriesResponse,
    SeriesStatus,
    format_volume_label,
)
from grimoirr.scoring.parser import ReleaseParser
from grimoirr.services.storage import VolumeFileManager, series_locks

logger = logging.getLogger(__name__)

DEFAULT_VOLUME_FORMAT = "{Series Title} - {Volume}{ Edition}{ (Year)}{ (Digital)}"
DEFAULT_SINGLE_FORMAT = "{Series Title} - {Issue}{ (Year)}{ (Digital)}"
MAX_TEMPLATE_LENGTH = 256

_TOKEN_BLOCK_RE = re.compile(r"\{([^{}]*)\}")
_TOKEN_INNER_RE = re.compile(
    r"^(?P<prefix>[^A-Za-z]*)(?P<name>[A-Za-z]+(?: [A-Za-z]+)*)"
    r"(?::(?P<pad>0+))?(?P<suffix>[^A-Za-z]*)$"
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


class SeriesRenamePreviewItem(BaseModel):
    """Planned filename transition for a single owned volume."""

    volume_id: int
    current_filename: str
    new_filename: str
    changed: bool


class SeriesRenamePreviewResponse(BaseModel):
    """Dry-run rename preview for a tracked series."""

    series_id: int
    rename_enabled: bool
    items: list[SeriesRenamePreviewItem] = Field(default_factory=list)


class SeriesRenameResponse(BaseModel):
    """Outcome summary for renaming files in a single series."""

    series_id: int
    renamed: int
    skipped: int
    errors: list[str] = Field(default_factory=list)


class LibraryRenameAllResponse(BaseModel):
    """Outcome summary for renaming files across all tracked series."""

    series_processed: int
    renamed: int
    skipped: int
    errors: list[str] = Field(default_factory=list)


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


class FilenameSanitizer:
    """Sanitizes, truncates, and disambiguates cross-platform archive filenames."""

    def __init__(
        self,
        colon_replacement: ColonReplacement = ColonReplacement.SMART,
        *,
        max_bytes: int = _MAX_FILENAME_BYTES,
    ) -> None:
        self._colon_replacement = colon_replacement
        self._max_bytes = max_bytes

    def replace_colons(self, text: str) -> str:
        """Apply the configured colon replacement policy."""
        if ":" not in text:
            return text
        if self._colon_replacement == ColonReplacement.SMART:
            return text.replace(": ", " - ").replace(":", "-")
        if self._colon_replacement == ColonReplacement.DASH:
            return text.replace(":", "-")
        if self._colon_replacement == ColonReplacement.SPACE_DASH:
            return text.replace(":", " - ")
        return text.replace(":", "")

    def sanitize_stem(self, raw: str) -> str:
        """Clean illegal chars, empty delimiters, and duplicate separators from a stem."""
        text = self.replace_colons(raw)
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

    @staticmethod
    def sanitize_fragment(raw: str) -> str:
        """Sanitize a short path fragment (e.g. parent folder hint) for filenames."""
        cleaned = "".join(
            ch if (ord(ch) >= 32 and ord(ch) != 127 and ch not in "/\\:") else "_" for ch in raw
        )
        return cleaned.strip(" ._")

    def truncate(self, stem: str, suffix: str) -> str:
        """Truncate stem on a UTF-8 boundary so stem + suffix fits within max_bytes."""
        suffix_bytes = suffix.encode("utf-8")
        budget = max(1, self._max_bytes - len(suffix_bytes))
        stem_bytes = stem.encode("utf-8")
        if len(stem_bytes) <= budget:
            return f"{stem}{suffix}"
        trimmed = stem_bytes[:budget].decode("utf-8", errors="ignore").rstrip(" ._")
        return f"{trimmed or 'file'}{suffix}"

    def disambiguate(self, filename: str, parent_hint: str, seen: set[str]) -> str:
        """Ensure filename is case-insensitively unique against seen, mutating seen."""
        if filename.casefold() not in seen:
            seen.add(filename.casefold())
            return filename
        p = PurePosixPath(filename)
        suffix = p.suffix
        stem = p.stem
        hint = self.sanitize_fragment(parent_hint)
        if hint:
            candidate = self.truncate(f"{hint} - {stem}", suffix)
            if candidate.casefold() not in seen:
                seen.add(candidate.casefold())
                return candidate
        base_stem = f"{hint} - {stem}" if hint else stem
        counter = 2
        while True:
            tag = f"_{counter}"
            candidate = self.truncate(base_stem, f"{tag}{suffix}")
            if candidate.casefold() not in seen:
                seen.add(candidate.casefold())
                return candidate
            counter += 1


@dataclass(frozen=True, slots=True)
class TemplateToken:
    """Parsed representation of a single `{[prefix]<Name>[:0+][suffix]}` token."""

    prefix: str
    name: str
    pad_width: int | None
    suffix: str

    @classmethod
    def parse(cls, inner: str) -> TemplateToken:
        """Parse and validate the interior text of a `{...}` template block."""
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
        return cls(
            prefix=prefix,
            name=key,
            pad_width=len(pad) if pad is not None else None,
            suffix=suffix,
        )

    def render(self, value: str) -> str:
        """Render the token with conditional prefix/suffix delimiters."""
        if not value:
            return ""
        return f"{self.prefix}{value}{self.suffix}"


class FilenameTemplate:
    """Validated Sonarr-style filename format template."""

    def __init__(self, raw: str) -> None:
        self._raw = self.validate(raw)

    @property
    def raw(self) -> str:
        return self._raw

    @classmethod
    def validate(cls, template: str) -> str:
        """Validate a naming template and return the stripped string."""
        cleaned = template.strip()
        if not cleaned:
            raise ValueError("Naming template must not be blank.")
        if len(cleaned) > MAX_TEMPLATE_LENGTH:
            raise ValueError(f"Naming template exceeds maximum length ({MAX_TEMPLATE_LENGTH}).")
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
            TemplateToken.parse(match.group(1))
        return cleaned

    def render(self, resolver: Callable[[TemplateToken], str]) -> str:
        """Substitute each token block using the provided resolver callback."""
        return _TOKEN_BLOCK_RE.sub(
            lambda m: (tok := TemplateToken.parse(m.group(1))).render(resolver(tok)),
            self._raw,
        )


validate_template = FilenameTemplate.validate


class NamingConfig(BaseModel):
    """Customizable filename renaming configuration."""

    enabled: bool = True
    volume_format: str = Field(default=DEFAULT_VOLUME_FORMAT, max_length=MAX_TEMPLATE_LENGTH)
    single_format: str = Field(default=DEFAULT_SINGLE_FORMAT, max_length=MAX_TEMPLATE_LENGTH)
    colon_replacement: ColonReplacement = ColonReplacement.SMART

    @field_validator("volume_format", "single_format")
    @classmethod
    def _validate_format(cls, value: str) -> str:
        return FilenameTemplate.validate(value)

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
            vol_fmt = FilenameTemplate.validate(str(raw_vol))
        except ValueError:
            vol_fmt = DEFAULT_VOLUME_FORMAT
        raw_single = getattr(cfg, "rename_single_format", DEFAULT_SINGLE_FORMAT)
        try:
            single_fmt = FilenameTemplate.validate(str(raw_single))
        except ValueError:
            single_fmt = DEFAULT_SINGLE_FORMAT
        return cls(
            enabled=bool(getattr(cfg, "rename_enabled", True)),
            volume_format=vol_fmt,
            single_format=single_fmt,
            colon_replacement=colon,
        )


class FileRenamer:
    """Renders canonical, cross-platform archive filenames from templates."""

    def __init__(
        self,
        config: NamingConfig,
        parser: ReleaseParser | None = None,
        sanitizer: FilenameSanitizer | None = None,
    ) -> None:
        self._config = config
        self._parser = parser or ReleaseParser()
        self._sanitizer = sanitizer or FilenameSanitizer(config.colon_replacement)
        self._volume_template = FilenameTemplate(config.volume_format)
        self._single_template = FilenameTemplate(config.single_format)

    @property
    def config(self) -> NamingConfig:
        return self._config

    @property
    def sanitizer(self) -> FilenameSanitizer:
        return self._sanitizer

    @staticmethod
    def format_volume(volumes: list[int], pad_width: int) -> str:
        """Format single or multi-volume numbers with zero padding."""
        if not volumes:
            return ""
        if len(volumes) == 1:
            return f"v{volumes[0]:0{pad_width}d}"
        return f"v{volumes[0]:0{pad_width}d}-v{volumes[-1]:0{pad_width}d}"

    @staticmethod
    def format_issue(issue_number: str | None, pad_width: int) -> str:
        """Format integer or decimal single issue/chapter numbers with zero padding."""
        if not issue_number:
            return ""
        if "." in issue_number:
            whole, frac = issue_number.split(".", 1)
            return f"#{int(whole):0{pad_width}d}.{frac}"
        return f"#{int(issue_number):0{pad_width}d}"

    @staticmethod
    def _make_sample_series(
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
        if archive_format in FORMAT_TO_SUFFIX:
            suffix = FORMAT_TO_SUFFIX[archive_format]
        else:
            suffix = orig_path.suffix.lower() or ".cbz"

        if not self._config.enabled:
            if archive_format in FORMAT_TO_SUFFIX and orig_path.suffix.lower() != suffix:
                return f"{orig_path.stem}{suffix}"
            return orig_path.name

        rel = parsed or self._parser.parse(orig_path.name, expected_title=series.title)
        effective_format = (
            archive_format if archive_format in FORMAT_TO_SUFFIX else rel.archive_format
        )

        if rel.is_single_issue and rel.issue_number:
            template = self._single_template
        elif rel.volumes or rel.edition_tier in {EditionTier.OMNIBUS, EditionTier.DELUXE}:
            template = self._volume_template
        else:
            fallback_stem = self._sanitizer.sanitize_stem(orig_path.stem)
            return self._sanitizer.truncate(fallback_stem or "file", suffix)

        rendered = self._render_template(template, series, orig_path.stem, rel, effective_format)
        stem = self._sanitizer.sanitize_stem(rendered)
        if not stem:
            stem = self._sanitizer.sanitize_stem(orig_path.stem)
        return self._sanitizer.truncate(stem or "file", suffix)

    def _render_template(
        self,
        template: FilenameTemplate,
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
        fmt_str = archive_format.value.upper() if archive_format in FORMAT_TO_SUFFIX else ""

        def resolve(token: TemplateToken) -> str:
            key = token.name
            if key == "series title":
                return series.title
            if key == "series cleantitle":
                return clean_title
            if key == "series year":
                return series_year
            if key == "series titleyear":
                return title_year
            if key == "volume":
                return self.format_volume(rel.volumes, token.pad_width or 2)
            if key == "issue":
                return self.format_issue(rel.issue_number, token.pad_width or 3)
            if key == "edition":
                return edition
            if key == "year":
                return str(rel.year) if rel.year else ""
            if key == "digital":
                return "Digital" if rel.is_digital else ""
            if key == "release group":
                return rel.release_group or ""
            if key == "original title":
                return original_stem
            if key == "media type":
                return "Comics" if series.media_type == MediaType.COMICS else "Manga"
            if key == "format":
                return fmt_str
            return ""

        return template.render(resolve)

    def preview_samples(self) -> list[NamingPreviewItem]:
        """Return representative rename previews for the current configuration."""
        samples = [
            (
                "Manga Volume",
                self._make_sample_series("Berserk", MediaType.MANGA, 1989),
                "Berserk v01 (2019) (Digital) (danke-Empire).cbz",
                ArchiveFormat.CBZ,
            ),
            (
                "Comics Omnibus",
                self._make_sample_series("Invincible: Ultimate Collection", MediaType.COMICS, 2005),
                "Invincible Omnibus v01 (2011) (Digital).cbz",
                ArchiveFormat.CBZ,
            ),
            (
                "Single Issue",
                self._make_sample_series("Batman", MediaType.COMICS, 2016),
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


class LibraryRenamer:
    """Plans and executes retroactive archive renames across series and the whole library."""

    def __init__(
        self,
        repo: Any,
        settings: Any,
        *,
        parser: ReleaseParser | None = None,
        on_series_renamed: Callable[[int], None] | None = None,
    ) -> None:
        self._repo = repo
        self._settings = settings
        self._parser = parser or ReleaseParser()
        self._on_series_renamed = on_series_renamed
        self._naming_cfg = NamingConfig.from_settings(settings)
        self._renamer = FileRenamer(self._naming_cfg, parser=self._parser)

    @property
    def naming_config(self) -> NamingConfig:
        return self._naming_cfg

    def plan_series(
        self,
        series: SeriesResponse,
        volumes: list[OwnedVolume],
        *,
        existing_disk_names: set[str] | None = None,
    ) -> list[SeriesRenamePreviewItem]:
        """Compute a collision-free rename plan for a series' owned volumes."""
        tracked_exact = {v.filename for v in volumes}
        seen: set[str] = set()
        if existing_disk_names:
            for name in existing_disk_names:
                if name not in tracked_exact:
                    seen.add(name.casefold())

        planned_raw: list[tuple[OwnedVolume, str]] = []
        for vol in sorted(volumes, key=lambda v: v.filename.casefold()):
            target = self._renamer.build_filename(
                series,
                vol.filename,
                archive_format=vol.archive_format,
            )
            planned_raw.append((vol, target))
            if target == vol.filename:
                seen.add(vol.filename.casefold())

        items: list[SeriesRenamePreviewItem] = []
        for vol, target in planned_raw:
            assert vol.id is not None
            if target == vol.filename:
                final_name = vol.filename
            else:
                final_name = self._renamer.sanitizer.disambiguate(target, "", seen)
            items.append(
                SeriesRenamePreviewItem(
                    volume_id=vol.id,
                    current_filename=vol.filename,
                    new_filename=final_name,
                    changed=final_name != vol.filename,
                )
            )
        return items

    def preview_series(self, series: SeriesResponse) -> SeriesRenamePreviewResponse:
        """Return a dry-run rename preview for the given series."""
        volumes = self._repo.list_owned_volumes(series.id)
        items = self.plan_series(series, volumes)
        return SeriesRenamePreviewResponse(
            series_id=series.id,
            rename_enabled=self._naming_cfg.enabled,
            items=items,
        )

    def _resolve_series_dir(self, series: SeriesResponse) -> Path:
        return VolumeFileManager.resolve_series_dir(
            self._settings.comics_root,
            self._settings.manga_root,
            series,
            must_exist=True,
        )

    def _rollback_renames(
        self,
        series_dir: Path,
        staged: list[tuple[SeriesRenamePreviewItem, str, str]],
        committed: list[tuple[SeriesRenamePreviewItem, str, str]],
        *,
        dir_fd: int | None = None,
    ) -> None:
        for _item, tmp_name, dst_name in reversed(committed):
            with suppress(OSError):
                if dir_fd is not None:
                    os.replace(dst_name, tmp_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                else:
                    os.replace(series_dir / dst_name, series_dir / tmp_name)
        for item, tmp_name, _dst_name in staged:
            with suppress(OSError):
                if dir_fd is not None:
                    os.replace(
                        tmp_name, item.current_filename, src_dir_fd=dir_fd, dst_dir_fd=dir_fd
                    )
                else:
                    os.replace(series_dir / tmp_name, series_dir / item.current_filename)

    def rename_series_on_disk(self, series: SeriesResponse) -> tuple[int, int, list[str]]:
        """Execute locked, two-phase safe renames on disk and update SQLite for a single series."""
        if not self._naming_cfg.enabled:
            return 0, 0, []
        with series_locks.for_series(series.id):
            volumes = self._repo.list_owned_volumes(series.id)
            if not volumes:
                return 0, 0, []

            series_dir = self._resolve_series_dir(series)
            with os.scandir(series_dir) as it:
                existing_disk_names = {entry.name for entry in it}

            plan = self.plan_series(series, volumes, existing_disk_names=existing_disk_names)
            to_rename = [item for item in plan if item.changed]
            skipped = len(plan) - len(to_rename)
            if not to_rename:
                return 0, skipped, []

            use_dir_fd = hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW")
            dir_fd: int | None = None
            try:
                if use_dir_fd:
                    dir_fd = os.open(series_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                errors: list[str] = []
                staged: list[tuple[SeriesRenamePreviewItem, str, str]] = []
                token = secrets.token_hex(6)
                for idx, item in enumerate(to_rename):
                    try:
                        VolumeFileManager.validate_filename(item.current_filename)
                        VolumeFileManager.validate_filename(item.new_filename)
                    except ValueError as exc:
                        errors.append(str(exc))
                        continue
                    try:
                        st = (
                            os.lstat(item.current_filename, dir_fd=dir_fd)
                            if dir_fd is not None
                            else os.lstat(series_dir / item.current_filename)
                        )
                    except OSError:
                        errors.append(f"Missing or inaccessible source: {item.current_filename}")
                        continue
                    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                        errors.append(
                            f"Refusing non-regular or symlinked file: {item.current_filename}"
                        )
                        continue
                    tmp_name = f".grimoirr.rename.{item.volume_id}.{idx}.{token}.tmp"
                    try:
                        if dir_fd is not None:
                            os.replace(
                                item.current_filename,
                                tmp_name,
                                src_dir_fd=dir_fd,
                                dst_dir_fd=dir_fd,
                            )
                        else:
                            os.replace(series_dir / item.current_filename, series_dir / tmp_name)
                        staged.append((item, tmp_name, item.new_filename))
                    except OSError as exc:
                        errors.append(f"{item.current_filename}: {exc}")

                # Pre-check destinations before promoting any temp file
                for item, _tmp_name, dst_name in staged:
                    dst_exists = False
                    try:
                        if dir_fd is not None:
                            os.lstat(dst_name, dir_fd=dir_fd)
                        else:
                            os.lstat(series_dir / dst_name)
                        dst_exists = True
                    except FileNotFoundError:
                        dst_exists = False
                    if dst_exists:
                        errors.append(
                            f"Target already exists on disk: {dst_name} (rolled back batch)"
                        )
                        self._rollback_renames(series_dir, staged, [], dir_fd=dir_fd)
                        return 0, skipped, errors

                committed: list[tuple[SeriesRenamePreviewItem, str, str]] = []
                db_updates: list[tuple[int, str, str]] = []
                for item, tmp_name, dst_name in staged:
                    try:
                        if dir_fd is not None:
                            os.link(
                                tmp_name, dst_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd
                            )
                            os.unlink(tmp_name, dir_fd=dir_fd)
                        else:
                            os.replace(series_dir / tmp_name, series_dir / dst_name)
                    except OSError as exc:
                        errors.append(f"{item.current_filename} -> {dst_name}: {exc}")
                        self._rollback_renames(series_dir, staged, committed, dir_fd=dir_fd)
                        return 0, skipped, errors
                    committed.append((item, tmp_name, dst_name))
                    parsed = self._parser.parse(item.current_filename, expected_title=series.title)
                    new_label = format_volume_label(parsed.volumes, dst_name)
                    db_updates.append((item.volume_id, dst_name, new_label))

                renamed_count = 0
                if db_updates:
                    try:
                        renamed_count = self._repo.rename_owned_volumes_bulk(series.id, db_updates)
                    except SQLAlchemyError as exc:
                        errors.append(f"Database update failed, rolled back disk renames: {exc}")
                        self._rollback_renames(series_dir, staged, committed, dir_fd=dir_fd)
                        return 0, skipped, errors
                    if self._on_series_renamed is not None:
                        self._on_series_renamed(series.id)
                return renamed_count, skipped, errors
            finally:
                if dir_fd is not None:
                    os.close(dir_fd)

    async def rename_series(self, series: SeriesResponse) -> SeriesRenameResponse:
        """Rename a single series' files on disk off the event loop and trigger Komga scan."""
        renamed_count, skipped, errors = await asyncio.to_thread(
            self.rename_series_on_disk, series
        )
        if renamed_count > 0:
            await self.scan_komga({series.media_type})
        return SeriesRenameResponse(
            series_id=series.id,
            renamed=renamed_count,
            skipped=skipped,
            errors=errors,
        )

    def _rename_all_sync(self) -> tuple[LibraryRenameAllResponse, set[MediaType]]:
        series_processed = 0
        total_renamed = 0
        total_skipped = 0
        errors: list[str] = []
        touched_types: set[MediaType] = set()

        for series in self._repo.list_series():
            if not self._repo.list_owned_volumes(series.id):
                continue
            series_processed += 1
            try:
                renamed, skipped, s_errors = self.rename_series_on_disk(series)
            except (ValueError, FileNotFoundError) as exc:
                errors.append(f"{series.title}: {exc}")
                continue
            total_renamed += renamed
            total_skipped += skipped
            if renamed > 0:
                touched_types.add(series.media_type)
            for err in s_errors:
                errors.append(f"{series.title}: {err}")

        return (
            LibraryRenameAllResponse(
                series_processed=series_processed,
                renamed=total_renamed,
                skipped=total_skipped,
                errors=errors,
            ),
            touched_types,
        )

    async def rename_all(self) -> LibraryRenameAllResponse:
        """Rename owned files across all tracked series and scan touched Komga libraries."""
        if not self._naming_cfg.enabled:
            return LibraryRenameAllResponse(series_processed=0, renamed=0, skipped=0, errors=[])

        response, touched_types = await asyncio.to_thread(self._rename_all_sync)
        if touched_types:
            await self.scan_komga(touched_types)
        return response

    def _matches_komga_library(self, lib_name: str, lib_root: str, media_type: MediaType) -> bool:
        root_path = (
            self._settings.comics_root
            if media_type == MediaType.COMICS
            else self._settings.manga_root
        )
        return KomgaClient.matches_library(lib_name, lib_root, media_type, root_path)

    async def scan_komga(self, touched_types: set[MediaType]) -> None:
        """Trigger a Komga library scan for each touched media type if configured."""
        if not touched_types or not self._settings.komga_url or not self._settings.komga_api_key:
            return
        try:
            async with httpx.AsyncClient(timeout=15.0) as http_client:
                komga = KomgaClient(
                    self._settings.komga_url,
                    self._settings.komga_api_key.get_secret_value(),
                    client=http_client,
                )
                for lib in await komga.list_libraries():
                    if any(
                        self._matches_komga_library(lib.name, lib.root, mt)
                        for mt in touched_types
                    ):
                        await komga.scan_library(lib.id)
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            logger.warning("Komga scan after rename failed: %s", exc)


__all__ = [
    "ColonReplacement",
    "DEFAULT_SINGLE_FORMAT",
    "DEFAULT_VOLUME_FORMAT",
    "FileRenamer",
    "FilenameSanitizer",
    "FilenameTemplate",
    "LibraryRenameAllResponse",
    "LibraryRenamer",
    "NamingConfig",
    "NamingPreviewItem",
    "NamingTokenInfo",
    "SUPPORTED_TOKENS",
    "SeriesRenamePreviewItem",
    "SeriesRenamePreviewResponse",
    "SeriesRenameResponse",
    "TemplateToken",
    "validate_template",
]
