"""Idempotent export of Grimoirr manga series to AniList PLANNING (TBR) list."""

import httpx
from pydantic import BaseModel, Field

from grimoirr.adapters.anilist import AniListClient, AniListListEntry
from grimoirr.db import GrimoirrRepository
from grimoirr.models import MediaType, MetadataRateLimitError, SeriesResponse, SeriesStatus
from grimoirr.sync.dedupe import extract_title_keys, normalize_series_title


class TbrExportItem(BaseModel):
    """A series exported (or queued for export) to a tracker TBR list."""

    series_id: int
    title: str
    external_id: str | None = None


class TbrSkippedItem(BaseModel):
    """A series skipped during TBR export because it already exists."""

    series_id: int
    title: str
    reason: str
    matched_title: str | None = None
    matched_status: str | None = None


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
        result = AniListExportResult(dry_run=dry_run)
        resolved_user_id = user_id if user_id is not None else await self._client.get_viewer_id()
        existing_entries = await self._client.get_all_manga_entries(resolved_user_id)

        by_id: dict[int, AniListListEntry] = {}
        by_related_id: dict[int, AniListListEntry] = {}
        by_norm_title: dict[str, AniListListEntry] = {}

        for entry in existing_entries:
            by_id[entry.media_id] = entry
            for rel_id in entry.related_manga_ids:
                by_related_id.setdefault(rel_id, entry)
            for raw_title in (*entry.titles, *entry.related_titles):
                for key in extract_title_keys(raw_title):
                    by_norm_title.setdefault(key, entry)

        candidates = [
            s
            for s in self._repo.list_series(media_type=MediaType.MANGA)
            if status_filter is None or s.status == status_filter
        ]

        for series in candidates:
            try:
                await self._process_series(
                    series,
                    by_id=by_id,
                    by_related_id=by_related_id,
                    by_norm_title=by_norm_title,
                    result=result,
                    dry_run=dry_run,
                )
            except MetadataRateLimitError:
                raise
            except (httpx.HTTPError, RuntimeError, ValueError) as exc:
                result.errors.append(f"{series.title}: {exc}")

        return result

    async def _resolve_media_id(self, series: SeriesResponse) -> tuple[int | None, str | None]:
        if (
            series.external_id
            and series.external_id.strip().isdigit()
            and series.external_provider in ("anilist", None)
        ):
            return int(series.external_id.strip()), series.title

        matches = await self._client.search_manga(series.title)
        if not matches:
            return None, None
        target_norm = normalize_series_title(series.title)
        for match in matches:
            if normalize_series_title(match.title) == target_norm and match.external_id.isdigit():
                return int(match.external_id), match.title
        best = matches[0]
        if best.external_id.isdigit():
            return int(best.external_id), best.title
        return None, None

    @staticmethod
    def _entry_display_title(entry: AniListListEntry) -> str:
        return entry.titles[0] if entry.titles else str(entry.media_id)

    async def _process_series(
        self,
        series: SeriesResponse,
        *,
        by_id: dict[int, AniListListEntry],
        by_related_id: dict[int, AniListListEntry],
        by_norm_title: dict[str, AniListListEntry],
        result: AniListExportResult,
        dry_run: bool,
    ) -> None:
        media_id, resolved_title = await self._resolve_media_id(series)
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
        for key in title_keys:
            if key in by_norm_title:
                entry = by_norm_title[key]
                matched_title = self._entry_display_title(entry)
                result.skipped_existing.append(
                    TbrSkippedItem(
                        series_id=series.id,
                        title=series.title,
                        reason=(
                            f"Already on AniList under alternate title: "
                            f"{matched_title} ({entry.status})"
                        ),
                        matched_title=matched_title,
                        matched_status=entry.status,
                    )
                )
                return

        if not dry_run:
            await self._client.add_to_planning(media_id)

        placeholder = AniListListEntry(
            media_id=media_id,
            status="PLANNING",
            titles=[resolved_title or series.title],
        )
        by_id[media_id] = placeholder
        for key in title_keys:
            by_norm_title.setdefault(key, placeholder)

        result.added.append(
            TbrExportItem(
                series_id=series.id,
                title=series.title,
                external_id=str(media_id),
            )
        )
