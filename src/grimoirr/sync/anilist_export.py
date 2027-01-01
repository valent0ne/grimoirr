"""Idempotent export of Grimoirr manga series to AniList PLANNING (TBR) list."""

import httpx
from pydantic import BaseModel, Field

from grimoirr.adapters.anilist import (
    ANILIST_PROVIDER,
    ANILIST_STATUS_PLANNING,
    AniListClient,
    AniListListEntry,
)
from grimoirr.db import GrimoirrRepository
from grimoirr.models import MediaType, MetadataRateLimitError, SeriesResponse, SeriesStatus
from grimoirr.sync.dedupe import (
    TbrExportItem,
    TbrSkippedItem,
    extract_title_keys,
    is_short_title_key,
    normalize_series_title,
)

__all__ = ["AniListExportResult", "AniListExportService", "TbrExportItem", "TbrSkippedItem"]


class AniListExportResult(BaseModel):
    """Summary returned after exporting Grimoirr manga to AniList PLANNING."""

    added: list[TbrExportItem] = Field(default_factory=list)
    skipped_existing: list[TbrSkippedItem] = Field(default_factory=list)
    unmatched: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    dry_run: bool = False


class AniListExportService:
    """Exports missing Grimoirr manga series to AniList PLANNING without duplicating entries."""

    def __init__(self, repo: GrimoirrRepository, client: AniListClient) -> None:
        self._repo = repo
        self._client = client

    async def export_tbr(
        self,
        *,
        user_id: int | None = None,
        status_filter: SeriesStatus | None = None,
        dry_run: bool = False,
    ) -> AniListExportResult:
        if self._client._client is not None:
            return await self._export_with_client(
                self._client,
                user_id=user_id,
                status_filter=status_filter,
                dry_run=dry_run,
            )
        async with httpx.AsyncClient(timeout=20.0) as shared_http:
            shared_client = AniListClient(
                access_token=self._client._access_token, client=shared_http
            )
            return await self._export_with_client(
                shared_client,
                user_id=user_id,
                status_filter=status_filter,
                dry_run=dry_run,
            )

    async def _export_with_client(
        self,
        client: AniListClient,
        *,
        user_id: int | None,
        status_filter: SeriesStatus | None,
        dry_run: bool,
    ) -> AniListExportResult:
        result = AniListExportResult(dry_run=dry_run)
        if not dry_run:
            viewer_id = await client.get_viewer_id()
            if user_id is not None and user_id != viewer_id:
                raise ValueError(
                    "Cannot export to another user's AniList list; "
                    "user_id must match the authenticated token."
                )
            resolved_user_id = viewer_id
        else:
            resolved_user_id = user_id if user_id is not None else await client.get_viewer_id()

        existing_entries = await client.get_all_manga_entries(resolved_user_id)

        by_id: dict[int, AniListListEntry] = {}
        by_related_id: dict[int, AniListListEntry] = {}
        by_norm_title: dict[str, AniListListEntry] = {}
        by_short_title: dict[str, AniListListEntry] = {}

        for entry in existing_entries:
            by_id[entry.media_id] = entry
            for rel_id in entry.related_manga_ids:
                by_related_id.setdefault(rel_id, entry)
            for raw_title in (*entry.titles, *entry.related_titles):
                for key in extract_title_keys(raw_title):
                    if is_short_title_key(key):
                        by_short_title.setdefault(key, entry)
                    else:
                        by_norm_title.setdefault(key, entry)

        candidates = [
            s
            for s in self._repo.list_series(media_type=MediaType.MANGA)
            if status_filter is None or s.status == status_filter
        ]

        for series in candidates:
            try:
                await self._process_series(
                    client,
                    series,
                    by_id=by_id,
                    by_related_id=by_related_id,
                    by_norm_title=by_norm_title,
                    by_short_title=by_short_title,
                    result=result,
                    dry_run=dry_run,
                )
            except MetadataRateLimitError:
                raise
            except httpx.HTTPStatusError as exc:
                result.errors.append(f"{series.title}: AniList HTTP {exc.response.status_code}")
            except (httpx.HTTPError, RuntimeError, ValueError) as exc:
                result.errors.append(f"{series.title}: {exc}")

        return result

    @staticmethod
    async def _resolve_media_id(
        client: AniListClient, series: SeriesResponse
    ) -> tuple[int | None, str | None]:
        if (
            series.external_id
            and series.external_id.strip().isdigit()
            and series.external_provider in (ANILIST_PROVIDER, None)
        ):
            return int(series.external_id.strip()), series.title

        results = await client.search_manga_with_titles(series.title)
        if not results:
            return None, None
        target_norm = normalize_series_title(series.title)
        if not target_norm:
            return None, None
        for media_id, all_titles in results:
            for candidate_title in all_titles:
                if normalize_series_title(candidate_title) == target_norm:
                    return media_id, all_titles[0]
        return None, None

    @staticmethod
    def _entry_display_title(entry: AniListListEntry) -> str:
        return entry.titles[0] if entry.titles else str(entry.media_id)

    async def _process_series(
        self,
        client: AniListClient,
        series: SeriesResponse,
        *,
        by_id: dict[int, AniListListEntry],
        by_related_id: dict[int, AniListListEntry],
        by_norm_title: dict[str, AniListListEntry],
        by_short_title: dict[str, AniListListEntry],
        result: AniListExportResult,
        dry_run: bool,
    ) -> None:
        media_id, resolved_title = await self._resolve_media_id(client, series)
        if media_id is None:
            result.unmatched.append(series.title)
            return

        if media_id in by_id:
            entry = by_id[media_id]
            result.skipped_existing.append(
                TbrSkippedItem(
                    series_id=series.id,
                    title=series.title,
                    reason=f"Already on AniList ({entry.status})",
                    matched_title=self._entry_display_title(entry),
                    matched_status=entry.status,
                )
            )
            return

        if media_id in by_related_id:
            entry = by_related_id[media_id]
            matched_title = self._entry_display_title(entry)
            result.skipped_existing.append(
                TbrSkippedItem(
                    series_id=series.id,
                    title=series.title,
                    reason=(
                        f"Already on AniList as related/alternate edition: "
                        f"{matched_title} ({entry.status})"
                    ),
                    matched_title=matched_title,
                    matched_status=entry.status,
                )
            )
            return

        title_keys = extract_title_keys(series.title)
        if resolved_title:
            title_keys |= extract_title_keys(resolved_title)
        series_full_norm = normalize_series_title(series.title)
        for key in title_keys:
            matched_entry = None
            if is_short_title_key(key):
                if key == series_full_norm and key in by_short_title:
                    matched_entry = by_short_title[key]
            elif key in by_norm_title:
                matched_entry = by_norm_title[key]
            if matched_entry is not None:
                matched_title = self._entry_display_title(matched_entry)
                result.skipped_existing.append(
                    TbrSkippedItem(
                        series_id=series.id,
                        title=series.title,
                        reason=(
                            f"Already on AniList under alternate title: "
                            f"{matched_title} ({matched_entry.status})"
                        ),
                        matched_title=matched_title,
                        matched_status=matched_entry.status,
                    )
                )
                return

        if not dry_run:
            await client.add_to_planning(media_id)

        placeholder = AniListListEntry(
            media_id=media_id,
            status=ANILIST_STATUS_PLANNING,
            titles=[resolved_title or series.title],
        )
        by_id[media_id] = placeholder
        for key in title_keys:
            if is_short_title_key(key):
                by_short_title.setdefault(key, placeholder)
            else:
                by_norm_title.setdefault(key, placeholder)

        result.added.append(
            TbrExportItem(
                series_id=series.id,
                title=series.title,
                external_id=str(media_id),
            )
        )
