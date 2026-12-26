"""REST API endpoints for profiles, series, scoring, scanning, search, sync, and blocklist."""

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError

from grimoirr.adapters.anilist import AniListClient
from grimoirr.adapters.prowlarr import ProwlarrClient
from grimoirr.config import GrimoirrSettings
from grimoirr.db import GrimoirrRepository
from grimoirr.models import (
    BlocklistEntry,
    ImportHistoryEntry,
    MediaType,
    OwnedVolume,
    QualityProfile,
    ReleaseCandidate,
    ReleaseProtocol,
    ScoredRelease,
    SeriesCreate,
    SeriesResponse,
)
from grimoirr.scoring import QualityScorer
from grimoirr.sync.anilist_sync import AniListSyncResult, AniListSyncService
from grimoirr.sync.komga_sync import KomgaSyncService

router = APIRouter(prefix="/api/v1")
_scorer = QualityScorer()


class ScoringPreviewRequest(BaseModel):
    profile_id: str
    candidates: list[ReleaseCandidate]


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


@router.get("/profiles", response_model=list[QualityProfile])
def list_profiles(request: Request) -> list[QualityProfile]:
    return _repo(request).list_profiles()


@router.get("/series", response_model=list[SeriesResponse])
def list_series(request: Request, media_type: MediaType | None = None) -> list[SeriesResponse]:
    return _repo(request).list_series(media_type=media_type)


@router.post("/series", response_model=SeriesResponse, status_code=status.HTTP_201_CREATED)
def create_series(request: Request, payload: SeriesCreate) -> SeriesResponse:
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
        return repo.create_series(payload)
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A series with that folder already exists for this media type.",
        ) from None


@router.delete("/series/{series_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_series(request: Request, series_id: int) -> None:
    deleted = _repo(request).delete_series(series_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )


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
    owned = repo.list_owned_volumes(series_id)
    return ScanResponse(
        series_id=series_id,
        scanned_files=result.discovered,
        added_files=result.added,
        total_volumes_owned=len(owned),
    )


@router.post("/series/{series_id}/search", response_model=list[ScoredRelease])
async def search_series(request: Request, series_id: int) -> list[ScoredRelease]:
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
    return _scorer.rank(candidates, profile)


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


@router.post("/scoring/preview", response_model=list[ScoredRelease])
def preview_scoring(request: Request, payload: ScoringPreviewRequest) -> list[ScoredRelease]:
    profile = _repo(request).get_profile(payload.profile_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown quality profile: {payload.profile_id}",
        )
    return _scorer.rank(payload.candidates, profile)


@router.get("/series/{series_id}/volumes", response_model=list[OwnedVolume])
def list_series_volumes(request: Request, series_id: int) -> list[OwnedVolume]:
    repo = _repo(request)
    if repo.get_series(series_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )
    return repo.list_owned_volumes(series_id)


@router.get("/history", response_model=list[ImportHistoryEntry])
def list_history(
    request: Request,
    limit: int = Query(default=100, ge=1, le=1000),
) -> list[ImportHistoryEntry]:
    return _repo(request).list_import_history(limit=limit)


@router.get("/blocklist", response_model=list[BlocklistEntry])
def list_blocklist(request: Request) -> list[BlocklistEntry]:
    return _repo(request).list_blocklist()


@router.delete("/blocklist/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_blocklist_entry(request: Request, entry_id: int) -> None:
    deleted = _repo(request).delete_blocklist_entry(entry_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Blocklist entry not found: {entry_id}",
        )
