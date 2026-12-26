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


class QueueWatchdog:
    """Monitors SABnzbd and Transmission queues to clean failures and dead torrents."""

    def __init__(
        self,
        repo: GrimoirrRepository,
        *,
        stalled_timeout_minutes: int = 120,
    ) -> None:
        self._repo = repo
        self._stalled_timeout_minutes = stalled_timeout_minutes

    async def sweep_sabnzbd(self, client: SabnzbdClient) -> WatchdogReport:
        report = WatchdogReport()
        history = await client.get_history()
        for item in history:
            if item.status.lower() != "failed":
                continue
            reason = item.fail_message or "SABnzbd failure"
            if not self._repo.is_blocklisted(item.name):
                self._repo.add_blocklist_entry(
                    item.name,
                    ReleaseProtocol.USENET,
                    reason,
                )
            await client.delete_item(item.nzo_id, history=True)
            report.blocklisted_nzbs.append(item.name)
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
        current_time = now or datetime.now(UTC)
        torrents = await client.list_torrents()
        stale_ids: list[int] = []
        for torrent in torrents:
            if torrent.percent_done > 0.0 or torrent.peers_sending > 0:
                continue
            if added_at_by_id is not None:
                added = added_at_by_id.get(torrent.id)
                if added is None:
                    continue
                age_minutes = (current_time - added).total_seconds() / 60.0
                if age_minutes < self._stalled_timeout_minutes:
                    continue
            stale_ids.append(torrent.id)
            if not self._repo.is_blocklisted(torrent.name):
                self._repo.add_blocklist_entry(
                    torrent.name,
                    ReleaseProtocol.TORRENT,
                    f"stalled at 0% with 0 seeders (> {self._stalled_timeout_minutes}m)",
                )
            report.removed_torrents.append(torrent.name)
            report.needs_fallback.append(torrent.name)

        if stale_ids:
            await client.remove_torrents(stale_ids, delete_local_data=True)
        return report
