"""REST API endpoints for profiles, series, metadata, scoring, scanning, search, and scheduler."""

import asyncio
import ipaddress
import logging
import os
import shutil
import socket
import stat
import tempfile
import time
import unicodedata
import zipfile
import zlib
from collections import deque
from contextlib import suppress
from decimal import Decimal
from pathlib import Path as StdPath
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi import Path as FastApiPath
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy.exc import IntegrityError

from grimoirr import __version__
from grimoirr.adapters.anilist import AniListClient
from grimoirr.adapters.comicvine import ComicVineClient
from grimoirr.adapters.komga import KomgaClient
from grimoirr.adapters.prowlarr import ProwlarrClient
from grimoirr.adapters.sabnzbd import SabnzbdClient
from grimoirr.adapters.transmission import TransmissionClient
from grimoirr.config import (
    EDITABLE_BOOL_FIELDS,
    EDITABLE_PATH_FIELDS,
    EDITABLE_SECRET_FIELDS,
    EDITABLE_STR_FIELDS,
    EDITABLE_URL_FIELDS,
    NON_NULLABLE_STR_FIELDS,
    SETTINGS_KEY_PREFIX,
    GrimoirrSettings,
)
from grimoirr.db import GrimoirrRepository
from grimoirr.importer.importer import _disambiguate_name
from grimoirr.importer.renamer import (
    SUPPORTED_TOKENS,
    ColonReplacement,
    FileRenamer,
    NamingConfig,
    NamingPreviewItem,
    NamingTokenInfo,
    validate_template,
)
from grimoirr.models import (
    BlocklistEntry,
    ImportHistoryEntry,
    MediaType,
    MetadataMatch,
    MetadataRateLimitError,
    OwnedVolume,
    ProfileUpdate,
    QualityProfile,
    ReleaseCandidate,
    ReleaseProtocol,
    ScoredRelease,
    SeriesCreate,
    SeriesDetailResponse,
    SeriesResponse,
    SeriesStatus,
    SeriesUpdate,
    SingleIssueDetailItem,
    SinglesPolicy,
    VolumeDetailItem,
    VolumeMonitorUpdate,
    format_volume_label,
)
from grimoirr.notifications import TelegramNotifier
from grimoirr.scheduler import (
    AutomationScheduler,
    JobStatus,
    SchedulerStatus,
    _match_series_for_download,
    _matches_komga_library,
)
from grimoirr.scoring import QualityScorer
from grimoirr.sync.anilist_sync import AniListSyncResult, AniListSyncService
from grimoirr.sync.komga_sync import KomgaSyncService

router = APIRouter(prefix="/api/v1")
logger = logging.getLogger(__name__)
_scorer = QualityScorer()
_ARCHIVE_SUFFIXES = frozenset({".cbz", ".cbr", ".pdf"})
_IMAGE_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
_MAX_COVER_BYTES = 10 * 1024 * 1024
_IGNORED_LIBRARY_DIRS = frozenset({"covers", "@eadir", "kfx"})
_PATH_STATUS_TTL_SECONDS = 600.0
_COVER_MISSING_TTL_SECONDS = 600.0
_path_status_cache: dict[tuple[str, ...], tuple[float, list["PathStatus"]]] = {}
_cover_missing_cache: dict[tuple[str, int], float] = {}


def _cover_cache_dir(cfg: GrimoirrSettings) -> StdPath:
    return cfg.db_path.parent / "covers"


def _invalidate_cover_cache(cfg: GrimoirrSettings, series_id: int) -> None:
    db_key = str(cfg.db_path)
    _cover_missing_cache.pop((db_key, series_id), None)
    cache_dir = _cover_cache_dir(cfg)
    if cache_dir.is_dir():
        for ext in _IMAGE_MEDIA_TYPES:
            p = cache_dir / f"{series_id}{ext}"
            with suppress(OSError):
                p.unlink(missing_ok=True)


def _invalidate_path_cache() -> None:
    _path_status_cache.clear()


def _get_cached_paths(cfg: GrimoirrSettings, *, refresh: bool = False) -> list["PathStatus"]:
    key = (
        str(cfg.db_path),
        str(cfg.comics_root),
        str(cfg.manga_root),
        str(cfg.sabnzbd_download_dir),
        str(cfg.transmission_download_dir),
    )
    now = time.monotonic()
    if not refresh and key in _path_status_cache:
        ts, cached = _path_status_cache[key]
        if (now - ts) < _PATH_STATUS_TTL_SECONDS:
            return cached
    paths = [
        PathStatus(name="db_path", path=str(cfg.db_path), exists=cfg.db_path.exists()),
        PathStatus(
            name="comics_root",
            path=str(cfg.comics_root),
            exists=cfg.comics_root.is_dir(),
        ),
        PathStatus(
            name="manga_root",
            path=str(cfg.manga_root),
            exists=cfg.manga_root.is_dir(),
        ),
        PathStatus(
            name="sabnzbd_download_dir",
            path=str(cfg.sabnzbd_download_dir),
            exists=cfg.sabnzbd_download_dir.is_dir(),
        ),
        PathStatus(
            name="transmission_download_dir",
            path=str(cfg.transmission_download_dir),
            exists=cfg.transmission_download_dir.is_dir(),
        ),
    ]
    _path_status_cache[key] = (now, paths)
    return paths


def _title_search_variants(title: str) -> list[str]:
    variants: list[str] = []

    def _add(val: str) -> None:
        cleaned = " ".join(val.split()).strip()
        if cleaned and cleaned not in variants and len(variants) < 4:
            variants.append(cleaned)

    _add(title)
    diacritic_stripped = "".join(
        ch for ch in unicodedata.normalize("NFKD", title) if unicodedata.category(ch) != "Mn"
    )
    _add(diacritic_stripped)
    if " - " in diacritic_stripped:
        _add(diacritic_stripped.replace(" - ", ": "))
        _add(diacritic_stripped.replace(" - ", " "))
        _add(diacritic_stripped.split(" - ", 1)[0])
    return variants


class ScoringPreviewRequest(BaseModel):
    profile_id: str
    candidates: list[ReleaseCandidate]
    expected_title: str | None = None


class SchedulerJobUpdate(BaseModel):
    enabled: bool


class SchedulerSettingsUpdate(BaseModel):
    remove_completed_torrents: bool


class PathStatus(BaseModel):
    name: str
    path: str
    exists: bool


class SystemStatusResponse(BaseModel):
    version: str
    integrations: dict[str, bool]
    paths: list[PathStatus]
    scheduler: SchedulerStatus


class SystemConfigResponse(BaseModel):
    prowlarr_url: str | None = None
    sabnzbd_url: str | None = None
    sabnzbd_verify_ssl: bool = True
    transmission_url: str | None = None
    transmission_username: str | None = None
    komga_url: str | None = None
    telegram_chat_id: str | None = None
    comics_root: str
    manga_root: str
    sabnzbd_download_dir: str
    transmission_download_dir: str
    sabnzbd_category: str | None = None
    transmission_labels: str = ""
    rename_enabled: bool = True
    rename_volume_format: str
    rename_single_format: str
    rename_colon_replacement: str
    has_prowlarr_api_key: bool = False
    has_sabnzbd_api_key: bool = False
    has_transmission_password: bool = False
    has_komga_api_key: bool = False
    has_anilist_token: bool = False
    has_comicvine_api_key: bool = False
    has_telegram_bot_token: bool = False


_BLOCKED_SYSTEM_ROOTS = frozenset({
    "/", "/etc", "/proc", "/sys", "/dev", "/usr", "/bin", "/sbin", "/boot", "/var", "/lib", "/root",
})
_URL_SECRET_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("prowlarr_url", "prowlarr_api_key", "Prowlarr"),
    ("sabnzbd_url", "sabnzbd_api_key", "SABnzbd"),
    ("transmission_url", "transmission_password", "Transmission"),
    ("komga_url", "komga_api_key", "Komga"),
)


def _url_origin(raw: str | None) -> tuple[str, str, int | None] | None:
    if not raw:
        return None
    parsed = urlparse(raw)
    if not parsed.hostname:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    default_port = 443 if parsed.scheme == "https" else 80
    return (parsed.scheme.lower(), parsed.hostname.lower(), port or default_port)


def _is_valid_cover_magic(data: bytes, ext: str) -> bool:
    if ext in {".jpg", ".jpeg"}:
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".webp":
        return len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    return False


