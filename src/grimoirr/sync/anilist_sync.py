"""Idempotent AniList PLANNING/CURRENT manga sync into Grimoirr."""

from pydantic import BaseModel, Field

from grimoirr.adapters.anilist import AniListClient
from grimoirr.db import GrimoirrRepository
from grimoirr.db.repository import DEFAULT_MANGA_PROFILE_ID
from grimoirr.models import MediaType, SeriesCreate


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
            found = self._repo.find_series_by_external_id("anilist", match.external_id)
            if found is not None:
                if match.volume_count is not None and match.volume_count != found.total_volumes:
                    self._repo.update_series_total_volumes(found.id, match.volume_count)
                result.existing.append(title)
                continue
            self._repo.create_series(
                SeriesCreate(
                    title=title,
                    media_type=MediaType.MANGA,
                    profile_id=self._profile_id,
                    external_provider="anilist",
                    external_id=match.external_id,
                    total_volumes=match.volume_count,
                )
            )
            result.added.append(title)
        return result
