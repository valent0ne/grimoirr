"""AniList GraphQL async client for manga metadata and wanted-list sync."""

import httpx

from grimoirr.models import MediaType, MetadataMatch

ANILIST_GRAPHQL_URL = "https://graphql.anilist.co"

_SEARCH_QUERY = """
query ($search: String!) {
  Page(perPage: 10) {
    media(search: $search, type: MANGA, sort: SEARCH_MATCH) {
      id
      status
      volumes
      title { english romaji native }
      startDate { year }
      coverImage { large }
    }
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
          status
          volumes
          title { english romaji native }
          startDate { year }
          coverImage { large }
        }
      }
    }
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
        return [self._to_match(item) for item in media_items]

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
                mid = str(media.get("id", ""))
                if not mid or mid in seen_ids:
                    continue
                seen_ids.add(mid)
                matches.append(self._to_match(media))
        return matches

    async def _gql(self, query: str, variables: dict[str, object]) -> dict:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        payload = {"query": query, "variables": variables}
        if self._client is not None:
            resp = await self._client.post(ANILIST_GRAPHQL_URL, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        else:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(ANILIST_GRAPHQL_URL, json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()
        if data.get("errors"):
            raise RuntimeError(f"AniList GraphQL error: {data['errors']}")
        return data

    @staticmethod
    def _to_match(item: dict) -> MetadataMatch:
        title_obj = item.get("title") or {}
        title = str(
            title_obj.get("english") or title_obj.get("romaji") or title_obj.get("native") or ""
        )
        start_date = item.get("startDate") or {}
        cover = item.get("coverImage") or {}
        return MetadataMatch(
            provider="anilist",
            external_id=str(item["id"]),
            title=title,
            media_type=MediaType.MANGA,
            year=start_date.get("year"),
            volume_count=item.get("volumes"),
            status=item.get("status"),
            cover_url=cover.get("large"),
        )