class SystemConfigUpdate(BaseModel):
    prowlarr_url: str | None = None
    prowlarr_api_key: str | None = None
    sabnzbd_url: str | None = None
    sabnzbd_api_key: str | None = None
    sabnzbd_verify_ssl: bool | None = None
    transmission_url: str | None = None
    transmission_username: str | None = None
    transmission_password: str | None = None
    komga_url: str | None = None
    komga_api_key: str | None = None
    anilist_token: str | None = None
    comicvine_api_key: str | None = None
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    comics_root: str | None = None
    manga_root: str | None = None
    sabnzbd_download_dir: str | None = None
    transmission_download_dir: str | None = None
    sabnzbd_category: str | None = None
    transmission_labels: str | None = None
    rename_enabled: bool | None = None
    rename_volume_format: str | None = None
    rename_single_format: str | None = None
    rename_colon_replacement: ColonReplacement | None = None

    @field_validator("rename_volume_format", "rename_single_format")
    @classmethod
    def _validate_rename_format(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_template(value)

    @field_validator("prowlarr_url", "sabnzbd_url", "transmission_url", "komga_url")
    @classmethod
    def _validate_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        parsed = urlparse(cleaned)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("URL must start with http:// or https:// and include a hostname.")
        if parsed.username or parsed.password:
            raise ValueError("URL must not contain embedded username or password.")
        try:
            _ = parsed.port
        except ValueError:
            raise ValueError("Invalid URL port.") from None
        host_lower = parsed.hostname.lower()
        host_norm = host_lower.rstrip(".")
        if host_norm == "metadata.google.internal":
            raise ValueError("Metadata hostnames are not allowed.")
        ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
        try:
            ip = ipaddress.ip_address(host_norm)
        except ValueError:
            try:
                packed = socket.inet_aton(host_norm)
            except OSError:
                ip = None
            else:
                ip = ipaddress.IPv4Address(packed)
        if ip is not None:
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
            if ip.is_link_local or ip.is_unspecified:
                raise ValueError("Link-local, unspecified, and metadata IPs are not allowed.")
        return cleaned

    @field_validator(
        "comics_root",
        "manga_root",
        "sabnzbd_download_dir",
        "transmission_download_dir",
    )
    @classmethod
    def _validate_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned or "\x00" in cleaned:
            raise ValueError("Storage path must not be blank or contain null bytes.")
        p = StdPath(cleaned)
        if not p.is_absolute():
            raise ValueError("Storage path must be absolute.")
        if ".." in p.parts:
            raise ValueError("Storage path must not contain '..'.")
        norm = str(p).rstrip("/") or "/"
        if norm in {"/", "/var"} or any(
            norm == r or norm.startswith(f"{r}/")
            for r in _BLOCKED_SYSTEM_ROOTS - {"/", "/var"}
        ):
            raise ValueError("System root directories are not allowed as storage paths.")
        return norm


def _build_system_config_response(cfg: GrimoirrSettings) -> SystemConfigResponse:
    return SystemConfigResponse(
        prowlarr_url=cfg.prowlarr_url,
        sabnzbd_url=cfg.sabnzbd_url,
        sabnzbd_verify_ssl=cfg.sabnzbd_verify_ssl,
        transmission_url=cfg.transmission_url,
        transmission_username=cfg.transmission_username,
        komga_url=cfg.komga_url,
        telegram_chat_id=cfg.telegram_chat_id,
        comics_root=str(cfg.comics_root),
        manga_root=str(cfg.manga_root),
        sabnzbd_download_dir=str(cfg.sabnzbd_download_dir),
        transmission_download_dir=str(cfg.transmission_download_dir),
        sabnzbd_category=cfg.sabnzbd_category,
        transmission_labels=cfg.transmission_labels,
        rename_enabled=cfg.rename_enabled,
        rename_volume_format=cfg.rename_volume_format,
        rename_single_format=cfg.rename_single_format,
        rename_colon_replacement=cfg.rename_colon_replacement,
        has_prowlarr_api_key=bool(cfg.prowlarr_api_key),
        has_sabnzbd_api_key=bool(cfg.sabnzbd_api_key),
        has_transmission_password=bool(cfg.transmission_password),
        has_komga_api_key=bool(cfg.komga_api_key),
        has_anilist_token=bool(cfg.anilist_token),
        has_comicvine_api_key=bool(cfg.comicvine_api_key),
        has_telegram_bot_token=bool(cfg.telegram_bot_token),
    )


class DownloadQueueItem(BaseModel):
    client: str
    id: str
    name: str
    status: str
    progress_pct: float = 0.0
    size: str = ""
    rate_bps: int = 0
    peers: int | None = None
    fail_message: str | None = None
    category_or_labels: str = ""
    is_history: bool = False


class DownloadsResponse(BaseModel):
    items: list[DownloadQueueItem] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class DiscoveredFolder(BaseModel):
    folder_name: str
    media_type: MediaType
    archive_count: int


class LibraryImportItem(BaseModel):
    folder_name: str = Field(min_length=1, max_length=255)
    media_type: MediaType
    profile_id: str
    status: SeriesStatus = SeriesStatus.COMPLETE


class LibraryImportRequest(BaseModel):
    items: list[LibraryImportItem]


class LibraryImportResponse(BaseModel):
    added: list[str] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    volumes_added: int = 0


class ScanAllResponse(BaseModel):
    series_scanned: int
    files_discovered: int
    files_added: int


class GrabRequest(BaseModel):
    guid: str = Field(min_length=1)
    indexer_id: int = Field(ge=1)
    title: str = ""
    protocol: ReleaseProtocol = ReleaseProtocol.USENET

    @field_validator("guid")
    @classmethod
    def _validate_guid(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("guid must not be blank.")
        return stripped


class AniListSyncRequest(BaseModel):
    user_id: int = Field(gt=0)


class ScanResponse(BaseModel):
    series_id: int
    scanned_files: int
    added_files: int
    total_volumes_owned: int


def _repo(request: Request) -> GrimoirrRepository:
    return request.app.state.repo


def _settings(request: Request) -> GrimoirrSettings:
    return request.app.state.settings


def _scheduler(request: Request) -> AutomationScheduler:
    return request.app.state.scheduler


@router.get("/profiles", response_model=list[QualityProfile])
def list_profiles(request: Request) -> list[QualityProfile]:
    return _repo(request).list_profiles()


@router.post("/profiles", response_model=QualityProfile, status_code=status.HTTP_201_CREATED)
def create_profile(request: Request, payload: QualityProfile) -> QualityProfile:
    repo = _repo(request)
    try:
        return repo.create_profile(payload)
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Profile already exists: {payload.id}",
        ) from None


@router.put("/profiles/{profile_id}", response_model=QualityProfile)
def update_profile(request: Request, profile_id: str, payload: ProfileUpdate) -> QualityProfile:
    repo = _repo(request)
    existing = repo.get_profile(profile_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown quality profile: {profile_id}",
        )
    merged = existing.model_dump()
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("singles_policy") is None:
        updates.pop("singles_policy", None)
    if "singles_policy" in updates and "allow_singles" not in updates:
        updates["allow_singles"] = updates["singles_policy"] != SinglesPolicy.OFF
    elif "allow_singles" in updates and "singles_policy" not in updates:
        updates["singles_policy"] = (
            existing.singles_policy
            if updates["allow_singles"] and existing.singles_policy != SinglesPolicy.OFF
            else (SinglesPolicy.MANUAL if updates["allow_singles"] else SinglesPolicy.OFF)
        )
    merged.update(updates)
    updated = QualityProfile.model_validate(merged)
    return repo.upsert_profile(updated)


@router.delete("/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(request: Request, profile_id: str) -> None:
    repo = _repo(request)
    if repo.get_profile(profile_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown quality profile: {profile_id}",
        )
    deleted, reason = repo.delete_profile(profile_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=reason or "Profile cannot be deleted.",
        )


@router.get("/metadata/search", response_model=list[MetadataMatch])
async def search_metadata(
    request: Request,
    query: str = Query(min_length=1, max_length=200),
    media_type: MediaType = Query(...),
) -> list[MetadataMatch]:
    q = query.strip()
    if not q:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="query must not be blank.",
        )
    cfg = _settings(request)
    try:
        if media_type == MediaType.MANGA:
            token = cfg.anilist_token.get_secret_value() if cfg.anilist_token else None
            return await AniListClient(access_token=token).search_manga(q)
        if not cfg.comicvine_api_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="ComicVine API key is not configured.",
            )
        return await ComicVineClient(cfg.comicvine_api_key.get_secret_value()).search_volumes(q)
    except HTTPException:
        raise
    except MetadataRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(int(exc.retry_after))},
        ) from None
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Metadata provider timed out.",
        ) from None
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Metadata lookup failed: {exc}",
        ) from None


