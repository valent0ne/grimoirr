import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from grimoirr.adapters import SabnzbdClient, TransmissionClient
from grimoirr.db import GrimoirrRepository, create_session_factory, create_sqlite_engine, init_db
from grimoirr.watchdog import QueueWatchdog


def _make_repo(tmp_path: Path) -> GrimoirrRepository:
    engine = create_sqlite_engine(tmp_path / "grimoirr.db")
    init_db(engine)
    repo = GrimoirrRepository(create_session_factory(engine))
    repo.seed_default_profiles()
    return repo


def test_watchdog_cleans_failed_sabnzbd_and_blocklists(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    deleted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("mode") == "history" and "name" not in request.url.params:
            return httpx.Response(
                200,
                json={
                    "history": {
                        "slots": [
                            {
                                "nzo_id": "bad1",
                                "name": "Broken Release.cbz",
                                "status": "Failed",
                                "fail_message": "not enough par2 blocks",
                            },
                            {
                                "nzo_id": "ok1",
                                "name": "Good Release.cbz",
                                "status": "Completed",
                            },
                        ]
                    }
                },
            )
        deleted.append(request.url.params["value"])
        return httpx.Response(200, json={"status": True})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = SabnzbdClient("https://sab.example.local", "k", client=http)
            wd = QueueWatchdog(repo)
            report = await wd.sweep_sabnzbd(client)
            assert report.blocklisted_nzbs == ["Broken Release.cbz"]

    asyncio.run(run())
    assert deleted == ["bad1"]
    assert repo.is_blocklisted("Broken Release.cbz") is True
    assert repo.is_blocklisted("Good Release.cbz") is False


def test_watchdog_removes_stalled_zero_seed_torrents(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    removed_ids: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("X-Transmission-Session-Id") != "s1":
            return httpx.Response(409, headers={"X-Transmission-Session-Id": "s1"})
        import json

        body = json.loads(request.content)
        if body["method"] == "torrent-get":
            return httpx.Response(
                200,
                json={
                    "result": "success",
                    "arguments": {
                        "torrents": [
                            {
                                "id": 10,
                                "name": "Dead Torrent",
                                "percentDone": 0.0,
                                "peersSendingToUs": 0,
                            },
                            {
                                "id": 11,
                                "name": "Fresh Torrent",
                                "percentDone": 0.0,
                                "peersSendingToUs": 0,
                            },
                            {
                                "id": 12,
                                "name": "Active Torrent",
                                "percentDone": 0.4,
                                "peersSendingToUs": 2,
                            },
                        ]
                    },
                },
            )
        removed_ids.extend(body["arguments"]["ids"])
        return httpx.Response(200, json={"result": "success"})

    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    added = {
        10: now - timedelta(hours=3),
        11: now - timedelta(minutes=15),
        12: now - timedelta(hours=5),
    }

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = TransmissionClient("http://tx.example.local/rpc", client=http)
            wd = QueueWatchdog(repo, stalled_timeout_minutes=120)
            report = await wd.sweep_transmission(client, added_at_by_id=added, now=now)
            assert report.removed_torrents == ["Dead Torrent"]

    asyncio.run(run())
    assert removed_ids == [10]
    assert repo.is_blocklisted("Dead Torrent") is True


def test_watchdog_skips_paused_unscoped_and_unknown_age_torrents(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    removed_ids: list[int] = []
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    old_epoch = int((now - timedelta(hours=5)).timestamp())

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("X-Transmission-Session-Id") != "s1":
            return httpx.Response(409, headers={"X-Transmission-Session-Id": "s1"})
        import json

        body = json.loads(request.content)
        if body["method"] == "torrent-get":
            return httpx.Response(
                200,
                json={
                    "result": "success",
                    "arguments": {
                        "torrents": [
                            {
                                "id": 1,
                                "name": "Paused Old",
                                "percentDone": 0.0,
                                "peersSendingToUs": 0,
                                "addedDate": old_epoch,
                                "status": 0,
                                "labels": ["grimoirr"],
                            },
                            {
                                "id": 2,
                                "name": "Sonarr Download",
                                "percentDone": 0.0,
                                "peersSendingToUs": 0,
                                "addedDate": old_epoch,
                                "status": 4,
                                "labels": ["sonarr"],
                            },
                            {
                                "id": 3,
                                "name": "Unknown Age",
                                "percentDone": 0.0,
                                "peersSendingToUs": 0,
                                "status": 4,
                                "labels": ["grimoirr"],
                            },
                            {
                                "id": 4,
                                "name": "Grimoirr Dead",
                                "percentDone": 0.0,
                                "peersSendingToUs": 0,
                                "addedDate": old_epoch,
                                "status": 4,
                                "labels": ["grimoirr"],
                            },
                        ]
                    },
                },
            )
        removed_ids.extend(body["arguments"]["ids"])
        return httpx.Response(200, json={"result": "success"})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = TransmissionClient("http://tx.example.local/rpc", client=http)
            wd = QueueWatchdog(repo, stalled_timeout_minutes=120, transmission_labels={"grimoirr"})
            report = await wd.sweep_transmission(client, now=now)
            assert report.removed_torrents == ["Grimoirr Dead"]

    asyncio.run(run())
    assert removed_ids == [4]


def test_watchdog_handles_naive_datetimes_and_delete_failure(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    naive_now = datetime(2026, 12, 26, 12, 0)
    naive_old = naive_now - timedelta(hours=3)

    # SABnzbd delete failure must NOT blocklist or drop needs_fallback
    def sab_handler(request: httpx.Request) -> httpx.Response:
        if "name" not in request.url.params:
            return httpx.Response(
                200,
                json={
                    "history": {
                        "slots": [
                            {"nzo_id": "f1", "name": "Retryable.cbz", "status": "Failed"}
                        ]
                    }
                },
            )
        return httpx.Response(200, json={"status": False})

    # Transmission skips queued (status=3) and handles naive datetimes
    removed_ids: list[int] = []

    def tx_handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("X-Transmission-Session-Id") != "s1":
            return httpx.Response(409, headers={"X-Transmission-Session-Id": "s1"})
        import json

        body = json.loads(request.content)
        if body["method"] == "torrent-get":
            return httpx.Response(
                200,
                json={
                    "result": "success",
                    "arguments": {
                        "torrents": [
                            {"id": 1, "name": "Queued", "percentDone": 0.0, "status": 3},
                            {"id": 2, "name": "Stalled", "percentDone": 0.0, "status": 4},
                        ]
                    },
                },
            )
        removed_ids.extend(body["arguments"]["ids"])
        return httpx.Response(200, json={"result": "success"})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(sab_handler)) as http:
            rep = await QueueWatchdog(repo).sweep_sabnzbd(
                SabnzbdClient("https://sab.example.local", "k", client=http)
            )
            assert rep.blocklisted_nzbs == []
            assert repo.is_blocklisted("Retryable.cbz") is False

        async with httpx.AsyncClient(transport=httpx.MockTransport(tx_handler)) as http:
            rep = await QueueWatchdog(repo, stalled_timeout_minutes=120).sweep_transmission(
                TransmissionClient("http://tx.example.local/rpc", client=http),
                added_at_by_id={1: naive_old, 2: naive_old},
                now=naive_now,
            )
            assert rep.removed_torrents == ["Stalled"]

    asyncio.run(run())
    assert removed_ids == [2]


def test_watchdog_case_insensitive_filters_and_already_blocklisted_nzb(tmp_path: Path) -> None:
    from grimoirr.models import ReleaseProtocol

    repo = _make_repo(tmp_path)
    repo.add_blocklist_entry("AlreadyBad.cbz", ReleaseProtocol.USENET, "prior failure")
    deleted: list[str] = []

    def sab_handler(request: httpx.Request) -> httpx.Response:
        if "name" not in request.url.params:
            return httpx.Response(
                200,
                json={
                    "history": {
                        "slots": [
                            {
                                "nzo_id": "dup1",
                                "name": "AlreadyBad.cbz",
                                "status": "Failed",
                                "category": "Comics",
                            }
                        ]
                    }
                },
            )
        deleted.append(request.url.params["value"])
        return httpx.Response(200, json={"status": True})

    removed_ids: list[int] = []
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    old_epoch = int((now - timedelta(hours=5)).timestamp())

    def tx_handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("X-Transmission-Session-Id") != "s1":
            return httpx.Response(409, headers={"X-Transmission-Session-Id": "s1"})
        import json

        body = json.loads(request.content)
        if body["method"] == "torrent-get":
            return httpx.Response(
                200,
                json={
                    "result": "success",
                    "arguments": {
                        "torrents": [
                            {
                                "id": 7,
                                "name": "CaseTorrent",
                                "percentDone": 0.0,
                                "peersSendingToUs": 0,
                                "addedDate": old_epoch,
                                "status": 4,
                                "labels": ["  GRIMOIRR "],
                            }
                        ]
                    },
                },
            )
        removed_ids.extend(body["arguments"]["ids"])
        return httpx.Response(200, json={"result": "success"})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(sab_handler)) as http:
            wd = QueueWatchdog(repo, sabnzbd_category="  comics ")
            rep = await wd.sweep_sabnzbd(
                SabnzbdClient("https://sab.example.local", "k", client=http)
            )
            assert rep.blocklisted_nzbs == ["AlreadyBad.cbz"]
            assert rep.needs_fallback == []

        async with httpx.AsyncClient(transport=httpx.MockTransport(tx_handler)) as http:
            wd = QueueWatchdog(repo, stalled_timeout_minutes=120, transmission_labels={"grimoirr"})
            rep = await wd.sweep_transmission(
                TransmissionClient("http://tx.example.local/rpc", client=http), now=now
            )
            assert rep.removed_torrents == ["CaseTorrent"]

    asyncio.run(run())
    assert deleted == ["dup1"]
    assert removed_ids == [7]
