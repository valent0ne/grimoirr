"""ComicVine async API client for Western comic metadata."""

import html
import re
from urllib.parse import quote, quote_plus

import httpx

from grimoirr.models import MediaType, MetadataMatch, MetadataRateLimitError

COMICVINE_BASE_URL = "https://comicvine.gamespot.com/api"
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


class _ComicVineNotFoundError(RuntimeError):
    """Raised when ComicVine returns HTTP 404 or status_code=101 (object not found)."""


class ComicVineClient:
    """Async client for ComicVine volume search."""

    def __init__(
        self,
        api_key: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self._client = client

    @staticmethod
    def scrub_secret(text: str, secret: str) -> str:
        """Redact raw and URL-encoded occurrences of an API key from error text."""
        if not secret:
            return text
        out = text
        for variant in (secret, quote_plus(secret), quote(secret, safe="")):
            if variant:
                out = out.replace(variant, "***")
        return out

    async def _get_json(self, url: str, params: dict[str, str]) -> dict:
        headers = {"User-Agent": "grimoirr/0.1"}

        async def _send(client: httpx.AsyncClient) -> dict:
            resp = await client.get(url, params=params, headers=headers)
            if resp.status_code in (420, 429):
                retry_raw = resp.headers.get("Retry-After", "")
                try:
                    retry_after = float(retry_raw)
                except ValueError:
                    retry_after = 60.0
                raise MetadataRateLimitError("ComicVine", retry_after=retry_after)
            resp.raise_for_status()
            return resp.json()

        try:
            if self._client is not None:
                data = await _send(self._client)
            else:
                async with httpx.AsyncClient(timeout=20.0) as client:
                    data = await _send(client)
        except httpx.HTTPError as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
                raise _ComicVineNotFoundError("ComicVine object not found") from None
            sanitized = self.scrub_secret(str(exc), self._api_key)
            raise RuntimeError(f"ComicVine request failed: {sanitized}") from None

        status_code = data.get("status_code")
        if status_code == 107:
            raise MetadataRateLimitError("ComicVine", retry_after=60.0)
        if status_code == 101:
            raise _ComicVineNotFoundError("ComicVine object not found")
        if status_code != 1:
            raise RuntimeError(
                f"ComicVine API error (status_code={status_code}): "
                f"{data.get('error', 'unknown error')}"
            )
        return data

    @staticmethod
    def _to_match(item: dict) -> MetadataMatch | None:
        item_id = item.get("id")
        if item_id is None or str(item_id).strip() == "":
            return None
        year_raw = item.get("start_year")
        start_year = int(year_raw) if year_raw and str(year_raw).isdigit() else None
        image = item.get("image") or {}
        publisher_obj = item.get("publisher") or {}
        publisher_name = (
            str(publisher_obj.get("name")).strip()[:120]
            if isinstance(publisher_obj, dict) and publisher_obj.get("name")
            else None
        )
        raw_synopsis = item.get("deck") or item.get("description") or ""
        synopsis = None
        if isinstance(raw_synopsis, str) and raw_synopsis.strip():
            cleaned = html.unescape(raw_synopsis)
            for _ in range(2):
                cleaned = _HTML_TAG_RE.sub(" ", cleaned)
            cleaned = _WS_RE.sub(" ", cleaned).strip()
            synopsis = cleaned[:1500] if cleaned else None
        return MetadataMatch(
            provider="comicvine",
            external_id=str(item_id),
            title=str(item.get("name", "")),
            media_type=MediaType.COMICS,
            year=start_year,
            volume_count=None,
            cover_url=image.get("medium_url"),
            synopsis=synopsis,
            publisher=publisher_name,
            start_year=start_year,
        )

    async def get_volume_by_id(self, volume_id: str) -> MetadataMatch | None:
        vid = str(volume_id).strip()
        if not vid.isdigit():
            return None
        params = {
            "api_key": self._api_key,
            "format": "json",
            "field_list": "id,name,start_year,count_of_issues,image,deck,description,publisher",
        }
        try:
            data = await self._get_json(f"{COMICVINE_BASE_URL}/volume/4050-{vid}/", params)
        except _ComicVineNotFoundError:
            return None
        item = data.get("results")
        if not isinstance(item, dict):
            return None
        return self._to_match(item)

    async def search_volumes(self, query: str, limit: int = 10) -> list[MetadataMatch]:
        params = {
            "api_key": self._api_key,
            "format": "json",
            "query": query,
            "resources": "volume",
            "limit": str(limit),
            "field_list": "id,name,start_year,count_of_issues,image,deck,description,publisher",
        }
        data = await self._get_json(f"{COMICVINE_BASE_URL}/search/", params)
        results = data.get("results") or []
        return [m for item in results if isinstance(item, dict) and (m := self._to_match(item))]
