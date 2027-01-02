import asyncio
import json
import struct

import httpx
import pymupdf
import pytest

from grimoirr.notifications import CoverPosterRenderer, PublicUrlValidator, TelegramNotifier


class _StubUrlValidator(PublicUrlValidator):
    """Test double that overrides DNS resolution without global monkeypatching."""

    def __init__(self, public_hosts: set[str] | None = None) -> None:
        self._public_hosts = public_hosts or set()

    def is_public_host(self, hostname: str) -> bool:
        return hostname in self._public_hosts


def _make_jpeg(width: int, height: int, rgb: tuple[int, int, int] = (128, 128, 128)) -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
    pix.set_rect(pix.irect, rgb)
    return pix.tobytes("jpeg", jpg_quality=90)


def _make_two_tone_jpeg(
    width: int,
    height: int,
    first_rgb: tuple[int, int, int],
    second_rgb: tuple[int, int, int],
) -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
    pix.set_rect(pymupdf.IRect(0, 0, width // 2, height), first_rgb)
    pix.set_rect(pymupdf.IRect(width // 2, 0, width, height), second_rgb)
    return pix.tobytes("jpeg", jpg_quality=90)


def test_telegram_notifier_sends_messages() -> None:
    sent: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"ok": True})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            notifier = TelegramNotifier("fake-token", "12345", client=http)
            await notifier.notify_test()
            await notifier.notify_grabbed("A <B> & C", "Example Omnibus.cbz", 1650)
            await notifier.notify_imported("Example", 1)
            await notifier.notify_imported("Example", 2)
            await notifier.notify_upgrade("Example", 700, 1650)
            await notifier.notify_manual_required("Example", "no sources")

    asyncio.run(run())
    assert len(sent) == 6
    assert all(path.endswith("/sendMessage") for path, _ in sent)
    assert all(msg["chat_id"] == "12345" for _, msg in sent)
    assert all(msg["parse_mode"] == "HTML" for _, msg in sent)
    assert "Test Notification" in sent[0][1]["text"]
    assert "A &lt;B&gt; &amp; C" in sent[1][1]["text"]
    assert "Release Grabbed" in sent[1][1]["text"]
    assert "Now Available" in sent[2][1]["text"]
    assert "1 volume\n" in sent[2][1]["text"]
    assert "2 volumes\n" in sent[3][1]["text"]
    assert "Upgrade Available" in sent[4][1]["text"]
    assert "Manual Action Required" in sent[5][1]["text"]


def test_telegram_send_photo_with_fallback() -> None:
    calls: list[tuple[str, dict]] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"ok": True})

    def reject_photo_handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, json.loads(request.content)))
        if request.url.path.endswith("/sendPhoto"):
            return httpx.Response(400, json={"ok": False, "description": "wrong type"})
        return httpx.Response(200, json={"ok": True})

    validator = _StubUrlValidator({"cdn.example.com"})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as http:
            notifier = TelegramNotifier("tok", "99", client=http, url_validator=validator)
            await notifier.notify_imported(
                "Akira",
                1,
                cover_url="https://cdn.example.com/akira.jpg",
            )
            # Caption > 1024 skips sendPhoto and uses sendMessage
            await notifier.send(
                "x" * 1100,
                photo_url="https://cdn.example.com/akira.jpg",
            )
            # Invalid scheme skips sendPhoto
            await notifier.send("hi", photo_url="ftp://example.com/cover.jpg")

        assert calls[0][0].endswith("/sendPhoto")
        assert calls[0][1]["photo"] == "https://cdn.example.com/akira.jpg"
        assert "<b>Akira</b>" in calls[0][1]["caption"]
        assert "<i>Now Available</i>" in calls[0][1]["caption"]
        assert calls[1][0].endswith("/sendMessage")
        assert calls[2][0].endswith("/sendMessage")

        calls.clear()
        async with httpx.AsyncClient(transport=httpx.MockTransport(reject_photo_handler)) as http:
            notifier = TelegramNotifier("tok", "99", client=http, url_validator=validator)
            await notifier.notify_grabbed(
                "Blame!",
                "Blame v01.cbz",
                900,
                cover_url="https://cdn.example.com/bad.jpg",
            )
        assert [p.rsplit("/", 1)[-1] for p, _ in calls] == ["sendPhoto", "sendMessage"]
        assert "<b>Blame!</b>" in calls[1][1]["text"]

    asyncio.run(run())


