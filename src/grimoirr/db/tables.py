"""SQLAlchemy ORM tables for Grimoirr."""

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from grimoirr.db.engine import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class QualityProfileTable(Base):
    __tablename__ = "quality_profiles"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    media_type: Mapped[str] = mapped_column(String(16), nullable=False)
    allow_singles: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    singles_policy: Mapped[str] = mapped_column(String(16), default="off", nullable=False)
    upgrade_mode: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(64), default="en", nullable=False)
    min_seeders: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    usenet_bonus: Mapped[int] = mapped_column(Integer, default=200, nullable=False)
    digital_bonus: Mapped[int] = mapped_column(Integer, default=150, nullable=False)
    min_size_bytes: Mapped[int] = mapped_column(Integer, default=1_000_000, nullable=False)
    custom_formats_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)


class SeriesTable(Base):
    __tablename__ = "series"
    __table_args__ = (
        UniqueConstraint("media_type", "folder_name", name="uq_series_media_folder"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    media_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    profile_id: Mapped[str] = mapped_column(
        String(80), ForeignKey("quality_profiles.id"), nullable=False
    )
    external_provider: Mapped[str | None] = mapped_column(String(40), nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    total_volumes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="wanted", nullable=False)
    folder_name: Mapped[str] = mapped_column(String(300), nullable=False)
    cover_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    synopsis: Mapped[str | None] = mapped_column(Text, nullable=True)
    authors: Mapped[str | None] = mapped_column(String(300), nullable=True)
    publisher: Mapped[str | None] = mapped_column(String(120), nullable=True)
    start_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    publication_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    genres: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class OwnedVolumeTable(Base):
    __tablename__ = "owned_volumes"
    __table_args__ = (
        UniqueConstraint("series_id", "filename", name="uq_owned_volumes_series_filename"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("series.id", ondelete="CASCADE"), nullable=False, index=True
    )
    volume_label: Mapped[str] = mapped_column(String(80), nullable=False)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    archive_format: Mapped[str] = mapped_column(String(16), default="unknown", nullable=False)
    edition_tier: Mapped[str] = mapped_column(String(24), default="unknown", nullable=False)
    score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class BlocklistTable(Base):
    __tablename__ = "blocklist"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("series.id", ondelete="CASCADE"), nullable=True, index=True
    )
    release_title: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    normalized_title: Mapped[str] = mapped_column(
        String(500), default="", nullable=False, index=True
    )
    protocol: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class QueueItemTable(Base):
    __tablename__ = "queue_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("series.id", ondelete="CASCADE"), nullable=False, index=True
    )
    client: Mapped[str] = mapped_column(String(24), nullable=False)
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    release_title: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class ImportHistoryTable(Base):
    __tablename__ = "import_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("series.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class VolumeMonitorTable(Base):
    __tablename__ = "series_volume_monitors"
    __table_args__ = (
        UniqueConstraint("series_id", "volume_number", name="uq_volume_monitors_series_vol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("series.id", ondelete="CASCADE"), nullable=False, index=True
    )
    volume_number: Mapped[int] = mapped_column(Integer, nullable=False)
    monitored: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class AppSettingTable(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
