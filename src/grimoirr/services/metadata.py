"""Metadata lookup, application, and rate-limited background refresh service."""

from __future__ import annotations

import asyncio
import logging
import unicodedata
from collections import deque
from typing import TYPE_CHECKING, Any

import httpx

from grimoirr.adapters.anilist import AniListClient
from grimoirr.adapters.comicvine import ComicVineClient
from grimoirr.db import GrimoirrRepository
from grimoirr.models import (
    MediaType,
    MetadataMatch,
    MetadataRateLimitError,
    SeriesResponse,
    SeriesUpdate,
)

if TYPE_CHECKING:
    from grimoirr.config import GrimoirrSettings

logger = logging.getLogger(__name__)


class MetadataProviderUnavailableError(RuntimeError):
    """Raised when the required metadata provider API key is not configured."""


class MetadataRefreshService:
    """Fetches, applies, and queues rate-limited AniList / ComicVine metadata refreshes."""

    @staticmethod
    def title_search_variants(title: str) -> list[str]:
        """Generate up to 4 normalized search query variants for a series title."""
        variants: list[str] = []

        def add(val: str) -> None:
            cleaned = " ".join(val.split()).strip()
            if cleaned and cleaned not in variants and len(variants) < 4:
                variants.append(cleaned)

        add(title)
        diacritic_stripped = "".join(
            ch for ch in unicodedata.normalize("NFKD", title) if unicodedata.category(ch) != "Mn"
        )
        add(diacritic_stripped)
        if " - " in diacritic_stripped:
            add(diacritic_stripped.replace(" - ", ": "))
            add(diacritic_stripped.replace(" - ", " "))
            add(diacritic_stripped.split(" - ", 1)[0])
        return variants

    @classmethod
    async def fetch_matches(
        cls,
        cfg: GrimoirrSettings,
        series: SeriesResponse,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> list[MetadataMatch]:
        """Fetch matching metadata records from AniList (manga) or ComicVine (comics)."""
        if series.media_type == MediaType.MANGA:
            token = cfg.anilist_token.get_secret_value() if cfg.anilist_token else None
            al = AniListClient(access_token=token, client=client)
            if series.external_id and series.external_id.isdigit():
                direct = await al.get_manga_by_id(int(series.external_id))
                if direct is not None:
                    return [direct]
            for query in cls.title_search_variants(series.title):
                matches = await al.search_manga(query)
                if matches:
                    return matches
            return []
        if not cfg.comicvine_api_key:
            raise MetadataProviderUnavailableError("ComicVine API key is not configured.")
        cv = ComicVineClient(cfg.comicvine_api_key.get_secret_value(), client=client)
        if series.external_id and series.external_id.isdigit():
            direct = await cv.get_volume_by_id(series.external_id)
            if direct is not None:
                return [direct]
        for query in cls.title_search_variants(series.title):
            matches = await cv.search_volumes(query)
            if matches:
                return matches
        return []

    @staticmethod
    def apply_match(
        repo: GrimoirrRepository, series_id: int, matches: list[MetadataMatch]
    ) -> SeriesResponse:
        """Apply the best matching metadata record onto a tracked series."""
        series = repo.get_series(series_id)
        if series is None:
            raise LookupError(f"Series not found: {series_id}")
        if not matches:
            raise LookupError(f"No metadata match found for '{series.title}'.")
        if series.external_id:
            chosen = next((m for m in matches if m.external_id == series.external_id), None)
            if chosen is None:
                raise LookupError(
                    f"Linked metadata ID '{series.external_id}' not found in search results."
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
            raise LookupError(f"Series not found: {series.id}")
        return updated

    @classmethod
    async def refresh_once(
        cls,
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
                matches = await cls.fetch_matches(cfg, series, client=client)
                return cls.apply_match(repo, series.id, matches), False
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
            except (LookupError, MetadataProviderUnavailableError) as exc:
                logger.warning(
                    "Metadata refresh skipped for '%s' (id=%d): %s",
                    series.title,
                    series.id,
                    exc,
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

    @classmethod
    def enqueue(
        cls,
        app_state: Any,
        repo: GrimoirrRepository,
        cfg: GrimoirrSettings,
        ids: list[int],
    ) -> int:
        """Enqueue series IDs for background metadata refresh and start drainer if idle."""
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
                cls.drain_queue(app_state, repo, cfg)
            )
        return added

    @classmethod
    async def drain_queue(
        cls,
        app_state: Any,
        repo: GrimoirrRepository,
        cfg: GrimoirrSettings,
    ) -> None:
        """Process queued metadata refreshes sequentially with pacing and backoff."""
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
                    updated, was_rate_limited = await cls.refresh_once(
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