@router.get("/series", response_model=list[SeriesResponse])
def list_series(request: Request, media_type: MediaType | None = None) -> list[SeriesResponse]:
    return _repo(request).list_series(media_type=media_type)


async def _fetch_metadata_matches(
    cfg: GrimoirrSettings,
    series: SeriesResponse,
    *,
    client: httpx.AsyncClient | None = None,
) -> list[MetadataMatch]:
    if series.media_type == MediaType.MANGA:
        token = cfg.anilist_token.get_secret_value() if cfg.anilist_token else None
        al = AniListClient(access_token=token, client=client)
        if series.external_id and series.external_id.isdigit():
            direct = await al.get_manga_by_id(int(series.external_id))
            if direct is not None:
                return [direct]
        for query in _title_search_variants(series.title):
            matches = await al.search_manga(query)
            if matches:
                return matches
        return []
    if not cfg.comicvine_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ComicVine API key is not configured.",
        )
    cv = ComicVineClient(cfg.comicvine_api_key.get_secret_value(), client=client)
    if series.external_id and series.external_id.isdigit():
        direct = await cv.get_volume_by_id(series.external_id)
        if direct is not None:
            return [direct]
    for query in _title_search_variants(series.title):
        matches = await cv.search_volumes(query)
        if matches:
            return matches
    return []


def _apply_metadata_match(
    repo: GrimoirrRepository, series_id: int, matches: list[MetadataMatch]
) -> SeriesResponse:
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    if not matches:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No metadata match found for '{series.title}'.",
        )
    if series.external_id:
        chosen = next((m for m in matches if m.external_id == series.external_id), None)
        if chosen is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Linked metadata ID '{series.external_id}' not found in search results.",
            )
    else:
        chosen = matches[0]
    patch_data: dict[str, object] = {}
    for key, val in (
        ("synopsis", chosen.synopsis),
        ("authors", chosen.authors),
        ("publisher", chosen.publisher),
        ("start_year", chosen.start_year or chosen.year),
        ("end_year", chosen.end_year),
        ("publication_status", chosen.publication_status or chosen.status),
        ("genres", chosen.genres),
    ):
        if val is not None:
            patch_data[key] = val
    if not series.external_provider:
        patch_data["external_provider"] = chosen.provider
    if not series.external_id:
        patch_data["external_id"] = chosen.external_id
    if not series.cover_url and chosen.cover_url:
        patch_data["cover_url"] = chosen.cover_url
    if series.total_volumes is None and chosen.volume_count:
        patch_data["total_volumes"] = chosen.volume_count
    updated = repo.update_series(series.id, SeriesUpdate.model_validate(patch_data))
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series.id}",
        )
    return updated


async def _refresh_series_metadata_once(
    repo: GrimoirrRepository,
    cfg: GrimoirrSettings,
    series: SeriesResponse,
    *,
    client: httpx.AsyncClient | None = None,
    retry_on_rate_limit: bool = True,
) -> tuple[SeriesResponse | None, bool]:
    """Return (updated_series, was_rate_limited)."""
    if series.media_type == MediaType.COMICS and not cfg.comicvine_api_key:
        return None, False
    attempts = 2 if retry_on_rate_limit else 1
    for attempt in range(attempts):
        try:
            matches = await _fetch_metadata_matches(cfg, series, client=client)
            return _apply_metadata_match(repo, series.id, matches), False
        except MetadataRateLimitError as exc:
            if retry_on_rate_limit and attempt == 0:
                logger.warning(
                    "Metadata rate limit for '%s' (id=%d); sleeping %.1fs before retry",
                    series.title,
                    series.id,
                    exc.retry_after,
                )
                await asyncio.sleep(exc.retry_after)
                continue
            logger.warning(
                "Metadata refresh rate-limited for '%s' (id=%d): %s",
                series.title,
                series.id,
                exc,
            )
            return None, True
        except HTTPException as exc:
            logger.warning(
                "Metadata refresh skipped for '%s' (id=%d): %s",
                series.title,
                series.id,
                exc.detail,
            )
            return None, False
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            logger.warning(
                "Metadata refresh failed for '%s' (id=%d): %s",
                series.title,
                series.id,
                exc,
            )
            return None, False
    return None, False


def _enqueue_metadata_refresh(
    app_state, repo: GrimoirrRepository, cfg: GrimoirrSettings, ids: list[int]
) -> int:
    queue: deque[int] | None = getattr(app_state, "metadata_refresh_queue", None)
    queued_set: set[int] | None = getattr(app_state, "metadata_refresh_queued", None)
    if queue is None or queued_set is None:
        queue = deque()
        queued_set = set()
        app_state.metadata_refresh_queue = queue
        app_state.metadata_refresh_queued = queued_set
    added = 0
    for sid in ids:
        if sid not in queued_set:
            queue.append(sid)
            queued_set.add(sid)
            added += 1
    existing_task = getattr(app_state, "metadata_refresh_task", None)
    if (added > 0 or queue) and (existing_task is None or existing_task.done()):
        app_state.metadata_refresh_task = asyncio.create_task(
            _drain_metadata_refresh_queue(app_state, repo, cfg)
        )
    return added


async def _drain_metadata_refresh_queue(
    app_state, repo: GrimoirrRepository, cfg: GrimoirrSettings
) -> None:
    queue: deque[int] = app_state.metadata_refresh_queue
    queued_set: set[int] = app_state.metadata_refresh_queued
    refreshed = 0
    failed = 0
    skipped = 0
    delay = max(0.0, float(cfg.metadata_refresh_delay_seconds))
    async with httpx.AsyncClient(timeout=20.0) as shared_http:
        while queue:
            sid = queue.popleft()
            queued_set.discard(sid)
            try:
                series = repo.get_series(sid)
                if series is None:
                    skipped += 1
                    continue
                if series.media_type == MediaType.COMICS and not cfg.comicvine_api_key:
                    skipped += 1
                    continue
                updated, was_rate_limited = await _refresh_series_metadata_once(
                    repo, cfg, series, client=shared_http
                )
                if updated is not None:
                    refreshed += 1
                else:
                    failed += 1
                if was_rate_limited and queue:
                    logger.warning("Metadata refresh queue backing off 60s after rate limit")
                    await asyncio.sleep(60.0)
                    continue
            except Exception:
                failed += 1
                logger.exception("Unexpected error refreshing metadata for series id=%d", sid)
            if queue and delay > 0:
                await asyncio.sleep(delay)
    logger.info(
        "Metadata refresh queue finished: refreshed=%d failed=%d skipped=%d",
        refreshed,
        failed,
        skipped,
    )


@router.post("/metadata/refresh-all")
async def refresh_all_metadata(
    request: Request,
    only_missing: bool = Query(default=False),
) -> dict[str, int | bool]:
    repo = _repo(request)
    cfg = _settings(request)
    target_ids = [
        s.id
        for s in repo.list_series()
        if (s.media_type != MediaType.COMICS or bool(cfg.comicvine_api_key))
        and (not only_missing or not s.synopsis or not s.external_id)
    ]
    existing_task = getattr(request.app.state, "metadata_refresh_task", None)
    was_running = existing_task is not None and not existing_task.done()
    queued = _enqueue_metadata_refresh(request.app.state, repo, cfg, target_ids)
    return {"queued": queued, "already_running": was_running}


@router.post("/series", response_model=SeriesResponse, status_code=status.HTTP_201_CREATED)
async def create_series(request: Request, payload: SeriesCreate) -> SeriesResponse:
    repo = _repo(request)
    profile = repo.get_profile(payload.profile_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown quality profile: {payload.profile_id}",
        )
    if profile.media_type != payload.media_type:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Profile '{profile.id}' is for {profile.media_type.value}, "
                f"not {payload.media_type.value}"
            ),
        )
    try:
        created = repo.create_series(payload)
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A series with that folder already exists for this media type.",
        ) from None
    cfg = _settings(request)
    if (
        cfg.auto_refresh_metadata
        and not created.external_id
        and not created.synopsis
        and not created.authors
        and not created.publisher
    ):
        updated, rate_limited = await _refresh_series_metadata_once(
            repo, cfg, created, retry_on_rate_limit=False
        )
        if updated is not None:
            return updated
        if rate_limited:
            _enqueue_metadata_refresh(request.app.state, repo, cfg, [created.id])
    return created


