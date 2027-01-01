"""Background asyncio automation scheduler for import, watchdog, and wanted search sweeps."""

import asyncio
import json
import logging
import re
import threading
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
from pydantic import BaseModel

from grimoirr.adapters.komga import KomgaClient
from grimoirr.adapters.prowlarr import ProwlarrClient
from grimoirr.adapters.sabnzbd import SabnzbdClient
from grimoirr.adapters.transmission import TransmissionClient
from grimoirr.config import GrimoirrSettings
from grimoirr.db import GrimoirrRepository
from grimoirr.importer import (
    ArchiveImporter,
    ArchiveValidator,
    FileRenamer,
    ImportMode,
    ImportReport,
    NamingConfig,
)
from grimoirr.models import (
    MediaType,
    ReleaseProtocol,
    SeriesResponse,
    SeriesStatus,
    SinglesPolicy,
    UpgradeAction,
    UpgradeMode,
)
from grimoirr.notifications import TelegramNotifier
from grimoirr.scoring import QualityScorer
from grimoirr.scoring.engine import protocol_neutral_score, title_matches_expected
from grimoirr.scoring.parser import ReleaseParser
from grimoirr.watchdog import QueueWatchdog

logger = logging.getLogger(__name__)

STALE_DOWNLOADING_GRACE_MINUTES = 10
_NORM_RE = re.compile(r"[^\W_]+", re.UNICODE)


class JobStatus(BaseModel):
    name: str
    interval_seconds: int
    enabled: bool = True
    running: bool = False
    last_run: datetime | None = None
    last_result: dict[str, object] | None = None
    last_error: str | None = None


class SchedulerStatus(BaseModel):
    enabled: bool
    remove_completed_torrents: bool = False
    jobs: list[JobStatus]


_PROCESSED_SETTINGS_KEY = "sched:processed_downloads"
_PROCESSED_MAX_ENTRIES = 500
_SEARCH_LAST_RUN_KEY = "sched:last_run:search"


