"""Zero-garbage archive importer flattening validated volumes into Komga-ready folders."""

import logging
import os
import shutil
import stat
import tempfile
import zipfile
from contextlib import suppress
from enum import StrEnum
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, Field

from grimoirr.db import GrimoirrRepository
from grimoirr.importer.pdf_converter import PdfToCbzConverter
from grimoirr.importer.renamer import FilenameSanitizer, FileRenamer
from grimoirr.importer.validator import ArchiveValidator
from grimoirr.models import (
    ARCHIVE_SUFFIXES,
    FORMAT_TO_SUFFIX,
    ArchiveFormat,
    OwnedVolume,
    QualityProfile,
    ReleaseCandidate,
    ReleaseProtocol,
    SeriesResponse,
    format_volume_label,
)
from grimoirr.scoring.engine import QualityScorer
from grimoirr.scoring.parser import ReleaseParser
from grimoirr.services.storage import VolumeFileManager, series_locks

_IGNORED_DIRS = frozenset({"covers", "@eadir"})
logger = logging.getLogger(__name__)
_CHUNK_SIZE = 1024 * 1024
_DEFAULT_MAX_MEMBER_BYTES = 4 * 1024 * 1024 * 1024  # 4 GiB
_DEFAULT_MAX_TOTAL_BYTES = 20 * 1024 * 1024 * 1024  # 20 GiB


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
        scorer: QualityScorer | None = None,
        renamer: FileRenamer | None = None,
        puid: int | None = None,
        pgid: int | None = None,
        convert_pdf_to_cbz: bool = False,
        max_member_bytes: int = _DEFAULT_MAX_MEMBER_BYTES,
        max_total_bytes: int = _DEFAULT_MAX_TOTAL_BYTES,
    ) -> None:
        self._repo = repo
        self._comics_root = comics_root
        self._manga_root = manga_root
        self._validator = validator or ArchiveValidator()
        self._parser = parser or ReleaseParser()
        self._scorer = scorer or QualityScorer()
        self._renamer = renamer
        self._sanitizer = renamer.sanitizer if renamer is not None else FilenameSanitizer()
        self._puid = puid
        self._pgid = pgid
        self._convert_pdf_to_cbz = convert_pdf_to_cbz
        self._max_member_bytes = max_member_bytes
        self._max_total_bytes = max_total_bytes

    def import_path(
        self,
        series_id: int,
        source: Path,
        *,
        mode: ImportMode = ImportMode.COPY,
        score: int | None = None,
    ) -> ImportReport:
        series = self._repo.get_series(series_id)
        if series is None:
            raise ValueError(f"Unknown series_id: {series_id}")
        profile = self._repo.get_profile(series.profile_id)

        with series_locks.for_series(series_id):
            dest_dir = VolumeFileManager.resolve_series_dir(
                self._comics_root, self._manga_root, series
            )
            return self._import_locked(series, profile, dest_dir, source, mode=mode, score=score)

    def _import_locked(
        self,
        series: SeriesResponse,
        profile: QualityProfile | None,
        dest_dir: Path,
        source: Path,
        *,
        mode: ImportMode,
        score: int | None,
    ) -> ImportReport:
        series_id = series.id
        report = ImportReport(series_id=series_id, dest_dir=dest_dir)
        candidates = self._collect_archives(source)
        seen_dst_names: set[str] = set()

        for src_file in candidates:
            if self._is_wrapper_zip(src_file):
                imported_count, skipped_count, error_count = self._import_wrapper_zip(
                    series,
                    src_file,
                    dest_dir,
                    report,
                    score=score,
                    profile=profile,
                    seen_dst_names=seen_dst_names,
                )
                if (
                    mode == ImportMode.MOVE
                    and (imported_count > 0 or skipped_count > 0)
                    and error_count == 0
                ):
                    src_file.unlink(missing_ok=True)
                continue

            raw_name = src_file.name
            parent_hint = src_file.parent.name if src_file.parent != source else ""
            if src_file.suffix.lower() != ".zip":
                planned_name = self._target_name(series, raw_name)
                candidate_name = self._sanitizer.disambiguate(
                    planned_name, parent_hint, set(seen_dst_names)
                )
                candidate_dst = dest_dir / candidate_name
                if src_file.resolve() == candidate_dst.resolve():
                    seen_dst_names.add(candidate_name.casefold())
                    report.skipped_files.append(candidate_name)
                    continue
                try:
                    if (
                        candidate_dst.is_file()
                        and candidate_dst.stat().st_size == src_file.stat().st_size
                    ):
                        seen_dst_names.add(candidate_name.casefold())
                        report.skipped_files.append(candidate_name)
                        if mode == ImportMode.MOVE:
                            src_file.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass

            result = self._validator.validate(src_file)
            if not result.valid:
                report.rejected_files.append((src_file.name, result.reason or "invalid"))
                continue

            if result.archive_format == ArchiveFormat.PDF and self._convert_pdf_to_cbz:
                cbz_planned = self._target_name(
                    series,
                    raw_name,
                    archive_format=ArchiveFormat.CBZ,
                    fallback_name=f"{src_file.stem}.cbz",
                )
                if not cbz_planned.lower().endswith(".cbz"):
                    cbz_planned = f"{Path(cbz_planned).stem}.cbz"
                cbz_name = self._sanitizer.disambiguate(cbz_planned, parent_hint, seen_dst_names)
                cbz_file = dest_dir / cbz_name
                if cbz_file.exists():
                    idx = 1
                    stem = Path(cbz_name).stem
                    while (dest_dir / f"{stem} ({idx}).cbz").exists():
                        idx += 1
                    cbz_name = f"{stem} ({idx}).cbz"
                    cbz_file = dest_dir / cbz_name
                    seen_dst_names.add(cbz_name.casefold())
                conv = None
                try:
                    conv = PdfToCbzConverter().convert(src_file, cbz_file)
                except Exception:
                    logger.warning(
                        "PDF-to-CBZ conversion failed for '%s'; falling back to PDF import.",
                        src_file.name,
                        exc_info=True,
                    )
                if conv is not None:
                    self._apply_ownership(cbz_file)
                    cbz_score_name = f"{Path(raw_name).stem}.cbz"
                    effective_score = self._resolve_score(
                        cbz_score_name, conv.size_bytes, score, profile
                    )
                    self._record_import(
                        series_id,
                        cbz_file.name,
                        ArchiveFormat.CBZ,
                        conv.size_bytes,
                        effective_score,
                        source_filename=raw_name,
                        expected_title=series.title,
                    )
                    if mode == ImportMode.MOVE:
                        src_file.unlink(missing_ok=True)
                    report.imported_files.append(cbz_file.name)
                    continue

            if src_file.suffix.lower() == ".zip":
                mapped_suffix = FORMAT_TO_SUFFIX.get(result.archive_format, ".cbz")
                zip_target = self._target_name(
                    series,
                    raw_name,
                    archive_format=result.archive_format,
                    fallback_name=f"{src_file.stem}{mapped_suffix}",
                )
                dst_name = self._sanitizer.disambiguate(zip_target, parent_hint, seen_dst_names)
            else:
                planned_name = self._target_name(
                    series, raw_name, archive_format=result.archive_format
                )
                dst_name = self._sanitizer.disambiguate(planned_name, parent_hint, seen_dst_names)
            dst_file = dest_dir / dst_name
            if src_file.resolve() == dst_file.resolve():
                report.skipped_files.append(dst_name)
                continue
            if dst_file.is_file() and dst_file.stat().st_size == result.size_bytes:
                report.skipped_files.append(dst_name)
                if mode == ImportMode.MOVE:
                    src_file.unlink(missing_ok=True)
                continue

            self._transfer_atomic(src_file, dst_file, mode=mode)
            self._apply_ownership(dst_file)
            effective_score = self._resolve_score(raw_name, result.size_bytes, score, profile)
            self._record_import(
                series_id,
                dst_file.name,
                result.archive_format,
                result.size_bytes,
                effective_score,
                source_filename=raw_name,
                expected_title=series.title,
            )
            report.imported_files.append(dst_file.name)

        if report.imported_files:
            self._apply_ownership(dest_dir)
        if mode == ImportMode.MOVE and source.is_dir():
            with suppress(OSError):
                source.rmdir()
        return report

    def _transfer_atomic(self, src_file: Path, dst_file: Path, *, mode: ImportMode) -> None:
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        if mode == ImportMode.MOVE:
            try:
                os.replace(src_file, dst_file)
                return
            except OSError:
                pass
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=dst_file.parent,
                prefix=".grimoirr.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
            shutil.copy2(src_file, tmp_path)
            os.replace(tmp_path, dst_file)
            tmp_path = None
            if mode == ImportMode.MOVE:
                src_file.unlink(missing_ok=True)
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

    def _import_wrapper_zip(
        self,
        series: SeriesResponse,
        zip_path: Path,
        dest_dir: Path,
        report: ImportReport,
        *,
        score: int | None,
        profile: QualityProfile | None,
        seen_dst_names: set[str] | None = None,
    ) -> tuple[int, int, int]:
        series_id = series.id
        imported_count = 0
        skipped_count = 0
        error_count = 0
        total_written = 0
        seen = seen_dst_names if seen_dst_names is not None else set()

        try:
            zf = zipfile.ZipFile(zip_path)
        except (zipfile.BadZipFile, OSError) as exc:
            report.rejected_files.append((zip_path.name, f"invalid wrapper zip: {exc}"))
            return 0, 0, 1

        with zf:
            members = [
                info
                for info in zf.infolist()
                if not info.is_dir()
                and not self.is_zip_symlink(info)
                and PurePosixPath(info.filename.replace("\\", "/")).suffix.lower()
                in ARCHIVE_SUFFIXES
            ]
            for info in sorted(members, key=lambda i: i.filename):
                member_path = PurePosixPath(info.filename.replace("\\", "/"))
                raw_filename = member_path.name
                if (
                    not raw_filename
                    or raw_filename in {".", ".."}
                    or ":" in raw_filename
                    or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_filename)
                ):
                    error_count += 1
                    report.rejected_files.append((repr(info.filename), "invalid member filename"))
                    continue
                parent_hint = (
                    member_path.parent.name if member_path.parent.name not in {"", "."} else ""
                )
                target_base = self._target_name(series, raw_filename)
                filename = self._sanitizer.disambiguate(target_base, parent_hint, seen)
                dst_file = dest_dir / filename
                if not dst_file.resolve().is_relative_to(dest_dir.resolve()):
                    error_count += 1
                    report.rejected_files.append((repr(info.filename), "invalid member filename"))
                    continue
                if (
                    dst_file.is_file()
                    and info.file_size > 0
                    and dst_file.stat().st_size == info.file_size
                ):
                    report.skipped_files.append(filename)
                    skipped_count += 1
                    continue
                tmp_path: Path | None = None
                member_written = 0
                try:
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(
                        dir=dest_dir,
                        prefix=".grimoirr.",
                        suffix=".tmp",
                        delete=False,
                    ) as dst:
                        tmp_path = Path(dst.name)
                        with zf.open(info) as src:
                            while chunk := src.read(_CHUNK_SIZE):
                                member_written += len(chunk)
                                total_written += len(chunk)
                                if member_written > self._max_member_bytes:
                                    raise ValueError(f"member exceeds size limit: {filename}")
                                if total_written > self._max_total_bytes:
                                    raise ValueError(
                                        "wrapper zip exceeds total uncompressed size cap"
                                    )
                                dst.write(chunk)

                    result = self._validator.validate(tmp_path)
                    if not result.valid:
                        error_count += 1
                        report.rejected_files.append((filename, result.reason or "invalid"))
                        continue

                    if dst_file.is_file() and dst_file.stat().st_size == result.size_bytes:
                        report.skipped_files.append(filename)
                        skipped_count += 1
                        continue

                    os.chmod(tmp_path, 0o644)
                    os.replace(tmp_path, dst_file)
                    tmp_path = None
                except ValueError as exc:
                    error_count += 1
                    report.rejected_files.append((filename, str(exc)))
                    continue
                except Exception as exc:
                    error_count += 1
                    report.rejected_files.append((filename, f"extraction error: {exc}"))
                    continue
                finally:
                    if tmp_path is not None:
                        tmp_path.unlink(missing_ok=True)

                self._apply_ownership(dst_file)
                effective_score = self._resolve_score(
                    raw_filename, result.size_bytes, score, profile
                )
                self._record_import(
                    series_id,
                    dst_file.name,
                    result.archive_format,
                    result.size_bytes,
                    effective_score,
                    source_filename=raw_filename,
                    expected_title=series.title,
                )
                report.imported_files.append(dst_file.name)
                imported_count += 1

        return imported_count, skipped_count, error_count

    def _resolve_score(
        self,
        filename: str,
        size_bytes: int,
        score: int | None,
        profile: QualityProfile | None,
    ) -> int:
        if score is not None:
            return score
        if profile is None:
            return 0
        scored = self._scorer.score(
            ReleaseCandidate(
                title=filename,
                protocol=ReleaseProtocol.DDL,
                size_bytes=size_bytes,
            ),
            profile,
        )
        return scored.score

    def _target_name(
        self,
        series: SeriesResponse,
        raw_filename: str,
        *,
        archive_format: ArchiveFormat | None = None,
        fallback_name: str | None = None,
    ) -> str:
        if self._renamer is None:
            return fallback_name or raw_filename
        return self._renamer.build_filename(
            series,
            raw_filename,
            archive_format=archive_format,
        )

    def _record_import(
        self,
        series_id: int,
        filename: str,
        archive_format: ArchiveFormat,
        size_bytes: int,
        score: int,
        *,
        source_filename: str | None = None,
        expected_title: str | None = None,
    ) -> None:
        parse_name = source_filename or filename
        parsed = self._parser.parse(parse_name, expected_title=expected_title)
        label = format_volume_label(parsed.volumes, parse_name)
        self._repo.add_owned_volume(
            OwnedVolume(
                series_id=series_id,
                volume_label=label,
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
        if source.is_symlink():
            return []
        if source.is_file():
            return [source] if source.suffix.lower() in ARCHIVE_SUFFIXES | {".zip"} else []
        found: list[Path] = []
        for root, dirs, files in os.walk(source, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d.lower() not in _IGNORED_DIRS)
            for fname in sorted(files):
                fpath = Path(root) / fname
                if fpath.is_symlink():
                    continue
                if fpath.suffix.lower() in ARCHIVE_SUFFIXES | {".zip"}:
                    found.append(fpath)
        return found

    @staticmethod
    def is_zip_symlink(info: zipfile.ZipInfo) -> bool:
        """Return True if the zip entry represents a POSIX symlink."""
        return stat.S_ISLNK(info.external_attr >> 16)

    @classmethod
    def _is_wrapper_zip(cls, path: Path) -> bool:
        if path.suffix.lower() != ".zip":
            return False
        try:
            with zipfile.ZipFile(path) as zf:
                return any(
                    not info.is_dir()
                    and not cls.is_zip_symlink(info)
                    and PurePosixPath(info.filename.replace("\\", "/")).suffix.lower()
                    in ARCHIVE_SUFFIXES
                    for info in zf.infolist()
                )
        except (zipfile.BadZipFile, OSError):
            return False
