"""Typed repository layer for Grimoirr persistence."""

import json
import re

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from grimoirr.db.tables import (
    AppSettingTable,
    BlocklistTable,
    ImportHistoryTable,
    OwnedVolumeTable,
    QualityProfileTable,
    SeriesTable,
    VolumeMonitorTable,
)
from grimoirr.models import (
    BlocklistEntry,
    CustomFormatRule,
    ImportHistoryEntry,
    MediaType,
    OwnedVolume,
    QualityProfile,
    ReleaseProtocol,
    SeriesCreate,
    SeriesResponse,
    SeriesStatus,
    SeriesUpdate,
    SinglesPolicy,
    SystemStats,
    UpgradeMode,
    sanitize_folder_name,
)

_RELEASE_EXT_RE = re.compile(
    r"\.(?:nzb|torrent|cbz|cbr|cb7|cbt|zip|rar|7z|pdf|epub)$",
    re.IGNORECASE,
)


def normalize_release_title(title: str) -> str:
    """Return a canonical lowercase space-separated key for release title matching."""
    cleaned = re.sub(r"^_UNPACK_", "", title.strip(), flags=re.IGNORECASE)
    while True:
        stripped = _RELEASE_EXT_RE.sub("", cleaned)
        if stripped == cleaned:
            break
        cleaned = stripped.rstrip()
    return re.sub(r"[\W_]+", " ", cleaned.casefold()).strip()


DEFAULT_COMICS_PROFILE_ID = "comics-collected-default"
DEFAULT_MANGA_PROFILE_ID = "manga-tankobon-default"

DEFAULT_PROFILES: tuple[QualityProfile, ...] = (
    QualityProfile(
        id=DEFAULT_COMICS_PROFILE_ID,
        name="Comics (Collected Editions)",
        media_type=MediaType.COMICS,
        allow_singles=False,
        upgrade_mode=UpgradeMode.AUTO,
        preferred_language="en",
        min_seeders=1,
        usenet_bonus=200,
        digital_bonus=150,
    ),
    QualityProfile(
        id=DEFAULT_MANGA_PROFILE_ID,
        name="Manga (Tankobon Volumes)",
        media_type=MediaType.MANGA,
        allow_singles=False,
        upgrade_mode=UpgradeMode.AUTO,
        preferred_language="en",
        min_seeders=1,
        usenet_bonus=200,
        digital_bonus=150,
    ),
)