def test_telegram_truncates_and_redacts_token_case_insensitive() -> None:
    sent: list[dict] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    secret_token = "12345:SECRET/TOK"

    def err_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("failed calling https://api.telegram.org/bot12345%3aSECRET%2fTOK")

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as http:
            await TelegramNotifier(secret_token, "12345", client=http).send("x" * 5000)
        assert len(sent[0]["text"]) == 4096
        assert "parse_mode" not in sent[0]

        async with httpx.AsyncClient(transport=httpx.MockTransport(err_handler)) as http:
            with pytest.raises(RuntimeError) as exc_info:
                await TelegramNotifier(secret_token, "12345", client=http).send("hi")
            msg = str(exc_info.value)
            assert "SECRET" not in msg
            assert "12345%3a" not in msg.lower()
            assert "***" in msg

    asyncio.run(run())


def test_telegram_links_and_cover_renderer() -> None:
    renderer = CoverPosterRenderer()
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            notifier = TelegramNotifier(
                "tok",
                "99",
                base_url="https://grimoirr.example.com/",
                client=http,
                cover_renderer=renderer,
            )
            await notifier.notify_grabbed("Akira", "Akira v01.cbz", 900, series_id=120)
            await notifier.notify_imported("Akira", 1, series_id=120)
            await notifier.notify_test()

            bad_base = TelegramNotifier(
                "tok", "99", base_url="ftp://bad.example.com", client=http
            )
            await bad_base.notify_test()

    asyncio.run(run())
    assert 'href="https://grimoirr.example.com/#series/120"' in sent[0]["text"]
    assert "View Media in Grimoirr" in sent[0]["text"]
    assert 'href="https://grimoirr.example.com/#series/120"' in sent[1]["text"]
    assert 'href="https://grimoirr.example.com"' in sent[2]["text"]
    assert "Open Grimoirr" in sent[2]["text"]
    assert "<a href=" not in sent[3]["text"]

    # Wide 400x200 solid gray verifies scrim darkening (< 128) and non-black blurred fill (> 50).
    gray_padded = renderer.render(_make_jpeg(400, 200, (128, 128, 128)))
    assert gray_padded is not None
    gray_out = pymupdf.Pixmap(gray_padded)
    assert (gray_out.width, gray_out.height) == (800, 1000)
    r, g, b = gray_out.pixel(0, 0)[:3]
    assert 50 < min(r, g, b) < 128

    # Tall two-tone (red left, blue right) verifies blurred pillarbox hues match each side.
    split_padded = renderer.render(_make_two_tone_jpeg(200, 400, (220, 40, 40), (40, 40, 220)))
    assert split_padded is not None
    split_out = pymupdf.Pixmap(split_padded)
    assert (split_out.width, split_out.height) == (800, 1000)
    lr, _lg, lb = split_out.pixel(20, 500)[:3]
    rr, _rg, rb = split_out.pixel(780, 500)[:3]
    assert lr > lb
    assert rb > rr

    # Invalid / empty / bomb headers rejected before full decode.
    assert renderer.render(b"") is None
    assert renderer.render(b"not an image") is None
    fake_png_bomb = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", 20000, 20000)
    assert renderer.render(fake_png_bomb) is None


def test_cover_renderer_config_validation() -> None:
    with pytest.raises(ValueError):
        CoverPosterRenderer(canvas_width=0)
    with pytest.raises(ValueError):
        CoverPosterRenderer(scrim_opacity=1.5)
    with pytest.raises(ValueError):
        CoverPosterRenderer(jpeg_quality=0)


