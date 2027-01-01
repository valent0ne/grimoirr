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
                                                "endDate": {"year": 2023},
                                                "description": "<b>Great</b> manga &amp; art.",
                                                "genres": ["Action", "Drama"],
                                                "staff": {
                                                    "edges": [
                                                        {
                                                            "role": "Story & Art",
                                                            "node": {"name": {"full": "Jane Doe"}},
                                                        }
                                                    ]
                                                },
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
                "status_code": 1,
                "results": [
                    {
                        "id": 999,
                        "name": "Example Comic",
                        "start_year": "2019",
                        "count_of_issues": 18,
                        "deck": "A <i>bold</i> comic run.",
                        "publisher": {"name": "Image Comics"},
                        "image": {"medium_url": "https://img.example/c.jpg"},
                    }
                ],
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
            assert wanted[0].authors == "Jane Doe"
            assert wanted[0].genres == "Action, Drama"
            assert wanted[0].start_year == 2020 and wanted[0].end_year == 2023
            assert wanted[0].synopsis == "Great manga & art."

            cv = ComicVineClient("cvkey", client=http)
            vols = await cv.search_volumes("Example")
            assert len(vols) == 1 and vols[0].year == 2019
            assert vols[0].volume_count is None
            assert vols[0].publisher == "Image Comics"
            assert vols[0].synopsis == "A bold comic run."

    asyncio.run(run())


def test_adapter_error_handling_and_redaction() -> None:
    import pytest

    async def run() -> None:
        def error_handler(request: httpx.Request) -> httpx.Response:
            host = request.url.host
            if host == "graphql.anilist.co":
                return httpx.Response(200, json={"errors": [{"message": "bad token"}]})
            if host == "comicvine.gamespot.com":
                return httpx.Response(200, json={"status_code": 100, "error": "Invalid API Key"})
            if host == "sab.example.local":
                return httpx.Response(200, json={"status": False, "error": "API Key Incorrect"})
            if host == "tx.example.local":
                return httpx.Response(200, json={"result": "invalid argument"})
            if host == "komga.example.local":
                assert "lib%2F1" in str(request.url)
                return httpx.Response(202)
            return httpx.Response(500)

        async with httpx.AsyncClient(transport=httpx.MockTransport(error_handler)) as http:
            with pytest.raises(RuntimeError, match="AniList GraphQL error"):
                await AniListClient("tok", client=http).search_manga("x")
            with pytest.raises(RuntimeError, match="ComicVine API error"):
                await ComicVineClient("cv", client=http).search_volumes("x")
            with pytest.raises(RuntimeError, match="SABnzbd API error"):
                await SabnzbdClient(
                    "https://sab.example.local", "secret123", client=http
                ).get_queue()
            with pytest.raises(RuntimeError, match="Transmission RPC error"):
                await TransmissionClient("http://tx.example.local/rpc", client=http).list_torrents()
            await KomgaClient("http://komga.example.local", "k", client=http).scan_library("lib/1")

        # SABnzbd & ComicVine HTTP errors must redact API key (raw and URL-encoded)
        def fail_http(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError(f"boom {request.url}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(fail_http)) as http:
            with pytest.raises(RuntimeError) as exc_info:
                await SabnzbdClient(
                    "https://sab.example.local", "SUPERSECRET+KEY/1", client=http
                ).get_queue()
            assert "SUPERSECRET" not in str(exc_info.value)

            with pytest.raises(RuntimeError) as cv_exc:
                await ComicVineClient("CVSECRET+KEY/2", client=http).search_volumes("x")
            assert "CVSECRET" not in str(cv_exc.value)

    asyncio.run(run())


def test_anilist_skips_novels_and_comicvine_404_not_confused_with_id() -> None:
    import pytest

    async def run() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "graphql.anilist.co":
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
                                                    "id": 1,
                                                    "format": "NOVEL",
                                                    "title": {"english": "Light Novel"},
                                                },
                                            },
                                            {
                                                "status": "PLANNING",
                                                "media": {
                                                    "id": 2,
                                                    "format": "MANGA",
                                                    "title": {"english": "Real Manga"},
                                                },
                                            },
                                        ]
                                    }
                                ]
                            }
                        }
                    },
                )
            # ComicVine returns 500 for volume_id containing "404" -> must raise, not return None
            return httpx.Response(500, request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            wanted = await AniListClient("tok", client=http).get_wanted_manga(user_id=1)
            assert [m.external_id for m in wanted] == ["2"]

            with pytest.raises(RuntimeError, match="ComicVine request failed"):
                await ComicVineClient("cv", client=http).get_volume_by_id("40412")

    asyncio.run(run())


def test_sabnzbd_queue_populates_rate_bps_on_active_download_only() -> None:
    async def run() -> None:
        responses = [
            {
                "queue": {
                    "status": "Downloading",
                    "kbpersec": "1024.5",
                    "slots": [
                        {
                            "nzo_id": "n1",
                            "filename": "First.cbz",
                            "status": "Downloading",
                            "size": "100 MB",
                            "percentage": "40",
                            "cat": "comics",
                        },
                        {
                            "nzo_id": "n2",
                            "filename": "Second.cbz",
                            "status": "Downloading",
                            "size": "100 MB",
                            "percentage": "0",
                            "cat": "comics",
                        },
                        {
                            "nzo_id": "n3",
                            "filename": "Third.cbz",
                            "status": "Queued",
                            "size": "100 MB",
                            "percentage": "0",
                            "cat": "comics",
                        },
                    ],
                }
            },
            {
                "queue": {
                    "status": "Paused",
                    "kbpersec": "1024.5",
                    "slots": [
                        {
                            "nzo_id": "n1",
                            "filename": "First.cbz",
                            "status": "Downloading",
                            "size": "100 MB",
                            "percentage": "40",
                            "cat": "comics",
                        }
                    ],
                }
            },
            {
                "queue": {
                    "status": "Downloading",
                    "kbpersec": "N/A",
                    "slots": [
                        {
                            "nzo_id": "n1",
                            "filename": "First.cbz",
                            "status": "Downloading",
                            "size": "100 MB",
                            "percentage": "40",
                            "cat": "comics",
                        }
                    ],
                }
            },
            {
                "queue": {
                    "status": "Downloading",
                    "kbpersec": "inf",
                    "slots": [
                        {
                            "nzo_id": "n1",
                            "filename": "First.cbz",
                            "status": "Downloading",
                            "size": "100 MB",
                            "percentage": "40",
                            "cat": "comics",
                        }
                    ],
                }
            },
        ]
        idx = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal idx
            body = responses[idx]
            idx += 1
            return httpx.Response(200, json=body, request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            sab = SabnzbdClient("http://sab.local", "key", client=http)
            active = await sab.get_queue()
            assert [it.rate_bps for it in active] == [int(1024.5 * 1024), 0, 0]

            paused = await sab.get_queue()
            assert [it.rate_bps for it in paused] == [0]

            invalid_rate = await sab.get_queue()
            assert [it.rate_bps for it in invalid_rate] == [0]

            inf_rate = await sab.get_queue()
            assert [it.rate_bps for it in inf_rate] == [0]

    asyncio.run(run())