@router.patch("/series/{series_id}", response_model=SeriesResponse)
def update_series(request: Request, series_id: int, payload: SeriesUpdate) -> SeriesResponse:
    repo = _repo(request)
    existing = repo.get_series(series_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    if payload.profile_id is not None:
        profile = repo.get_profile(payload.profile_id)
        if profile is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Unknown quality profile: {payload.profile_id}",
            )
        if profile.media_type != existing.media_type:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Profile '{profile.id}' is for {profile.media_type.value}, "
                    f"not {existing.media_type.value}"
                ),
            )
    try:
        updated = repo.update_series(series_id, payload)
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A series with that folder already exists for this media type.",
        ) from None
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    if payload.folder_name is not None and updated.folder_name != existing.folder_name:
        _invalidate_cover_cache(_settings(request), series_id)
    return updated


@router.delete("/series/{series_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_series(
    request: Request,
    series_id: int,
    delete_files: bool = Query(default=False),
) -> None:
    repo = _repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = _settings(request)
    if delete_files:
        media_root = (
            cfg.comics_root if series.media_type == MediaType.COMICS else cfg.manga_root
        ).resolve()
        raw_dir = media_root / series.folder_name
        if raw_dir.is_symlink():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Refusing to delete symlinked series directory.",
            )
        series_dir = raw_dir.resolve()
        if not series_dir.is_relative_to(media_root) or series_dir == media_root:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Series directory escapes media root.",
            )
        if series_dir.exists():
            if not series_dir.is_dir():
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Series target is not a directory.",
                )
            try:
                shutil.rmtree(series_dir)
            except OSError as exc:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to delete series folder: {exc}",
                ) from None
    repo.delete_series(series_id)
    _invalidate_cover_cache(cfg, series_id)


@router.post("/series/{series_id}/scan", response_model=ScanResponse)
def scan_series(request: Request, series_id: int) -> ScanResponse:
    repo = _repo(request)
    if repo.get_series(series_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = _settings(request)
    scanner = KomgaSyncService(repo, cfg.comics_root, cfg.manga_root)
    try:
        result = scanner.scan_series(series_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from None
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Media folder inaccessible: {exc}",
        ) from None
    _invalidate_cover_cache(cfg, series_id)
    owned = repo.list_owned_volumes(series_id)
    return ScanResponse(
        series_id=series_id,
        scanned_files=result.discovered,
        added_files=result.added,
        total_volumes_owned=len(owned),
    )


@router.post("/series/{series_id}/search", response_model=list[ScoredRelease])
async def search_series(
    request: Request,
    series_id: int,
    volume: int | None = Query(default=None, ge=1, le=2000),
) -> list[ScoredRelease]:
    repo = _repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    profile = repo.get_profile(series.profile_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown quality profile: {series.profile_id}",
        )
    cfg = _settings(request)
    if not cfg.prowlarr_url or not cfg.prowlarr_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Prowlarr is not configured.",
        )
    client = ProwlarrClient(cfg.prowlarr_url, cfg.prowlarr_api_key.get_secret_value())
    try:
        if volume is not None:
            candidates = await client.search(f"{series.title} v{volume:02d}")
            ranked = _scorer.rank(candidates, profile, expected_title=series.title)
            matched = [r for r in ranked if r.accepted and volume in r.parsed.volumes]
            if matched:
                return matched
            broad_candidates = await client.search(series.title)
            if broad_candidates:
                seen_keys = {
                    (c.guid, c.indexer_id, c.title) for c in candidates
                }
                for bc in broad_candidates:
                    key = (bc.guid, bc.indexer_id, bc.title)
                    if key not in seen_keys:
                        candidates.append(bc)
                        seen_keys.add(key)
        else:
            candidates = await client.search(series.title)
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Prowlarr search timed out.",
        ) from None
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Prowlarr search failed: {exc}",
        ) from None
    ranked = _scorer.rank(candidates, profile, expected_title=series.title)
    if volume is not None:
        filtered = [r for r in ranked if volume in r.parsed.volumes]
        if filtered:
            return filtered
    return ranked


@router.post("/series/{series_id}/grab")
async def grab_release(request: Request, series_id: int, payload: GrabRequest) -> dict[str, str]:
    repo = _repo(request)
    if repo.get_series(series_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = _settings(request)
    if not cfg.prowlarr_url or not cfg.prowlarr_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Prowlarr is not configured.",
        )
    client = ProwlarrClient(cfg.prowlarr_url, cfg.prowlarr_api_key.get_secret_value())
    try:
        await client.grab(
            ReleaseCandidate(
                title=payload.title or payload.guid,
                protocol=payload.protocol,
                guid=payload.guid,
                indexer_id=payload.indexer_id,
            )
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Prowlarr grab timed out.",
        ) from None
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Prowlarr grab failed: {exc}",
        ) from None
    repo.update_series_status(series_id, SeriesStatus.DOWNLOADING)
    _scheduler(request).notify_download_started()
    return {"status": "grabbed"}


@router.post("/sync/anilist", response_model=AniListSyncResult)
async def sync_anilist(request: Request, payload: AniListSyncRequest) -> AniListSyncResult:
    cfg = _settings(request)
    if not cfg.anilist_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AniList token is not configured.",
        )
    client = AniListClient(access_token=cfg.anilist_token.get_secret_value())
    service = AniListSyncService(_repo(request), client)
    try:
        return await service.sync_user(user_id=payload.user_id)
    except MetadataRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(int(exc.retry_after))},
        ) from None
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="AniList sync timed out.",
        ) from None
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"AniList sync failed: {exc}",
        ) from None


@router.get("/scheduler/status", response_model=SchedulerStatus)
def scheduler_status(request: Request) -> SchedulerStatus:
    return _scheduler(request).status()


@router.patch("/scheduler/jobs/{job}", response_model=JobStatus)
def update_scheduler_job(
    request: Request, job: str, payload: SchedulerJobUpdate
) -> JobStatus:
    if job not in {"import", "watchdog", "search"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown scheduler job: {job}",
        )
    return _scheduler(request).set_job_enabled(job, payload.enabled)


@router.patch("/scheduler/settings", response_model=SchedulerStatus)
def update_scheduler_settings(
    request: Request, payload: SchedulerSettingsUpdate
) -> SchedulerStatus:
    sched = _scheduler(request)
    sched.set_remove_completed_torrents(payload.remove_completed_torrents)
    return sched.status()


@router.post("/scheduler/run/{job}")
async def run_scheduler_job(request: Request, job: str) -> dict[str, object]:
    if job not in {"import", "watchdog", "search"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown scheduler job: {job}",
        )
    try:
        return await _scheduler(request).run_job(job)
    except (httpx.HTTPError, RuntimeError, ValueError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Scheduler job '{job}' failed: {exc}",
        ) from None


@router.get("/system/status", response_model=SystemStatusResponse)
def system_status(
    request: Request,
    refresh_paths: bool = Query(default=False),
) -> SystemStatusResponse:
    cfg = _settings(request)
    return SystemStatusResponse(
        version=__version__,
        integrations={
            "prowlarr": bool(cfg.prowlarr_url and cfg.prowlarr_api_key),
            "sabnzbd": bool(cfg.sabnzbd_url and cfg.sabnzbd_api_key),
            "transmission": bool(cfg.transmission_url),
            "komga": bool(cfg.komga_url and cfg.komga_api_key),
            "anilist": bool(cfg.anilist_token),
            "comicvine": bool(cfg.comicvine_api_key),
            "telegram": bool(cfg.telegram_bot_token and cfg.telegram_chat_id),
        },
        paths=_get_cached_paths(cfg, refresh=refresh_paths),
        scheduler=_scheduler(request).status(),
    )


@router.get("/system/config", response_model=SystemConfigResponse)
def get_system_config(request: Request) -> SystemConfigResponse:
    return _build_system_config_response(_settings(request))


