import asyncio
import json

import httpx

from grimoirr.notifications import TelegramNotifier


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
            await notifier.notify_imported("Example", 2)
            await notifier.notify_upgrade("Example", 700, 1650)
            await notifier.notify_manual_required("Example", "no sources")

    asyncio.run(run())
    assert len(sent) == 5
    assert all(path.endswith("/sendMessage") for path, _ in sent)
    assert all(msg["chat_id"] == "12345" for _, msg in sent)
    assert all(msg["parse_mode"] == "HTML" for _, msg in sent)
    assert "Test Notification" in sent[0][1]["text"]
    assert "A &lt;B&gt; &amp; C" in sent[1][1]["text"]
    assert "Release Grabbed" in sent[1][1]["text"]
    assert "Now Available" in sent[2][1]["text"]
    assert "2 volumes" in sent[2][1]["text"]
    assert "Upgrade Available" in sent[3][1]["text"]
    assert "Manual Action Required" in sent[4][1]["text"]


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

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as http:
            notifier = TelegramNotifier("tok", "99", client=http)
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
            notifier = TelegramNotifier("tok", "99", client=http)
            await notifier.notify_grabbed(
                "Blame!",
                "Blame v01.cbz",
                900,
                cover_url="https://cdn.example.com/bad.jpg",
            )
        assert [p.rsplit("/", 1)[-1] for p, _ in calls] == ["sendPhoto", "sendMessage"]
        assert "<b>Blame!</b>" in calls[1][1]["text"]

    asyncio.run(run())


def test_telegram_truncates_and_redacts_token_on_error() -> None:
    import pytest

    sent: list[dict] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    def err_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed calling {request.url}")

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as http:
            await TelegramNotifier("SECRET-TOK", "12345", client=http).send("x" * 5000)
        assert len(sent[0]["text"]) == 4096
        assert "parse_mode" not in sent[0]

        async with httpx.AsyncClient(transport=httpx.MockTransport(err_handler)) as http:
            with pytest.raises(RuntimeError) as exc_info:
                await TelegramNotifier("SECRET-TOK", "12345", client=http).send("hi")
            assert "SECRET-TOK" not in str(exc_info.value)

    asyncio.run(run())


def test_telegram_links_and_padded_cover() -> None:
    import pymupdf

    from grimoirr.notifications.telegram import _render_padded_cover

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
            )
            await notifier.notify_grabbed("Akira", "Akira v01.cbz", 900, series_id=120)
            await notifier.notify_imported("Akira", 1, series_id=120)
            await notifier.notify_test()

    asyncio.run(run())
    assert 'href="https://grimoirr.example.com/#series/120"' in sent[0]["text"]
    assert "View Media in Grimoirr" in sent[0]["text"]
    assert 'href="https://grimoirr.example.com/#series/120"' in sent[1]["text"]
    assert 'href="https://grimoirr.example.com"' in sent[2]["text"]
    assert "Open Grimoirr" in sent[2]["text"]

    # Wide 400x200 image center-crops full-bleed to 600x900 (no dark letterbox bars)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 400, 200), False)
    pix.clear_with(128)
    raw = pix.tobytes("jpeg", jpg_quality=85)
    padded = _render_padded_cover(raw)
    assert padded is not None
    out = pymupdf.Pixmap(padded)
    assert out.width == 600
    assert out.height == 900
    r, g, b = out.pixel(0, 0)[:3]
    assert min(r, g, b) > 100


def test_telegram_ssrf_guard_and_no_retry_on_auth_error(monkeypatch) -> None:
    import pytest

    from grimoirr.notifications import telegram as tg_mod

    assert tg_mod._validate_public_http_url("http://127.0.0.1:8790/cover.jpg") is False
    assert tg_mod._validate_public_http_url("http://192.168.1.10/cover.jpg") is False
    assert tg_mod._validate_public_http_url("http://169.254.169.254/latest/meta-data/") is False
    assert tg_mod._validate_public_http_url("https://user:pass@example.com/a.jpg") is False

    # HTTP 401 from sendPhoto must NOT fall back to sendMessage (avoid 3x auth retry)
    called_paths: list[str] = []

    def auth_err_handler(request: httpx.Request) -> httpx.Response:
        called_paths.append(request.url.path)
        return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})

    monkeypatch.setattr(tg_mod, "_is_public_host", lambda _host: False)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(auth_err_handler)) as http:
            notifier = TelegramNotifier("SECRET-TOK", "99", client=http)
            with pytest.raises(RuntimeError, match="Telegram notification failed"):
                await notifier.send("hi", photo_url="https://cdn.example.com/a.jpg")

    asyncio.run(run())
    assert len(called_paths) == 1
    assert called_paths[0].endswith("/sendPhoto")


def test_telegram_multipart_cover_upload(monkeypatch) -> None:
    import pymupdf

    from grimoirr.notifications import telegram as tg_mod

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 300), False)
    pix.clear_with(150)
    jpeg_bytes = pix.tobytes("jpeg", jpg_quality=85)
    monkeypatch.setattr(tg_mod, "_is_public_host", lambda _host: True)

    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url)))
        if request.method == "GET":
            return httpx.Response(
                200,
                headers={"content-type": "image/jpeg", "content-length": str(len(jpeg_bytes))},
                content=jpeg_bytes,
            )
        assert b"cover.jpg" in request.content
        return httpx.Response(200, json={"ok": True})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            notifier = TelegramNotifier(
                "tok", "99", base_url="https://grimoirr.example.com", client=http
            )
            await notifier.notify_imported(
                "Akira", 1, cover_url="https://cdn.example.com/akira.jpg", series_id=120
            )

    asyncio.run(run())
    assert seen[0][0] == "GET"
    assert seen[1][0] == "POST"
    assert seen[1][1].endswith("/sendPhoto")
