"""SSD cover cache and CBZ cover extraction service."""

from __future__ import annotations

import os
import tempfile
import time
import zipfile
import zlib
from contextlib import suppress
from pathlib import Path

from grimoirr.config import GrimoirrSettings
from grimoirr.models import MediaType, SeriesResponse

IMAGE_MEDIA_TYPES: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
_MAX_COVER_BYTES = 10 * 1024 * 1024
_COVER_MISSING_TTL_SECONDS = 600.0


class CoverCacheService:
    """Extracts, caches, and invalidates series cover thumbnails on local storage."""

    def __init__(self, *, missing_ttl_seconds: float = _COVER_MISSING_TTL_SECONDS) -> None:
        self._missing_ttl_seconds = missing_ttl_seconds
        self.missing_cache: dict[tuple[str, int], float] = {}

    @staticmethod
    def cache_dir(cfg: GrimoirrSettings) -> Path:
        """Return the SSD cover cache directory next to the SQLite database."""
        return cfg.db_path.parent / "covers"

    @staticmethod
    def is_valid_magic(data: bytes, ext: str) -> bool:
        """Validate leading image magic bytes for supported cover formats."""
        if ext in {".jpg", ".jpeg"}:
            return data.startswith(b"\xff\xd8\xff")
        if ext == ".png":
            return data.startswith(b"\x89PNG\r\n\x1a\n")
        if ext == ".webp":
            return len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"
        return False

    def invalidate(self, cfg: GrimoirrSettings, series_id: int) -> None:
        """Remove cached cover image and negative-cache entry for a series."""
        self.missing_cache.pop((str(cfg.db_path), series_id), None)
        cache_dir = self.cache_dir(cfg)
        if cache_dir.is_dir():
            for ext in IMAGE_MEDIA_TYPES:
                with suppress(OSError):
                    (cache_dir / f"{series_id}{ext}").unlink(missing_ok=True)

    @classmethod
    def extract_from_folder(cls, folder: os.PathLike[str] | str) -> tuple[bytes, str] | None:
        """Extract the first valid image from the first 3 CBZ files in folder."""
        try:
            with os.scandir(folder) as it:
                cbz_files = sorted(
                    e.path
                    for e in it
                    if not e.is_symlink()
                    and e.is_file(follow_symlinks=False)
                    and e.name.lower().endswith(".cbz")
                )
        except OSError:
            return None
        for cbz_path in cbz_files[:3]:
            try:
                with zipfile.ZipFile(cbz_path) as zf:
                    entries = zf.infolist()
                    if len(entries) > 2000:
                        continue
                    images = sorted(
                        (
                            info
                            for info in entries
                            if not info.is_dir()
                            and not info.filename.startswith("__MACOSX/")
                            and "/." not in f"/{info.filename}"
                            and os.path.splitext(info.filename)[1].lower() in IMAGE_MEDIA_TYPES
                        ),
                        key=lambda info: info.filename,
                    )
                    if not images:
                        continue
                    first = images[0]
                    if first.file_size > _MAX_COVER_BYTES:
                        continue
                    ext = os.path.splitext(first.filename)[1].lower()
                    with zf.open(first) as src:
                        data = src.read(_MAX_COVER_BYTES + 1)
                    if (
                        not data
                        or len(data) > _MAX_COVER_BYTES
                        or not cls.is_valid_magic(data, ext)
                    ):
                        continue
                    return data, IMAGE_MEDIA_TYPES[ext]
            except (
                zipfile.BadZipFile,
                zipfile.LargeZipFile,
                OSError,
                RuntimeError,
                zlib.error,
                EOFError,
                NotImplementedError,
            ):
                continue
        return None

    def get_or_extract(
        self, cfg: GrimoirrSettings, series: SeriesResponse
    ) -> tuple[bytes, str] | None:
        """Return (image_bytes, media_type) from SSD cache or CBZ extraction."""
        cache_key = (str(cfg.db_path), series.id)
        missing_ts = self.missing_cache.get(cache_key)
        if missing_ts is not None:
            if (time.monotonic() - missing_ts) < self._missing_ttl_seconds:
                return None
            self.missing_cache.pop(cache_key, None)

        cache_dir = self.cache_dir(cfg)
        if cache_dir.is_dir():
            for ext, mt in IMAGE_MEDIA_TYPES.items():
                cached_path = cache_dir / f"{series.id}{ext}"
                if cached_path.is_file():
                    with suppress(OSError):
                        return cached_path.read_bytes(), mt

        media_root = cfg.comics_root if series.media_type == MediaType.COMICS else cfg.manga_root
        root_resolved = media_root.resolve()
        series_dir = (media_root / series.folder_name).resolve()
        if not series_dir.is_relative_to(root_resolved) or series_dir == root_resolved:
            self.missing_cache[cache_key] = time.monotonic()
            return None
        extracted = self.extract_from_folder(series_dir)
        if extracted is None:
            self.missing_cache[cache_key] = time.monotonic()
            return None

        img_bytes, media_type = extracted
        ext_for_type = next(
            (ext for ext, mt in IMAGE_MEDIA_TYPES.items() if mt == media_type),
            ".jpg",
        )
        tmp_path: Path | None = None
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            for other_ext in IMAGE_MEDIA_TYPES:
                if other_ext != ext_for_type:
                    (cache_dir / f"{series.id}{other_ext}").unlink(missing_ok=True)
            with tempfile.NamedTemporaryFile(
                dir=cache_dir, prefix=f".{series.id}.", suffix=".tmp", delete=False
            ) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(img_bytes)
            os.chmod(tmp_path, 0o644)
            os.replace(tmp_path, cache_dir / f"{series.id}{ext_for_type}")
            tmp_path = None
        except OSError:
            if tmp_path is not None:
                with suppress(OSError):
                    tmp_path.unlink(missing_ok=True)
        return img_bytes, media_type
