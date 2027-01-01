"""Idempotent, deduped Goodreads to-read CSV export service."""

from pydantic import BaseModel, Field

from grimoirr.adapters.goodreads import (
    GOODREADS_IMPORT_URL,
    GoodreadsBook,
    GoodreadsClient,
)
from grimoirr.db import GrimoirrRepository
from grimoirr.models import MediaType, SeriesResponse, SeriesStatus
from grimoirr.sync.anilist_export import TbrExportItem, TbrSkippedItem
from grimoirr.sync.dedupe import (
    authors_overlap,
    extract_goodreads_series_name,
    extract_title_keys,
    is_short_title_key,
)


class GoodreadsExportResult(BaseModel):
    """Summary and generated CSV payload for Goodreads to-read import."""

    exported: list[TbrExportItem] = Field(default_factory=list)
    skipped_existing: list[TbrSkippedItem] = Field(default_factory=list)
    goodreads_library_count: int = 0
    csv_content: str = ""
    import_url: str = GOODREADS_IMPORT_URL


class GoodreadsExportService:
    """Builds a deduplicated Goodreads to-read CSV skipping any already-tracked editions."""

    def __init__(self, repo: GrimoirrRepository, client: GoodreadsClient) -> None:
        self._repo = repo
        self._client = client

    async def export_tbr_csv(
        self,
        *,
        user_id: str | None = None,
        rss_key: str | None = None,
        existing_csv: str | None = None,
        media_types: list[MediaType] | None = None,
        status_filter: SeriesStatus | None = None,
    ) -> GoodreadsExportResult:
        library_books: list[GoodreadsBook] = []
        if user_id and user_id.strip():
            library_books.extend(
                await self._client.fetch_rss_library(user_id.strip(), rss_key=rss_key)
            )
        if existing_csv and existing_csv.strip():
            library_books.extend(GoodreadsClient.parse_export_csv(existing_csv))

        title_index: dict[str, list[tuple[GoodreadsBook, str | None]]] = {}
        for book in library_books:
            gr_series = extract_goodreads_series_name(book.title)
            for key in extract_title_keys(book.title):
                title_index.setdefault(key, []).append((book, gr_series))

        allowed_types = set(media_types or [MediaType.COMICS])
        candidates = [
            s
            for s in self._repo.list_series()
            if s.media_type in allowed_types
            and (status_filter is None or s.status == status_filter)
        ]

        to_export: list[SeriesResponse] = []
        skipped: list[TbrSkippedItem] = []

        for series in candidates:
            matched_book = self._find_existing_match(series, title_index)
            if matched_book is not None:
                skipped.append(
                    TbrSkippedItem(
                        series_id=series.id,
                        title=series.title,
                        reason=f"Already on Goodreads ({matched_book.shelf})",
                        matched_title=matched_book.title,
                        matched_status=matched_book.shelf,
                    )
                )
                continue
            to_export.append(series)

        csv_content = GoodreadsClient.build_tbr_csv(to_export) if to_export else ""
        return GoodreadsExportResult(
            exported=[
                TbrExportItem(
                    series_id=s.id,
                    title=s.title,
                    external_id=s.external_id,
                )
                for s in to_export
            ],
            skipped_existing=skipped,
            goodreads_library_count=len(library_books),
            csv_content=csv_content,
            import_url=GOODREADS_IMPORT_URL,
        )

    @staticmethod
    def _find_existing_match(
        series: SeriesResponse,
        title_index: dict[str, list[tuple[GoodreadsBook, str | None]]],
    ) -> GoodreadsBook | None:
        for key in extract_title_keys(series.title):
            entries = title_index.get(key)
            if not entries:
                continue
            if not is_short_title_key(key):
                return entries[0][0]
            for book, gr_series in entries:
                if gr_series == key:
                    return book
                if authors_overlap(series.authors, book.author):
                    return book
                if not series.authors or not book.author:
                    return book
        return None
