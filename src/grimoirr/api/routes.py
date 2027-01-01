"""REST API endpoints for profiles, series, metadata, scoring, scanning, search, and scheduler."""

import asyncio
import ipaddress
import logging
import os
import shutil
import socket
from contextlib import suppress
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
from grimoirr.importer.pdf_converter import PdfToCbzConverter
from grimoirr.importer.renamer import (
    MAX_TEMPLATE_LENGTH,
    SUPPORTED_TOKENS,
    ColonReplacement,
    FileRenamer,
    LibraryRenameAllResponse,
    LibraryRenamer,
    NamingConfig,
    NamingPreviewItem,
    NamingTokenInfo,
    SeriesRenamePreviewResponse,
    SeriesRenameResponse,
    validate_template,
)
from grimoirr.models import (
    ARCHIVE_SUFFIXES,
    ArchiveFormat,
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
    SystemStats,
    VolumeDetailItem,
    VolumeMonitorUpdate,
)
from grimoirr.notifications import TelegramNotifier
from grimoirr.scheduler import (
    AutomationScheduler,
    JobStatus,
    SchedulerStatus,
)
from grimoirr.scoring import QualityScorer
from grimoirr.services import (
    CoverCacheService,
    MetadataProviderUnavailableError,
    MetadataRefreshService,
    PathStatus,
    PathStatusCache,
    VolumeFileManager,
    series_locks,
)
from grimoirr.sync.anilist_export import AniListExportResult, AniListExportService
from grimoirr.sync.anilist_sync import AniListSyncResult, AniListSyncService
from grimoirr.sync.goodreads_export import GoodreadsExportResult, GoodreadsExportService
from grimoirr.sync.komga_sync import KomgaSyncService

router = APIRouter(prefix="/api/v1")
logger = logging.getLogger(__name__)
_scorer = QualityScorer()
_IGNORED_LIBRARY_DIRS = frozenset({"covers", "@eadir", "kfx"})

cover_cache = CoverCacheService()
path_cache = PathStatusCache()
metadata_service = MetadataRefreshService()
volume_files = VolumeFileManager()


class AppContext:
    """Typed accessors for FastAPI application state dependencies."""

    @staticmethod
    def repo(request: Request) -> GrimoirrRepository:
        return request.app.state.repo

    @staticmethod
    def settings(request: Request) -> GrimoirrSettings:
        return request.app.state.settings

    @staticmethod
    def scheduler(request: Request) -> AutomationScheduler:
        return request.app.state.scheduler


class ScoringPreviewRequest(BaseModel):
    profile_id: str
    candidates: list[ReleaseCandidate]
    expected_title: str | None = None


class SchedulerJobUpdate(BaseModel):
    enabled: bool


class SchedulerSettingsUpdate(BaseModel):
    remove_completed_torrents: bool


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
    komga_external_url: str | None = None
    grimoirr_external_url: str | None = None
    telegram_chat_id: str | None = None
    telegram_enabled: bool = True
    telegram_notify_on_grab: bool = True
    telegram_notify_on_import: bool = True
    comics_root: str
    manga_root: str
    sabnzbd_download_dir: str
    transmission_download_dir: str
    sabnzbd_category: str | None = None
    transmission_labels: str = ""
    rename_enabled: bool = True
    convert_pdf_to_cbz: bool = False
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

    @classmethod
    def from_settings(cls, cfg: GrimoirrSettings) -> "SystemConfigResponse":
        return cls(
            prowlarr_url=cfg.prowlarr_url,
            sabnzbd_url=cfg.sabnzbd_url,
            sabnzbd_verify_ssl=cfg.sabnzbd_verify_ssl,
            transmission_url=cfg.transmission_url,
            transmission_username=cfg.transmission_username,
            komga_url=cfg.komga_url,
            komga_external_url=cfg.komga_external_url,
            grimoirr_external_url=cfg.grimoirr_external_url,
            telegram_chat_id=cfg.telegram_chat_id,
            telegram_enabled=cfg.telegram_enabled,
            telegram_notify_on_grab=cfg.telegram_notify_on_grab,
            telegram_notify_on_import=cfg.telegram_notify_on_import,
            comics_root=str(cfg.comics_root),
            manga_root=str(cfg.manga_root),
            sabnzbd_download_dir=str(cfg.sabnzbd_download_dir),
            transmission_download_dir=str(cfg.transmission_download_dir),
            sabnzbd_category=cfg.sabnzbd_category,
            transmission_labels=cfg.transmission_labels,
            rename_enabled=cfg.rename_enabled,
            convert_pdf_to_cbz=cfg.convert_pdf_to_cbz,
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


_BLOCKED_SYSTEM_ROOTS = frozenset({
    "/", "/etc", "/proc", "/sys", "/dev", "/usr", "/bin", "/sbin", "/boot", "/var", "/lib", "/root",
})
_URL_SECRET_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("prowlarr_url", "prowlarr_api_key", "Prowlarr"),
    ("sabnzbd_url", "sabnzbd_api_key", "SABnzbd"),
    ("transmission_url", "transmission_password", "Transmission"),
    ("komga_url", "komga_api_key", "Komga"),
)


