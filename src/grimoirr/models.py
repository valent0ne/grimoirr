"""Typed domain enums and Pydantic models for Grimoirr."""

import math
import re
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_LANG_ALIASES: dict[str, str] = {
    "eng": "en",
    "english": "en",
    "ita": "it",
    "italian": "it",
    "italiano": "it",
    "fre": "fr",
    "fra": "fr",
    "french": "fr",
    "esp": "es",
    "spa": "es",
    "spanish": "es",
    "deu": "de",
    "ger": "de",
    "german": "de",
    "deutsch": "de",
    "por": "pt",
    "portuguese": "pt",
    "rus": "ru",
    "russian": "ru",
    "pol": "pl",
    "polish": "pl",
    "jpn": "ja",
    "jp": "ja",
    "japanese": "ja",
    "any": "*",
    "all": "*",
}


def parse_preferred_languages(raw: str) -> list[str]:
    """Parse an ordered comma/space-separated language priority list."""
    tokens = [t.strip().lower() for t in re.split(r"[,;\s]+", raw or "") if t.strip()]
    out: list[str] = []
    for tok in tokens:
        code = _LANG_ALIASES.get(tok, tok)
        if code not in out:
            out.append(code)
    return out or ["en"]


class SinglesPolicy(StrEnum):
    OFF = "off"
    MANUAL = "manual"
    AUTO = "auto"


class MetadataRateLimitError(RuntimeError):
    """Raised when an upstream metadata provider responds with HTTP 429."""

    def __init__(self, provider: str, retry_after: float = 60.0) -> None:
        self.provider = provider
        try:
            parsed = float(retry_after)
        except (TypeError, ValueError):
            parsed = 60.0
        if not math.isfinite(parsed):
            parsed = 60.0
        self.retry_after = max(5.0, min(90.0, parsed))
        super().__init__(f"{provider} rate limited (HTTP 429); retry after {self.retry_after:.0f}s")


def sanitize_folder_name(name: str) -> str:
    """Sanitize a series folder name to prevent path traversal."""
    cleaned = name.strip().replace("/", "_").replace("\\", "_").replace("\x00", "")
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError(f"Invalid folder name: {name!r}")
    return cleaned


def format_volume_label(volumes: list[int], filename: str) -> str:
    """Format a compact volume label from parsed volume numbers or filename stem."""
    if len(volumes) == 1:
        label = f"v{volumes[0]:02d}"
    elif len(volumes) > 1:
        label = f"v{volumes[0]:02d}-v{volumes[-1]:02d}"
    else:
        label = Path(filename).stem
    return label[:80]


class MediaType(StrEnum):
    COMICS = "comics"
    MANGA = "manga"


class EditionTier(StrEnum):
    UNKNOWN = "unknown"
    SINGLE_ISSUE = "single_issue"
    VOLUME = "volume"
    DELUXE = "deluxe"
    OMNIBUS = "omnibus"


class ArchiveFormat(StrEnum):
    UNKNOWN = "unknown"
    PDF = "pdf"
    CBR = "cbr"
    CBZ = "cbz"


ARCHIVE_SUFFIXES: frozenset[str] = frozenset({".cbz", ".cbr", ".pdf"})
FORMAT_TO_SUFFIX: dict[ArchiveFormat, str] = {
    ArchiveFormat.CBZ: ".cbz",
    ArchiveFormat.CBR: ".cbr",
    ArchiveFormat.PDF: ".pdf",
}


class ReleaseProtocol(StrEnum):
    USENET = "usenet"
    TORRENT = "torrent"
    DDL = "ddl"


class UpgradeMode(StrEnum):
    OFF = "off"
    NOTIFY = "notify"
    AUTO = "auto"


class UpgradeAction(StrEnum):
    SKIP = "skip"
    NOTIFY = "notify"
    UPGRADE = "upgrade"


class SeriesStatus(StrEnum):
    WANTED = "wanted"
    DOWNLOADING = "downloading"
    COMPLETE = "complete"
    MANUAL_REQUIRED = "manual_required"


class CustomFormatRule(BaseModel):
    """Regex-based score adjustment rule applied to candidate release titles."""

    name: str
    pattern: str
    score: int

    @field_validator("pattern")
    @classmethod
    def _validate_regex(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"Invalid regex pattern {value!r}: {exc}") from exc
        return value


_PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class QualityProfile(BaseModel):
    """Volume-first quality scoring and upgrade policy."""

    id: str
    name: str
    media_type: MediaType
    allow_singles: bool = False
    singles_policy: SinglesPolicy = SinglesPolicy.OFF
    upgrade_mode: UpgradeMode = UpgradeMode.AUTO
    preferred_language: str = "en"
    min_seeders: int = 1
    usenet_bonus: int = 200
    digital_bonus: int = 150
    min_size_bytes: int = 1_000_000
    custom_formats: list[CustomFormatRule] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _sync_singles_policy(cls, data: object) -> object:
        if isinstance(data, dict):
            data = dict(data)
            if "singles_policy" in data and data["singles_policy"] is not None:
                data["allow_singles"] = str(data["singles_policy"]) != SinglesPolicy.OFF.value
            elif data.get("allow_singles"):
                data["singles_policy"] = SinglesPolicy.MANUAL.value
        return data

    @field_validator("preferred_language")
    @classmethod
    def _normalize_preferred_language(cls, value: str) -> str:
        return ", ".join(parse_preferred_languages(value))

    @field_validator("id")
    @classmethod
    def _validate_profile_id(cls, value: str) -> str:
        if not _PROFILE_ID_RE.match(value):
            raise ValueError(
                "Profile ID must be 1-80 chars using letters, digits, hyphens, or underscores."
            )
        return value


class ParsedRelease(BaseModel):
    """Structured metadata extracted from a release title."""

    raw_title: str
    edition_tier: EditionTier = EditionTier.UNKNOWN
    archive_format: ArchiveFormat = ArchiveFormat.UNKNOWN
    volumes: list[int] = Field(default_factory=list)
    is_single_issue: bool = False
    issue_number: str | None = None
    is_digital: bool = False
    detected_language: str | None = None
    is_non_english: bool = False
    is_non_comic_media: bool = False
    year: int | None = None
    release_group: str | None = None


class ReleaseCandidate(BaseModel):
    """Candidate release returned by an indexer or DDL provider."""

    title: str
    protocol: ReleaseProtocol
    indexer_id: int | None = None
    guid: str | None = None
    size_bytes: int = 0
    seeders: int | None = None
    download_url: str | None = None


class ScoredRelease(BaseModel):
    """Candidate release paired with its parsed attributes and score verdict."""

    candidate: ReleaseCandidate
    parsed: ParsedRelease
    accepted: bool
    score: int
    rejection_reasons: list[str] = Field(default_factory=list)
    matched_formats: list[str] = Field(default_factory=list)


class MetadataMatch(BaseModel):
    """Normalized search result from AniList or ComicVine."""

    provider: str
    external_id: str
    title: str
    media_type: MediaType
    year: int | None = None
    volume_count: int | None = None
    status: str | None = None
    cover_url: str | None = None
    synopsis: str | None = None
    authors: str | None = None
    publisher: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    publication_status: str | None = None
    genres: str | None = None


class OwnedVolume(BaseModel):
    """File already present in the user's library (e.g. synced from Komga)."""

    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    series_id: int
    volume_label: str
    filename: str
    archive_format: ArchiveFormat = ArchiveFormat.UNKNOWN
    edition_tier: EditionTier = EditionTier.UNKNOWN
    score: int = 0
    size_bytes: int = 0


