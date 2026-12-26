"""Async Telegram Bot notification client."""

from urllib.parse import quote, quote_plus

import httpx


class TelegramNotifier:
    """Sends formatted status alerts to a configured Telegram chat."""

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._bot_token = bot_token
        self._chat_id = chat_id
        self._client = client

    async def notify_grabbed(self, series_title: str, release_title: str, score: int) -> None:
        await self.send(
            f"[Grimoirr] Grabbed: {series_title}\nRelease: {release_title}\nScore: {score}"
        )

    async def notify_imported(self, series_title: str, count: int) -> None:
        await self.send(f"[Grimoirr] Imported {count} file(s) for: {series_title}")

    async def notify_upgrade(self, series_title: str, old_score: int, new_score: int) -> None:
        await self.send(
            f"[Grimoirr] Upgrade available for {series_title} ({old_score} -> {new_score})"
        )

    async def notify_manual_required(self, series_title: str, reason: str) -> None:
        await self.send(f"[Grimoirr] Manual action needed: {series_title}\nReason: {reason}")

    async def send(self, text: str) -> None:
        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        payload = {"chat_id": self._chat_id, "text": text[:4096]}
        try:
            if self._client is not None:
                resp = await self._client.post(url, json=payload)
                resp.raise_for_status()
                return
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            sanitized = str(exc)
            if self._bot_token:
                for variant in (
                    self._bot_token,
                    quote_plus(self._bot_token),
                    quote(self._bot_token, safe=""),
                ):
                    if variant:
                        sanitized = sanitized.replace(variant, "***")
            raise RuntimeError(f"Telegram notification failed: {sanitized}") from None
