"""Async Telegram Bot notification client with Seerr-style HTML formatting and cover photos."""

import html
from urllib.parse import quote, quote_plus, urlparse

import httpx


def _is_valid_photo_url(url: str | None) -> bool:
    if not url:
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


class TelegramNotifier:
    """Sends rich Seerr-style HTML status alerts (with cover images) to a Telegram chat."""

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
            "<b>Grimoirr</b>\n"
            "<i>Test Notification</i>\n\n"
            "Telegram notifications are connected and ready."
        )

    async def notify_grabbed(
        self,
        series_title: str,
        release_title: str,
        score: int,
        *,
        cover_url: str | None = None,
    ) -> None:
        safe_series = html.escape(series_title[:300])
        safe_release = html.escape(release_title[:400])
        await self.send(
            f"<b>{safe_series}</b>\n"
            "<i>Release Grabbed</i>\n\n"
            f"<b>Release:</b> <code>{safe_release}</code>\n"
            f"<b>Score:</b> {score}",
            photo_url=cover_url,
        )

    async def notify_imported(
        self,
        series_title: str,
        count: int,
        *,
        cover_url: str | None = None,
    ) -> None:
        safe_series = html.escape(series_title[:300])
        unit = "volume" if count == 1 else "volumes"
        await self.send(
            f"<b>{safe_series}</b>\n"
            "<i>Now Available</i>\n\n"
            f"<b>Imported:</b> {count} {unit}\n"
            "<b>Library:</b> Komga",
            photo_url=cover_url,
        )

    async def notify_upgrade(
        self,
        series_title: str,
        old_score: int,
        new_score: int,
        *,
        cover_url: str | None = None,
    ) -> None:
        safe_series = html.escape(series_title[:300])
        await self.send(
            f"<b>{safe_series}</b>\n"
            "<i>Upgrade Available</i>\n\n"
            f"<b>Score:</b> {old_score} → {new_score}",
            photo_url=cover_url,
        )

    async def notify_manual_required(
        self,
        series_title: str,
        reason: str,
        *,
        cover_url: str | None = None,
    ) -> None:
        safe_series = html.escape(series_title[:300])
        safe_reason = html.escape(reason[:800])
        await self.send(
            f"<b>{safe_series}</b>\n"
            "<i>Manual Action Required</i>\n\n"
            f"<b>Reason:</b> {safe_reason}",
            photo_url=cover_url,
        )

    def _sanitize_error(self, exc: Exception) -> str:
        sanitized = str(exc)
        if self._bot_token:
            for variant in (
                self._bot_token,
                quote_plus(self._bot_token),
                quote(self._bot_token, safe=""),
            ):
                if variant:
                    sanitized = sanitized.replace(variant, "***")
        return sanitized

    async def _post(self, method: str, payload: dict[str, object]) -> None:
        url = f"https://api.telegram.org/bot{self._bot_token}/{method}"
        if self._client is not None:
            resp = await self._client.post(url, json=payload)
            resp.raise_for_status()
            return
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()

    async def send(
        self,
        text: str,
        *,
        parse_mode: str | None = "HTML",
        photo_url: str | None = None,
    ) -> None:
        if _is_valid_photo_url(photo_url) and len(text) <= 1024:
            photo_payload: dict[str, object] = {
                "chat_id": self._chat_id,
                "photo": photo_url.strip(),
                "caption": text,
            }
            if parse_mode:
                photo_payload["parse_mode"] = parse_mode
            try:
                await self._post("sendPhoto", photo_payload)
                return
            except httpx.HTTPStatusError:
                # Fall back to text message if Telegram rejects/cannot fetch the cover image URL.
                pass
            except httpx.HTTPError as exc:
                raise RuntimeError(
                    f"Telegram notification failed: {self._sanitize_error(exc)}"
                ) from None

        payload: dict[str, object] = {
            "chat_id": self._chat_id,
            "disable_web_page_preview": True,
        }
        if len(text) > 4096:
            # Drop parse_mode if truncating to avoid cutting mid-tag or mid-entity.
            payload["text"] = text[:4096]
        else:
            payload["text"] = text
            if parse_mode:
                payload["parse_mode"] = parse_mode
        try:
            await self._post("sendMessage", payload)
        except httpx.HTTPError as exc:
            raise RuntimeError(
                f"Telegram notification failed: {self._sanitize_error(exc)}"
            ) from None
