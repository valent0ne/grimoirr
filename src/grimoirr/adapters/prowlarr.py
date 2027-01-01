"""Prowlarr async search and grab client."""

from collections.abc import Sequence

import httpx

from grimoirr.models import MediaType, ReleaseCandidate, ReleaseProtocol

PROWLARR_COMICS_CATEGORIES: tuple[int, ...] = (7030,)
PROWLARR_MANGA_CATEGORIES: tuple[int, ...] = (7030, 7000)

_BOOKS_CAT_MIN = 7000
_BOOKS_CAT_MAX = 7999
_NON_BOOK_CAT_MIN = 1000
_NON_BOOK_CAT_MAX = 6999
_OTHER_CAT_MIN = 8000
_OTHER_CAT_MAX = 8999
_CUSTOM_CAT_MIN = 100000


def _extract_category_ids(raw_categories: object) -> list[int]:
    if not isinstance(raw_categories, list):
        return []
    ids: list[int] = []
    for cat in raw_categories:
        raw_id = cat.get("id") if isinstance(cat, dict) else cat
        if isinstance(raw_id, int):
            ids.append(raw_id)
        elif isinstance(raw_id, str) and raw_id.isdigit():
            ids.append(int(raw_id))
    return ids


def _is_non_book_only_categories(cat_ids: list[int]) -> bool:
    std_ids = [cid for cid in cat_ids if cid < _CUSTOM_CAT_MIN]
    if not std_ids:
        return False
    has_book_or_other = any(
        (_BOOKS_CAT_MIN <= cid <= _BOOKS_CAT_MAX)
        or (_OTHER_CAT_MIN <= cid <= _OTHER_CAT_MAX)
        for cid in std_ids
    )
    if has_book_or_other:
        return False
    return all(_NON_BOOK_CAT_MIN <= cid <= _NON_BOOK_CAT_MAX for cid in std_ids)


class ProwlarrClient:
    """Client for Prowlarr v1 search and release grab endpoints."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._headers = {"X-Api-Key": api_key}
        self._client = client

    @staticmethod
    def categories_for_media_type(media_type: MediaType) -> tuple[int, ...]:
        return (
            PROWLARR_MANGA_CATEGORIES
            if media_type == MediaType.MANGA
            else PROWLARR_COMICS_CATEGORIES
        )

    async def search(
        self,
        query: str,
        indexer_ids: Sequence[int] | None = None,
        categories: Sequence[int] | None = None,
        limit: int = 50,
    ) -> list[ReleaseCandidate]:
        params: list[tuple[str, str]] = [
            ("query", query),
            ("type", "search"),
            ("limit", str(limit)),
        ]
        if indexer_ids:
            params.extend(("indexerIds", str(iid)) for iid in indexer_ids)
        if categories:
            params.extend(("categories", str(cid)) for cid in categories)

        async with self._use_client() as client:
            resp = await client.get(
                f"{self._base_url}/api/v1/search",
                params=params,
                headers=self._headers,
            )
            resp.raise_for_status()
            items = resp.json()

        candidates: list[ReleaseCandidate] = []
        for item in items:
            proto_raw = str(item.get("protocol", "")).lower()
            if proto_raw == ReleaseProtocol.USENET.value:
                protocol = ReleaseProtocol.USENET
            elif proto_raw == ReleaseProtocol.TORRENT.value:
                protocol = ReleaseProtocol.TORRENT
            else:
                continue
            cat_ids = _extract_category_ids(item.get("categories"))
            if _is_non_book_only_categories(cat_ids):
                continue
            candidates.append(
                ReleaseCandidate(
                    title=str(item.get("title", "")),
                    protocol=protocol,
                    indexer_id=item.get("indexerId"),
                    guid=item.get("guid"),
                    size_bytes=int(item.get("size") or 0),
                    seeders=item.get("seeders"),
                    download_url=item.get("downloadUrl"),
                )
            )
        return candidates

    async def grab(self, candidate: ReleaseCandidate) -> None:
        if candidate.guid is None or candidate.indexer_id is None:
            raise ValueError("Candidate must include guid and indexer_id to grab via Prowlarr.")
        payload = {"guid": candidate.guid, "indexerId": candidate.indexer_id}
        async with self._use_client() as client:
            resp = await client.post(
                f"{self._base_url}/api/v1/search",
                json=payload,
                headers=self._headers,
            )
            resp.raise_for_status()

    def _use_client(self) -> "_ClientContext":
        return _ClientContext(self._client)


class _ClientContext:
    def __init__(self, existing: httpx.AsyncClient | None) -> None:
        self._existing = existing
        self._created: httpx.AsyncClient | None = None

    async def __aenter__(self) -> httpx.AsyncClient:
        if self._existing is not None:
            return self._existing
        self._created = httpx.AsyncClient(timeout=30.0)
        return self._created

    async def __aexit__(self, *_args: object) -> None:
        if self._created is not None:
            await self._created.aclose()
