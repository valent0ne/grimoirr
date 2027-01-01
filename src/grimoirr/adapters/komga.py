"""Komga async REST API client."""

from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlparse

import httpx
from pydantic import BaseModel

from grimoirr.models import MediaType


class KomgaLibrary(BaseModel):
    id: str
    name: str
    root: str = ""


class KomgaSeries(BaseModel):
    id: str
    name: str
    library_id: str
    books_count: int = 0


class KomgaClient:
    """Async client for Komga library listing and scan triggers."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._headers = {"X-API-Key": api_key}
        self._client = client

    async def list_libraries(self) -> list[KomgaLibrary]:
        data = await self._get("/api/v1/libraries")
        return [
            KomgaLibrary(
                id=str(item["id"]),
                name=str(item.get("name", "")),
                root=str(item.get("root", "")),
            )
            for item in data
        ]

    async def list_series(self, library_id: str | None = None) -> list[KomgaSeries]:
        params = {"unpaged": "true"}
        if library_id:
            params["library_id"] = library_id
        data = await self._get("/api/v1/series", params=params)
        content = data.get("content", []) if isinstance(data, dict) else data
        return [
            KomgaSeries(
                id=str(item["id"]),
                name=str(item.get("name", "")),
                library_id=str(item.get("libraryId", "")),
                books_count=int(item.get("booksCount", 0)),
            )
            for item in content
        ]

    async def scan_library(self, library_id: str) -> None:
        encoded_id = quote(library_id, safe="")
        url = f"{self._base_url}/api/v1/libraries/{encoded_id}/scan"
        if self._client is not None:
            resp = await self._client.post(url, headers=self._headers)
            resp.raise_for_status()
            return
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, headers=self._headers)
            resp.raise_for_status()

    async def resolve_series_link(
        self,
        *,
        title: str,
        folder_name: str | None,
        media_type: MediaType,
        media_root: Path,
        public_base_url: str | None = None,
    ) -> tuple[str, str, str] | None:
        """Resolve (url, komga_series_id, komga_series_name) for a tracked series."""
        from grimoirr.sync.dedupe import normalize_series_title

        libs = await self.list_libraries()
        target_libs = [
            lib
            for lib in libs
            if self.matches_library(lib.name, lib.root, media_type, media_root)
        ] or libs
        all_series: list[KomgaSeries] = []
        for lib in target_libs:
            all_series.extend(await self.list_series(library_id=lib.id))

        candidates_raw = [folder_name, title]
        candidates_lower = {c.strip().casefold() for c in candidates_raw if c and c.strip()}
        candidates_norm = {normalize_series_title(c) for c in candidates_raw if c and c.strip()}
        candidates_norm.discard("")

        matched = next(
            (ks for ks in all_series if ks.name.strip().casefold() in candidates_lower),
            None,
        )
        if matched is None and candidates_norm:
            matched = next(
                (ks for ks in all_series if normalize_series_title(ks.name) in candidates_norm),
                None,
            )
        if matched is None:
            return None

        raw_base = (public_base_url or self._base_url).rstrip("/")
        parsed = urlparse(raw_base)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            return None
        return (f"{raw_base}/series/{quote(matched.id, safe='')}", matched.id, matched.name)

    @staticmethod
    def matches_library(
        lib_name: str, lib_root: str, media_type: MediaType, media_root: Path
    ) -> bool:
        """Return True if a Komga library corresponds to the given media type root."""
        target_name = media_root.name.casefold()
        target_norm = str(media_root).rstrip("/\\")
        if lib_root and target_norm:
            lib_norm = lib_root.replace("\\", "/").rstrip("/")
            target_posix = target_norm.replace("\\", "/").rstrip("/")
            leaf = PurePosixPath(lib_norm).name.casefold()
            if (
                lib_norm == target_posix
                or lib_norm.casefold().endswith(f"/{media_type.value}")
                or (leaf and leaf == target_name)
            ):
                return True
        lname = lib_name.lower()
        return "manga" in lname if media_type == MediaType.MANGA else "comic" in lname

    async def _get(self, path: str, params: dict[str, str] | None = None):
        url = f"{self._base_url}{path}"
        if self._client is not None:
            resp = await self._client.get(url, params=params, headers=self._headers)
            resp.raise_for_status()
            return resp.json()
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url, params=params, headers=self._headers)
            resp.raise_for_status()
            return resp.json()
