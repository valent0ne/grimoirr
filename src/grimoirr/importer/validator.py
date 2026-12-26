"""Magic-byte and integrity validation for comic and manga archives."""

import zipfile
from pathlib import Path

from pydantic import BaseModel

from grimoirr.models import ArchiveFormat

_ZIP_MAGIC = b"PK\x03\x04"
_RAR_MAGIC = b"Rar!"
_PDF_MAGIC = b"%PDF"


class ValidationResult(BaseModel):
    """Outcome of validating a candidate archive file."""

    path: Path
    valid: bool
    archive_format: ArchiveFormat = ArchiveFormat.UNKNOWN
    size_bytes: int = 0
    reason: str | None = None


class ArchiveValidator:
    """Validates archive magic bytes, minimum file size, and optional ZIP integrity."""

    def __init__(self, min_size_bytes: int = 1_000_000, *, verify_zip_crc: bool = False) -> None:
        self._min_size_bytes = min_size_bytes
        self._verify_zip_crc = verify_zip_crc

    def validate(self, path: Path) -> ValidationResult:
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

        if header.startswith(_ZIP_MAGIC):
            if self._verify_zip_crc:
                try:
                    with zipfile.ZipFile(path) as zf:
                        bad = zf.testzip()
                    if bad is not None:
                        return ValidationResult(
                            path=path,
                            valid=False,
                            archive_format=ArchiveFormat.CBZ,
                            size_bytes=size_bytes,
                            reason=f"corrupt zip member: {bad}",
                        )
                except zipfile.BadZipFile:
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

        if header.startswith(_RAR_MAGIC):
            return ValidationResult(
                path=path,
                valid=True,
                archive_format=ArchiveFormat.CBR,
                size_bytes=size_bytes,
            )

        if header.startswith(_PDF_MAGIC):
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