@router.patch("/system/config", response_model=SystemConfigResponse)
def update_system_config(
    request: Request, payload: SystemConfigUpdate
) -> SystemConfigResponse:
    cfg = _settings(request)
    repo = _repo(request)
    sent = payload.model_fields_set

    # Prevent silent secret exfiltration if an integration URL origin changes without new secret
    for url_field, secret_field, label in _URL_SECRET_PAIRS:
        if url_field not in sent:
            continue
        new_url = getattr(payload, url_field)
        new_origin = _url_origin(new_url)
        old_origin = _url_origin(getattr(cfg, url_field))
        has_existing_secret = bool(getattr(cfg, secret_field))
        new_secret = getattr(payload, secret_field) if secret_field in sent else None
        has_new_secret = isinstance(new_secret, str) and bool(new_secret.strip())
        if (
            new_origin is not None
            and new_origin != old_origin
            and has_existing_secret
            and not has_new_secret
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Changing {label} URL requires re-entering its secret.",
            )

    to_persist: dict[str, str] = {}
    updates: list[tuple[str, object]] = []

    for field in EDITABLE_URL_FIELDS + EDITABLE_STR_FIELDS:
        if field not in sent:
            continue
        raw = getattr(payload, field)
        if field in NON_NULLABLE_STR_FIELDS:
            if raw is None:
                continue
            val_str = raw.value if isinstance(raw, ColonReplacement) else str(raw).strip()
            if not val_str:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"{field} must not be blank.",
                )
            updates.append((field, val_str))
            to_persist[f"{SETTINGS_KEY_PREFIX}{field}"] = val_str
            continue
        cleaned = raw.strip() if isinstance(raw, str) else ""
        if field == "transmission_labels":
            updates.append((field, cleaned))
            to_persist[f"{SETTINGS_KEY_PREFIX}{field}"] = cleaned
        else:
            updates.append((field, cleaned or None))
            to_persist[f"{SETTINGS_KEY_PREFIX}{field}"] = cleaned

    for field in EDITABLE_BOOL_FIELDS:
        if field not in sent:
            continue
        val = getattr(payload, field)
        if val is None:
            continue
        updates.append((field, bool(val)))
        to_persist[f"{SETTINGS_KEY_PREFIX}{field}"] = "true" if val else "false"

    for field in EDITABLE_PATH_FIELDS:
        if field not in sent:
            continue
        raw = getattr(payload, field)
        if raw is None:
            continue
        updates.append((field, StdPath(raw)))
        to_persist[f"{SETTINGS_KEY_PREFIX}{field}"] = raw

    for field in EDITABLE_SECRET_FIELDS:
        if field not in sent:
            continue
        raw = getattr(payload, field)
        if isinstance(raw, str) and raw.strip():
            secret = raw.strip()
            updates.append((field, SecretStr(secret)))
            to_persist[f"{SETTINGS_KEY_PREFIX}{field}"] = secret

    repo.set_settings_bulk(to_persist)
    for field, value in updates:
        setattr(cfg, field, value)
    _invalidate_path_cache()

    return _build_system_config_response(cfg)


class NamingPreviewResponse(BaseModel):
    valid: bool = True
    previews: list[NamingPreviewItem] = Field(default_factory=list)
    tokens: list[NamingTokenInfo] = Field(default_factory=list)


class SeriesRenamePreviewItem(BaseModel):
    volume_id: int
    current_filename: str
    new_filename: str
    changed: bool


class SeriesRenamePreviewResponse(BaseModel):
    series_id: int
    rename_enabled: bool
    items: list[SeriesRenamePreviewItem] = Field(default_factory=list)


class SeriesRenameResponse(BaseModel):
    series_id: int
    renamed: int
    skipped: int
    errors: list[str] = Field(default_factory=list)


class LibraryRenameAllResponse(BaseModel):
    series_processed: int
    renamed: int
    skipped: int
    errors: list[str] = Field(default_factory=list)


def _plan_series_renames(
    series: SeriesResponse,
    volumes: list[OwnedVolume],
    naming_cfg: NamingConfig,
    *,
    existing_disk_names: set[str] | None = None,
) -> list[SeriesRenamePreviewItem]:
    renamer = FileRenamer(naming_cfg, parser=_scorer._parser)
    tracked_casefold = {v.filename.casefold() for v in volumes}
    seen: set[str] = set()
    if existing_disk_names:
        for name in existing_disk_names:
            cf = name.casefold()
            if cf not in tracked_casefold:
                seen.add(cf)
    planned_raw: list[tuple[OwnedVolume, str]] = []
    for vol in sorted(volumes, key=lambda v: v.filename.casefold()):
        target = renamer.build_filename(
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
            final_name = _disambiguate_name(target, "", seen)
        items.append(
            SeriesRenamePreviewItem(
                volume_id=vol.id,
                current_filename=vol.filename,
                new_filename=final_name,
                changed=final_name != vol.filename,
            )
        )
    return items


def _rename_series_on_disk(
    repo: GrimoirrRepository,
    cfg: GrimoirrSettings,
    series: SeriesResponse,
    naming_cfg: NamingConfig,
) -> tuple[int, int, list[str]]:
    if not naming_cfg.enabled:
        return 0, 0, []
    volumes = repo.list_owned_volumes(series.id)
    if not volumes:
        return 0, 0, []

    media_root = (
        cfg.comics_root if series.media_type == MediaType.COMICS else cfg.manga_root
    ).resolve()
    series_path = media_root / series.folder_name
    if series_path.is_symlink():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Refusing to rename inside symlinked series directory.",
        )
    series_dir = series_path.resolve()
    if not series_dir.is_relative_to(media_root) or series_dir == media_root:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid series directory path.",
        )
    if not series_dir.is_dir():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Series directory not found on disk.",
        )

    existing_disk_names: set[str] = set()
    with os.scandir(series_dir) as it:
        for entry in it:
            existing_disk_names.add(entry.name)

    plan = _plan_series_renames(
        series, volumes, naming_cfg, existing_disk_names=existing_disk_names
    )
    to_rename = [item for item in plan if item.changed]
    skipped = len(plan) - len(to_rename)
    if not to_rename:
        return 0, skipped, []

    errors: list[str] = []
    staged: list[tuple[SeriesRenamePreviewItem, StdPath, StdPath]] = []
    for idx, item in enumerate(to_rename):
        for bad in (item.current_filename, item.new_filename):
            if "/" in bad or "\\" in bad or "\x00" in bad or bad in {"", ".", ".."}:
                errors.append(f"Invalid filename: {bad}")
                break
        else:
            src = series_dir / item.current_filename
            dst = series_dir / item.new_filename
            if src.is_symlink() or not src.is_file():
                errors.append(f"Missing or symlinked source file: {item.current_filename}")
                continue
            tmp = series_dir / f".grimoirr.rename.{item.volume_id}.{idx}.tmp"
            try:
                os.replace(src, tmp)
                staged.append((item, tmp, dst))
            except OSError as exc:
                errors.append(f"{item.current_filename}: {exc}")

    db_updates: list[tuple[int, str, str]] = []
    for item, tmp, dst in staged:
        if dst.exists() or dst.is_symlink():
            errors.append(
                f"Target already exists on disk: {item.new_filename} "
                f"(kept {item.current_filename})"
            )
            with suppress(OSError):
                os.replace(tmp, series_dir / item.current_filename)
            continue
        try:
            os.replace(tmp, dst)
        except OSError as exc:
            errors.append(f"{item.current_filename} -> {item.new_filename}: {exc}")
            with suppress(OSError):
                os.replace(tmp, series_dir / item.current_filename)
            continue
        parsed = _scorer._parser.parse(item.current_filename, expected_title=series.title)
        new_label = format_volume_label(parsed.volumes, item.new_filename)
        db_updates.append((item.volume_id, item.new_filename, new_label))

    renamed_count = 0
    if db_updates:
        renamed_count = repo.rename_owned_volumes_bulk(series.id, db_updates)
        _invalidate_cover_cache(cfg, series.id)
    return renamed_count, skipped, errors


async def _scan_komga_libraries_for_types(
    cfg: GrimoirrSettings, touched_types: set[MediaType]
) -> None:
    if not touched_types or not cfg.komga_url or not cfg.komga_api_key:
        return
    try:
        async with httpx.AsyncClient(timeout=15.0) as http_client:
            komga = KomgaClient(
                cfg.komga_url,
                cfg.komga_api_key.get_secret_value(),
                client=http_client,
            )
            for lib in await komga.list_libraries():
                if any(
                    _matches_komga_library(lib.name, lib.root, mt, cfg)
                    for mt in touched_types
                ):
                    await komga.scan_library(lib.id)
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        logger.warning("Komga scan after rename failed: %s", exc)


@router.post("/system/naming/preview", response_model=NamingPreviewResponse)
def preview_naming(payload: NamingConfig) -> NamingPreviewResponse:
    renamer = FileRenamer(payload, parser=_scorer._parser)
    return NamingPreviewResponse(
        valid=True,
        previews=renamer.preview_samples(),
        tokens=list(SUPPORTED_TOKENS),
    )


