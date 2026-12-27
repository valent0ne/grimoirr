"""Idempotent AniList PLANNING/CURRENT manga sync into Grimoirr."""

from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError

from grimoirr.adapters.anilist import AniListClient
from grimoirr.db import GrimoirrRepository
from grimoirr.db.repository import DEFAULT_MANGA_PROFILE_ID
from grimoirr.models import MediaType, SeriesCreate, SeriesUpdate


class AniListSyncResult(BaseModel):
    added: list[str] = Field(default_factory=list)
    existing: list[str] = Field(default_factory=list)


class AniListSyncService:
    """Syncs wanted manga series from AniList into the local Grimoirr database."""

    def __init__(
        self,
        repo: GrimoirrRepository,
        client: AniListClient,
        *,
        profile_id: str = DEFAULT_MANGA_PROFILE_ID,
    ) -> None:
        self._repo = repo
        self._client = client
        self._profile_id = profile_id

    async def sync_user(
        self,
        user_id: int,
        statuses: tuple[str, ...] = ("PLANNING", "CURRENT"),
    ) -> AniListSyncResult:
        result = AniListSyncResult()
        matches = await self._client.get_wanted_manga(user_id=user_id, statuses=statuses)
        for match in matches:
            title = match.title.strip()
            if not title:
                continue
            vol_count = (
                match.volume_count if (match.volume_count and match.volume_count >= 1) else None
            )
            found = self._repo.find_series_by_external_id("anilist", match.external_id)
            if found is not None:
                patch: dict[str, object] = {}
                if vol_count is not None and vol_count != found.total_volumes:
                    patch["total_volumes"] = vol_count
                for field in (
                    "cover_url",
                    "synopsis",
                    "authors",
                    "start_year",
                    "end_year",
                    "genres",
                ):
                    val = getattr(match, field)
                    if getattr(found, field) is None and val is not None:
                        patch[field] = val
                if (
                    match.publication_status is not None
                    and match.publication_status != found.publication_status
                ):
                    patch["publication_status"] = match.publication_status
                if patch:
                    self._repo.update_series(found.id, SeriesUpdate.model_validate(patch))
                result.existing.append(title)
                continue
            try:
                self._repo.create_series(
                    SeriesCreate(
                        title=title,
                        media_type=MediaType.MANGA,
                        profile_id=self._profile_id,
                        external_provider="anilist",
                        external_id=match.external_id,
                        total_volumes=vol_count,
                        cover_url=match.cover_url,
                        synopsis=match.synopsis,
                        authors=match.authors,
                        start_year=match.start_year,
                        end_year=match.end_year,
                        publication_status=match.publication_status,
                        genres=match.genres,
                    )
                )
            except (IntegrityError, ValueError):
                result.existing.append(title)
                continue
            result.added.append(title)
        return result