class SystemConfigUpdate(BaseModel):
    @staticmethod
    def url_origin(raw: str | None) -> tuple[str, str, int | None] | None:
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
    prowlarr_url: str | None = None
    prowlarr_api_key: str | None = None
    sabnzbd_url: str | None = None
    sabnzbd_api_key: str | None = None
    sabnzbd_verify_ssl: bool | None = None
    transmission_url: str | None = None
    transmission_username: str | None = None
    transmission_password: str | None = None
    komga_url: str | None = None
    komga_external_url: str | None = None
    grimoirr_external_url: str | None = None
    komga_api_key: str | None = None
    anilist_token: str | None = None
    comicvine_api_key: str | None = None
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    telegram_enabled: bool | None = None
    telegram_notify_on_grab: bool | None = None
    telegram_notify_on_import: bool | None = None
    comics_root: str | None = None
    manga_root: str | None = None
    sabnzbd_download_dir: str | None = None
    transmission_download_dir: str | None = None
    sabnzbd_category: str | None = None
    transmission_labels: str | None = None
    rename_enabled: bool | None = None
    convert_pdf_to_cbz: bool | None = None
    rename_volume_format: str | None = Field(default=None, max_length=MAX_TEMPLATE_LENGTH)
    rename_single_format: str | None = Field(default=None, max_length=MAX_TEMPLATE_LENGTH)
    rename_colon_replacement: ColonReplacement | None = None

    @field_validator("rename_volume_format", "rename_single_format")
    @classmethod
    def _validate_rename_format(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_template(value)

    @field_validator(*EDITABLE_URL_FIELDS)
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
        if host_norm in {"metadata.google.internal", "metadata.goog", "instance-data"}:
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
    user_id: int | None = Field(default=None, gt=0)


class AniListExportRequest(BaseModel):
    user_id: int | None = Field(default=None, gt=0)
    status_filter: SeriesStatus | None = None
    dry_run: bool = False


class GoodreadsExportRequest(BaseModel):
    existing_csv: str | None = Field(default=None, max_length=5_000_000)
    media_types: list[MediaType] = Field(default_factory=lambda: [MediaType.COMICS])
    status_filter: SeriesStatus | None = None


class ScanResponse(BaseModel):
    series_id: int
    scanned_files: int
    added_files: int
    total_volumes_owned: int


@router.get("/profiles", response_model=list[QualityProfile])
def list_profiles(request: Request) -> list[QualityProfile]:
    return AppContext.repo(request).list_profiles()


@router.post("/profiles", response_model=QualityProfile, status_code=status.HTTP_201_CREATED)
def create_profile(request: Request, payload: QualityProfile) -> QualityProfile:
    repo = AppContext.repo(request)
    try:
        return repo.create_profile(payload)
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Profile already exists: {payload.id}",
        ) from None


@router.put("/profiles/{profile_id}", response_model=QualityProfile)
def update_profile(request: Request, profile_id: str, payload: ProfileUpdate) -> QualityProfile:
    repo = AppContext.repo(request)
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
    repo = AppContext.repo(request)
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
    cfg = AppContext.settings(request)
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
    return AppContext.repo(request).list_series(media_type=media_type)