class AutomationScheduler:
    """Pure-asyncio periodic automation loop for hands-off comics & manga workflows."""

    @staticmethod
    def normalize_text(text: str) -> str:
        """Normalize text to space-joined Unicode word tokens for matching."""
        return " ".join(_NORM_RE.findall(text.casefold()))

    @staticmethod
    def parse_bool_setting(raw: str | None, default: bool) -> bool:
        """Parse a persisted boolean setting string with a fallback default."""
        if raw is None:
            return default
        return raw.strip().lower() not in {"false", "0", "no", "off"}

    @staticmethod
    def is_confined_existing(candidate: Path, base_resolved: Path) -> bool:
        """Return True when candidate exists, is not a symlink, and lies inside base_resolved."""
        if not candidate.exists() or candidate.is_symlink():
            return False
        resolved = candidate.resolve()
        return resolved.is_relative_to(base_resolved) and resolved != base_resolved

    @classmethod
    def resolve_under(cls, base_dir: Path, raw_path: str | None, fallback_name: str) -> Path | None:
        """Resolve a download path safely confined inside the container's mounted root."""
        base_resolved = base_dir.resolve()
        if raw_path:
            direct = Path(raw_path)
            if cls.is_confined_existing(direct, base_resolved):
                return direct
            if direct.name and direct.name not in {".", ".."}:
                rebased = base_dir / direct.name
                if cls.is_confined_existing(rebased, base_resolved):
                    return rebased
        if fallback_name and fallback_name not in {".", ".."}:
            candidate = base_dir / fallback_name
            if cls.is_confined_existing(candidate, base_resolved):
                return candidate
        return None

    @classmethod
    def match_series_for_download(
        cls, download_name: str, series_list: list[SeriesResponse]
    ) -> SeriesResponse | None:
        """Match a download folder/file name strictly by prefix + boundary token; None on ties."""
        matches: list[tuple[int, SeriesResponse]] = []
        for series in series_list:
            best_len = 0
            for candidate in (series.folder_name, series.title):
                if candidate and title_matches_expected(download_name, candidate):
                    best_len = max(best_len, len(cls.normalize_text(candidate)))
            if best_len > 0:
                matches.append((best_len, series))
        if not matches:
            return None
        matches.sort(key=lambda item: item[0], reverse=True)
        if len(matches) > 1 and matches[0][0] == matches[1][0]:
            return None
        return matches[0][1]

    @staticmethod
    def matches_komga_library(
        lib_name: str, lib_root: str, media_type: MediaType, cfg: GrimoirrSettings
    ) -> bool:
        """Return True if a Komga library corresponds to the given media type root."""
        root_path = cfg.comics_root if media_type == MediaType.COMICS else cfg.manga_root
        return KomgaClient.matches_library(lib_name, lib_root, media_type, root_path)

    def __init__(self, settings: GrimoirrSettings, repo: GrimoirrRepository) -> None:
        self._settings = settings
        self._repo = repo
        self._parser = ReleaseParser()
        self._scorer = QualityScorer(self._parser)
        self._tasks: list[asyncio.Task[None]] = []
        self._locks = {
            "import": asyncio.Lock(),
            "watchdog": asyncio.Lock(),
            "search": asyncio.Lock(),
        }
        self._remove_completed_torrents = self.parse_bool_setting(
            self._repo.get_setting("remove_completed_torrents"),
            settings.remove_completed_torrents,
        )
        self._state_lock = threading.Lock()
        self._processed_downloads: list[str] = self._load_processed_downloads()
        self._processed_set: set[str] = set(self._processed_downloads)
        self._idle_import_mode = False
        self._wake_events: dict[str, asyncio.Event] = {
            "import": asyncio.Event(),
            "watchdog": asyncio.Event(),
        }
        self._on_series_imported = None
        self._http_client: httpx.AsyncClient | None = None
        self._tx_client: TransmissionClient | None = None
        self._tx_fingerprint: tuple[object, ...] | None = None
        self._sab_client: SabnzbdClient | None = None
        self._sab_fingerprint: tuple[object, ...] | None = None
        self._jobs = {
            "import": JobStatus(
                name="import",
                interval_seconds=max(10, settings.import_poll_seconds),
                enabled=self.parse_bool_setting(
                    self._repo.get_setting("scheduler_job_import_enabled"), True
                ),
            ),
            "watchdog": JobStatus(
                name="watchdog",
                interval_seconds=max(60, settings.watchdog_interval_minutes * 60),
                enabled=self.parse_bool_setting(
                    self._repo.get_setting("scheduler_job_watchdog_enabled"), True
                ),
            ),
            "search": JobStatus(
                name="search",
                interval_seconds=max(60, settings.search_interval_minutes * 60),
                enabled=self.parse_bool_setting(
                    self._repo.get_setting("scheduler_job_search_enabled"), True
                ),
            ),
        }
        raw_search_ts = self._repo.get_setting(_SEARCH_LAST_RUN_KEY)
        if raw_search_ts:
            with suppress(ValueError):
                self._jobs["search"].last_run = datetime.fromisoformat(raw_search_ts)

    def _load_processed_downloads(self) -> list[str]:
        raw = self._repo.get_setting(_PROCESSED_SETTINGS_KEY)
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return []
        if not isinstance(data, list):
            return []
        return [str(x) for x in data if isinstance(x, str)][-_PROCESSED_MAX_ENTRIES:]

    def _mark_processed(self, key: str) -> None:
        with self._state_lock:
            if key in self._processed_set:
                return
            self._processed_downloads.append(key)
            self._processed_set.add(key)
            if len(self._processed_downloads) > _PROCESSED_MAX_ENTRIES:
                overflow = self._processed_downloads[:-_PROCESSED_MAX_ENTRIES]
                self._processed_downloads = self._processed_downloads[-_PROCESSED_MAX_ENTRIES:]
                self._processed_set.difference_update(overflow)

    def _is_processed(self, key: str) -> bool:
        with self._state_lock:
            return key in self._processed_set

    def _flush_processed(self) -> None:
        with self._state_lock:
            snapshot = json.dumps(self._processed_downloads)
        self._repo.set_setting(_PROCESSED_SETTINGS_KEY, snapshot)

    def set_import_callback(self, callback) -> None:
        self._on_series_imported = callback

    def notify_download_started(self) -> None:
        self._idle_import_mode = False
        for event in self._wake_events.values():
            event.set()

    def start(self) -> None:
        if not self._settings.scheduler_enabled or self._tasks:
            return
        search_delay = 120
        last_search = self._jobs["search"].last_run
        if last_search is not None:
            now = datetime.now(UTC)
            if last_search.tzinfo is None:
                last_search = last_search.replace(tzinfo=UTC)
            elapsed = (now - last_search).total_seconds()
            remaining = self._jobs["search"].interval_seconds - elapsed
            search_delay = max(60, int(remaining))
        self._tasks = [
            asyncio.create_task(self._loop("import", initial_delay=15)),
            asyncio.create_task(self._loop("watchdog", initial_delay=45)),
            asyncio.create_task(self._loop("search", initial_delay=search_delay)),
        ]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()
        if self._http_client is not None:
            with suppress(Exception):
                await self._http_client.aclose()
            self._http_client = None
        self._tx_client = None
        self._sab_client = None
        self._tx_fingerprint = None
        self._sab_fingerprint = None

    def status(self) -> SchedulerStatus:
        return SchedulerStatus(
            enabled=self._settings.scheduler_enabled,
            remove_completed_torrents=self._remove_completed_torrents,
            jobs=list(self._jobs.values()),
        )

    def set_job_enabled(self, name: str, enabled: bool) -> JobStatus:
        if name not in self._jobs:
            raise ValueError(f"Unknown scheduler job: {name}")
        self._jobs[name].enabled = enabled
        self._repo.set_setting(f"scheduler_job_{name}_enabled", "true" if enabled else "false")
        return self._jobs[name]

    def set_remove_completed_torrents(self, enabled: bool) -> bool:
        was_enabled = self._remove_completed_torrents
        self._remove_completed_torrents = enabled
        self._repo.set_setting("remove_completed_torrents", "true" if enabled else "false")
        if enabled and not was_enabled:
            with self._state_lock:
                self._processed_downloads = [
                    k for k in self._processed_downloads if not k.startswith("tx:")
                ]
                self._processed_set = set(self._processed_downloads)
            self._flush_processed()
        return self._remove_completed_torrents

    async def run_job(self, name: str) -> dict[str, object]:
        if name not in self._jobs:
            raise ValueError(f"Unknown scheduler job: {name}")
        lock = self._locks[name]
        job = self._jobs[name]
        if lock.locked():
            return {"status": "already_running", "job": name}
        async with lock:
            job.running = True
            try:
                if name == "import":
                    result = await self.run_import_sweep()
                elif name == "watchdog":
                    result = await self.run_watchdog_sweep()
                else:
                    result = await self.run_wanted_search()
                job.last_run = datetime.now(UTC)
                job.last_result = result
                job.last_error = None
                if name == "search":
                    self._repo.set_setting(_SEARCH_LAST_RUN_KEY, job.last_run.isoformat())
                return result
            except Exception as exc:
                job.last_run = datetime.now(UTC)
                job.last_error = str(exc)
                logger.exception("Scheduler job '%s' failed", name)
                raise
            finally:
                job.running = False

    async def _loop(self, name: str, *, initial_delay: int) -> None:
        await asyncio.sleep(initial_delay)
        while True:
            if self._jobs[name].enabled:
                try:
                    await self.run_job(name)
                except Exception:
                    pass
            interval = self._jobs[name].interval_seconds
            if name in self._wake_events:
                if self._idle_import_mode:
                    interval = max(interval, self._settings.idle_poll_seconds)
                wake = self._wake_events[name]
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(wake.wait(), timeout=interval)
                wake.clear()
            else:
                await asyncio.sleep(interval)

    def _update_status_after_import(self, series: SeriesResponse) -> None:
        updated = self._repo.get_series(series.id)
        if updated is None:
            return
        profile = self._repo.get_profile(updated.profile_id)
        owned_rows = self._repo.list_owned_volumes(series.id)
        non_single_owned = 0
        covered_vols: set[int] = set()
        for v in owned_rows:
            p = self._parser.parse(v.filename, expected_title=series.title)
            if p.is_single_issue:
                continue
            non_single_owned += 1
            covered_vols.update(p.volumes)
        vols_complete = bool(
            updated.total_volumes
            and (
                all(v in covered_vols for v in range(1, updated.total_volumes + 1))
                if covered_vols
                else non_single_owned >= updated.total_volumes
            )
        )
        if vols_complete and (profile is None or profile.singles_policy != SinglesPolicy.AUTO):
            if updated.status != SeriesStatus.COMPLETE:
                self._repo.update_series_status(series.id, SeriesStatus.COMPLETE)
        elif updated.status == SeriesStatus.DOWNLOADING:
            self._repo.update_series_status(series.id, SeriesStatus.WANTED)

    def _finalize_import_result(
        self,
        series: SeriesResponse,
        release_name: str,
        protocol: ReleaseProtocol,
        report: ImportReport,
    ) -> None:
        if report.imported_files or report.skipped_files:
            self._update_status_after_import(series)
            if not report.imported_files and report.skipped_files:
                current = self._repo.get_series(series.id)
                if current is not None and current.status == SeriesStatus.WANTED:
                    self._repo.add_blocklist_entry(
                        release_name,
                        protocol,
                        "all files already owned (skipped)",
                        series_id=series.id,
                    )
            return
        if report.rejected_files:
            reason = (
                "; ".join(r for _, r in report.rejected_files[:3])[:280]
                or "all files rejected"
            )
        else:
            reason = "no importable archive files found"
        self._repo.add_blocklist_entry(
            release_name,
            protocol,
            reason,
            series_id=series.id,
        )
        current = self._repo.get_series(series.id)
        if current is not None and current.status == SeriesStatus.DOWNLOADING:
            self._repo.update_series_status(series.id, SeriesStatus.WANTED)

    async def run_import_sweep(
        self,
        *,
        sab_client: SabnzbdClient | None = None,
        tx_client: TransmissionClient | None = None,
        komga_client: KomgaClient | None = None,
        notifier: TelegramNotifier | None = None,
    ) -> dict[str, object]:
        cfg = self._settings
        series_list = self._repo.list_series()
        imported_count = 0
        skipped_count = 0
        removed_torrents = 0
        errors: list[str] = []
        touched_types: set[MediaType] = set()
        touched_counts: dict[int, int] = {}
        touched_titles: dict[int, str] = {}
        touched_covers: dict[int, str | None] = {}

        if not series_list:
            return {"imported": 0, "skipped": 0, "scanned_libraries": 0, "errors": []}

        renamer = FileRenamer(NamingConfig.from_settings(cfg), parser=self._parser)
        importer = ArchiveImporter(
            self._repo,
            cfg.comics_root,
            cfg.manga_root,
            validator=ArchiveValidator(),
            parser=self._parser,
            scorer=self._scorer,
            renamer=renamer,
            puid=cfg.puid,
            pgid=cfg.pgid,
            convert_pdf_to_cbz=cfg.convert_pdf_to_cbz,
        )

        processed_dirty = False
        saw_active_or_unprocessed = any(
            s.status == SeriesStatus.DOWNLOADING for s in series_list
        )

        # 1. SABnzbd completed items -> MOVE
        sab = sab_client or self._build_sab_client()
        if sab is not None:
            try:
                sab_cat = (cfg.sabnzbd_category or "").strip().casefold()
                history = await sab.get_history(limit=30)
                for item in history:
                    if item.status.lower() != "completed":
                        continue
                    if sab_cat and (item.category or "").strip().casefold() != sab_cat:
                        continue
                    if not item.nzo_id:
                        continue
                    proc_key = f"sab:{item.nzo_id}"
                    if self._is_processed(proc_key):
                        continue
                    series = self.match_series_for_download(item.name, series_list)
                    if series is None:
                        continue
                    saw_active_or_unprocessed = True
                    src_path = self.resolve_under(cfg.sabnzbd_download_dir, item.storage, item.name)
                    if src_path is None:
                        current = self._repo.get_series(series.id)
                        if current is not None and current.status == SeriesStatus.DOWNLOADING:
                            self._repo.update_series_status(series.id, SeriesStatus.WANTED)
                        self._mark_processed(proc_key)
                        processed_dirty = True
                        continue
                    try:
                        report = await asyncio.to_thread(
                            importer.import_path, series.id, src_path, mode=ImportMode.MOVE
                        )
                    except Exception as exc:
                        logger.exception("SABnzbd import failed for '%s'", item.name)
                        errors.append(f"sabnzbd ({item.name}): {exc}")
                        continue
                    if report.imported_files:
                        imported_count += len(report.imported_files)
                        touched_types.add(series.media_type)
                        touched_counts[series.id] = (
                            touched_counts.get(series.id, 0) + len(report.imported_files)
                        )
                        touched_titles[series.id] = series.title
                        touched_covers.setdefault(series.id, series.cover_url)
                        if self._on_series_imported is not None:
                            with suppress(Exception):
                                self._on_series_imported(series.id)
                    self._finalize_import_result(series, item.name, ReleaseProtocol.USENET, report)
                    self._mark_processed(proc_key)
                    processed_dirty = True
                    skipped_count += len(report.skipped_files)
            except Exception as exc:
                logger.exception("SABnzbd import sweep failed")
                errors.append(f"sabnzbd: {exc}")

        # 2. Transmission completed torrents -> COPY (keeps seeding)
        tx = tx_client or self._build_tx_client()
        if tx is not None:
            try:
                allowed_labels = {
                    lbl.strip().casefold()
                    for lbl in cfg.transmission_labels.split(",")
                    if lbl.strip()
                }
                torrents = await tx.list_torrents()
                for torrent in torrents:
                    norm_labels = {lbl.strip().casefold() for lbl in torrent.labels}
                    if torrent.percent_done < 1.0:
                        if not allowed_labels or allowed_labels.intersection(norm_labels):
                            saw_active_or_unprocessed = True
                        continue
                    if allowed_labels and not allowed_labels.intersection(norm_labels):
                        continue
                    proc_key = f"tx:{torrent.id}:{torrent.total_size}:{torrent.name}"
                    if self._is_processed(proc_key):
                        continue
                    series = self.match_series_for_download(torrent.name, series_list)
                    if series is None:
                        continue
                    saw_active_or_unprocessed = True
                    raw = (
                        str(Path(torrent.download_dir) / torrent.name)
                        if torrent.download_dir
                        else None
                    )
                    src_path = self.resolve_under(
                        cfg.transmission_download_dir, raw, torrent.name
                    )
                    if src_path is None:
                        current = self._repo.get_series(series.id)
                        if current is not None and current.status == SeriesStatus.DOWNLOADING:
                            self._repo.update_series_status(series.id, SeriesStatus.WANTED)
                        self._mark_processed(proc_key)
                        processed_dirty = True
                        continue
                    try:
                        report = await asyncio.to_thread(
                            importer.import_path, series.id, src_path, mode=ImportMode.COPY
                        )
                    except Exception as exc:
                        logger.exception("Transmission import failed for '%s'", torrent.name)
                        errors.append(f"transmission ({torrent.name}): {exc}")
                        continue
                    if report.imported_files:
                        imported_count += len(report.imported_files)
                        touched_types.add(series.media_type)
                        touched_counts[series.id] = (
                            touched_counts.get(series.id, 0) + len(report.imported_files)
                        )
                        touched_titles[series.id] = series.title
                        touched_covers.setdefault(series.id, series.cover_url)
                        if self._on_series_imported is not None:
                            with suppress(Exception):
                                self._on_series_imported(series.id)
                    self._finalize_import_result(
                        series, torrent.name, ReleaseProtocol.TORRENT, report
                    )
                    skipped_count += len(report.skipped_files)
                    if (
                        self._remove_completed_torrents
                        and not report.rejected_files
                        and (report.imported_files or report.skipped_files)
                    ):
                        resolved_src = src_path.resolve()
                        media_roots = (cfg.comics_root.resolve(), cfg.manga_root.resolve())
                        overlaps_media = any(
                            resolved_src.is_relative_to(r) or r.is_relative_to(resolved_src)
                            for r in media_roots
                        )
                        if not overlaps_media:
                            try:
                                await tx.remove_torrents([torrent.id], delete_local_data=True)
                                removed_torrents += 1
                            except Exception as exc:
                                logger.exception(
                                    "Failed to remove completed torrent '%s'", torrent.name
                                )
                                errors.append(f"transmission remove ({torrent.name}): {exc}")
                    self._mark_processed(proc_key)
                    processed_dirty = True
            except Exception as exc:
                logger.exception("Transmission import sweep failed")
                errors.append(f"transmission: {exc}")

        if processed_dirty:
            self._flush_processed()
        self._idle_import_mode = not saw_active_or_unprocessed

        # 3. Trigger Komga library scan if anything was imported
        scanned_libraries = 0
        komga = komga_client or self._build_komga_client()
        if imported_count > 0 and komga is not None:
            try:
                libs = await komga.list_libraries()
                for lib in libs:
                    if any(
                        self.matches_komga_library(lib.name, lib.root, mtype, cfg)
                        for mtype in touched_types
                    ):
                        await komga.scan_library(lib.id)
                        scanned_libraries += 1
            except Exception as exc:
                logger.exception("Komga library scan failed")
                errors.append(f"komga: {exc}")

        # 4. Notify Telegram if configured
        tg = notifier or self._build_telegram_notifier()
        if (
            tg is not None
            and self._settings.telegram_enabled
            and self._settings.telegram_notify_on_import
        ):
            for sid, count in touched_counts.items():
                try:
                    await tg.notify_imported(
                        touched_titles[sid],
                        count,
                        cover_url=touched_covers.get(sid),
                        series_id=sid,
                    )
                except Exception as exc:
                    logger.exception("Telegram notification failed")
                    errors.append(f"telegram: {exc}")

        return {
            "imported": imported_count,
            "skipped": skipped_count,
            "removed_torrents": removed_torrents,
            "scanned_libraries": scanned_libraries,
            "errors": errors,
        }

    async def run_watchdog_sweep(
        self,
        *,
        sab_client: SabnzbdClient | None = None,
        tx_client: TransmissionClient | None = None,
    ) -> dict[str, object]:
        cfg = self._settings
        allowed_labels = (
            {lbl.strip() for lbl in cfg.transmission_labels.split(",") if lbl.strip()} or None
        )
        wd = QueueWatchdog(
            self._repo,
            stalled_timeout_minutes=cfg.stalled_torrent_timeout_minutes,
            sabnzbd_category=cfg.sabnzbd_category,
            transmission_labels=allowed_labels,
        )
        blocklisted: list[str] = []
        removed: list[str] = []
        reset_stale: list[str] = []
        errors: list[str] = []
        sab_ok = True
        tx_ok = True
        sab = sab_client or self._build_sab_client()
        if sab is not None:
            try:
                rep = await wd.sweep_sabnzbd(sab)
                blocklisted.extend(rep.blocklisted_nzbs)
            except Exception as exc:
                sab_ok = False
                logger.exception("SABnzbd watchdog sweep failed")
                errors.append(f"sabnzbd: {exc}")
        tx = tx_client or self._build_tx_client()
        if tx is not None:
            try:
                rep = await wd.sweep_transmission(tx)
                removed.extend(rep.removed_torrents)
            except Exception as exc:
                tx_ok = False
                logger.exception("Transmission watchdog sweep failed")
                errors.append(f"transmission: {exc}")

        # Reset matching DOWNLOADING series back to WANTED so next search retries automatically
        failed_names = [*blocklisted, *removed]
        if failed_names:
            downloading = [
                s for s in self._repo.list_series() if s.status == SeriesStatus.DOWNLOADING
            ]
            for release_name in failed_names:
                matched = self.match_series_for_download(release_name, downloading)
                if matched is not None:
                    self._repo.update_series_status(matched.id, SeriesStatus.WANTED)

        # Reconcile orphaned DOWNLOADING series with no active queue item past grace period
        if sab_ok and tx_ok and (sab is not None or tx is not None):
            active_names: list[str] = []
            allowed_sab_cat = (
                self._settings.sabnzbd_category.strip().casefold()
                if self._settings.sabnzbd_category
                else None
            )
            allowed_tx_labels = {
                lbl.strip().casefold()
                for lbl in (self._settings.transmission_labels or "").split(",")
                if lbl.strip()
            }
            if sab is not None:
                try:
                    for it in await sab.get_queue():
                        if allowed_sab_cat and (it.category or "").strip().casefold() != (
                            allowed_sab_cat
                        ):
                            continue
                        active_names.append(it.name)
                    for hist in await sab.get_history(limit=30):
                        if allowed_sab_cat and (hist.category or "").strip().casefold() != (
                            allowed_sab_cat
                        ):
                            continue
                        if (
                            hist.status.strip().lower() == "completed"
                            and not self._is_processed(f"sab:{hist.nzo_id}")
                        ):
                            active_names.append(hist.name)
                except Exception as exc:
                    sab_ok = False
                    logger.exception("SABnzbd queue check failed during stale reconciliation")
                    errors.append(f"sabnzbd queue: {exc}")
            if tx is not None and sab_ok:
                try:
                    for t in await tx.list_torrents():
                        if allowed_tx_labels and not any(
                            lbl.strip().casefold() in allowed_tx_labels for lbl in t.labels
                        ):
                            continue
                        proc_key = f"tx:{t.id}:{t.total_size}:{t.name}"
                        if t.percent_done < 1.0 or not self._is_processed(proc_key):
                            active_names.append(t.name)
                except Exception as exc:
                    tx_ok = False
                    logger.exception("Transmission queue check failed during stale reconciliation")
                    errors.append(f"transmission queue: {exc}")
            if sab_ok and tx_ok:
                cutoff = datetime.now(UTC) - timedelta(minutes=STALE_DOWNLOADING_GRACE_MINUTES)
                for s in self._repo.list_series():
                    if s.status != SeriesStatus.DOWNLOADING:
                        continue
                    updated = s.updated_at
                    if updated.tzinfo is None:
                        updated = updated.replace(tzinfo=UTC)
                    if updated > cutoff:
                        continue
                    if any(
                        self.match_series_for_download(name, [s]) is not None
                        for name in active_names
                    ):
                        continue
                    self._repo.update_series_status(s.id, SeriesStatus.WANTED)
                    reset_stale.append(s.title)

        return {
            "blocklisted_nzbs": blocklisted,
            "removed_torrents": removed,
            "reset_stale": reset_stale,
            "errors": errors,
        }

    async def run_wanted_search(
        self,
        *,
        prowlarr_client: ProwlarrClient | None = None,
        notifier: TelegramNotifier | None = None,
        series_ids: set[int] | None = None,
    ) -> dict[str, object]:
        cfg = self._settings
        if prowlarr_client is None and (not cfg.prowlarr_url or not cfg.prowlarr_api_key):
            return {"status": "prowlarr_unconfigured", "searched": 0, "grabbed": [], "errors": []}

        if series_ids is not None:
            wanted = [s for s in self._repo.list_series() if s.id in series_ids]
        else:
            wanted = [s for s in self._repo.list_series() if s.status == SeriesStatus.WANTED]
        if not wanted:
            return {"searched": 0, "grabbed": [], "errors": []}
        grabbed: list[str] = []
        errors: list[str] = []
        tg = notifier or self._build_telegram_notifier()

        async def _process(prowlarr: ProwlarrClient) -> None:
            for idx, series in enumerate(wanted):
                try:
                    profile = self._repo.get_profile(series.profile_id)
                    if profile is None:
                        continue
                    owned = self._repo.list_owned_volumes(series.id)
                    monitors = self._repo.get_volume_monitors(series.id)
                    owned_vol_nums: dict[int, int] = {}
                    owned_single_nums: set[Decimal] = set()
                    non_single_scores: list[int] = []
                    has_non_single_owned = False
                    for vol in owned:
                        p = self._parser.parse(vol.filename, expected_title=series.title)
                        if p.is_single_issue:
                            if p.issue_number is not None:
                                owned_single_nums.add(Decimal(p.issue_number))
                            continue
                        has_non_single_owned = True
                        non_single_scores.append(vol.score)
                        for num in p.volumes:
                            owned_vol_nums[num] = (
                                vol.score
                                if num not in owned_vol_nums
                                else max(owned_vol_nums[num], vol.score)
                            )
                    max_owned_single = max(owned_single_nums, default=None)

                    if (
                        series.total_volumes
                        and profile.upgrade_mode == UpgradeMode.OFF
                        and profile.singles_policy != SinglesPolicy.AUTO
                        and all(
                            (not monitors.get(v, True)) or (v in owned_vol_nums)
                            for v in range(1, series.total_volumes + 1)
                        )
                    ):
                        continue

                    if idx > 0 and cfg.search_delay_seconds > 0:
                        await asyncio.sleep(cfg.search_delay_seconds)

                    candidates = await prowlarr.search(
                        series.title,
                        categories=ProwlarrClient.categories_for_media_type(series.media_type),
                    )
                    ranked = self._scorer.rank(candidates, profile, expected_title=series.title)
                    pick = None
                    for item in ranked:
                        if (
                            not item.accepted
                            or not item.candidate.guid
                            or item.candidate.indexer_id is None
                        ):
                            continue
                        if self._repo.is_blocklisted(item.candidate.title, series_id=series.id):
                            continue
                        if item.parsed.is_single_issue:
                            if profile.singles_policy != SinglesPolicy.AUTO:
                                continue
                            if item.parsed.issue_number is not None:
                                cand_issue = Decimal(item.parsed.issue_number)
                                if cand_issue in owned_single_nums:
                                    continue
                                if has_non_single_owned and (
                                    max_owned_single is None or cand_issue <= max_owned_single
                                ):
                                    continue
                            elif owned:
                                continue
                            pick = item
                            break
                        cand_vols = item.parsed.volumes
                        if cand_vols:
                            missing_vols = [v for v in cand_vols if v not in owned_vol_nums]
                            if missing_vols:
                                monitored_missing = [
                                    v for v in missing_vols if monitors.get(v, True)
                                ]
                                if not monitored_missing:
                                    continue
                                has_missing = True
                            else:
                                if not any(monitors.get(v, True) for v in cand_vols):
                                    continue
                                has_missing = False
                        else:
                            has_missing = not has_non_single_owned
                        if not has_missing:
                            # All candidate volumes owned: require protocol-neutral upgrade
                            existing_scores = (
                                [owned_vol_nums[v] for v in cand_vols if monitors.get(v, True)]
                                if cand_vols
                                else non_single_scores
                            )
                            current_best = max(existing_scores, default=0)
                            neutral = protocol_neutral_score(item, profile)
                            if (
                                self._scorer.evaluate_upgrade(current_best, neutral, profile)
                                != UpgradeAction.UPGRADE
                            ):
                                continue
                        pick = item
                        break

                    if pick is None:
                        continue
                    await prowlarr.grab(pick.candidate)
                    self._repo.update_series_status(series.id, SeriesStatus.DOWNLOADING)
                    self.notify_download_started()
                    grabbed.append(pick.candidate.title)
                    if (
                        tg is not None
                        and self._settings.telegram_enabled
                        and self._settings.telegram_notify_on_grab
                    ):
                        with suppress(Exception):
                            await tg.notify_grabbed(
                                series.title,
                                pick.candidate.title,
                                pick.score,
                                cover_url=series.cover_url,
                                series_id=series.id,
                            )
                except Exception as exc:
                    logger.exception("Wanted search failed for '%s'", series.title)
                    errors.append(f"{series.title}: {exc}")

        if prowlarr_client is not None:
            await _process(prowlarr_client)
        else:
            assert cfg.prowlarr_url and cfg.prowlarr_api_key
            async with httpx.AsyncClient(timeout=30.0) as shared_http:
                client = ProwlarrClient(
                    cfg.prowlarr_url,
                    cfg.prowlarr_api_key.get_secret_value(),
                    client=shared_http,
                )
                await _process(client)

        return {"searched": len(wanted), "grabbed": grabbed, "errors": errors}

    def _get_http_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=20.0)
        return self._http_client

    def _build_sab_client(self) -> SabnzbdClient | None:
        cfg = self._settings
        if not cfg.sabnzbd_url or not cfg.sabnzbd_api_key:
            self._sab_client = None
            self._sab_fingerprint = None
            return None
        key = cfg.sabnzbd_api_key.get_secret_value()
        fp = (cfg.sabnzbd_url, key, cfg.sabnzbd_verify_ssl)
        if self._sab_client is None or self._sab_fingerprint != fp or (
            cfg.sabnzbd_verify_ssl and (self._http_client is None or self._http_client.is_closed)
        ):
            self._sab_client = SabnzbdClient(
                cfg.sabnzbd_url,
                key,
                verify_ssl=cfg.sabnzbd_verify_ssl,
                client=self._get_http_client() if cfg.sabnzbd_verify_ssl else None,
            )
            self._sab_fingerprint = fp
        return self._sab_client

    def _build_tx_client(self) -> TransmissionClient | None:
        cfg = self._settings
        if not cfg.transmission_url:
            self._tx_client = None
            self._tx_fingerprint = None
            return None
        pw = (
            cfg.transmission_password.get_secret_value()
            if cfg.transmission_password
            else None
        )
        fp = (cfg.transmission_url, cfg.transmission_username, pw)
        if (
            self._tx_client is None
            or self._tx_fingerprint != fp
            or self._http_client is None
            or self._http_client.is_closed
        ):
            self._tx_client = TransmissionClient(
                cfg.transmission_url,
                username=cfg.transmission_username,
                password=pw,
                client=self._get_http_client(),
            )
            self._tx_fingerprint = fp
        return self._tx_client

    def _build_komga_client(self) -> KomgaClient | None:
        cfg = self._settings
        if not cfg.komga_url or not cfg.komga_api_key:
            return None
        return KomgaClient(cfg.komga_url, cfg.komga_api_key.get_secret_value())

    def _build_telegram_notifier(self) -> TelegramNotifier | None:
        cfg = self._settings
        if not cfg.telegram_enabled or not cfg.telegram_bot_token or not cfg.telegram_chat_id:
            return None
        return TelegramNotifier(
            cfg.telegram_bot_token.get_secret_value(),
            cfg.telegram_chat_id,
            base_url=cfg.grimoirr_external_url,
        )
