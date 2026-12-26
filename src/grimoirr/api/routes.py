"""Core M1 REST API endpoints for profiles, series, and scoring preview."""

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from grimoirr.db import GrimoirrRepository
from grimoirr.models import (
    BlocklistEntry,
    ImportHistoryEntry,
    MediaType,
    OwnedVolume,
    QualityProfile,
    ReleaseCandidate,
    ScoredRelease,
    SeriesCreate,
    SeriesResponse,
)
from grimoirr.scoring import QualityScorer

router = APIRouter(prefix="/api/v1")
_scorer = QualityScorer()


class ScoringPreviewRequest(BaseModel):
    profile_id: str
    candidates: list[ReleaseCandidate]


def _repo(request: Request) -> GrimoirrRepository:
    return request.app.state.repo


@router.get("/profiles", response_model=list[QualityProfile])
def list_profiles(request: Request) -> list[QualityProfile]:
    return _repo(request).list_profiles()


@router.get("/series", response_model=list[SeriesResponse])
def list_series(request: Request, media_type: MediaType | None = None) -> list[SeriesResponse]:
    return _repo(request).list_series(media_type=media_type)


@router.post("/series", response_model=SeriesResponse, status_code=status.HTTP_201_CREATED)
def create_series(request: Request, payload: SeriesCreate) -> SeriesResponse:
    repo = _repo(request)
    if repo.get_profile(payload.profile_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown quality profile: {payload.profile_id}",
        )
    return repo.create_series(payload)


@router.delete("/series/{series_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_series(request: Request, series_id: int) -> None:
    deleted = _repo(request).delete_series(series_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Series not found: {series_id}",
        )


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
def list_history(request: Request, limit: int = 100) -> list[ImportHistoryEntry]:
    return _repo(request).list_import_history(limit=limit)


@router.get("/blocklist", response_model=list[BlocklistEntry])
def list_blocklist(request: Request) -> list[BlocklistEntry]:
    return _repo(request).list_blocklist()