@router.get("/series/{series_id}/rename/preview", response_model=SeriesRenamePreviewResponse)
def preview_series_rename(request: Request, series_id: int) -> SeriesRenamePreviewResponse:
    repo = _repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    naming_cfg = NamingConfig.from_settings(_settings(request))
    volumes = repo.list_owned_volumes(series_id)
    items = _plan_series_renames(series, volumes, naming_cfg)
    return SeriesRenamePreviewResponse(
        series_id=series_id,
        rename_enabled=naming_cfg.enabled,
        items=items,
    )


@router.post("/series/{series_id}/rename", response_model=SeriesRenameResponse)
async def execute_series_rename(request: Request, series_id: int) -> SeriesRenameResponse:
    repo = _repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = _settings(request)
    naming_cfg = NamingConfig.from_settings(cfg)
    renamed_count, skipped, errors = _rename_series_on_disk(repo, cfg, series, naming_cfg)
    if renamed_count > 0:
        await _scan_komga_libraries_for_types(cfg, {series.media_type})
    return SeriesRenameResponse(
        series_id=series_id,
        renamed=renamed_count,
        skipped=skipped,
        errors=errors,
    )


@router.post("/library/rename-all", response_model=LibraryRenameAllResponse)
async def execute_library_rename_all(request: Request) -> LibraryRenameAllResponse:
    repo = _repo(request)
    cfg = _settings(request)
    naming_cfg = NamingConfig.from_settings(cfg)
    if not naming_cfg.enabled:
        return LibraryRenameAllResponse(series_processed=0, renamed=0, skipped=0, errors=[])

    series_processed = 0
    total_renamed = 0
    total_skipped = 0
    errors: list[str] = []
    touched_types: set[MediaType] = set()

    for series in repo.list_series():
        if not repo.list_owned_volumes(series.id):
            continue
        series_processed += 1
        try:
            renamed, skipped, s_errors = _rename_series_on_disk(repo, cfg, series, naming_cfg)
        except HTTPException as exc:
            errors.append(f"{series.title}: {exc.detail}")
            continue
        total_renamed += renamed
        total_skipped += skipped
        if renamed > 0:
            touched_types.add(series.media_type)
        for err in s_errors:
            errors.append(f"{series.title}: {err}")

    if touched_types:
        await _scan_komga_libraries_for_types(cfg, touched_types)

    return LibraryRenameAllResponse(
        series_processed=series_processed,
        renamed=total_renamed,
        skipped=total_skipped,
        errors=errors,
    )


@router.get("/downloads", response_model=DownloadsResponse)
async def list_downloads(
    request: Request,
    show_all: bool = Query(default=False),
) -> DownloadsResponse:
    cfg = _settings(request)
    series_list = [] if show_all else _repo(request).list_series()
    sab_cat = (cfg.sabnzbd_category or "").strip().casefold()
    allowed_labels = {
        lbl.strip().casefold() for lbl in cfg.transmission_labels.split(",") if lbl.strip()
    }
    items: list[DownloadQueueItem] = []
    errors: list[str] = []

    if cfg.sabnzbd_url and cfg.sabnzbd_api_key:
        try:
            async with httpx.AsyncClient(timeout=8.0, verify=cfg.sabnzbd_verify_ssl) as sab_http:
                sab = SabnzbdClient(
                    cfg.sabnzbd_url,
                    cfg.sabnzbd_api_key.get_secret_value(),
                    verify_ssl=cfg.sabnzbd_verify_ssl,
                    client=sab_http,
                )
                for q in await sab.get_queue():
                    if not show_all:
                        if sab_cat:
                            if (q.category or "").strip().casefold() != sab_cat:
                                continue
                        elif _match_series_for_download(q.name, series_list) is None:
                            continue
                    items.append(
                        DownloadQueueItem(
                            client="sabnzbd",
                            id=q.nzo_id,
                            name=q.name,
                            status=q.status,
                            progress_pct=float(q.percentage),
                            size=q.size,
                            category_or_labels=q.category or "",
                        )
                    )
                for h in await sab.get_history(limit=15):
                    if h.status.lower() in {"failed", "aborted"}:
                        if not show_all:
                            if sab_cat:
                                if (h.category or "").strip().casefold() != sab_cat:
                                    continue
                            elif _match_series_for_download(h.name, series_list) is None:
                                continue
                        items.append(
                            DownloadQueueItem(
                                client="sabnzbd",
                                id=h.nzo_id,
                                name=h.name,
                                status=h.status,
                                progress_pct=0.0,
                                size=h.size,
                                fail_message=h.fail_message,
                                category_or_labels=h.category or "",
                                is_history=True,
                            )
                        )
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            errors.append(f"sabnzbd: {exc}")

    if cfg.transmission_url:
        tx_status_map = {
            0: "Paused",
            1: "Check Wait",
            2: "Checking",
            3: "Queued",
            4: "Downloading",
            5: "Seed Wait",
            6: "Seeding",
        }
        try:
            async with httpx.AsyncClient(timeout=8.0) as tx_http:
                tx = TransmissionClient(
                    cfg.transmission_url,
                    username=cfg.transmission_username,
                    password=(
                        cfg.transmission_password.get_secret_value()
                        if cfg.transmission_password
                        else None
                    ),
                    client=tx_http,
                )
                for t in await tx.list_torrents():
                    if not show_all:
                        if allowed_labels:
                            if not allowed_labels.intersection(
                                lbl.strip().casefold() for lbl in t.labels
                            ):
                                continue
                        elif _match_series_for_download(t.name, series_list) is None:
                            continue
                    label = (
                        tx_status_map.get(t.status, "Unknown")
                        if t.status is not None
                        else "Active"
                    )
                    size_str = (
                        f"{t.total_size / 1e9:.2f} GB"
                        if t.total_size >= 1e9
                        else f"{t.total_size / 1e6:.1f} MB"
                    )
                    items.append(
                        DownloadQueueItem(
                            client="transmission",
                            id=str(t.id),
                            name=t.name,
                            status=label,
                            progress_pct=round(t.percent_done * 100.0, 1),
                            size=size_str,
                            rate_bps=t.rate_download,
                            peers=t.peers_sending,
                            category_or_labels=",".join(t.labels),
                        )
                    )
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            errors.append(f"transmission: {exc}")

    return DownloadsResponse(items=items, errors=errors)


@router.delete("/downloads/{client}/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_download(
    request: Request,
    client: str,
    item_id: str,
    history: bool = False,
    delete_data: bool = True,
) -> None:
    cfg = _settings(request)
    try:
        if client == "sabnzbd":
            if not cfg.sabnzbd_url or not cfg.sabnzbd_api_key:
                raise HTTPException(status_code=503, detail="SABnzbd is not configured.")
            sab = SabnzbdClient(
                cfg.sabnzbd_url,
                cfg.sabnzbd_api_key.get_secret_value(),
                verify_ssl=cfg.sabnzbd_verify_ssl,
            )
            deleted = await sab.delete_item(item_id, history=history, delete_files=delete_data)
            if not deleted:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"SABnzbd item not found or could not be deleted: {item_id}",
                )
            return
        if client == "transmission":
            if not cfg.transmission_url:
                raise HTTPException(status_code=503, detail="Transmission is not configured.")
            try:
                tid = int(item_id)
            except ValueError:
                raise HTTPException(status_code=422, detail="Invalid torrent ID.") from None
            tx = TransmissionClient(
                cfg.transmission_url,
                username=cfg.transmission_username,
                password=(
                    cfg.transmission_password.get_secret_value()
                    if cfg.transmission_password
                    else None
                ),
            )
            await tx.remove_torrents([tid], delete_local_data=delete_data)
            return
    except HTTPException:
        raise
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Delete failed: {exc}") from None
    raise HTTPException(status_code=400, detail=f"Unknown download client: {client}")


@router.get("/library/discover", response_model=list[DiscoveredFolder])
def discover_library(request: Request) -> list[DiscoveredFolder]:
    cfg = _settings(request)
    repo = _repo(request)
    existing = {(s.media_type, s.folder_name) for s in repo.list_series()}
    ignored = _IGNORED_LIBRARY_DIRS | {"#recycle", "lost+found"}
    discovered: list[DiscoveredFolder] = []
    for media_type, root in (
        (MediaType.COMICS, cfg.comics_root),
        (MediaType.MANGA, cfg.manga_root),
    ):
        try:
            with os.scandir(root) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith(".") or entry.name.lower() in ignored:
                continue
            try:
                if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            if (media_type, entry.name) in existing:
                continue
            count = 0
            try:
                with os.scandir(entry.path) as sub_it:
                    for child in sub_it:
                        try:
                            if (
                                not child.is_symlink()
                                and child.is_file(follow_symlinks=False)
                                and os.path.splitext(child.name)[1].lower() in _ARCHIVE_SUFFIXES
                            ):
                                count += 1
                        except OSError:
                            continue
            except OSError:
                continue
            discovered.append(
                DiscoveredFolder(
                    folder_name=entry.name,
                    media_type=media_type,
                    archive_count=count,
                )
            )
    return discovered


