"""ComicVine async API client for Western comic metadata."""

import html
import re
from urllib.parse import quote, quote_plus

import httpx

from grimoirr.models import MediaType, MetadataMatch, MetadataRateLimitError

COMICVINE_BASE_URL = "https://comicvine.gamespot.com/api"
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _scrub_secret(text: str, secret: str) -> str:
    if not secret:
        return text
    out = text
    for variant in (secret, quote_plus(secret), quote(secret, safe="")):
        if variant:
            out = out.replace(variant, "***")
    return out


class ComicVineClient:
    """Async client for ComicVine volume search."""

    def __init__(
        self,
        api_key: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self._client = client

    async def search_volumes(self, query: str, limit: int = 10) -> list[MetadataMatch]:
        params = {
            "api_key": self._api_key,
            "format": "json",
            "query": query,
            "resources": "volume",
            "limit": str(limit),
            "field_list": "id,name,start_year,count_of_issues,image,deck,description,publisher",
        }
        headers = {"User-Agent": "grimoirr/0.1"}
        url = f"{COMICVINE_BASE_URL}/search/"
        try:
            if self._client is not None:
                resp = await self._client.get(url, params=params, headers=headers)
                if resp.status_code == 429:
                    retry_raw = resp.headers.get("Retry-After", "")
                    try:
                        retry_after = float(retry_raw)
                    except ValueError:
                        retry_after = 60.0
                    raise MetadataRateLimitError("ComicVine", retry_after=retry_after)
                resp.raise_for_status()
                data = resp.json()
            else:
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.get(url, params=params, headers=headers)
                    if resp.status_code == 429:
                        retry_raw = resp.headers.get("Retry-After", "")
                        try:
                            retry_after = float(retry_raw)
                        except ValueError:
                            retry_after = 60.0
                        raise MetadataRateLimitError("ComicVine", retry_after=retry_after)
                    resp.raise_for_status()
                    data = resp.json()
        except httpx.HTTPError as exc:
            sanitized = _scrub_secret(str(exc), self._api_key)
            raise RuntimeError(f"ComicVine request failed: {sanitized}") from None

        if data.get("status_code") != 1:
            raise RuntimeError(
                f"ComicVine API error (status_code={data.get('status_code')}): "
                f"{data.get('error', 'unknown error')}"
            )
        results = data.get("results", [])
        matches: list[MetadataMatch] = []
        for item in results:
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
            matches.append(
                MetadataMatch(
                    provider="comicvine",
                    external_id=str(item["id"]),
                    title=str(item.get("name", "")),
                    media_type=MediaType.COMICS,
                    year=start_year,
                    volume_count=None,
                    cover_url=image.get("medium_url"),
                    synopsis=synopsis,
                    publisher=publisher_name,
                    start_year=start_year,
                )
            )
        return matches
