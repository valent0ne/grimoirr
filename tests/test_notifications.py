import asyncio
import json

import httpx

from grimoirr.notifications import TelegramNotifier


def test_telegram_notifier_sends_messages() -> None:
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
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
    assert all(msg["chat_id"] == "12345" for msg in sent)
    assert all(msg["parse_mode"] == "HTML" for msg in sent)
    assert "Grimoirr — Test Notification" in sent[0]["text"]
    assert "A &lt;B&gt; &amp; C" in sent[1]["text"]
    assert "Grimoirr — Release Grabbed" in sent[1]["text"]
    assert "Grimoirr — Library Updated" in sent[2]["text"]
    assert "2 volumes" in sent[2]["text"]
    assert "Grimoirr — Upgrade Available" in sent[3]["text"]
    assert "Grimoirr — Manual Action Required" in sent[4]["text"]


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