@router.post("/library/import", response_model=LibraryImportResponse)
async def import_library_folders(
    request: Request, payload: LibraryImportRequest
) -> LibraryImportResponse:
    repo = _repo(request)
    cfg = _settings(request)
    scanner = KomgaSyncService(repo, cfg.comics_root, cfg.manga_root)
    added: list[str] = []
    added_ids: list[int] = []
    skipped: list[str] = []
    volumes_added = 0
    for item in payload.items:
        profile = repo.get_profile(item.profile_id)
        if profile is None or profile.media_type != item.media_type:
            skipped.append(item.folder_name)
            continue
        try:
            series = repo.create_series(
                SeriesCreate(
                    title=item.folder_name,
                    folder_name=item.folder_name,
                    media_type=item.media_type,
                    profile_id=item.profile_id,
                    status=item.status,
                )
            )
        except (IntegrityError, ValueError):
            skipped.append(item.folder_name)
            continue
        added.append(series.title)
        added_ids.append(series.id)
        try:
            scan_res = await asyncio.to_thread(scanner.scan_series, series.id)
            volumes_added += scan_res.added
            _invalidate_cover_cache(cfg, series.id)
        except (ValueError, OSError):
            pass
    if cfg.auto_refresh_metadata and added_ids:
        _enqueue_metadata_refresh(request.app.state, repo, cfg, added_ids)
    return LibraryImportResponse(added=added, skipped=skipped, volumes_added=volumes_added)


@router.post("/library/scan-all", response_model=ScanAllResponse)
def scan_all_series(request: Request) -> ScanAllResponse:
    repo = _repo(request)
    cfg = _settings(request)
    scanner = KomgaSyncService(repo, cfg.comics_root, cfg.manga_root)
    discovered = 0
    added = 0
    series_list = repo.list_series()
    for series in series_list:
        try:
            res = scanner.scan_series(series.id)
            discovered += res.discovered
            added += res.added
            _invalidate_cover_cache(cfg, series.id)
        except (ValueError, OSError):
            continue
    return ScanAllResponse(
        series_scanned=len(series_list),
        files_discovered=discovered,
        files_added=added,
    )


@router.post("/komga/scan")
async def trigger_komga_scan(
    request: Request,
    media_type: MediaType | None = None,
) -> dict[str, object]:
    cfg = _settings(request)
    if not cfg.komga_url or not cfg.komga_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Komga is not configured.",
        )
    client = KomgaClient(cfg.komga_url, cfg.komga_api_key.get_secret_value())
    try:
        libs = await client.list_libraries()
        target_types = (
            [media_type] if media_type is not None else [MediaType.COMICS, MediaType.MANGA]
        )
        scanned: list[str] = []
        for lib in libs:
            if not any(
                _matches_komga_library(lib.name, lib.root, mtype, cfg)
                for mtype in target_types
            ):
                continue
            await client.scan_library(lib.id)
            scanned.append(lib.name)
        return {"scanned_libraries": scanned}
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Komga scan timed out.",
        ) from None
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Komga scan failed: {exc}",
        ) from None


@router.post("/notifications/test")
async def test_telegram_notification(request: Request) -> dict[str, str]:
    cfg = _settings(request)
    if not cfg.telegram_bot_token or not cfg.telegram_chat_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram is not configured.",
        )
    notifier = TelegramNotifier(cfg.telegram_bot_token.get_secret_value(), cfg.telegram_chat_id)
    try:
        await notifier.notify_test()
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Telegram test failed: {exc}",
        ) from None
    return {"status": "sent"}


@router.post("/scoring/preview", response_model=list[ScoredRelease])
def preview_scoring(request: Request, payload: ScoringPreviewRequest) -> list[ScoredRelease]:
    profile = _repo(request).get_profile(payload.profile_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown quality profile: {payload.profile_id}",
        )
    return _scorer.rank(
        payload.candidates,
        profile,
        expected_title=payload.expected_title or None,
    )


@router.get("/series/{series_id}/volumes", response_model=list[OwnedVolume])
def list_series_volumes(request: Request, series_id: int) -> list[OwnedVolume]:
    repo = _repo(request)
    if repo.get_series(series_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    return repo.list_owned_volumes(series_id)


@router.post("/series/{series_id}/metadata/refresh", response_model=SeriesResponse)
async def refresh_series_metadata(request: Request, series_id: int) -> SeriesResponse:
    repo = _repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = _settings(request)
    try:
        matches = await _fetch_metadata_matches(cfg, series)
    except HTTPException:
        raise
    except MetadataRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(int(exc.retry_after))},
        ) from None
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Metadata provider timed out.",
        ) from None
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Metadata lookup failed: {exc}",
        ) from None
    return _apply_metadata_match(repo, series_id, matches)


def _issue_sort_key(item: SingleIssueDetailItem) -> tuple[int, Decimal, int, str]:
    if item.issue_number is not None:
        return (
            0,
            Decimal(item.issue_number),
            1 if "." in item.issue_number else 0,
            item.file.filename.lower(),
        )
    return (1, Decimal(0), 0, item.file.filename.lower())


@router.get("/series/{series_id}", response_model=SeriesDetailResponse)
def get_series_detail(request: Request, series_id: int) -> SeriesDetailResponse:
    repo = _repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    profile = repo.get_profile(series.profile_id)
    owned = repo.list_owned_volumes(series_id)
    monitors = repo.get_volume_monitors(series_id)

    by_vol: dict[int, list[OwnedVolume]] = {}
    singles: list[SingleIssueDetailItem] = []
    unnumbered_files: list[OwnedVolume] = []
    for vol in owned:
        parsed = _scorer._parser.parse(vol.filename)
        effective_vol = (
            vol.model_copy(update={"edition_tier": parsed.edition_tier})
            if parsed.edition_tier != vol.edition_tier
            else vol
        )
        if parsed.is_single_issue:
            singles.append(
                SingleIssueDetailItem(issue_number=parsed.issue_number, file=effective_vol)
            )
            continue
        if not parsed.volumes:
            unnumbered_files.append(effective_vol)
            continue
        for num in parsed.volumes:
            if 1 <= num <= 2000:
                by_vol.setdefault(num, []).append(effective_vol)

    singles.sort(key=_issue_sort_key)

    max_vol = min(
        2000,
        max(
            [series.total_volumes or 0, *by_vol.keys(), *monitors.keys()],
            default=0,
        ),
    )
    volumes = [
        VolumeDetailItem(
            volume_number=n,
            monitored=monitors.get(n, True),
            owned=bool(by_vol.get(n)),
            files=by_vol.get(n, []),
        )
        for n in range(1, max_vol + 1)
    ]
    return SeriesDetailResponse(
        series=series,
        profile_name=profile.name if profile else series.profile_id,
        volumes=volumes,
        singles=singles,
        unnumbered_files=unnumbered_files,
    )


@router.patch("/series/{series_id}/volumes/{volume_number}/monitor")
def update_volume_monitor(
    request: Request,
    series_id: int,
    payload: VolumeMonitorUpdate,
    volume_number: int = FastApiPath(ge=1, le=2000),
) -> dict[str, int | bool]:
    repo = _repo(request)
    if repo.get_series(series_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    try:
        repo.set_volume_monitored(series_id, volume_number, payload.monitored)
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        ) from None
    return {
        "series_id": series_id,
        "volume_number": volume_number,
        "monitored": payload.monitored,
    }


class BulkDeleteVolumesRequest(BaseModel):
    volume_ids: list[int] = Field(min_length=1, max_length=500)
    delete_file: bool = True


class BulkMonitorVolumesRequest(BaseModel):
    volume_numbers: list[int] = Field(min_length=1, max_length=500)
    monitored: bool

    @field_validator("volume_numbers")
    @classmethod
    def _validate_volume_numbers(cls, values: list[int]) -> list[int]:
        for num in values:
            if num < 1 or num > 2000:
                raise ValueError(f"Volume number out of range (1-2000): {num}")
        return values