@router.post("/metadata/refresh-all")
async def refresh_all_metadata(
    request: Request,
    only_missing: bool = Query(default=False),
) -> dict[str, int | bool]:
    repo = AppContext.repo(request)
    cfg = AppContext.settings(request)
    target_ids = [
        s.id
        for s in repo.list_series()
        if (s.media_type != MediaType.COMICS or bool(cfg.comicvine_api_key))
        and (not only_missing or not s.synopsis or not s.external_id)
    ]
    existing_task = getattr(request.app.state, "metadata_refresh_task", None)
    was_running = existing_task is not None and not existing_task.done()
    queued = metadata_service.enqueue(request.app.state, repo, cfg, target_ids)
    return {"queued": queued, "already_running": was_running}


@router.post("/series", response_model=SeriesResponse, status_code=status.HTTP_201_CREATED)
async def create_series(request: Request, payload: SeriesCreate) -> SeriesResponse:
    repo = AppContext.repo(request)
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
    cfg = AppContext.settings(request)
    if created.media_type == MediaType.COMICS:
        needs_enrichment = (
            not created.external_provider or not created.synopsis or not created.publisher
        )
    else:
        needs_enrichment = (
            not created.external_provider
            or not created.synopsis
            or not created.authors
            or not created.genres
        )
    if cfg.auto_refresh_metadata and needs_enrichment:
        updated, rate_limited = await metadata_service.refresh_once(
            repo, cfg, created, retry_on_rate_limit=False
        )
        if updated is not None:
            return updated
        if rate_limited:
            metadata_service.enqueue(request.app.state, repo, cfg, [created.id])
    return created


_FINISHED_PUB_STATUS = "FINISHED"


class UnmonitorCompleteResponse(BaseModel):
    unmonitored_count: int
    titles: list[str] = Field(default_factory=list)


@router.post("/series/unmonitor-complete", response_model=UnmonitorCompleteResponse)
def unmonitor_complete_series(request: Request) -> UnmonitorCompleteResponse:
    repo = AppContext.repo(request)
    titles: list[str] = []
    for s in repo.list_series():
        if s.status != SeriesStatus.WANTED:
            continue
        if not s.total_volumes or s.total_volumes < 1:
            continue
        if s.publication_status and s.publication_status.strip().upper() != _FINISHED_PUB_STATUS:
            continue
        owned_nums: set[int] = set()
        for vol in repo.list_owned_volumes(s.id):
            parsed = _scorer.parser.parse(vol.filename, expected_title=s.title)
            if not parsed.is_single_issue:
                owned_nums.update(parsed.volumes)
        if all(v in owned_nums for v in range(1, s.total_volumes + 1)):
            repo.update_series_status(s.id, SeriesStatus.COMPLETE)
            titles.append(s.title)
    return UnmonitorCompleteResponse(unmonitored_count=len(titles), titles=titles)


@router.patch("/series/{series_id}", response_model=SeriesResponse)
def update_series(request: Request, series_id: int, payload: SeriesUpdate) -> SeriesResponse:
    repo = AppContext.repo(request)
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
        cover_cache.invalidate(AppContext.settings(request), series_id)
    return updated


