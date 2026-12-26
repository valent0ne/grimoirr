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
            await notifier.notify_grabbed("Example", "Example Omnibus.cbz", 1650)
            await notifier.notify_imported("Example", 2)
            await notifier.notify_upgrade("Example", 700, 1650)
            await notifier.notify_manual_required("Example", "no sources")

    asyncio.run(run())
    assert len(sent) == 4
    assert all(msg["chat_id"] == "12345" for msg in sent)
    assert "Grabbed: Example" in sent[0]["text"]
