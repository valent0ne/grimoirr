"""Magic-byte and integrity validation for comic and manga archives."""

import zipfile
import zlib
from pathlib import Path

from pydantic import BaseModel

from grimoirr.models import ArchiveFormat

_ZIP_MAGIC = b"PK\x03\x04"
_RAR4_MAGIC = b"Rar!\x1a\x07\x00"
_RAR5_MAGIC = b"Rar!\x1a\x07\x01\x00"
_PDF_MAGIC = b"%PDF-"
_CRC_CHUNK_SIZE = 65_536
_DEFAULT_MAX_UNCOMPRESSED_BYTES = 8 * 1024 * 1024 * 1024  # 8 GiB


class ValidationResult(BaseModel):
    """Outcome of validating a candidate archive file."""

    path: Path
    valid: bool
    archive_format: ArchiveFormat = ArchiveFormat.UNKNOWN
    size_bytes: int = 0
    reason: str | None = None


class ArchiveValidator:
    """Validates archive magic bytes, minimum file size, and ZIP integrity."""

    def __init__(
        self,
        min_size_bytes: int = 1_000_000,
        *,
        verify_zip_crc: bool = False,
        max_uncompressed_bytes: int = _DEFAULT_MAX_UNCOMPRESSED_BYTES,
    ) -> None:
        self._min_size_bytes = min_size_bytes
        self._verify_zip_crc = verify_zip_crc
        self._max_uncompressed_bytes = max_uncompressed_bytes

    def validate(self, path: Path) -> ValidationResult:
        try:
            if not path.is_file():
                return ValidationResult(path=path, valid=False, reason="file does not exist")

            size_bytes = path.stat().st_size
            if size_bytes < self._min_size_bytes:
                return ValidationResult(
                    path=path,
                    valid=False,
                    size_bytes=size_bytes,
                    reason=f"file size below minimum ({size_bytes} < {self._min_size_bytes})",
                )

            with path.open("rb") as fh:
                header = fh.read(8)
        except OSError as exc:
            return ValidationResult(path=path, valid=False, reason=f"file unreadable: {exc}")

        if header.startswith(_ZIP_MAGIC):
            try:
                with zipfile.ZipFile(path) as zf:
                    infos = zf.infolist()
                    if not infos:
                        return ValidationResult(
                            path=path,
                            valid=False,
                            archive_format=ArchiveFormat.CBZ,
                            size_bytes=size_bytes,
                            reason="empty zip archive",
                        )
                    for info in infos:
                        if info.flag_bits & 0x1:
                            return ValidationResult(
                                path=path,
                                valid=False,
                                archive_format=ArchiveFormat.CBZ,
                                size_bytes=size_bytes,
                                reason=f"encrypted zip member: {info.filename}",
                            )
                    if self._verify_zip_crc:
                        total_uncompressed = 0
                        for info in infos:
                            if info.is_dir():
                                continue
                            try:
                                with zf.open(info) as member_fh:
                                    while chunk := member_fh.read(_CRC_CHUNK_SIZE):
                                        total_uncompressed += len(chunk)
                                        if total_uncompressed > self._max_uncompressed_bytes:
                                            return ValidationResult(
                                                path=path,
                                                valid=False,
                                                archive_format=ArchiveFormat.CBZ,
                                                size_bytes=size_bytes,
                                                reason="zip uncompressed size exceeds limit",
                                            )
                            except (
                                zipfile.BadZipFile,
                                zipfile.LargeZipFile,
                                RuntimeError,
                                zlib.error,
                                EOFError,
                            ):
                                return ValidationResult(
                                    path=path,
                                    valid=False,
                                    archive_format=ArchiveFormat.CBZ,
                                    size_bytes=size_bytes,
                                    reason=f"corrupt zip member: {info.filename}",
                                )
            except (
                zipfile.BadZipFile,
                zipfile.LargeZipFile,
                RuntimeError,
                zlib.error,
                EOFError,
                OSError,
            ):
                return ValidationResult(
                    path=path,
                    valid=False,
                    archive_format=ArchiveFormat.CBZ,
                    size_bytes=size_bytes,
                    reason="invalid zip archive",
                )
            return ValidationResult(
                path=path,
                valid=True,
                archive_format=ArchiveFormat.CBZ,
                size_bytes=size_bytes,
            )

        if header.startswith(_RAR4_MAGIC) or header.startswith(_RAR5_MAGIC):
            return ValidationResult(
                path=path,
                valid=True,
                archive_format=ArchiveFormat.CBR,
                size_bytes=size_bytes,
            )

        if header.startswith(_PDF_MAGIC):
            try:
                with path.open("rb") as fh:
                    seek_pos = max(0, size_bytes - 1024)
                    fh.seek(seek_pos)
                    tail = fh.read()
            except OSError as exc:
                return ValidationResult(
                    path=path,
                    valid=False,
                    archive_format=ArchiveFormat.PDF,
                    size_bytes=size_bytes,
                    reason=f"file unreadable: {exc}",
                )
            if b"%%EOF" not in tail:
                return ValidationResult(
                    path=path,
                    valid=False,
                    archive_format=ArchiveFormat.PDF,
                    size_bytes=size_bytes,
                    reason="truncated pdf archive (missing %%EOF)",
                )
            return ValidationResult(
                path=path,
                valid=True,
                archive_format=ArchiveFormat.PDF,
                size_bytes=size_bytes,
            )

        return ValidationResult(
            path=path,
            valid=False,
            size_bytes=size_bytes,
            reason="unrecognized archive magic header",
        )
