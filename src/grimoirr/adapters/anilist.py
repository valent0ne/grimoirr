"""AniList GraphQL async client for manga metadata and wanted-list sync."""

import html
import re
import time

import httpx
from pydantic import BaseModel, Field

from grimoirr.models import MediaType, MetadataMatch, MetadataRateLimitError

ANILIST_GRAPHQL_URL = "https://graphql.anilist.co"
ANILIST_PROVIDER = "anilist"
ANILIST_MEDIA_TYPE_MANGA = "MANGA"
ANILIST_STATUS_PLANNING = "PLANNING"
ANILIST_STATUS_UNKNOWN = "UNKNOWN"
ANILIST_RELATED_EDITION_TYPES: frozenset[str] = frozenset(
    {"ALTERNATIVE", "ADAPTATION", "PARENT", "COMPILATION", "CONTAINS", "OTHER"}
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_AUTHOR_ROLE_KEYS = ("story", "art", "original creator", "author", "writer")


class AniListListEntry(BaseModel):
    """Existing AniList user manga list entry with titles and related editions."""

    media_id: int
    status: str
    format: str | None = None
    titles: list[str] = Field(default_factory=list)
    related_manga_ids: set[int] = Field(default_factory=set)
    related_titles: list[str] = Field(default_factory=list)

_SEARCH_QUERY = """
query ($search: String!) {
  Page(perPage: 10) {
    media(search: $search, type: MANGA, format_in: [MANGA, ONE_SHOT], sort: SEARCH_MATCH) {
      id
      status
      volumes
      title { english romaji native }
      synonyms
      startDate { year }
      endDate { year }
      description(asHtml: false)
      genres
      staff(perPage: 6, sort: RELEVANCE) {
        edges { role node { name { full } } }
      }
      coverImage { large }
    }
  }
}
"""

_BY_ID_QUERY = """
query ($id: Int!) {
  Media(id: $id, type: MANGA) {
    id
    status
    volumes
    title { english romaji native }
    startDate { year }
    endDate { year }
    description(asHtml: false)
    genres
    staff(perPage: 6, sort: RELEVANCE) {
      edges { role node { name { full } } }
    }
    coverImage { large }
  }
}
"""

_WANTED_QUERY = """
query ($userId: Int!, $statuses: [MediaListStatus]) {
  MediaListCollection(userId: $userId, type: MANGA, status_in: $statuses) {
    lists {
      entries {
        status
        media {
          id
          format
          status
          volumes
          title { english romaji native }
          startDate { year }
          endDate { year }
          description(asHtml: false)
          genres
          staff(perPage: 6, sort: RELEVANCE) {
            edges { role node { name { full } } }
          }
          coverImage { large }
        }
      }
    }
  }
}
"""


_VIEWER_QUERY = """
query {
  Viewer {
    id
  }
}
"""

_ALL_MANGA_ENTRIES_QUERY = """
query ($userId: Int!) {
  MediaListCollection(userId: $userId, type: MANGA) {
    lists {
      entries {
        status
        media {
          id
          format
          title { english romaji native }
          synonyms
          relations {
            edges {
              relationType
              node {
                id
                type
                format
                title { english romaji native }
              }
            }
          }
        }
      }
    }
  }
}
"""

_SAVE_PLANNING_MUTATION = """
mutation ($mediaId: Int!) {
  SaveMediaListEntry(mediaId: $mediaId, status: PLANNING) {
    id
    status
  }
}
"""


class AniListClient:
    """Async AniList GraphQL client."""

    def __init__(
        self,
        access_token: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._access_token = access_token
        self._client = client

    async def search_manga(self, query: str) -> list[MetadataMatch]:
        data = await self._gql(_SEARCH_QUERY, {"search": query})
        media_items = ((data.get("data") or {}).get("Page") or {}).get("media") or []
        return [m for item in media_items if (m := self._to_match(item)) is not None]

    async def search_manga_with_titles(self, query: str) -> list[tuple[int, list[str]]]:
        """Search AniList manga returning (media_id, all titles + synonyms)."""
        data = await self._gql(_SEARCH_QUERY, {"search": query})
        media_items = ((data.get("data") or {}).get("Page") or {}).get("media") or []
        results: list[tuple[int, list[str]]] = []
        for item in media_items:
            mid = item.get("id")
            if not isinstance(mid, int):
                continue
            titles = self._collect_titles(item.get("title"), item.get("synonyms"))
            if titles:
                results.append((mid, titles))
        return results

    async def get_manga_by_id(self, media_id: int) -> MetadataMatch | None:
        try:
            data = await self._gql(_BY_ID_QUERY, {"id": media_id})
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        except RuntimeError as exc:
            if "'status': 404" in str(exc) or '"status": 404' in str(exc):
                return None
            raise
        item = (data.get("data") or {}).get("Media")
        if not isinstance(item, dict):
            return None
        return self._to_match(item)

    async def get_wanted_manga(
        self,
        user_id: int,
        statuses: tuple[str, ...] = ("PLANNING", "CURRENT"),
    ) -> list[MetadataMatch]:
        data = await self._gql(_WANTED_QUERY, {"userId": user_id, "statuses": list(statuses)})
        lists = (
            ((data.get("data") or {}).get("MediaListCollection") or {}).get("lists") or []
        )
        matches: list[MetadataMatch] = []
        seen_ids: set[str] = set()
        for lst in lists:
            for entry in (lst.get("entries") or []):
                media = entry.get("media") or {}
                if media.get("format") not in (None, "MANGA", "ONE_SHOT"):
                    continue
                mid = str(media.get("id", ""))
                if not mid or mid in seen_ids:
                    continue
                seen_ids.add(mid)
                m = self._to_match(media)
                if m is not None:
                    matches.append(m)
        return matches

    async def get_viewer_id(self) -> int:
        if not self._access_token:
            raise ValueError("AniList token is required to resolve the authenticated user ID.")
        data = await self._gql(_VIEWER_QUERY, {})
        viewer = (data.get("data") or {}).get("Viewer") or {}
        vid = viewer.get("id")
        if not isinstance(vid, int):
            raise RuntimeError("AniList Viewer response did not include a numeric user ID.")
        return vid

    async def get_all_manga_entries(self, user_id: int) -> list[AniListListEntry]:
        data = await self._gql(_ALL_MANGA_ENTRIES_QUERY, {"userId": user_id})
        lists = (
            ((data.get("data") or {}).get("MediaListCollection") or {}).get("lists") or []
        )
        entries: list[AniListListEntry] = []
        seen_ids: set[int] = set()
        for lst in lists:
            for raw_entry in (lst.get("entries") or []):
                media = raw_entry.get("media") or {}
                mid = media.get("id")
                if not isinstance(mid, int) or mid in seen_ids:
                    continue
                seen_ids.add(mid)
                status_val = str(raw_entry.get("status") or ANILIST_STATUS_UNKNOWN)
                titles = self._collect_titles(media.get("title"), media.get("synonyms"))
                related_ids: set[int] = set()
                related_titles: list[str] = []
                rel_edges = ((media.get("relations") or {}).get("edges")) or []
                for edge in rel_edges:
                    rel_type = str(edge.get("relationType") or "")
                    node = edge.get("node") or {}
                    if rel_type not in ANILIST_RELATED_EDITION_TYPES:
                        continue
                    if node.get("type") != ANILIST_MEDIA_TYPE_MANGA:
                        continue
                    nid = node.get("id")
                    if isinstance(nid, int):
                        related_ids.add(nid)
                    related_titles.extend(self._collect_titles(node.get("title"), None))
                entries.append(
                    AniListListEntry(
                        media_id=mid,
                        status=status_val,
                        format=media.get("format"),
                        titles=titles,
                        related_manga_ids=related_ids,
                        related_titles=related_titles,
                    )
                )
        return entries

    async def add_to_planning(self, media_id: int) -> int:
        if not self._access_token:
            raise ValueError("AniList token is required to add entries to PLANNING.")
        data = await self._gql(_SAVE_PLANNING_MUTATION, {"mediaId": media_id})
        saved = (data.get("data") or {}).get("SaveMediaListEntry") or {}
        entry_id = saved.get("id")
        if not isinstance(entry_id, int):
            raise RuntimeError("AniList SaveMediaListEntry did not return an entry ID.")
        return entry_id

    @staticmethod
    def _collect_titles(title_obj: object, synonyms: object) -> list[str]:
        collected: list[str] = []
        seen: set[str] = set()
        if isinstance(title_obj, dict):
            for key in ("english", "romaji", "native"):
                val = title_obj.get(key)
                if isinstance(val, str):
                    cleaned = val.strip()
                    if cleaned and cleaned not in seen:
                        seen.add(cleaned)
                        collected.append(cleaned)
        if isinstance(synonyms, list):
            for val in synonyms:
                if isinstance(val, str):
                    cleaned = val.strip()
                    if cleaned and cleaned not in seen:
                        seen.add(cleaned)
                        collected.append(cleaned)
        return collected

    @staticmethod
    def _parse_retry_after(headers: httpx.Headers) -> float:
        retry_raw = headers.get("Retry-After", "")
        try:
            return max(1.0, float(retry_raw))
        except ValueError:
            pass
        reset_raw = headers.get("X-RateLimit-Reset", "")
        try:
            reset_ts = float(reset_raw)
            return max(5.0, reset_ts - time.time())
        except ValueError:
            return 60.0

    async def _gql(self, query: str, variables: dict[str, object]) -> dict:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        payload = {"query": query, "variables": variables}

        async def _send(client: httpx.AsyncClient) -> tuple[dict, httpx.Headers]:
            resp = await client.post(ANILIST_GRAPHQL_URL, json=payload, headers=headers)
            if resp.status_code == 429:
                raise MetadataRateLimitError(
                    "AniList", retry_after=self._parse_retry_after(resp.headers)
                )
            resp.raise_for_status()
            return resp.json(), resp.headers

        if self._client is not None:
            data, resp_headers = await _send(self._client)
        else:
            async with httpx.AsyncClient(timeout=20.0) as client:
                data, resp_headers = await _send(client)
        if data.get("errors"):
            if any(
                isinstance(err, dict) and err.get("status") == 429
                for err in data["errors"]
            ):
                raise MetadataRateLimitError(
                    "AniList", retry_after=self._parse_retry_after(resp_headers)
                )
            raise RuntimeError(f"AniList GraphQL error: {data['errors']}")
        return data

    @staticmethod
    def _clean_synopsis(raw: object) -> str | None:
        if not raw or not isinstance(raw, str):
            return None
        text = html.unescape(raw)
        for _ in range(2):
            text = _HTML_TAG_RE.sub(" ", text)
        text = _WS_RE.sub(" ", text).strip()
        return text[:1500] if text else None

    @staticmethod
    def _extract_authors(item: dict) -> str | None:
        edges = ((item.get("staff") or {}).get("edges")) or []
        preferred: list[str] = []
        fallback: list[str] = []
        seen: set[str] = set()
        for edge in edges:
            name = ((edge.get("node") or {}).get("name") or {}).get("full")
            if not name or not isinstance(name, str):
                continue
            cleaned = name.strip()
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            role = str(edge.get("role") or "").lower()
            if any(k in role for k in _AUTHOR_ROLE_KEYS):
                preferred.append(cleaned)
            fallback.append(cleaned)
        picked = preferred[:3] if preferred else fallback[:3]
        return ", ".join(picked) if picked else None

    @staticmethod
    def _to_match(item: dict) -> MetadataMatch | None:
        item_id = item.get("id")
        if item_id is None or str(item_id).strip() == "":
            return None
        title_obj = item.get("title") or {}
        title = str(
            title_obj.get("english") or title_obj.get("romaji") or title_obj.get("native") or ""
        )
        start_date = item.get("startDate") or {}
        end_date = item.get("endDate") or {}
        cover = item.get("coverImage") or {}
        raw_genres = item.get("genres") or []
        genres = ", ".join(str(g) for g in raw_genres[:6] if g) or None
        start_year = start_date.get("year")
        end_year = end_date.get("year")
        pub_status = item.get("status")
        return MetadataMatch(
            provider="anilist",
            external_id=str(item_id),
            title=title,
            media_type=MediaType.MANGA,
            year=start_year,
            volume_count=item.get("volumes"),
            status=pub_status,
            cover_url=cover.get("large"),
            synopsis=AniListClient._clean_synopsis(item.get("description")),
            authors=AniListClient._extract_authors(item),
            start_year=start_year,
            end_year=end_year,
            publication_status=pub_status,
            genres=genres,
        )