def ensure_utc(value: datetime) -> datetime:
    """Return value normalized to UTC timezone."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class BlocklistEntry(BaseModel):
    """Recorded bad or stalled release that should be skipped on retry."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    series_id: int | None = None
    release_title: str
    protocol: ReleaseProtocol
    reason: str
    created_at: datetime

    @field_validator("created_at", mode="after")
    @classmethod
    def _normalize_created_at(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class ImportHistoryEntry(BaseModel):
    """Recorded successful import into the media library."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    series_id: int
    series_title: str | None = None
    filename: str
    size_bytes: int
    score: int
    imported_at: datetime

    @field_validator("imported_at", mode="after")
    @classmethod
    def _normalize_imported_at(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class SeriesCreate(BaseModel):
    """Payload to register a new comic or manga series for tracking."""

    title: str = Field(min_length=1, max_length=300)
    media_type: MediaType
    profile_id: str
    external_provider: str | None = None
    external_id: str | None = None
    total_volumes: int | None = Field(default=None, ge=1)
    status: SeriesStatus = SeriesStatus.WANTED
    folder_name: str | None = None
    cover_url: str | None = None
    synopsis: str | None = None
    authors: str | None = None
    publisher: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    publication_status: str | None = None
    genres: str | None = None

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Series title must not be blank.")
        return stripped

    @field_validator("folder_name")
    @classmethod
    def _validate_folder_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return sanitize_folder_name(value)

    @model_validator(mode="after")
    def _validate_effective_folder(self) -> "SeriesCreate":
        folder = sanitize_folder_name(self.folder_name or self.title)
        if len(folder.encode("utf-8")) > 255:
            raise ValueError("Effective folder name exceeds 255 UTF-8 bytes.")
        return self


class ProfileUpdate(BaseModel):
    """Payload to update an existing quality profile's scoring and policy settings."""

    name: str = Field(min_length=1, max_length=120)
    allow_singles: bool = False
    singles_policy: SinglesPolicy | None = None
    upgrade_mode: UpgradeMode = UpgradeMode.AUTO
    preferred_language: str = "en"
    min_seeders: int = Field(default=1, ge=0)
    usenet_bonus: int = 200
    digital_bonus: int = 150
    min_size_bytes: int = Field(default=1_000_000, ge=0)
    custom_formats: list[CustomFormatRule] = Field(default_factory=list)

    @field_validator("preferred_language")
    @classmethod
    def _normalize_preferred_language(cls, value: str) -> str:
        return ", ".join(parse_preferred_languages(value))


class SeriesUpdate(BaseModel):
    """Partial update payload for an existing tracked series."""

    status: SeriesStatus | None = None
    profile_id: str | None = None
    total_volumes: int | None = Field(default=None, ge=1)
    folder_name: str | None = None
    cover_url: str | None = None
    external_provider: str | None = None
    external_id: str | None = None
    synopsis: str | None = None
    authors: str | None = None
    publisher: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    publication_status: str | None = None
    genres: str | None = None

    @field_validator("folder_name")
    @classmethod
    def _validate_folder_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = sanitize_folder_name(value)
        if len(cleaned.encode("utf-8")) > 255:
            raise ValueError("Folder name exceeds 255 UTF-8 bytes.")
        return cleaned


class SeriesResponse(BaseModel):
    """Tracked series returned by the repository and REST API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    media_type: MediaType
    profile_id: str
    external_provider: str | None = None
    external_id: str | None = None
    total_volumes: int | None = Field(default=None, ge=1)
    owned_volumes: int = 0
    status: SeriesStatus
    folder_name: str
    cover_url: str | None = None
    synopsis: str | None = None
    authors: str | None = None
    publisher: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    publication_status: str | None = None
    genres: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="after")
    @classmethod
    def _normalize_timestamps(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class VolumeDetailItem(BaseModel):
    """Per-volume status entry combining owned files and monitoring preference."""

    volume_number: int
    monitored: bool = True
    owned: bool = False
    files: list[OwnedVolume] = Field(default_factory=list)


class SingleIssueDetailItem(BaseModel):
    """Single issue/chapter entry with optional normalized issue number."""

    issue_number: str | None = None
    file: OwnedVolume

    def sort_key(self) -> tuple[int, Decimal, int, str]:
        """Return a deterministic numeric-first sort key for issues/chapters."""
        if self.issue_number is not None:
            return (
                0,
                Decimal(self.issue_number),
                1 if "." in self.issue_number else 0,
                self.file.filename.lower(),
            )
        return (1, Decimal(0), 0, self.file.filename.lower())


class SeriesDetailResponse(BaseModel):
    """Full series detail payload including volumes, single issues, and other editions."""

    series: SeriesResponse
    profile_name: str
    volumes: list[VolumeDetailItem] = Field(default_factory=list)
    singles: list[SingleIssueDetailItem] = Field(default_factory=list)
    unnumbered_files: list[OwnedVolume] = Field(default_factory=list)


class VolumeMonitorUpdate(BaseModel):
    """Payload to toggle monitoring for an individual volume number."""

    monitored: bool


class SystemStats(BaseModel):
    """Aggregate library counts for dashboard widgets."""

    series: int = 0
    wanted: int = 0
    downloading: int = 0
    complete: int = 0
    owned_volumes: int = 0