@router.delete("/series/{series_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_series(
    request: Request,
    series_id: int,
    delete_files: bool = Query(default=False),
) -> None:
    repo = AppContext.repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = AppContext.settings(request)
    with series_locks.for_series(series_id):
        if delete_files:
            try:
                series_dir = VolumeFileManager.resolve_series_dir(
                    cfg.comics_root, cfg.manga_root, series
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from None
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
        cover_cache.invalidate(cfg, series_id)


@router.post("/series/{series_id}/scan", response_model=ScanResponse)
def scan_series(request: Request, series_id: int) -> ScanResponse:
    repo = AppContext.repo(request)
    if repo.get_series(series_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = AppContext.settings(request)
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
    cover_cache.invalidate(cfg, series_id)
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
    repo = AppContext.repo(request)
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
    cfg = AppContext.settings(request)
    if not cfg.prowlarr_url or not cfg.prowlarr_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Prowlarr is not configured.",
        )
    client = ProwlarrClient(cfg.prowlarr_url, cfg.prowlarr_api_key.get_secret_value())
    categories = ProwlarrClient.categories_for_media_type(series.media_type)
    try:
        if volume is not None:
            candidates = await client.search(
                f"{series.title} v{volume:02d}", categories=categories
            )
            ranked = _scorer.rank(candidates, profile, expected_title=series.title)
            matched = [r for r in ranked if r.accepted and volume in r.parsed.volumes]
            if matched:
                return matched
            broad_candidates = await client.search(series.title, categories=categories)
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
            candidates = await client.search(series.title, categories=categories)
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
    repo = AppContext.repo(request)
    if repo.get_series(series_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = AppContext.settings(request)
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
    AppContext.scheduler(request).notify_download_started()
    return {"status": "grabbed"}


class ConvertPdfsRequest(BaseModel):
    volume_ids: list[int] | None = Field(default=None, max_length=500)


class ConvertPdfsResponse(BaseModel):
    converted: int = 0
    files: list[str] = Field(default_factory=list)
    failed: list[str] = Field(default_factory=list)


@router.post("/series/{series_id}/convert-pdfs", response_model=ConvertPdfsResponse)
async def convert_series_pdfs(
    request: Request,
    series_id: int,
    body: ConvertPdfsRequest | None = None,
) -> ConvertPdfsResponse:
    repo = AppContext.repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = AppContext.settings(request)
    profile = repo.get_profile(series.profile_id)
    selected_ids = (
        set(body.volume_ids) if body is not None and body.volume_ids is not None else None
    )

    def _run() -> ConvertPdfsResponse:
        converter = PdfToCbzConverter()
        converted_files: list[str] = []
        failed: list[str] = []
        with series_locks.for_series(series_id):
            series_dir = VolumeFileManager.resolve_series_dir(
                cfg.comics_root, cfg.manga_root, series, must_exist=True
            )
            volumes = repo.list_owned_volumes(series_id)
            pdfs = [
                v
                for v in volumes
                if (v.archive_format == ArchiveFormat.PDF or v.filename.lower().endswith(".pdf"))
                and (selected_ids is None or v.id in selected_ids)
            ]
            for vol in pdfs:
                try:
                    VolumeFileManager.validate_filename(vol.filename)
                except ValueError as exc:
                    failed.append(f"{vol.filename}: {exc}")
                    continue
                raw_src = series_dir / vol.filename
                if raw_src.is_symlink():
                    failed.append(f"{vol.filename}: symlinks are not allowed")
                    continue
                src_pdf = raw_src.resolve()
                try:
                    src_pdf.relative_to(series_dir)
                except ValueError:
                    failed.append(f"{vol.filename}: path escapes series folder")
                    continue
                if not src_pdf.is_file():
                    failed.append(f"{vol.filename}: file not found on disk")
                    continue
                dst_cbz = series_dir / f"{src_pdf.stem}.cbz"
                if dst_cbz.exists():
                    idx = 1
                    while (series_dir / f"{src_pdf.stem} ({idx}).cbz").exists():
                        idx += 1
                    dst_cbz = series_dir / f"{src_pdf.stem} ({idx}).cbz"
                created_cbz = False
                try:
                    conv = converter.convert(src_pdf, dst_cbz)
                    created_cbz = True
                    if os.name == "posix" and cfg.puid is not None and cfg.pgid is not None:
                        with suppress(PermissionError):
                            os.chown(dst_cbz, cfg.puid, cfg.pgid)
                    new_score = vol.score
                    if profile is not None:
                        scored = _scorer.score(
                            ReleaseCandidate(
                                title=dst_cbz.name,
                                protocol=ReleaseProtocol.DDL,
                                size_bytes=conv.size_bytes,
                            ),
                            profile,
                        )
                        new_score = scored.score
                    new_vol = OwnedVolume(
                        series_id=series_id,
                        volume_label=vol.volume_label,
                        filename=dst_cbz.name,
                        archive_format=ArchiveFormat.CBZ,
                        edition_tier=vol.edition_tier,
                        score=new_score,
                        size_bytes=conv.size_bytes,
                    )
                    repo.add_owned_volume(new_vol)
                    repo.delete_owned_volume(series_id, vol.id)
                    VolumeFileManager.unlink_volume(cfg, series, vol)
                    converted_files.append(dst_cbz.name)
                except Exception as exc:
                    if created_cbz:
                        with suppress(OSError):
                            dst_cbz.unlink(missing_ok=True)
                    failed.append(f"{vol.filename}: {exc}")
            if converted_files:
                cover_cache.invalidate(cfg, series_id)
        return ConvertPdfsResponse(
            converted=len(converted_files),
            files=converted_files,
            failed=failed,
        )

    return await asyncio.to_thread(_run)


@router.post("/series/{series_id}/search-missing")
async def search_missing_for_series(
    request: Request, series_id: int
) -> dict[str, object]:
    repo = AppContext.repo(request)
    if repo.get_series(series_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = AppContext.settings(request)
    if not cfg.prowlarr_url or not cfg.prowlarr_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Prowlarr is not configured.",
        )
    return await AppContext.scheduler(request).run_wanted_search(series_ids={series_id})


def _require_anilist_client(cfg: GrimoirrSettings) -> AniListClient:
    if not cfg.anilist_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AniList token is not configured.",
        )
    return AniListClient(access_token=cfg.anilist_token.get_secret_value())


def _raise_anilist_http_error(exc: Exception, action: str) -> None:
    if isinstance(exc, MetadataRateLimitError):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(max(1, int(exc.retry_after)))},
        ) from None
    if isinstance(exc, httpx.TimeoutException):
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"AniList {action} timed out.",
        ) from None
    if isinstance(exc, httpx.HTTPStatusError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"AniList {action} failed (HTTP {exc.response.status_code}).",
        ) from None
    if isinstance(exc, ValueError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from None
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=f"AniList {action} failed.",
    ) from None


