"""Async Telegram Bot notification client with Seerr-style HTML formatting."""

import html
from urllib.parse import quote, quote_plus

import httpx


class TelegramNotifier:
    """Sends rich HTML status alerts to a configured Telegram chat."""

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

    async def notify_test(self) -> None:
        await self.send(
            "🔮 <b>Grimoirr — Test Notification</b>\n\n"
            "Telegram notifications are connected and ready.\n\n"
            "• <b>Status:</b> Active\n"
            "• <b>Events:</b> Grabbed · Imported · Upgrades · Manual Action"
        )

    async def notify_grabbed(self, series_title: str, release_title: str, score: int) -> None:
        safe_series = html.escape(series_title)
        safe_release = html.escape(release_title)
        await self.send(
            "📥 <b>Release Grabbed</b>\n\n"
            f"<b>{safe_series}</b>\n\n"
            f"• <b>Release:</b> <code>{safe_release}</code>\n"
            f"• <b>Score:</b> {score}"
        )

    async def notify_imported(self, series_title: str, count: int) -> None:
        safe_series = html.escape(series_title)
        unit = "volume" if count == 1 else "volumes"
        await self.send(
            "📚 <b>Library Updated</b>\n\n"
            f"<b>{safe_series}</b>\n\n"
            f"• <b>Imported:</b> {count} {unit}\n"
            "• <b>Status:</b> Available in Komga"
        )

    async def notify_upgrade(self, series_title: str, old_score: int, new_score: int) -> None:
        safe_series = html.escape(series_title)
        await self.send(
            "⬆️ <b>Upgrade Available</b>\n\n"
            f"<b>{safe_series}</b>\n\n"
            f"• <b>Score:</b> {old_score} → {new_score}"
        )

    async def notify_manual_required(self, series_title: str, reason: str) -> None:
        safe_series = html.escape(series_title)
        safe_reason = html.escape(reason)
        await self.send(
            "⚠️ <b>Manual Action Required</b>\n\n"
            f"<b>{safe_series}</b>\n\n"
            f"• <b>Reason:</b> {safe_reason}"
        )

    async def send(self, text: str) -> None:
        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        payload = {
            "chat_id": self._chat_id,
            "text": text[:4096],
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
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
