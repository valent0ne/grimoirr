"""Offline tests for PDF-to-CBZ post-processing converter, auto-import, and manual endpoint."""

import os
import stat
import time
import zipfile
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from grimoirr.config import GrimoirrSettings
from grimoirr.importer import (
    ArchiveImporter,
    ArchiveValidator,
    ImportMode,
    PdfToCbzConverter,
    cleanup_stale_pdf_temps,
)
from grimoirr.main import create_app
from grimoirr.models import ArchiveFormat, EditionTier, OwnedVolume

DEFAULT_COMICS_PROFILE_ID = "comics-collected-default"


def _make_sample_pdf(path: Path) -> Path:
    """Create a 2-page PDF: page 1 = embedded JPEG image, page 2 = vector text."""
    doc = pymupdf.open()

    # Page 1: single unmasked JPEG image (lossless fast path)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 120, 160), False)
    pix.clear_with(200)
    jpeg_bytes = pix.tobytes("jpeg", jpg_quality=85)
    p1 = doc.new_page(width=120, height=160)
    p1.insert_image(pymupdf.Rect(0, 0, 120, 160), stream=jpeg_bytes)

    # Page 2: vector text (render fallback)
    p2 = doc.new_page(width=120, height=160)
    p2.insert_text((10, 80), "Vector page")

    doc.save(path)
    doc.close()
    return path


def test_pdf_to_cbz_converter_hybrid_pages(tmp_path: Path) -> None:
    src_pdf = _make_sample_pdf(tmp_path / "sample.pdf")
    dst_cbz = tmp_path / "sample.cbz"

    res = PdfToCbzConverter(dpi=100, jpeg_quality=85).convert(src_pdf, dst_cbz)
    assert res.page_count == 2
    assert res.lossless_pages == 1
    assert res.rendered_pages == 1
    assert dst_cbz.is_file()
    if os.name == "posix":
        assert (stat.S_IMODE(dst_cbz.stat().st_mode) & 0o444) == 0o444
    assert res.size_bytes == dst_cbz.stat().st_size

    val = ArchiveValidator(min_size_bytes=100).validate(dst_cbz)
    assert val.valid is True
    assert val.archive_format == ArchiveFormat.CBZ
    with zipfile.ZipFile(dst_cbz, "r") as zf:
        assert sorted(zf.namelist()) == ["0001.jpg", "0002.jpg"]


def test_importer_auto_converts_pdf_when_enabled(tmp_path: Path) -> None:
    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    src_dir = tmp_path / "dl"
    src_dir.mkdir()
    src_pdf = _make_sample_pdf(src_dir / "SampleBook v01 (2024).pdf")

    cfg = GrimoirrSettings(
        db_path=tmp_path / "imp.db",
        comics_root=comics,
        manga_root=manga,
        scheduler_enabled=False,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/series",
            json={
                "title": "SampleBook",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
            },
        ).json()
        repo = app.state.repo
        importer = ArchiveImporter(
            repo,
            comics,
            manga,
            validator=ArchiveValidator(min_size_bytes=100),
            convert_pdf_to_cbz=True,
        )
        report = importer.import_path(created["id"], src_pdf, mode=ImportMode.MOVE)
        assert len(report.imported_files) == 1
        assert report.imported_files[0].endswith(".cbz")
        assert not src_pdf.exists()
        vols = repo.list_owned_volumes(created["id"])
        assert len(vols) == 1
        assert vols[0].archive_format == ArchiveFormat.CBZ
        assert (comics / created["folder_name"] / vols[0].filename).is_file()