@router.post("/sync/anilist", response_model=AniListSyncResult)
async def sync_anilist(request: Request, payload: AniListSyncRequest) -> AniListSyncResult:
    client = _require_anilist_client(AppContext.settings(request))
    service = AniListSyncService(AppContext.repo(request), client)
    try:
        user_id = (
            payload.user_id if payload.user_id is not None else await client.get_viewer_id()
        )
        return await service.sync_user(user_id=user_id)
    except (MetadataRateLimitError, httpx.HTTPError, RuntimeError, ValueError) as exc:
        _raise_anilist_http_error(exc, "sync")


@router.post("/export/anilist", response_model=AniListExportResult)
async def export_anilist(request: Request, payload: AniListExportRequest) -> AniListExportResult:
    client = _require_anilist_client(AppContext.settings(request))
    service = AniListExportService(AppContext.repo(request), client)
    try:
        return await service.export_tbr(
            user_id=payload.user_id,
            status_filter=payload.status_filter,
            dry_run=payload.dry_run,
        )
    except (MetadataRateLimitError, httpx.HTTPError, RuntimeError, ValueError) as exc:
        _raise_anilist_http_error(exc, "export")


@router.post("/export/goodreads", response_model=GoodreadsExportResult)
async def export_goodreads(
    request: Request, payload: GoodreadsExportRequest
) -> GoodreadsExportResult:
    existing_csv = (
        payload.existing_csv
        if payload.existing_csv and payload.existing_csv.lstrip("\ufeff").strip()
        else None
    )
    if not existing_csv:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Upload a Goodreads library export CSV to deduplicate.",
        )
    if not payload.media_types:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Select at least one media type to export.",
        )
    service = GoodreadsExportService(AppContext.repo(request))
    try:
        return await service.export_tbr_csv(
            existing_csv=existing_csv,
            media_types=payload.media_types,
            status_filter=payload.status_filter,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from None


@router.get("/scheduler/status", response_model=SchedulerStatus)
def scheduler_status(request: Request) -> SchedulerStatus:
    return AppContext.scheduler(request).status()


@router.patch("/scheduler/jobs/{job}", response_model=JobStatus)
def update_scheduler_job(
    request: Request, job: str, payload: SchedulerJobUpdate
) -> JobStatus:
    if job not in {"import", "watchdog", "search"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown scheduler job: {job}",
        )
    return AppContext.scheduler(request).set_job_enabled(job, payload.enabled)


@router.patch("/scheduler/settings", response_model=SchedulerStatus)
async def update_scheduler_settings(
    request: Request, payload: SchedulerSettingsUpdate
) -> SchedulerStatus:
    sched = AppContext.scheduler(request)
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
        return await AppContext.scheduler(request).run_job(job)
    except (httpx.HTTPError, RuntimeError, ValueError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Scheduler job '{job}' failed: {exc}",
        ) from None


@router.get("/system/stats", response_model=SystemStats)
def system_stats(request: Request) -> SystemStats:
    return AppContext.repo(request).get_system_stats()


@router.get("/system/status", response_model=SystemStatusResponse)
def system_status(
    request: Request,
    refresh_paths: bool = Query(default=False),
) -> SystemStatusResponse:
    cfg = AppContext.settings(request)
    return SystemStatusResponse(
        version=__version__,
        integrations={
            "prowlarr": bool(cfg.prowlarr_url and cfg.prowlarr_api_key),
            "sabnzbd": bool(cfg.sabnzbd_url and cfg.sabnzbd_api_key),
            "transmission": bool(cfg.transmission_url),
            "komga": bool(cfg.komga_url and cfg.komga_api_key),
            "anilist": bool(cfg.anilist_token),
            "comicvine": bool(cfg.comicvine_api_key),
            "telegram": bool(
                cfg.telegram_enabled and cfg.telegram_bot_token and cfg.telegram_chat_id
            ),
        },
        paths=path_cache.get(cfg, refresh=refresh_paths),
        scheduler=AppContext.scheduler(request).status(),
    )


@router.get("/system/config", response_model=SystemConfigResponse)
def get_system_config(request: Request) -> SystemConfigResponse:
    return SystemConfigResponse.from_settings(AppContext.settings(request))


@router.patch("/system/config", response_model=SystemConfigResponse)
def update_system_config(
    request: Request, payload: SystemConfigUpdate
) -> SystemConfigResponse:
    cfg = AppContext.settings(request)
    repo = AppContext.repo(request)
    sent = payload.model_fields_set

    # Prevent silent secret exfiltration if an integration URL origin changes without new secret
    for url_field, secret_field, label in _URL_SECRET_PAIRS:
        if url_field not in sent:
            continue
        new_url = getattr(payload, url_field)
        new_origin = SystemConfigUpdate.url_origin(new_url)
        old_origin = SystemConfigUpdate.url_origin(getattr(cfg, url_field))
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
    path_cache.invalidate()

    return SystemConfigResponse.from_settings(cfg)


class NamingPreviewResponse(BaseModel):
    valid: bool = True
    previews: list[NamingPreviewItem] = Field(default_factory=list)
    tokens: list[NamingTokenInfo] = Field(default_factory=list)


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
    repo = AppContext.repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    renamer = LibraryRenamer(repo, AppContext.settings(request), parser=_scorer.parser)
    return renamer.preview_series(series)


@router.post("/series/{series_id}/rename", response_model=SeriesRenameResponse)
async def execute_series_rename(request: Request, series_id: int) -> SeriesRenameResponse:
    repo = AppContext.repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = AppContext.settings(request)
    renamer = LibraryRenamer(
        repo,
        cfg,
        parser=_scorer.parser,
        on_series_renamed=lambda sid: cover_cache.invalidate(cfg, sid),
    )
    try:
        return await renamer.rename_series(series)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from None
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from None


@router.post("/library/rename-all", response_model=LibraryRenameAllResponse)
async def execute_library_rename_all(request: Request) -> LibraryRenameAllResponse:
    cfg = AppContext.settings(request)
    renamer = LibraryRenamer(
        AppContext.repo(request),
        cfg,
        parser=_scorer.parser,
        on_series_renamed=lambda sid: cover_cache.invalidate(cfg, sid),
    )
    return await renamer.rename_all()


@router.get("/downloads", response_model=DownloadsResponse)
async def list_downloads(
    request: Request,
    show_all: bool = Query(default=False),
) -> DownloadsResponse:
    cfg = AppContext.settings(request)
    series_list = [] if show_all else AppContext.repo(request).list_series()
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
                        elif (
                            AutomationScheduler.match_series_for_download(q.name, series_list)
                            is None
                        ):
                            continue
                    items.append(
                        DownloadQueueItem(
                            client="sabnzbd",
                            id=q.nzo_id,
                            name=q.name,
                            status=q.status,
                            progress_pct=float(q.percentage),
                            size=q.size,
                            rate_bps=q.rate_bps,
                            category_or_labels=q.category or "",
                        )
                    )
                for h in await sab.get_history(limit=15):
                    if h.status.lower() in {"failed", "aborted"}:
                        if not show_all:
                            if sab_cat:
                                if (h.category or "").strip().casefold() != sab_cat:
                                    continue
                            elif (
                                AutomationScheduler.match_series_for_download(h.name, series_list)
                                is None
                            ):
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
                        elif (
                            AutomationScheduler.match_series_for_download(t.name, series_list)
                            is None
                        ):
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
    cfg = AppContext.settings(request)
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
    cfg = AppContext.settings(request)
    repo = AppContext.repo(request)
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
                                and StdPath(child.name).suffix.lower() in ARCHIVE_SUFFIXES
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
    repo = AppContext.repo(request)
    cfg = AppContext.settings(request)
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
            cover_cache.invalidate(cfg, series.id)
        except (ValueError, OSError) as exc:
            logger.warning("Scan after library import failed for series id=%d: %s", series.id, exc)
    if cfg.auto_refresh_metadata and added_ids:
        metadata_service.enqueue(request.app.state, repo, cfg, added_ids)
    return LibraryImportResponse(added=added, skipped=skipped, volumes_added=volumes_added)


@router.post("/library/scan-all", response_model=ScanAllResponse)
def scan_all_series(request: Request) -> ScanAllResponse:
    repo = AppContext.repo(request)
    cfg = AppContext.settings(request)
    scanner = KomgaSyncService(repo, cfg.comics_root, cfg.manga_root)
    discovered = 0
    added = 0
    series_list = repo.list_series()
    for series in series_list:
        try:
            res = scanner.scan_series(series.id)
            discovered += res.discovered
            added += res.added
            cover_cache.invalidate(cfg, series.id)
        except (ValueError, OSError) as exc:
            logger.warning("Scan-all skipped series id=%d: %s", series.id, exc)
            continue
    return ScanAllResponse(
        series_scanned=len(series_list),
        files_discovered=discovered,
        files_added=added,
    )


class KomgaLinkResponse(BaseModel):
    url: str | None = None
    komga_series_id: str | None = None
    komga_series_name: str | None = None


@router.get("/series/{series_id}/komga-link", response_model=KomgaLinkResponse)
async def get_series_komga_link(request: Request, series_id: int) -> KomgaLinkResponse:
    repo = AppContext.repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = AppContext.settings(request)
    if not cfg.komga_url or not cfg.komga_api_key:
        return KomgaLinkResponse()
    media_root = cfg.comics_root if series.media_type == MediaType.COMICS else cfg.manga_root
    client = KomgaClient(cfg.komga_url, cfg.komga_api_key.get_secret_value())
    try:
        resolved = await client.resolve_series_link(
            title=series.title,
            folder_name=series.folder_name,
            media_type=series.media_type,
            media_root=media_root,
            public_base_url=cfg.komga_external_url,
        )
    except (httpx.HTTPError, RuntimeError, ValueError):
        return KomgaLinkResponse()
    if resolved is None:
        return KomgaLinkResponse()
    url, komga_id, komga_name = resolved
    return KomgaLinkResponse(
        url=url,
        komga_series_id=komga_id,
        komga_series_name=komga_name,
    )


@router.post("/komga/scan")
async def trigger_komga_scan(
    request: Request,
    media_type: MediaType | None = None,
) -> dict[str, object]:
    cfg = AppContext.settings(request)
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
                AutomationScheduler.matches_komga_library(lib.name, lib.root, mtype, cfg)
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
    cfg = AppContext.settings(request)
    if not cfg.telegram_bot_token or not cfg.telegram_chat_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram is not configured.",
        )
    notifier = TelegramNotifier(
        cfg.telegram_bot_token.get_secret_value(),
        cfg.telegram_chat_id,
        base_url=cfg.grimoirr_external_url,
    )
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
    profile = AppContext.repo(request).get_profile(payload.profile_id)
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
    repo = AppContext.repo(request)
    if repo.get_series(series_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    return repo.list_owned_volumes(series_id)


@router.post("/series/{series_id}/metadata/refresh", response_model=SeriesResponse)
async def refresh_series_metadata(request: Request, series_id: int) -> SeriesResponse:
    repo = AppContext.repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = AppContext.settings(request)
    try:
        matches = await metadata_service.fetch_matches(cfg, series)
    except MetadataProviderUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from None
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
    try:
        return metadata_service.apply_match(repo, series_id, matches)
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from None


@router.get("/series/{series_id}", response_model=SeriesDetailResponse)
def get_series_detail(request: Request, series_id: int) -> SeriesDetailResponse:
    repo = AppContext.repo(request)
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
        parsed = _scorer.parser.parse(vol.filename, expected_title=series.title)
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
        positive_vols = [num for num in parsed.volumes if 1 <= num <= 2000]
        if not positive_vols:
            unnumbered_files.append(effective_vol)
            continue
        for num in positive_vols:
            by_vol.setdefault(num, []).append(effective_vol)

    singles.sort(key=lambda item: item.sort_key())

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
    repo = AppContext.repo(request)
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



@router.post("/series/{series_id}/volumes/bulk-monitor")
def bulk_monitor_volumes(
    request: Request,
    series_id: int,
    payload: BulkMonitorVolumesRequest,
) -> dict[str, int | bool]:
    repo = AppContext.repo(request)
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
    repo = AppContext.repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    cfg = AppContext.settings(request)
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
    with series_locks.for_series(series_id):
        try:
            for vol in targets:
                if payload.delete_file:
                    try:
                        volume_files.unlink_volume(cfg, series, vol)
                    except ValueError as exc:
                        raise HTTPException(
                            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail=str(exc),
                        ) from None
                    except OSError:
                        raise HTTPException(
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Failed to delete file from disk.",
                        ) from None
                assert vol.id is not None
                repo.delete_owned_volume(series_id, vol.id)
                deleted += 1
        finally:
            if deleted > 0:
                cover_cache.invalidate(cfg, series_id)
    return {"deleted": deleted, "not_found": not_found}


@router.delete("/series/{series_id}/volumes/{volume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_series_volume(
    request: Request,
    series_id: int,
    volume_id: int,
    delete_file: bool = True,
) -> None:
    repo = AppContext.repo(request)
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
    cfg = AppContext.settings(request)
    with series_locks.for_series(series_id):
        if delete_file:
            try:
                volume_files.unlink_volume(cfg, series, vol)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from None
            except OSError:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Failed to delete file from disk.",
                ) from None
        repo.delete_owned_volume(series_id, volume_id)
        cover_cache.invalidate(cfg, series_id)