def _unlink_volume_file(
    cfg: GrimoirrSettings, series: SeriesResponse, vol: OwnedVolume
) -> None:
    if (
        "/" in vol.filename
        or "\\" in vol.filename
        or "\x00" in vol.filename
        or vol.filename in {"", ".", ".."}
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid volume filename.",
        )
    media_root = (
        cfg.comics_root if series.media_type == MediaType.COMICS else cfg.manga_root
    ).resolve()
    series_path = media_root / series.folder_name
    if series_path.is_symlink():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Refusing to delete from symlinked series directory.",
        )
    series_dir = series_path.resolve()
    if not series_dir.is_relative_to(media_root) or series_dir == media_root:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid series directory path.",
        )
    if series_dir.is_dir():
        dir_fd: int | None = None
        try:
            dir_fd = os.open(series_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                st = os.lstat(vol.filename, dir_fd=dir_fd)
            except FileNotFoundError:
                st = None
            if st is not None:
                if stat.S_ISLNK(st.st_mode):
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="Refusing to delete symlinked volume file.",
                    )
                if not stat.S_ISREG(st.st_mode):
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="Refusing to delete non-regular volume path.",
                    )
                with suppress(FileNotFoundError):
                    os.unlink(vol.filename, dir_fd=dir_fd)
        except HTTPException:
            raise
        except OSError as exc:
            logger.warning("Failed to delete volume file id=%s: %s", vol.id, exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Failed to delete file from disk.",
            ) from None
        finally:
            if dir_fd is not None:
                os.close(dir_fd)


@router.post("/series/{series_id}/volumes/bulk-monitor")
def bulk_monitor_volumes(
    request: Request,
    series_id: int,
    payload: BulkMonitorVolumesRequest,
) -> dict[str, int | bool]:
    repo = _repo(request)
    if repo.get_series(series_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    unique_nums = list(dict.fromkeys(payload.volume_numbers))
    try:
        updated = repo.set_volumes_monitored_bulk(series_id, unique_nums, payload.monitored)
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        ) from None
    return {"updated": updated, "monitored": payload.monitored}


@router.post("/series/{series_id}/volumes/bulk-delete")
def bulk_delete_volumes(
    request: Request,
    series_id: int,
    payload: BulkDeleteVolumesRequest,
) -> dict[str, int]:
    repo = _repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = _settings(request)
    targets: list[OwnedVolume] = []
    not_found = 0
    for vol_id in dict.fromkeys(payload.volume_ids):
        vol = repo.get_owned_volume(series_id, vol_id)
        if vol is None:
            not_found += 1
            continue
        if payload.delete_file and (
            "/" in vol.filename
            or "\\" in vol.filename
            or "\x00" in vol.filename
            or vol.filename in {"", ".", ".."}
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid volume filename: {vol.filename}",
            )
        targets.append(vol)
    deleted = 0
    try:
        for vol in targets:
            if payload.delete_file:
                _unlink_volume_file(cfg, series, vol)
            assert vol.id is not None
            repo.delete_owned_volume(series_id, vol.id)
            deleted += 1
    finally:
        if deleted > 0:
            _invalidate_cover_cache(cfg, series_id)
    return {"deleted": deleted, "not_found": not_found}


@router.delete("/series/{series_id}/volumes/{volume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_series_volume(
    request: Request,
    series_id: int,
    volume_id: int,
    delete_file: bool = True,
) -> None:
    repo = _repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    vol = repo.get_owned_volume(series_id, volume_id)
    if vol is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Volume not found: {volume_id}",
        )
    cfg = _settings(request)
    if delete_file:
        _unlink_volume_file(cfg, series, vol)
    repo.delete_owned_volume(series_id, volume_id)
    _invalidate_cover_cache(cfg, series_id)


def _extract_cover_from_folder(folder: os.PathLike[str] | str) -> tuple[bytes, str] | None:
    try:
        with os.scandir(folder) as it:
            cbz_files = sorted(
                
                    e.path
                    for e in it
                    if not e.is_symlink()
                    and e.is_file(follow_symlinks=False)
                    and e.name.lower().endswith(".cbz")
                
            )
    except OSError:
        return None
    for cbz_path in cbz_files[:3]:
        try:
            with zipfile.ZipFile(cbz_path) as zf:
                entries = zf.infolist()
                if len(entries) > 2000:
                    continue
                images = sorted(
                    (
                        info
                        for info in entries
                        if not info.is_dir()
                        and not info.filename.startswith("__MACOSX/")
                        and "/." not in f"/{info.filename}"
                        and os.path.splitext(info.filename)[1].lower() in _IMAGE_MEDIA_TYPES
                    ),
                    key=lambda info: info.filename,
                )
                if not images:
                    continue
                first = images[0]
                if first.file_size > _MAX_COVER_BYTES:
                    continue
                ext = os.path.splitext(first.filename)[1].lower()
                with zf.open(first) as src:
                    data = src.read(_MAX_COVER_BYTES + 1)
                if (
                    not data
                    or len(data) > _MAX_COVER_BYTES
                    or not _is_valid_cover_magic(data, ext)
                ):
                    continue
                return data, _IMAGE_MEDIA_TYPES[ext]
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            OSError,
            RuntimeError,
            zlib.error,
            EOFError,
            NotImplementedError,
        ):
            continue
    return None


@router.get("/series/{series_id}/cover")
def get_series_cover(request: Request, series_id: int) -> Response:
    repo = _repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = _settings(request)
    cache_headers = {
        "Cache-Control": "private, max-age=86400",
        "X-Content-Type-Options": "nosniff",
    }
    cache_key = (str(cfg.db_path), series_id)
    missing_ts = _cover_missing_cache.get(cache_key)
    if missing_ts is not None:
        if (time.monotonic() - missing_ts) < _COVER_MISSING_TTL_SECONDS:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cover not found.")
        _cover_missing_cache.pop(cache_key, None)

    # Check SSD cover cache first before touching MergerFS
    cache_dir = _cover_cache_dir(cfg)
    if cache_dir.is_dir():
        for ext, mt in _IMAGE_MEDIA_TYPES.items():
            cached_path = cache_dir / f"{series_id}{ext}"
            if cached_path.is_file():
                with suppress(OSError):
                    return Response(
                        content=cached_path.read_bytes(),
                        media_type=mt,
                        headers=cache_headers,
                    )

    media_root = cfg.comics_root if series.media_type == MediaType.COMICS else cfg.manga_root
    root_resolved = media_root.resolve()
    series_dir = (media_root / series.folder_name).resolve()
    if not series_dir.is_relative_to(root_resolved) or series_dir == root_resolved:
        _cover_missing_cache[cache_key] = time.monotonic()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cover not found.")
    extracted = _extract_cover_from_folder(series_dir)
    if extracted is None:
        _cover_missing_cache[cache_key] = time.monotonic()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cover not found.")
    img_bytes, media_type = extracted

    ext_for_type = next(
        (ext for ext, mt in _IMAGE_MEDIA_TYPES.items() if mt == media_type),
        ".jpg",
    )
    tmp_path: StdPath | None = None
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        for other_ext in _IMAGE_MEDIA_TYPES:
            if other_ext != ext_for_type:
                (cache_dir / f"{series_id}{other_ext}").unlink(missing_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=cache_dir, prefix=f".{series_id}.", suffix=".tmp", delete=False
        ) as tmp:
            tmp_path = StdPath(tmp.name)
            tmp.write(img_bytes)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, cache_dir / f"{series_id}{ext_for_type}")
        tmp_path = None
    except OSError:
        if tmp_path is not None:
            with suppress(OSError):
                tmp_path.unlink(missing_ok=True)

    return Response(
        content=img_bytes,
        media_type=media_type,
        headers=cache_headers,
    )


@router.get("/history", response_model=list[ImportHistoryEntry])
def list_history(
    request: Request,
    response: Response,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[ImportHistoryEntry]:
    repo = _repo(request)
    response.headers["X-Total-Count"] = str(repo.count_import_history())
    return repo.list_import_history(limit=limit, offset=offset)


@router.get("/blocklist", response_model=list[BlocklistEntry])
def list_blocklist(
    request: Request,
    response: Response,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[BlocklistEntry]:
    repo = _repo(request)
    response.headers["X-Total-Count"] = str(repo.count_blocklist())
    return repo.list_blocklist(limit=limit, offset=offset)


@router.delete("/blocklist/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_blocklist_entry(request: Request, entry_id: int) -> None:
    deleted = _repo(request).delete_blocklist_entry(entry_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Blocklist entry not found: {entry_id}",
        )