def test_telegram_octet_stream_via_public_send() -> None:
    jpeg_bytes = _make_jpeg(200, 300, (150, 150, 150))
    validator = _StubUrlValidator({"cdn.example.com"})
    seen: list[tuple[str, bool]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            url = str(request.url)
            if url.endswith("good.jpg"):
                return httpx.Response(
                    200,
                    headers={"content-type": "application/octet-stream"},
                    content=jpeg_bytes,
                )
            if url.endswith("bad-bin.jpg"):
                return httpx.Response(
                    200,
                    headers={"content-type": "application/octet-stream"},
                    content=b"not an image",
                )
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                content=b"<html>nope</html>",
            )
        is_multipart = "multipart/form-data" in (request.headers.get("content-type") or "")
        seen.append((request.url.path.rsplit("/", 1)[-1], is_multipart))
        return httpx.Response(200, json={"ok": True})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            notifier = TelegramNotifier("tok", "99", client=http, url_validator=validator)
            await notifier.send("good", photo_url="https://cdn.example.com/good.jpg")
            await notifier.send("bad", photo_url="https://cdn.example.com/bad-bin.jpg")
            await notifier.send("html", photo_url="https://cdn.example.com/page.html")

    asyncio.run(run())
    assert seen == [
        ("sendPhoto", True),
        ("sendPhoto", False),
        ("sendPhoto", False),
    ]


def test_telegram_ssrf_guard_and_url_validator_edges() -> None:
    validator = PublicUrlValidator()
    assert validator.is_public_http_url("http://127.0.0.1:8790/cover.jpg") is False
    assert validator.is_public_http_url("http://192.168.1.10/cover.jpg") is False
    assert validator.is_public_http_url("http://169.254.169.254/latest/meta-data/") is False
    assert validator.is_public_http_url("http://[::ffff:127.0.0.1]/cover.jpg") is False
    assert validator.is_public_http_url("https://user:pass@example.com/a.jpg") is False
    assert validator.is_valid_http_url("http://[::1") is False
    assert validator.is_valid_http_url("http://example.com:99999/a.jpg") is False
    assert validator.is_valid_http_url("http://example.com:abc/a.jpg") is False
    assert validator.is_valid_http_url(None) is False
    assert validator.is_valid_http_url("") is False

    # Private photo_url must skip sendPhoto completely and fall straight back to sendMessage.
    called_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called_paths.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, json={"ok": True})

    stub = _StubUrlValidator(set())

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            notifier = TelegramNotifier("SECRET-TOK", "99", client=http, url_validator=stub)
            await notifier.send("hi", photo_url="https://internal.local/a.jpg")

    asyncio.run(run())
    assert called_paths == ["sendMessage"]


def test_telegram_no_retry_on_auth_error() -> None:
    called_paths: list[str] = []
    stub = _StubUrlValidator({"cdn.example.com"})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(404)
        called_paths.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            notifier = TelegramNotifier("SECRET-TOK", "99", client=http, url_validator=stub)
            with pytest.raises(RuntimeError, match="Telegram notification failed"):
                await notifier.send("hi", photo_url="https://cdn.example.com/a.jpg")

    asyncio.run(run())
    assert called_paths == ["sendPhoto"]