@router.get("/series/{series_id}/cover")
def get_series_cover(request: Request, series_id: int) -> Response:
    repo = AppContext.repo(request)
    series = repo.get_series(series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    result = cover_cache.get_or_extract(AppContext.settings(request), series)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cover not found.")
    img_bytes, media_type = result
    return Response(
        content=img_bytes,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/history", response_model=list[ImportHistoryEntry])
def list_history(
    request: Request,
    response: Response,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[ImportHistoryEntry]:
    repo = AppContext.repo(request)
    response.headers["X-Total-Count"] = str(repo.count_import_history())
    return repo.list_import_history(limit=limit, offset=offset)


@router.get("/blocklist", response_model=list[BlocklistEntry])
def list_blocklist(
    request: Request,
    response: Response,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[BlocklistEntry]:
    repo = AppContext.repo(request)
    response.headers["X-Total-Count"] = str(repo.count_blocklist())
    return repo.list_blocklist(limit=limit, offset=offset)


class BlocklistCreate(BaseModel):
    release_title: str = Field(min_length=1, max_length=500)
    protocol: ReleaseProtocol = ReleaseProtocol.USENET
    reason: str = Field(default="Manually blocklisted", min_length=1, max_length=300)
    series_id: int | None = Field(default=None, gt=0)

    @field_validator("release_title", "reason")
    @classmethod
    def _strip_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank.")
        return cleaned


@router.post("/blocklist", response_model=BlocklistEntry, status_code=status.HTTP_201_CREATED)
def create_blocklist_entry(request: Request, payload: BlocklistCreate) -> BlocklistEntry:
    repo = AppContext.repo(request)
    if payload.series_id is not None and repo.get_series(payload.series_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {payload.series_id}",
        )
    return repo.add_blocklist_entry(
        release_title=payload.release_title,
        protocol=payload.protocol,
        reason=payload.reason,
        series_id=payload.series_id,
    )


@router.delete("/blocklist/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_blocklist_entry(request: Request, entry_id: int) -> None:
    deleted = AppContext.repo(request).delete_blocklist_entry(entry_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Blocklist entry not found: {entry_id}",
        )
