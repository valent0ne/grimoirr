"""Storage path health caching, per-series locking, and safe volume file operations."""

from __future__ import annotations

import logging
import os
import stat
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel

from grimoirr.models import MediaType, OwnedVolume, SeriesResponse

if TYPE_CHECKING:
    from grimoirr.config import GrimoirrSettings

logger = logging.getLogger(__name__)
_PATH_STATUS_TTL_SECONDS = 600.0


class SeriesLockRegistry:
    """Thread-safe registry providing a re-entrant lock per tracked series ID."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: dict[int, threading.RLock] = {}

    def for_series(self, series_id: int) -> threading.RLock:
        with self._guard:
            lock = self._locks.get(series_id)
            if lock is None:
                lock = threading.RLock()
                self._locks[series_id] = lock
            return lock


series_locks = SeriesLockRegistry()


class PathStatus(BaseModel):
    """Health status for a single configured filesystem path."""

    name: str
    path: str
    exists: bool


class PathStatusCache:
    """TTL cache for checking configured storage paths without hammering MergerFS."""

    def __init__(self, *, ttl_seconds: float = _PATH_STATUS_TTL_SECONDS) -> None:
        self._ttl_seconds = ttl_seconds
        self._cache: dict[tuple[str, ...], tuple[float, list[PathStatus]]] = {}

    def invalidate(self) -> None:
        self._cache.clear()

    def get(self, cfg: GrimoirrSettings, *, refresh: bool = False) -> list[PathStatus]:
        key = (
            str(cfg.db_path),
            str(cfg.comics_root),
            str(cfg.manga_root),
            str(cfg.sabnzbd_download_dir),
            str(cfg.transmission_download_dir),
        )
        now = time.monotonic()
        if not refresh and key in self._cache:
            ts, cached = self._cache[key]
            if (now - ts) < self._ttl_seconds:
                return cached
        paths = [
            PathStatus(name="db_path", path=str(cfg.db_path), exists=cfg.db_path.exists()),
            PathStatus(
                name="comics_root",
                path=str(cfg.comics_root),
                exists=cfg.comics_root.is_dir(),
            ),
            PathStatus(
                name="manga_root",
                path=str(cfg.manga_root),
                exists=cfg.manga_root.is_dir(),
            ),
            PathStatus(
                name="sabnzbd_download_dir",
                path=str(cfg.sabnzbd_download_dir),
                exists=cfg.sabnzbd_download_dir.is_dir(),
            ),
            PathStatus(
                name="transmission_download_dir",
                path=str(cfg.transmission_download_dir),
                exists=cfg.transmission_download_dir.is_dir(),
            ),
        ]
        self._cache[key] = (now, paths)
        return paths


class VolumeFileManager:
    """Performs symlink-safe volume file operations confined to the media root."""

    @staticmethod
    def validate_filename(name: str) -> None:
        """Raise ValueError if a single archive filename contains separators or traversal."""
        if "/" in name or "\\" in name or "\x00" in name or name in {"", ".", ".."}:
            raise ValueError(f"Invalid filename: {name}")

    @staticmethod
    def resolve_series_dir(
        comics_root: Path,
        manga_root: Path,
        series: SeriesResponse,
        *,
        must_exist: bool = False,
    ) -> Path:
        """Resolve a series directory safely confined under its media root, rejecting symlinks."""
        media_root = (
            comics_root if series.media_type == MediaType.COMICS else manga_root
        ).resolve()
        series_path = media_root / series.folder_name
        if series_path.is_symlink():
            raise ValueError("Refusing to access symlinked series directory.")
        series_dir = series_path.resolve()
        if not series_dir.is_relative_to(media_root) or series_dir == media_root:
            raise ValueError(f"Series folder escapes media root: {series.folder_name!r}")
        if must_exist and not series_dir.is_dir():
            raise FileNotFoundError("Series directory not found on disk.")
        return series_dir

    @classmethod
    def unlink_volume(cls, cfg: GrimoirrSettings, series: SeriesResponse, vol: OwnedVolume) -> None:
        """Delete a single regular archive file from disk using dir_fd + O_NOFOLLOW on POSIX."""
        cls.validate_filename(vol.filename)
        series_dir = cls.resolve_series_dir(cfg.comics_root, cfg.manga_root, series)
        if not series_dir.is_dir():
            return
        if hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"):
            dir_fd: int | None = None
            try:
                dir_fd = os.open(series_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    st = os.lstat(vol.filename, dir_fd=dir_fd)
                except FileNotFoundError:
                    st = None
                if st is not None:
                    if stat.S_ISLNK(st.st_mode):
                        raise ValueError("Refusing to delete symlinked volume file.")
                    if not stat.S_ISREG(st.st_mode):
                        raise ValueError("Refusing to delete non-regular volume path.")
                    with suppress(FileNotFoundError):
                        os.unlink(vol.filename, dir_fd=dir_fd)
            except OSError as exc:
                logger.warning("Failed to delete volume file id=%s: %s", vol.id, exc)
                raise
            finally:
                if dir_fd is not None:
                    os.close(dir_fd)
            return

        # Cross-platform fallback (Windows)
        target = series_dir / vol.filename
        if target.is_symlink():
            raise ValueError("Refusing to delete symlinked volume file.")
        if target.exists() and not target.is_file():
            raise ValueError("Refusing to delete non-regular volume path.")
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Failed to delete volume file id=%s: %s", vol.id, exc)
            raise