class GrimoirrRepository:
    """Cohesive CRUD repository wrapping a SQLAlchemy sessionmaker."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @staticmethod
    def _row_to_profile(row: QualityProfileTable) -> QualityProfile:
        raw_formats = json.loads(row.custom_formats_json)
        return QualityProfile(
            id=row.id,
            name=row.name,
            media_type=MediaType(row.media_type),
            allow_singles=row.allow_singles,
            singles_policy=SinglesPolicy(row.singles_policy),
            upgrade_mode=UpgradeMode(row.upgrade_mode),
            preferred_language=row.preferred_language,
            min_seeders=row.min_seeders,
            usenet_bonus=row.usenet_bonus,
            digital_bonus=row.digital_bonus,
            min_size_bytes=row.min_size_bytes,
            custom_formats=[CustomFormatRule.model_validate(item) for item in raw_formats],
        )

    def seed_default_profiles(self) -> None:
        """Ensure default comics and manga quality profiles exist."""
        with self._session_factory() as session:
            for profile in DEFAULT_PROFILES:
                stmt = (
                    sqlite_insert(QualityProfileTable)
                    .values(
                        id=profile.id,
                        name=profile.name,
                        media_type=profile.media_type.value,
                        allow_singles=profile.singles_policy != SinglesPolicy.OFF,
                        singles_policy=profile.singles_policy.value,
                        upgrade_mode=profile.upgrade_mode.value,
                        preferred_language=profile.preferred_language,
                        min_seeders=profile.min_seeders,
                        usenet_bonus=profile.usenet_bonus,
                        digital_bonus=profile.digital_bonus,
                        min_size_bytes=profile.min_size_bytes,
                        custom_formats_json=json.dumps(
                            [rule.model_dump() for rule in profile.custom_formats]
                        ),
                    )
                    .on_conflict_do_nothing(index_elements=["id"])
                )
                session.execute(stmt)
            session.commit()

    def list_profiles(self) -> list[QualityProfile]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(QualityProfileTable).order_by(QualityProfileTable.id)
            ).all()
            return [self._row_to_profile(row) for row in rows]

    def get_profile(self, profile_id: str) -> QualityProfile | None:
        with self._session_factory() as session:
            row = session.get(QualityProfileTable, profile_id)
            return self._row_to_profile(row) if row is not None else None

    def create_profile(self, profile: QualityProfile) -> QualityProfile:
        """Insert a new quality profile, raising IntegrityError if the id already exists."""
        formats_json = json.dumps([rule.model_dump() for rule in profile.custom_formats])
        with self._session_factory() as session:
            row = QualityProfileTable(
                id=profile.id,
                name=profile.name,
                media_type=profile.media_type.value,
                allow_singles=profile.singles_policy != SinglesPolicy.OFF,
                singles_policy=profile.singles_policy.value,
                upgrade_mode=profile.upgrade_mode.value,
                preferred_language=profile.preferred_language,
                min_seeders=profile.min_seeders,
                usenet_bonus=profile.usenet_bonus,
                digital_bonus=profile.digital_bonus,
                min_size_bytes=profile.min_size_bytes,
                custom_formats_json=formats_json,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return self._row_to_profile(row)

    def upsert_profile(self, profile: QualityProfile) -> QualityProfile:
        formats_json = json.dumps([rule.model_dump() for rule in profile.custom_formats])
        with self._session_factory() as session:
            stmt = (
                sqlite_insert(QualityProfileTable)
                .values(
                    id=profile.id,
                    name=profile.name,
                    media_type=profile.media_type.value,
                    allow_singles=profile.singles_policy != SinglesPolicy.OFF,
                    singles_policy=profile.singles_policy.value,
                    upgrade_mode=profile.upgrade_mode.value,
                    preferred_language=profile.preferred_language,
                    min_seeders=profile.min_seeders,
                    usenet_bonus=profile.usenet_bonus,
                    digital_bonus=profile.digital_bonus,
                    min_size_bytes=profile.min_size_bytes,
                    custom_formats_json=formats_json,
                )
                .on_conflict_do_update(
                    index_elements=["id"],
                    set_={
                        "name": profile.name,
                        "media_type": profile.media_type.value,
                        "allow_singles": profile.singles_policy != SinglesPolicy.OFF,
                        "singles_policy": profile.singles_policy.value,
                        "upgrade_mode": profile.upgrade_mode.value,
                        "preferred_language": profile.preferred_language,
                        "min_seeders": profile.min_seeders,
                        "usenet_bonus": profile.usenet_bonus,
                        "digital_bonus": profile.digital_bonus,
                        "min_size_bytes": profile.min_size_bytes,
                        "custom_formats_json": formats_json,
                    },
                )
            )
            session.execute(stmt)
            session.commit()
            row = session.get(QualityProfileTable, profile.id)
            assert row is not None
            return self._row_to_profile(row)

    def delete_profile(self, profile_id: str) -> tuple[bool, str | None]:
        """Delete a custom profile if unused. Returns (deleted, error_reason)."""
        if profile_id in {DEFAULT_COMICS_PROFILE_ID, DEFAULT_MANGA_PROFILE_ID}:
            return False, "Default profiles cannot be deleted."
        with self._session_factory() as session:
            in_use = session.scalars(
                select(SeriesTable.id).where(SeriesTable.profile_id == profile_id).limit(1)
            ).first()
            if in_use is not None:
                return False, "Profile is currently assigned to one or more series."
            try:
                res = session.execute(
                    delete(QualityProfileTable).where(QualityProfileTable.id == profile_id)
                )
                session.commit()
            except IntegrityError:
                session.rollback()
                return False, "Profile is currently assigned to one or more series."
            return (res.rowcount or 0) > 0, None

    def create_series(self, payload: SeriesCreate) -> SeriesResponse:
        folder = sanitize_folder_name(payload.folder_name or payload.title)
        with self._session_factory() as session:
            row = SeriesTable(
                title=payload.title.strip(),
                media_type=payload.media_type.value,
                profile_id=payload.profile_id,
                external_provider=payload.external_provider,
                external_id=payload.external_id,
                total_volumes=payload.total_volumes,
                status=payload.status.value,
                folder_name=folder,
                cover_url=payload.cover_url,
                synopsis=payload.synopsis,
                authors=payload.authors,
                publisher=payload.publisher,
                start_year=payload.start_year,
                end_year=payload.end_year,
                publication_status=payload.publication_status,
                genres=payload.genres,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return SeriesResponse.model_validate(row)

    def list_series(self, media_type: MediaType | None = None) -> list[SeriesResponse]:
        with self._session_factory() as session:
            vol_count = func.count(OwnedVolumeTable.id).label("owned_volumes")
            stmt = (
                select(SeriesTable, vol_count)
                .outerjoin(OwnedVolumeTable, OwnedVolumeTable.series_id == SeriesTable.id)
                .group_by(SeriesTable.id)
                .order_by(SeriesTable.title)
            )
            if media_type is not None:
                stmt = stmt.where(SeriesTable.media_type == media_type.value)
            results: list[SeriesResponse] = []
            for row, count in session.execute(stmt).all():
                item = SeriesResponse.model_validate(row)
                item.owned_volumes = int(count or 0)
                results.append(item)
            return results

    def get_series(self, series_id: int) -> SeriesResponse | None:
        with self._session_factory() as session:
            row = session.get(SeriesTable, series_id)
            if row is None:
                return None
            count = session.scalar(
                select(func.count(OwnedVolumeTable.id)).where(
                    OwnedVolumeTable.series_id == series_id
                )
            )
            item = SeriesResponse.model_validate(row)
            item.owned_volumes = int(count or 0)
            return item

    def delete_series(self, series_id: int) -> bool:
        with self._session_factory() as session:
            res = session.execute(delete(SeriesTable).where(SeriesTable.id == series_id))
            session.commit()
            return (res.rowcount or 0) > 0

    def update_series_total_volumes(self, series_id: int, total_volumes: int | None) -> bool:
        with self._session_factory() as session:
            res = session.execute(
                update(SeriesTable)
                .where(SeriesTable.id == series_id)
                .values(total_volumes=total_volumes)
            )
            session.commit()
            return (res.rowcount or 0) > 0

    def update_series_status(self, series_id: int, status: SeriesStatus) -> bool:
        with self._session_factory() as session:
            res = session.execute(
                update(SeriesTable)
                .where(SeriesTable.id == series_id)
                .values(status=status.value)
            )
            session.commit()
            return (res.rowcount or 0) > 0

    def update_series(self, series_id: int, patch: SeriesUpdate) -> SeriesResponse | None:
        values: dict[str, object] = {}
        if patch.status is not None:
            values["status"] = patch.status.value
        if patch.profile_id is not None:
            values["profile_id"] = patch.profile_id
        if "total_volumes" in patch.model_fields_set:
            values["total_volumes"] = patch.total_volumes
        if patch.folder_name is not None:
            values["folder_name"] = sanitize_folder_name(patch.folder_name)
        for field in (
            "cover_url",
            "external_provider",
            "external_id",
            "synopsis",
            "authors",
            "publisher",
            "start_year",
            "end_year",
            "publication_status",
            "genres",
        ):
            if field in patch.model_fields_set:
                values[field] = getattr(patch, field)
        with self._session_factory() as session:
            if values:
                res = session.execute(
                    update(SeriesTable).where(SeriesTable.id == series_id).values(**values)
                )
                if (res.rowcount or 0) == 0:
                    return None
                session.commit()
        return self.get_series(series_id)

    def add_owned_volume(self, volume: OwnedVolume) -> OwnedVolume:
        with self._session_factory() as session:
            stmt = (
                sqlite_insert(OwnedVolumeTable)
                .values(
                    series_id=volume.series_id,
                    volume_label=volume.volume_label,
                    filename=volume.filename,
                    archive_format=volume.archive_format.value,
                    edition_tier=volume.edition_tier.value,
                    score=volume.score,
                    size_bytes=volume.size_bytes,
                )
                .on_conflict_do_update(
                    index_elements=["series_id", "filename"],
                    set_={
                        "volume_label": volume.volume_label,
                        "archive_format": volume.archive_format.value,
                        "edition_tier": volume.edition_tier.value,
                        "score": volume.score,
                        "size_bytes": volume.size_bytes,
                    },
                )
            )
            session.execute(stmt)
            session.commit()
            row = session.scalars(
                select(OwnedVolumeTable).where(
                    OwnedVolumeTable.series_id == volume.series_id,
                    OwnedVolumeTable.filename == volume.filename,
                )
            ).one()
            return OwnedVolume.model_validate(row)

    def add_owned_volumes_bulk(self, volumes: list[OwnedVolume]) -> int:
        if not volumes:
            return 0
        with self._session_factory() as session:
            for volume in volumes:
                stmt = (
                    sqlite_insert(OwnedVolumeTable)
                    .values(
                        series_id=volume.series_id,
                        volume_label=volume.volume_label,
                        filename=volume.filename,
                        archive_format=volume.archive_format.value,
                        edition_tier=volume.edition_tier.value,
                        score=volume.score,
                        size_bytes=volume.size_bytes,
                    )
                    .on_conflict_do_update(
                        index_elements=["series_id", "filename"],
                        set_={
                            "volume_label": volume.volume_label,
                            "archive_format": volume.archive_format.value,
                            "edition_tier": volume.edition_tier.value,
                            "score": volume.score,
                            "size_bytes": volume.size_bytes,
                        },
                    )
                )
                session.execute(stmt)
            session.commit()
        return len(volumes)

    def prune_owned_volumes(self, series_id: int, keep_filenames: set[str]) -> int:
        with self._session_factory() as session:
            stmt = delete(OwnedVolumeTable).where(OwnedVolumeTable.series_id == series_id)
            if keep_filenames:
                stmt = stmt.where(OwnedVolumeTable.filename.not_in(keep_filenames))
            res = session.execute(stmt)
            session.commit()
            return int(res.rowcount or 0)

    def is_blocklisted(self, release_title: str, series_id: int | None = None) -> bool:
        norm = normalize_release_title(release_title)
        with self._session_factory() as session:
            title_clause = (
                (BlocklistTable.normalized_title == norm)
                | (BlocklistTable.release_title == release_title)
                if norm
                else (BlocklistTable.release_title == release_title)
            )
            stmt = select(BlocklistTable).where(title_clause)
            if series_id is not None:
                stmt = stmt.where(
                    (BlocklistTable.series_id == series_id) | (BlocklistTable.series_id.is_(None))
                )
            else:
                stmt = stmt.where(BlocklistTable.series_id.is_(None))
            return session.scalars(stmt).first() is not None

    def delete_blocklist_entry(self, entry_id: int) -> bool:
        with self._session_factory() as session:
            res = session.execute(delete(BlocklistTable).where(BlocklistTable.id == entry_id))
            session.commit()
            return (res.rowcount or 0) > 0

    def add_blocklist_entry(
        self,
        release_title: str,
        protocol: ReleaseProtocol,
        reason: str,
        series_id: int | None = None,
    ) -> BlocklistEntry:
        norm = normalize_release_title(release_title)
        with self._session_factory() as session:
            dup_stmt = select(BlocklistTable).where(
                BlocklistTable.normalized_title == norm
                if norm
                else BlocklistTable.release_title == release_title
            )
            if series_id is not None:
                dup_stmt = dup_stmt.where(BlocklistTable.series_id == series_id)
            else:
                dup_stmt = dup_stmt.where(BlocklistTable.series_id.is_(None))
            existing = session.scalars(dup_stmt).first()
            if existing is not None:
                return BlocklistEntry.model_validate(existing)
            row = BlocklistTable(
                series_id=series_id,
                release_title=release_title,
                normalized_title=norm,
                protocol=protocol.value,
                reason=reason,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return BlocklistEntry.model_validate(row)

    def find_series_by_external_id(self, provider: str, external_id: str) -> SeriesResponse | None:
        with self._session_factory() as session:
            stmt = select(SeriesTable).where(
                SeriesTable.external_provider == provider,
                SeriesTable.external_id == external_id,
            )
            row = session.scalars(stmt).first()
            return SeriesResponse.model_validate(row) if row is not None else None

    def list_owned_volumes(self, series_id: int) -> list[OwnedVolume]:
        with self._session_factory() as session:
            stmt = (
                select(OwnedVolumeTable)
                .where(OwnedVolumeTable.series_id == series_id)
                .order_by(OwnedVolumeTable.filename)
            )
            rows = session.scalars(stmt).all()
            return [OwnedVolume.model_validate(row) for row in rows]

    def get_owned_volume(self, series_id: int, volume_id: int) -> OwnedVolume | None:
        with self._session_factory() as session:
            row = session.scalars(
                select(OwnedVolumeTable).where(
                    OwnedVolumeTable.id == volume_id,
                    OwnedVolumeTable.series_id == series_id,
                )
            ).first()
            return OwnedVolume.model_validate(row) if row is not None else None

    def delete_owned_volume(self, series_id: int, volume_id: int) -> bool:
        with self._session_factory() as session:
            res = session.execute(
                delete(OwnedVolumeTable).where(
                    OwnedVolumeTable.id == volume_id,
                    OwnedVolumeTable.series_id == series_id,
                )
            )
            session.commit()
            return (res.rowcount or 0) > 0

    def rename_owned_volumes_bulk(
        self,
        series_id: int,
        updates: list[tuple[int, str, str]],
    ) -> int:
        """Atomically rename owned volume rows using temporary names to avoid unique collisions."""
        if not updates:
            return 0
        with self._session_factory() as session:
            for idx, (vol_id, _new_filename, _new_label) in enumerate(updates):
                session.execute(
                    update(OwnedVolumeTable)
                    .where(
                        OwnedVolumeTable.id == vol_id,
                        OwnedVolumeTable.series_id == series_id,
                    )
                    .values(filename=f".grimoirr.rename.{vol_id}.{idx}.tmp")
                )
            updated = 0
            for vol_id, new_filename, new_label in updates:
                res = session.execute(
                    update(OwnedVolumeTable)
                    .where(
                        OwnedVolumeTable.id == vol_id,
                        OwnedVolumeTable.series_id == series_id,
                    )
                    .values(filename=new_filename, volume_label=new_label)
                )
                updated += int(res.rowcount or 0)
            session.commit()
            return updated

    def get_volume_monitors(self, series_id: int) -> dict[int, bool]:
        with self._session_factory() as session:
            rows = session.execute(
                select(VolumeMonitorTable.volume_number, VolumeMonitorTable.monitored).where(
                    VolumeMonitorTable.series_id == series_id
                )
            ).all()
            return {int(vol_num): bool(monitored) for vol_num, monitored in rows}

    def set_volume_monitored(self, series_id: int, volume_number: int, monitored: bool) -> bool:
        with self._session_factory() as session:
            stmt = (
                sqlite_insert(VolumeMonitorTable)
                .values(
                    series_id=series_id,
                    volume_number=volume_number,
                    monitored=monitored,
                )
                .on_conflict_do_update(
                    index_elements=["series_id", "volume_number"],
                    set_={"monitored": monitored},
                )
            )
            session.execute(stmt)
            session.commit()
            return True

    def set_volumes_monitored_bulk(
        self, series_id: int, volume_numbers: list[int], monitored: bool
    ) -> int:
        if not volume_numbers:
            return 0
        with self._session_factory() as session:
            for vol_num in volume_numbers:
                stmt = (
                    sqlite_insert(VolumeMonitorTable)
                    .values(
                        series_id=series_id,
                        volume_number=vol_num,
                        monitored=monitored,
                    )
                    .on_conflict_do_update(
                        index_elements=["series_id", "volume_number"],
                        set_={"monitored": monitored},
                    )
                )
                session.execute(stmt)
            session.commit()
        return len(volume_numbers)

    def get_setting(self, key: str) -> str | None:
        with self._session_factory() as session:
            row = session.get(AppSettingTable, key)
            return row.value if row is not None else None

    def set_setting(self, key: str, value: str) -> None:
        with self._session_factory() as session:
            stmt = (
                sqlite_insert(AppSettingTable)
                .values(key=key, value=value)
                .on_conflict_do_update(
                    index_elements=["key"],
                    set_={"value": value},
                )
            )
            session.execute(stmt)
            session.commit()

    def set_settings_bulk(self, items: dict[str, str]) -> None:
        if not items:
            return
        with self._session_factory() as session:
            for key, value in items.items():
                stmt = (
                    sqlite_insert(AppSettingTable)
                    .values(key=key, value=value)
                    .on_conflict_do_update(
                        index_elements=["key"],
                        set_={"value": value},
                    )
                )
                session.execute(stmt)
            session.commit()

    def list_settings(self, prefix: str = "") -> dict[str, str]:
        with self._session_factory() as session:
            stmt = select(AppSettingTable.key, AppSettingTable.value)
            if prefix:
                stmt = stmt.where(AppSettingTable.key.startswith(prefix, autoescape=True))
            return {str(k): str(v) for k, v in session.execute(stmt).all()}

    def list_blocklist(self, limit: int = 200, offset: int = 0) -> list[BlocklistEntry]:
        with self._session_factory() as session:
            stmt = (
                select(BlocklistTable)
                .order_by(BlocklistTable.created_at.desc(), BlocklistTable.id.desc())
                .limit(limit)
                .offset(offset)
            )
            rows = session.scalars(stmt).all()
            return [BlocklistEntry.model_validate(row) for row in rows]

    def count_blocklist(self) -> int:
        with self._session_factory() as session:
            return int(
                session.scalar(select(func.count()).select_from(BlocklistTable)) or 0
            )

    def add_import_history(
        self, series_id: int, filename: str, size_bytes: int, score: int
    ) -> ImportHistoryEntry:
        with self._session_factory() as session:
            row = ImportHistoryTable(
                series_id=series_id,
                filename=filename,
                size_bytes=size_bytes,
                score=score,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return ImportHistoryEntry.model_validate(row)

    def list_import_history(
        self, limit: int = 100, offset: int = 0
    ) -> list[ImportHistoryEntry]:
        with self._session_factory() as session:
            stmt = (
                select(ImportHistoryTable, SeriesTable.title)
                .outerjoin(SeriesTable, SeriesTable.id == ImportHistoryTable.series_id)
                .order_by(ImportHistoryTable.imported_at.desc(), ImportHistoryTable.id.desc())
                .limit(limit)
                .offset(offset)
            )
            results: list[ImportHistoryEntry] = []
            for row, series_title in session.execute(stmt).all():
                entry = ImportHistoryEntry.model_validate(row)
                entry.series_title = series_title
                results.append(entry)
            return results

    def count_import_history(self) -> int:
        with self._session_factory() as session:
            return int(
                session.scalar(select(func.count()).select_from(ImportHistoryTable)) or 0
            )

    def get_system_stats(self) -> SystemStats:
        with self._session_factory() as session:
            rows = session.execute(
                select(SeriesTable.status, func.count()).group_by(SeriesTable.status)
            ).all()
            by_status = {str(st): int(cnt) for st, cnt in rows}
            owned_volumes = int(
                session.scalar(select(func.count()).select_from(OwnedVolumeTable)) or 0
            )
            return SystemStats(
                series=sum(by_status.values()),
                wanted=by_status.get(SeriesStatus.WANTED.value, 0),
                downloading=by_status.get(SeriesStatus.DOWNLOADING.value, 0),
                complete=by_status.get(SeriesStatus.COMPLETE.value, 0),
                owned_volumes=owned_volumes,
            )
