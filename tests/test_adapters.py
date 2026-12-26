import asyncio
import json

import httpx

from grimoirr.adapters import (
    AniListClient,
    ComicVineClient,
    KomgaClient,
    ProwlarrClient,
    SabnzbdClient,
    TransmissionClient,
)
from grimoirr.models import ReleaseProtocol


def test_prowlarr_search_and_grab() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {
                        "title": "Example Omnibus.cbz",
                        "protocol": "usenet",
                        "indexerId": 7,
                        "guid": "abc-123",
                        "size": 500_000_000,
                    },
                    {
                        "title": "Example Vol 1.cbz",
                        "protocol": "torrent",
                        "indexerId": 9,
                        "guid": "def-456",
                        "size": 120_000_000,
                        "seeders": 12,
                    },
                ],
            )
        return httpx.Response(200, json={"ok": True})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = ProwlarrClient("http://prowlarr.example.local", "key", client=http)
            results = await client.search("Example", indexer_ids=[7, 9])
            assert len(results) == 2
            assert results[0].protocol == ReleaseProtocol.USENET
            assert results[1].seeders == 12
            await client.grab(results[0])

    asyncio.run(run())
    assert calls[1].method == "POST"
    assert json.loads(calls[1].content) == {"guid": "abc-123", "indexerId": 7}


def test_sabnzbd_queue_history_delete() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        mode = request.url.params.get("mode")
        if mode == "queue" and "name" not in request.url.params:
            return httpx.Response(
                200,
                json={
                    "queue": {
                        "slots": [
                            {
                                "nzo_id": "nzo1",
                                "filename": "Example Omnibus",
                                "status": "Downloading",
                                "size": "1.2 GB",
                                "percentage": "45",
                            }
                        ]
                    }
                },
            )
        if mode == "history":
            return httpx.Response(
                200,
                json={
                    "history": {
                        "slots": [
                            {
                                "nzo_id": "nzo2",
                                "name": "Old Item",
                                "status": "Completed",
                                "size": "500 MB",
                                "storage": "/downloads/old/file.cbz",
                            }
                        ]
                    }
                },
            )
        return httpx.Response(200, json={"status": True})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = SabnzbdClient(
                "https://sab.example.local", "key", verify_ssl=False, client=http
            )
            q = await client.get_queue()
            assert len(q) == 1 and q[0].percentage == 45
            h = await client.get_history()
            assert len(h) == 1 and h[0].status == "Completed"
            assert await client.delete_item("nzo1") is True

    asyncio.run(run())


def test_transmission_handles_409_session_handshake() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if request.headers.get("X-Transmission-Session-Id") != "sess-token":
            return httpx.Response(409, headers={"X-Transmission-Session-Id": "sess-token"})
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
                                "name": "Example Manga",
                                "percentDone": 1.0,
                                "totalSize": 1_000_000_000,
                                "peersSendingToUs": 0,
                                "rateDownload": 0,
                                "downloadDir": "/downloads/complete",
                            }
                        ]
                    },
                },
            )
        return httpx.Response(200, json={"result": "success"})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = TransmissionClient(
                "http://tx.example.local/transmission/rpc",
                username="u",
                password="p",
                client=http,
            )
            torrents = await client.list_torrents()
            assert len(torrents) == 1 and torrents[0].percent_done == 1.0
            await client.remove_torrents([1])

    asyncio.run(run())
    assert attempts == 3


def test_komga_anilist_comicvine_adapters() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host == "komga.example.local":
            if request.url.path == "/api/v1/libraries":
                return httpx.Response(200, json=[{"id": "lib1", "name": "Manga", "root": "/manga"}])
            if request.url.path == "/api/v1/series":
                return httpx.Response(
                    200,
                    json={
                        "content": [
                            {"id": "s1", "name": "Example", "libraryId": "lib1", "booksCount": 5}
                        ]
                    },
                )
            return httpx.Response(202)
        if host == "graphql.anilist.co":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "MediaListCollection": {
                            "lists": [
                                {
                                    "entries": [
                                        {
                                            "status": "PLANNING",
                                            "media": {
                                                "id": 101,
                                                "status": "FINISHED",
                                                "volumes": 12,
                                                "title": {"english": "Example Manga", "romaji": ""},
                                                "startDate": {"year": 2020},
                                                "coverImage": {"large": "https://img.example/1.jpg"},
                                            },
                                        }
                                    ]
                                }
                            ]
                        }
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": 999,
                        "name": "Example Comic",
                        "start_year": "2019",
                        "count_of_issues": 18,
                        "image": {"medium_url": "https://img.example/c.jpg"},
                    }
                ]
            },
        )

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            komga = KomgaClient("http://komga.example.local", "key", client=http)
            libs = await komga.list_libraries()
            assert libs[0].id == "lib1"
            series = await komga.list_series("lib1")
            assert series[0].books_count == 5
            await komga.scan_library("lib1")

            al = AniListClient("tok", client=http)
            wanted = await al.get_wanted_manga(user_id=1)
            assert len(wanted) == 1 and wanted[0].external_id == "101"

            cv = ComicVineClient("cvkey", client=http)
            vols = await cv.search_volumes("Example")
            assert len(vols) == 1 and vols[0].year == 2019

    asyncio.run(run())
