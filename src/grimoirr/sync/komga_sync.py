"""Local library scanner syncing already-owned volumes into Grimoirr."""

from pathlib import Path

from pydantic import BaseModel

from grimoirr.db import GrimoirrRepository
from grimoirr.importer.validator import ArchiveValidator
from grimoirr.models import (
    ARCHIVE_SUFFIXES,
    MediaType,
    OwnedVolume,
    ReleaseCandidate,
    ReleaseProtocol,
    format_volume_label,
)
from grimoirr.scoring.engine import QualityScorer
from grimoirr.services.storage import VolumeFileManager, series_locks


class LibraryScanResult(BaseModel):
    series_id: int
    discovered: int = 0
    added: int = 0


class KomgaSyncService:
    """Scans local media roots matching tracked series folders and records owned volumes."""

    def __init__(
        self,
        repo: GrimoirrRepository,
        comics_root: Path,
        manga_root: Path,
        *,
        validator: ArchiveValidator | None = None,
        scorer: QualityScorer | None = None,
    ) -> None:
        self._repo = repo
        self._comics_root = comics_root
        self._manga_root = manga_root
        self._validator = validator or ArchiveValidator()
        self._scorer = scorer or QualityScorer()

    def scan_series(self, series_id: int) -> LibraryScanResult:
        series = self._repo.get_series(series_id)
        if series is None:
            raise ValueError(f"Unknown series_id: {series_id}")
        profile = self._repo.get_profile(series.profile_id)
        if profile is None:
            raise ValueError(f"Unknown profile_id: {series.profile_id}")

        with series_locks.for_series(series_id):
            media_root = (
                self._comics_root if series.media_type == MediaType.COMICS else self._manga_root
            )
            root_resolved = media_root.resolve()
            series_dir = VolumeFileManager.resolve_series_dir(
                self._comics_root, self._manga_root, series
            )
            result = LibraryScanResult(series_id=series_id)
            if not series_dir.is_dir():
                if root_resolved.is_dir():
                    self._repo.prune_owned_volumes(series_id, set())
                return result

            return self._scan_locked(series_id, series.title, profile, series_dir, result)

    def _scan_locked(
        self,
        series_id: int,
        series_title: str,
        profile,
        series_dir: Path,
        result: LibraryScanResult,
    ) -> LibraryScanResult:

        existing_by_name = {vol.filename: vol for vol in self._repo.list_owned_volumes(series_id)}
        discovered_names: set[str] = set()
        new_volumes: list[OwnedVolume] = []
        updated_volumes: list[OwnedVolume] = []
        for entry in sorted(series_dir.iterdir()):
            if (
                entry.is_symlink()
                or not entry.is_file()
                or entry.suffix.lower() not in ARCHIVE_SUFFIXES
            ):
                continue
            result.discovered += 1
            discovered_names.add(entry.name)
            existing = existing_by_name.get(entry.name)
            if existing is not None:
                disk_size = entry.stat().st_size
                scored = self._scorer.score(
                    ReleaseCandidate(
                        title=entry.name,
                        protocol=ReleaseProtocol.DDL,
                        size_bytes=disk_size,
                    ),
                    profile,
                    expected_title=series_title,
                )
                label = format_volume_label(scored.parsed.volumes, entry.name)
                if (
                    scored.parsed.edition_tier != existing.edition_tier
                    or label != existing.volume_label
                    or disk_size != existing.size_bytes
                    or scored.score != existing.score
                ):
                    updated_volumes.append(
                        existing.model_copy(
                            update={
                                "volume_label": label,
                                "edition_tier": scored.parsed.edition_tier,
                                "score": scored.score,
                                "size_bytes": disk_size,
                            }
                        )
                    )
                continue
            val = self._validator.validate(entry)
            if not val.valid:
                continue
            scored = self._scorer.score(
                ReleaseCandidate(
                    title=entry.name,
                    protocol=ReleaseProtocol.DDL,
                    size_bytes=val.size_bytes,
                ),
                profile,
                expected_title=series_title,
            )
            label = format_volume_label(scored.parsed.volumes, entry.name)
            new_volumes.append(
                OwnedVolume(
                    series_id=series_id,
                    volume_label=label,
                    filename=entry.name,
                    archive_format=val.archive_format,
                    edition_tier=scored.parsed.edition_tier,
                    score=scored.score,
                    size_bytes=val.size_bytes,
                )
            )
        if updated_volumes:
            self._repo.add_owned_volumes_bulk(updated_volumes)
        if new_volumes:
            result.added = self._repo.add_owned_volumes_bulk(new_volumes)
        self._repo.prune_owned_volumes(series_id, discovered_names)
        return result
