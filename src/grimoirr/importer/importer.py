"""Zero-garbage archive importer flattening validated volumes into Komga-ready folders."""

import os
import shutil
import zipfile
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field

from grimoirr.adapters.komga import KomgaClient
from grimoirr.db import GrimoirrRepository
from grimoirr.importer.validator import ArchiveValidator
from grimoirr.models import ArchiveFormat, MediaType, OwnedVolume
from grimoirr.scoring.parser import ReleaseParser

_ARCHIVE_SUFFIXES = frozenset({".cbz", ".cbr", ".pdf"})
_IGNORED_DIRS = frozenset({"covers", "@eadir"})


class ImportMode(StrEnum):
    MOVE = "move"
    COPY = "copy"


class ImportReport(BaseModel):
    """Summary of files imported or skipped during a single import operation."""

    series_id: int
    dest_dir: Path
    imported_files: list[str] = Field(default_factory=list)
    skipped_files: list[str] = Field(default_factory=list)
    rejected_files: list[tuple[str, str]] = Field(default_factory=list)


class ArchiveImporter:
    """Validates, flattens, and imports comic/manga archives into the library."""

    def __init__(
        self,
        repo: GrimoirrRepository,
        comics_root: Path,
        manga_root: Path,
        *,
        validator: ArchiveValidator | None = None,
        parser: ReleaseParser | None = None,
        puid: int | None = None,
        pgid: int | None = None,
    ) -> None:
        self._repo = repo
        self._comics_root = comics_root
        self._manga_root = manga_root
        self._validator = validator or ArchiveValidator()
        self._parser = parser or ReleaseParser()
        self._puid = puid
        self._pgid = pgid

    def import_path(
        self,
        series_id: int,
        source: Path,
        *,
        mode: ImportMode = ImportMode.COPY,
        score: int = 0,
    ) -> ImportReport:
        series = self._repo.get_series(series_id)
        if series is None:
            raise ValueError(f"Unknown series_id: {series_id}")

        media_root = (
            self._comics_root if series.media_type == MediaType.COMICS else self._manga_root
        )
        dest_dir = media_root / series.folder_name
        dest_dir.mkdir(parents=True, exist_ok=True)

        report = ImportReport(series_id=series_id, dest_dir=dest_dir)
        candidates = self._collect_archives(source)

        for src_file in candidates:
            if self._is_wrapper_zip(src_file):
                self._import_wrapper_zip(series_id, src_file, dest_dir, report, score=score)
                if mode == ImportMode.MOVE:
                    src_file.unlink(missing_ok=True)
                continue

            result = self._validator.validate(src_file)
            if not result.valid:
                report.rejected_files.append((src_file.name, result.reason or "invalid"))
                continue

            dst_file = dest_dir / src_file.name
            if dst_file.is_file() and dst_file.stat().st_size == result.size_bytes:
                report.skipped_files.append(src_file.name)
                if mode == ImportMode.MOVE:
                    src_file.unlink(missing_ok=True)
                continue

            if mode == ImportMode.MOVE:
                shutil.move(str(src_file), str(dst_file))
            else:
                shutil.copy2(src_file, dst_file)

            self._apply_ownership(dst_file)
            self._record_import(
                series_id, dst_file.name, result.archive_format, result.size_bytes, score
            )
            report.imported_files.append(dst_file.name)

        self._apply_ownership(dest_dir)
        return report

    async def trigger_komga_scan(self, komga: KomgaClient, library_id: str) -> None:
        await komga.scan_library(library_id)

    def _import_wrapper_zip(
        self,
        series_id: int,
        zip_path: Path,
        dest_dir: Path,
        report: ImportReport,
        *,
        score: int,
    ) -> None:
        with zipfile.ZipFile(zip_path) as zf:
            members = [
                name for name in zf.namelist() if Path(name).suffix.lower() in {".cbz", ".cbr"}
            ]
            for member in sorted(members):
                filename = Path(member).name
                dst_file = dest_dir / filename
                with zf.open(member) as src, dst_file.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                result = self._validator.validate(dst_file)
                if not result.valid:
                    dst_file.unlink(missing_ok=True)
                    report.rejected_files.append((filename, result.reason or "invalid"))
                    continue
                self._apply_ownership(dst_file)
                self._record_import(
                    series_id, dst_file.name, result.archive_format, result.size_bytes, score
                )
                report.imported_files.append(dst_file.name)

    def _record_import(
        self,
        series_id: int,
        filename: str,
        archive_format: ArchiveFormat,
        size_bytes: int,
        score: int,
    ) -> None:
        parsed = self._parser.parse(filename)
        label = (
            f"v{parsed.volumes[0]:02d}"
            if len(parsed.volumes) == 1
            else (
                f"v{parsed.volumes[0]:02d}-v{parsed.volumes[-1]:02d}"
                if len(parsed.volumes) > 1
                else Path(filename).stem
            )
        )
        self._repo.add_owned_volume(
            OwnedVolume(
                series_id=series_id,
                volume_label=label[:80],
                filename=filename,
                archive_format=archive_format,
                edition_tier=parsed.edition_tier,
                score=score,
                size_bytes=size_bytes,
            )
        )
        self._repo.add_import_history(series_id, filename, size_bytes, score)

    def _apply_ownership(self, path: Path) -> None:
        if self._puid is None or self._pgid is None or not hasattr(os, "chown"):
            return
        try:
            os.chown(path, self._puid, self._pgid)
        except PermissionError:
            pass

    @staticmethod
    def _collect_archives(source: Path) -> list[Path]:
        if source.is_file():
            return [source] if source.suffix.lower() in _ARCHIVE_SUFFIXES | {".zip"} else []
        found: list[Path] = []
        for root, dirs, files in os.walk(source):
            dirs[:] = sorted(d for d in dirs if d.lower() not in _IGNORED_DIRS)
            for fname in sorted(files):
                fpath = Path(root) / fname
                if fpath.suffix.lower() in _ARCHIVE_SUFFIXES | {".zip"}:
                    found.append(fpath)
        return found

    @staticmethod
    def _is_wrapper_zip(path: Path) -> bool:
        if path.suffix.lower() != ".zip":
            return False
        try:
            with zipfile.ZipFile(path) as zf:
                return any(Path(name).suffix.lower() in {".cbz", ".cbr"} for name in zf.namelist())
        except zipfile.BadZipFile:
            return False