def test_manual_convert_pdfs_endpoint_and_setting_toggle(tmp_path: Path) -> None:
    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    cfg = GrimoirrSettings(
        db_path=tmp_path / "api.db",
        comics_root=comics,
        manga_root=manga,
        scheduler_enabled=False,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        # Config toggle defaults to False and persists via PATCH
        assert client.get("/api/v1/system/config").json()["convert_pdf_to_cbz"] is False
        upd = client.patch("/api/v1/system/config", json={"convert_pdf_to_cbz": True})
        assert upd.status_code == 200
        assert upd.json()["convert_pdf_to_cbz"] is True

        assert client.post("/api/v1/series/999/convert-pdfs").status_code == 404

        created = client.post(
            "/api/v1/series",
            json={
                "title": "PdfComic",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
            },
        ).json()
        series_dir = comics / created["folder_name"]
        series_dir.mkdir(parents=True, exist_ok=True)
        pdf_file = _make_sample_pdf(series_dir / "PdfComic v01.pdf")
        repo = app.state.repo
        repo.add_owned_volume(
            OwnedVolume(
                series_id=created["id"],
                volume_label="v01",
                filename=pdf_file.name,
                archive_format=ArchiveFormat.PDF,
                edition_tier=EditionTier.VOLUME,
                score=100,
                size_bytes=pdf_file.stat().st_size,
            )
        )

        resp = client.post(f"/api/v1/series/{created['id']}/convert-pdfs")
        assert resp.status_code == 200
        data = resp.json()
        assert data["converted"] == 1
        assert data["failed"] == []
        assert data["files"] == ["PdfComic v01.cbz"]
        assert not pdf_file.exists()
        assert (series_dir / "PdfComic v01.cbz").is_file()

        vols = repo.list_owned_volumes(created["id"])
        assert len(vols) == 1
        assert vols[0].filename == "PdfComic v01.cbz"
        assert vols[0].archive_format == ArchiveFormat.CBZ


def test_convert_series_pdfs_filters_by_volume_ids(tmp_path: Path) -> None:
    comics = tmp_path / "comics"
    manga = tmp_path / "manga"
    cfg = GrimoirrSettings(
        db_path=tmp_path / "selective.db",
        comics_root=comics,
        manga_root=manga,
        scheduler_enabled=False,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/series",
            json={
                "title": "SelectivePdf",
                "media_type": "comics",
                "profile_id": DEFAULT_COMICS_PROFILE_ID,
            },
        ).json()
        series_dir = comics / created["folder_name"]
        series_dir.mkdir(parents=True, exist_ok=True)
        pdf1 = _make_sample_pdf(series_dir / "SelectivePdf v01.pdf")
        pdf2 = _make_sample_pdf(series_dir / "SelectivePdf v02.pdf")
        repo = app.state.repo
        repo.add_owned_volume(
            OwnedVolume(
                series_id=created["id"],
                volume_label="v01",
                filename=pdf1.name,
                archive_format=ArchiveFormat.PDF,
                edition_tier=EditionTier.VOLUME,
                score=100,
                size_bytes=pdf1.stat().st_size,
            )
        )
        repo.add_owned_volume(
            OwnedVolume(
                series_id=created["id"],
                volume_label="v02",
                filename=pdf2.name,
                archive_format=ArchiveFormat.PDF,
                edition_tier=EditionTier.VOLUME,
                score=100,
                size_bytes=pdf2.stat().st_size,
            )
        )
        vols = sorted(repo.list_owned_volumes(created["id"]), key=lambda v: v.filename)
        vol1_id = vols[0].id

        resp = client.post(
            f"/api/v1/series/{created['id']}/convert-pdfs",
            json={"volume_ids": [vol1_id]},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["converted"] == 1
        assert data["failed"] == []
        assert data["files"] == ["SelectivePdf v01.cbz"]

        assert not pdf1.exists()
        assert (series_dir / "SelectivePdf v01.cbz").is_file()
        assert pdf2.is_file()
        assert not (series_dir / "SelectivePdf v02.cbz").exists()

        after = {v.filename: v.archive_format for v in repo.list_owned_volumes(created["id"])}
        assert after == {
            "SelectivePdf v01.cbz": ArchiveFormat.CBZ,
            "SelectivePdf v02.pdf": ArchiveFormat.PDF,
        }


def test_pdf_converter_fallbacks_rotated_and_partial_image(tmp_path: Path) -> None:
    src_pdf = tmp_path / "edge.pdf"
    dst_cbz = tmp_path / "edge.cbz"
    doc = pymupdf.open()

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 120, 160), False)
    pix.clear_with(180)
    jpeg_bytes = pix.tobytes("jpeg", jpg_quality=85)

    # Page 1: full-page image but rotated 90 degrees -> render fallback
    p1 = doc.new_page(width=120, height=160)
    p1.insert_image(pymupdf.Rect(0, 0, 120, 160), stream=jpeg_bytes)
    p1.set_rotation(90)

    # Page 2: small embedded image covering <25% of page -> render fallback
    p2 = doc.new_page(width=200, height=200)
    p2.insert_image(pymupdf.Rect(10, 10, 50, 50), stream=jpeg_bytes)

    doc.save(src_pdf)
    doc.close()

    res = PdfToCbzConverter(dpi=72, jpeg_quality=80).convert(src_pdf, dst_cbz)
    assert res.page_count == 2
    assert res.lossless_pages == 0
    assert res.rendered_pages == 2


def test_pdf_converter_rejects_encrypted_pdf(tmp_path: Path) -> None:
    src_pdf = tmp_path / "locked.pdf"
    dst_cbz = tmp_path / "locked.cbz"
    doc = pymupdf.open()
    page = doc.new_page(width=100, height=100)
    page.insert_text((10, 50), "Secret")
    doc.save(src_pdf, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret")
    doc.close()

    with pytest.raises(ValueError, match="password-protected"):
        PdfToCbzConverter().convert(src_pdf, dst_cbz)
    assert not dst_cbz.exists()


def test_cleanup_stale_pdf_temps(tmp_path: Path) -> None:
    sub = tmp_path / "SeriesA"
    sub.mkdir()
    old_file = sub / ".grimoirr-pdf-old.cbz.tmp"
    fresh_file = sub / ".grimoirr-pdf-fresh.cbz.tmp"
    keep_file = sub / "normal.cbz"
    old_file.write_bytes(b"old")
    fresh_file.write_bytes(b"fresh")
    keep_file.write_bytes(b"keep")
    old_ts = time.time() - 7200
    os.utime(old_file, (old_ts, old_ts))

    assert cleanup_stale_pdf_temps(sub, max_age_seconds=3600, recursive=False) == 1
    assert not old_file.exists()
    assert fresh_file.exists()
    assert keep_file.exists()

    assert cleanup_stale_pdf_temps(tmp_path, max_age_seconds=0, recursive=True) == 1
    assert not fresh_file.exists()
    assert keep_file.exists()


def test_cleanup_stale_pdf_temps_skips_symlinks(tmp_path: Path) -> None:
    target = tmp_path / "real-target.cbz"
    target.write_bytes(b"precious")
    link = tmp_path / ".grimoirr-pdf-evil.cbz.tmp"
    if os.name == "posix":
        link.symlink_to(target)
        assert cleanup_stale_pdf_temps(tmp_path, max_age_seconds=0, recursive=True) == 0
        assert target.exists()
        assert link.is_symlink()


def test_pdf_converter_output_mode_0644(tmp_path: Path) -> None:
    src_pdf = _make_sample_pdf(tmp_path / "perm.pdf")
    dst_cbz = tmp_path / "perm.cbz"
    PdfToCbzConverter(dpi=100, jpeg_quality=85).convert(src_pdf, dst_cbz)
    if os.name == "posix":
        assert stat.S_IMODE(dst_cbz.stat().st_mode) == 0o644
