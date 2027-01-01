"""Memory-safe PDF-to-CBZ converter with lossless image extraction and render fallback."""

import os
import tempfile
import time
import zipfile
from contextlib import suppress
from pathlib import Path

import pymupdf
from pydantic import BaseModel

_LOSSLESS_EXTS = frozenset({"jpeg", "jpg", "png", "webp"})
_TMP_PREFIX = ".grimoirr-pdf-"
_TMP_SUFFIX = ".cbz.tmp"
_MAX_PAGES = 2000
_MAX_RENDER_DIM = 4096
_MAX_OUTPUT_BYTES = 4 * 1024 * 1024 * 1024


def cleanup_stale_pdf_temps(
    root: Path,
    *,
    max_age_seconds: int = 3600,
    recursive: bool = False,
) -> int:
    """Delete leftover PDF-to-CBZ temporary files older than ``max_age_seconds``."""
    if not root.is_dir():
        return 0
    pattern = f"{_TMP_PREFIX}*{_TMP_SUFFIX}"
    entries = root.rglob(pattern) if recursive else root.glob(pattern)
    removed = 0
    now = time.time()
    for path in entries:
        if path.is_symlink() or not path.is_file():
            continue
        try:
            if max_age_seconds > 0 and (now - path.stat().st_mtime) < max_age_seconds:
                continue
            path.unlink(missing_ok=True)
            removed += 1
        except OSError:
            continue
    return removed


class PdfConversionResult(BaseModel):
    """Summary of a completed PDF-to-CBZ conversion."""

    source_name: str
    output_name: str
    page_count: int
    lossless_pages: int = 0
    rendered_pages: int = 0
    size_bytes: int = 0


class PdfToCbzConverter:
    """Streams PDF pages into a CBZ archive, preferring lossless embedded image extraction."""

    def __init__(self, *, dpi: int = 300, jpeg_quality: int = 92) -> None:
        self._dpi = dpi
        self._jpeg_quality = jpeg_quality

    def convert(self, pdf_path: Path, dst_cbz: Path) -> PdfConversionResult:
        """Convert ``pdf_path`` atomically into ``dst_cbz``."""
        dst_cbz.parent.mkdir(parents=True, exist_ok=True)
        cleanup_stale_pdf_temps(dst_cbz.parent, max_age_seconds=3600, recursive=False)
        lossless_pages = 0
        rendered_pages = 0
        written_bytes = 0
        tmp_path: Path | None = None

        doc = pymupdf.open(pdf_path)
        try:
            if doc.needs_pass:
                raise ValueError("PDF is password-protected.")
            page_count = len(doc)
            if page_count == 0:
                raise ValueError("PDF contains no pages.")
            if page_count > _MAX_PAGES:
                raise ValueError(f"PDF exceeds maximum supported page count ({_MAX_PAGES}).")

            fd, raw_tmp = tempfile.mkstemp(
                prefix=_TMP_PREFIX,
                suffix=_TMP_SUFFIX,
                dir=dst_cbz.parent,
            )
            os.close(fd)
            tmp_path = Path(raw_tmp)

            with zipfile.ZipFile(
                tmp_path,
                "w",
                compression=zipfile.ZIP_STORED,
                allowZip64=True,
            ) as zf:
                for idx in range(page_count):
                    page = doc[idx]
                    page_num = idx + 1
                    extracted = self._try_extract_single_image(doc, page)
                    if extracted is not None:
                        img_bytes, ext = extracted
                        written_bytes += len(img_bytes)
                        if written_bytes > _MAX_OUTPUT_BYTES:
                            raise ValueError("Converted CBZ exceeds maximum allowed size.")
                        zf.writestr(f"{page_num:04d}.{ext}", img_bytes)
                        lossless_pages += 1
                    else:
                        scale = self._dpi / 72.0
                        max_pt = max(page.rect.width, page.rect.height, 1.0)
                        if max_pt * scale > _MAX_RENDER_DIM:
                            scale = _MAX_RENDER_DIM / max_pt
                        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                        img_bytes = pix.tobytes("jpeg", jpg_quality=self._jpeg_quality)
                        written_bytes += len(img_bytes)
                        if written_bytes > _MAX_OUTPUT_BYTES:
                            raise ValueError("Converted CBZ exceeds maximum allowed size.")
                        zf.writestr(f"{page_num:04d}.jpg", img_bytes)
                        rendered_pages += 1
                    pymupdf.TOOLS.store_shrink(100)

            if os.name == "posix":
                os.chmod(tmp_path, 0o644)
            os.replace(tmp_path, dst_cbz)
            tmp_path = None
        except Exception:
            if tmp_path is not None:
                with suppress(OSError):
                    tmp_path.unlink(missing_ok=True)
            raise
        finally:
            doc.close()

        return PdfConversionResult(
            source_name=pdf_path.name,
            output_name=dst_cbz.name,
            page_count=page_count,
            lossless_pages=lossless_pages,
            rendered_pages=rendered_pages,
            size_bytes=dst_cbz.stat().st_size,
        )

    @staticmethod
    def _try_extract_single_image(
        doc: pymupdf.Document, page: pymupdf.Page
    ) -> tuple[bytes, str] | None:
        """Return (image_bytes, ext) for a full-page unmasked Gray/RGB image with no text layer."""
        if page.rotation != 0:
            return None
        images = page.get_images(full=True)
        if len(images) != 1:
            return None
        xref, smask = images[0][0], images[0][1]
        if smask != 0:
            return None
        if page.get_text("text").strip():
            return None
        rects = page.get_image_rects(xref, transform=True)
        if len(rects) != 1:
            return None
        rect, mat = rects[0]
        if mat.b != 0 or mat.c != 0 or mat.a <= 0 or mat.d <= 0:
            return None
        page_area = abs(page.rect.get_area())
        img_area = abs(rect.get_area())
        if page_area > 0 and img_area < page_area * 0.80:
            return None
        info = doc.extract_image(xref)
        if not info:
            return None
        if info.get("colorspace") not in (1, 3):
            return None
        ext = str(info.get("ext", "")).lower()
        img_bytes = info.get("image")
        if ext not in _LOSSLESS_EXTS or not isinstance(img_bytes, (bytes, bytearray)):
            return None
        if not img_bytes:
            return None
        return bytes(img_bytes), "jpg" if ext == "jpeg" else ext