def test_telegram_redirect_and_size_limits() -> None:
    jpeg_bytes = _make_jpeg(200, 300, (140, 140, 140))
    stub = _StubUrlValidator({"cdn.example.com"})
    seen: list[tuple[str, bool]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            path = request.url.path
            if path == "/rel":
                return httpx.Response(302, headers={"location": "/final.jpg"})
            if path == "/final.jpg":
                return httpx.Response(
                    200, headers={"content-type": "image/jpeg"}, content=jpeg_bytes
                )
            if path == "/to-private":
                return httpx.Response(
                    302, headers={"location": "http://127.0.0.1/secret.jpg"}
                )
            if path == "/blank-loc":
                return httpx.Response(302, headers={"location": "   "})
            if path == "/loop":
                return httpx.Response(302, headers={"location": "/loop"})
            if path == "/too-big-cl":
                return httpx.Response(
                    200,
                    headers={
                        "content-type": "image/jpeg",
                        "content-length": str(11 * 1024 * 1024),
                    },
                    content=b"small",
                )
            if path == "/too-big-stream":
                return httpx.Response(
                    200,
                    headers={"content-type": "image/jpeg"},
                    content=b"x" * (10 * 1024 * 1024 + 1),
                )
            return httpx.Response(500)
        is_multipart = "multipart/form-data" in (request.headers.get("content-type") or "")
        seen.append((request.url.path.rsplit("/", 1)[-1], is_multipart))
        return httpx.Response(200, json={"ok": True})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            notifier = TelegramNotifier("tok", "99", client=http, url_validator=stub)
            for p in (
                "/rel",
                "/to-private",
                "/blank-loc",
                "/loop",
                "/too-big-cl",
                "/too-big-stream",
                "/err",
            ):
                await notifier.send(p, photo_url=f"https://cdn.example.com{p}")

    asyncio.run(run())
    assert seen == [
        ("sendPhoto", True),   # /rel followed relative redirect
        ("sendPhoto", False),  # /to-private blocked SSRF redirect
        ("sendPhoto", False),  # /blank-loc rejected whitespace location
        ("sendPhoto", False),  # /loop stopped after MAX_REDIRECTS
        ("sendPhoto", False),  # /too-big-cl rejected by Content-Length
        ("sendPhoto", False),  # /too-big-stream rejected while streaming
        ("sendPhoto", False),  # /err fell back on HTTP 500
    ]


def test_telegram_multipart_cover_upload_and_400_fallback() -> None:
    jpeg_bytes = _make_jpeg(200, 300, (150, 150, 150))
    stub = _StubUrlValidator({"cdn.example.com"})
    seen: list[tuple[str, str]] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url)))
        if request.method == "GET":
            return httpx.Response(
                200,
                headers={"content-type": "image/jpeg", "content-length": str(len(jpeg_bytes))},
                content=jpeg_bytes,
            )
        body = request.content
        assert b'name="chat_id"' in body and b"99" in body
        assert b'name="parse_mode"' in body and b"HTML" in body
        assert b'name="caption"' in body and b"Akira" in body
        assert b'filename="cover.jpg"' in body
        assert b"image/jpeg" in body
        # Confirm uploaded JPEG parses as 800x1000.
        start = body.find(b"\xff\xd8\xff")
        end = body.rfind(b"\xff\xd9") + 2
        assert start != -1 and end > start
        pix = pymupdf.Pixmap(body[start:end])
        assert (pix.width, pix.height) == (800, 1000)
        return httpx.Response(200, json={"ok": True})

    def multipart_400_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200, headers={"content-type": "image/jpeg"}, content=jpeg_bytes
            )
        is_multipart = "multipart/form-data" in (request.headers.get("content-type") or "")
        seen.append((request.url.path.rsplit("/", 1)[-1], "multipart" if is_multipart else "json"))
        if is_multipart:
            return httpx.Response(400, json={"ok": False, "description": "bad photo"})
        return httpx.Response(200, json={"ok": True})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as http:
            notifier = TelegramNotifier(
                "tok",
                "99",
                base_url="https://grimoirr.example.com",
                client=http,
                url_validator=stub,
            )
            await notifier.notify_imported(
                "Akira", 1, cover_url="https://cdn.example.com/akira.jpg", series_id=120
            )
        assert seen[0][0] == "GET"
        assert seen[1][0] == "POST"
        assert seen[1][1].endswith("/sendPhoto")

        seen.clear()
        async with httpx.AsyncClient(transport=httpx.MockTransport(multipart_400_handler)) as http:
            notifier = TelegramNotifier("tok", "99", client=http, url_validator=stub)
            await notifier.send("Akira", photo_url="https://cdn.example.com/akira.jpg")
        assert seen == [("sendPhoto", "multipart"), ("sendPhoto", "json")]

    asyncio.run(run())
