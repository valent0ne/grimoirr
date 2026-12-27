"""Detects failed NZBs and stalled zero-seed torrents, blocklists them, and cleans queues."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from grimoirr.adapters.sabnzbd import SabnzbdClient
from grimoirr.adapters.transmission import TransmissionClient
from grimoirr.db import GrimoirrRepository
from grimoirr.models import ReleaseProtocol


class WatchdogReport(BaseModel):
    """Summary of self-healing actions taken during a watchdog sweep."""

    blocklisted_nzbs: list[str] = Field(default_factory=list)
    removed_torrents: list[str] = Field(default_factory=list)
    needs_fallback: list[str] = Field(default_factory=list)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class QueueWatchdog:
    """Monitors SABnzbd and Transmission queues to clean failures and dead torrents."""

    def __init__(
        self,
        repo: GrimoirrRepository,
        *,
        stalled_timeout_minutes: int = 120,
        sabnzbd_category: str | None = None,
        transmission_labels: set[str] | None = None,
    ) -> None:
        self._repo = repo
        self._stalled_timeout_minutes = stalled_timeout_minutes
        norm_cat = (sabnzbd_category or "").strip().casefold()
        self._sabnzbd_category: str | None = norm_cat or None
        self._transmission_labels: set[str] | None = (
            {lbl.strip().casefold() for lbl in transmission_labels if lbl.strip()}
            if transmission_labels is not None
            else None
        )

    async def sweep_sabnzbd(self, client: SabnzbdClient) -> WatchdogReport:
        report = WatchdogReport()
        history = await client.get_history()
        for item in history:
            if item.status.lower() not in {"failed", "aborted"}:
                continue
            item_cat = (item.category or "").strip().casefold()
            if self._sabnzbd_category is not None and item_cat != self._sabnzbd_category:
                continue
            reason = item.fail_message or "SABnzbd failure"
            deleted = await client.delete_item(item.nzo_id, history=True)
            if not deleted:
                continue
            report.blocklisted_nzbs.append(item.name)
            if not self._repo.is_blocklisted(item.name):
                self._repo.add_blocklist_entry(
                    item.name,
                    ReleaseProtocol.USENET,
                    reason,
                )
                report.needs_fallback.append(item.name)
        return report

    async def sweep_transmission(
        self,
        client: TransmissionClient,
        *,
        added_at_by_id: dict[int, datetime] | None = None,
        now: datetime | None = None,
    ) -> WatchdogReport:
        report = WatchdogReport()
        current_time = _ensure_utc(now or datetime.now(UTC))
        torrents = await client.list_torrents()
        stale_torrents = []
        for torrent in torrents:
            norm_labels = {lbl.strip().casefold() for lbl in torrent.labels}
            if self._transmission_labels is not None and not (
                self._transmission_labels.intersection(norm_labels)
            ):
                continue
            # Only actively downloading torrents (TR_STATUS_DOWNLOAD == 4) can stall.
            # Status None preserves compatibility with minimal test fixtures.
            if torrent.status is not None and torrent.status != 4:
                continue
            if torrent.percent_done > 0.0 or torrent.peers_sending > 0:
                continue
            added: datetime | None = None
            if added_at_by_id is not None:
                added = added_at_by_id.get(torrent.id)
            if added is None and torrent.added_date and torrent.added_date > 0:
                added = datetime.fromtimestamp(torrent.added_date, tz=UTC)
            if added is None:
                continue
            age_minutes = (current_time - _ensure_utc(added)).total_seconds() / 60.0
            if age_minutes < self._stalled_timeout_minutes:
                continue
            stale_torrents.append(torrent)

        if stale_torrents:
            await client.remove_torrents(
                [t.id for t in stale_torrents], delete_local_data=True
            )
            for torrent in stale_torrents:
                report.removed_torrents.append(torrent.name)
                if not self._repo.is_blocklisted(torrent.name):
                    self._repo.add_blocklist_entry(
                        torrent.name,
                        ReleaseProtocol.TORRENT,
                        f"stalled at 0% with 0 seeders (> {self._stalled_timeout_minutes}m)",
                    )
                    report.needs_fallback.append(torrent.name)
        return report
