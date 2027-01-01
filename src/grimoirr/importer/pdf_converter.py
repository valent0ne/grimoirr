"""Memory-safe PDF-to-CBZ converter with lossless image extraction and render fallback."""

import os
import tempfile
import zipfile
from contextlib import suppress
from pathlib import Path

import pymupdf
from pydantic import BaseModel

_LOSSLESS_EXTS = frozenset({"jpeg", "jpg", "png", "webp"})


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

    def __init__(self, *, dpi: int = 200, jpeg_quality: int = 90) -> None:
        self._dpi = dpi
        self._jpeg_quality = jpeg_quality

    def convert(self, pdf_path: Path, dst_cbz: Path) -> PdfConversionResult:
        """Convert ``pdf_path`` atomically into ``dst_cbz``."""
        dst_cbz.parent.mkdir(parents=True, exist_ok=True)
        lossless_pages = 0
        rendered_pages = 0
        tmp_path: Path | None = None

        doc = pymupdf.open(pdf_path)
        try:
            page_count = len(doc)
            if page_count == 0:
                raise ValueError("PDF contains no pages.")

            fd, raw_tmp = tempfile.mkstemp(
                prefix=".grimoirr-pdf-",
                suffix=".cbz.tmp",
                dir=dst_cbz.parent,
            )
            os.close(fd)
            tmp_path = Path(raw_tmp)

            with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_STORED) as zf:
                for idx in range(page_count):
                    page = doc[idx]
                    page_num = idx + 1
                    extracted = self._try_extract_single_image(doc, page)
                    if extracted is not None:
                        img_bytes, ext = extracted
                        zf.writestr(f"{page_num:04d}.{ext}", img_bytes)
                        lossless_pages += 1
                    else:
                        pix = page.get_pixmap(dpi=self._dpi, alpha=False)
                        img_bytes = pix.tobytes("jpeg", jpg_quality=self._jpeg_quality)
                        zf.writestr(f"{page_num:04d}.jpg", img_bytes)
                        rendered_pages += 1
                    pymupdf.TOOLS.store_shrink(100)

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
        """Return (image_bytes, ext) when a page is a single unmasked image with no text layer."""
        images = page.get_images(full=True)
        if len(images) != 1:
            return None
        xref, smask = images[0][0], images[0][1]
        if smask != 0:
            return None
        if page.get_text("text").strip():
            return None
        info = doc.extract_image(xref)
        if not info:
            return None
        ext = str(info.get("ext", "")).lower()
        img_bytes = info.get("image")
        if ext not in _LOSSLESS_EXTS or not isinstance(img_bytes, (bytes, bytearray)):
            return None
        if not img_bytes:
            return None
        return bytes(img_bytes), "jpg" if ext == "jpeg" else ext
