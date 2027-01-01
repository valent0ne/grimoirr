"""Async Telegram Bot notification client with Seerr-style HTML formatting and cover photos."""

import asyncio
import html
from urllib.parse import quote, quote_plus, urlparse

import httpx

_COVER_CANVAS_W = 600
_COVER_CANVAS_H = 900
_MAX_COVER_BYTES = 10 * 1024 * 1024


def _is_valid_photo_url(url: str | None) -> bool:
    if not url:
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _render_padded_cover(image_bytes: bytes) -> bytes | None:
    """Center-crop a cover image to a full-bleed 600x900 (2:3) JPEG matching Seerr posters."""
    import pymupdf

    if not image_bytes:
        return None
    doc = pymupdf.open()
    try:
        src_pix = pymupdf.Pixmap(image_bytes)
        src_w, src_h = src_pix.width, src_pix.height
        if src_w <= 0 or src_h <= 0:
            return None
        scale = max(_COVER_CANVAS_W / src_w, _COVER_CANVAS_H / src_h)
        draw_w = src_w * scale
        draw_h = src_h * scale
        x0 = (_COVER_CANVAS_W - draw_w) / 2.0
        y0 = (_COVER_CANVAS_H - draw_h) / 2.0
        page = doc.new_page(width=_COVER_CANVAS_W, height=_COVER_CANVAS_H)
        target = pymupdf.Rect(x0, y0, x0 + draw_w, y0 + draw_h)
        page.insert_image(target, stream=image_bytes, keep_proportion=False)
        pix = page.get_pixmap(alpha=False)
        return pix.tobytes("jpeg", jpg_quality=90)
    except Exception:
        return None
    finally:
        doc.close()


class TelegramNotifier:
    """Sends rich Seerr-style HTML status alerts (with cover images) to a Telegram chat."""

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        *,
        base_url: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._bot_token = bot_token
        self._chat_id = chat_id
        self._base_url = base_url.strip().rstrip("/") if base_url else None
        self._client = client

    def _format_link(
        self,
        *,
        series_id: int | None = None,
        label: str = "View Media in Grimoirr",
    ) -> str:
        if not _is_valid_photo_url(self._base_url):
            return ""
        href = f"{self._base_url}/#series/{series_id}" if series_id is not None else self._base_url
        safe_href = html.escape(str(href), quote=True)
        safe_label = html.escape(label)
        return f'\n\n<a href="{safe_href}">{safe_label}</a>'

    async def notify_test(self) -> None:
        await self.send(
            "<b>Grimoirr</b>\n"
            "<i>Test Notification</i>\n\n"
            "Telegram notifications are connected and ready."
            f"{self._format_link(label='Open Grimoirr')}"
        )

    async def notify_grabbed(
        self,
        series_title: str,
        release_title: str,
        score: int,
        *,
        cover_url: str | None = None,
        series_id: int | None = None,
    ) -> None:
        safe_series = html.escape(series_title[:300])
        safe_release = html.escape(release_title[:400])
        await self.send(
            f"<b>{safe_series}</b>\n"
            "<i>Release Grabbed</i>\n\n"
            f"<b>Release:</b> <code>{safe_release}</code>\n"
            f"<b>Score:</b> {score}"
            f"{self._format_link(series_id=series_id)}",
            photo_url=cover_url,
        )

    async def notify_imported(
        self,
        series_title: str,
        count: int,
        *,
        cover_url: str | None = None,
        series_id: int | None = None,
    ) -> None:
        safe_series = html.escape(series_title[:300])
        unit = "volume" if count == 1 else "volumes"
        await self.send(
            f"<b>{safe_series}</b>\n"
            "<i>Now Available</i>\n\n"
            f"<b>Imported:</b> {count} {unit}\n"
            "<b>Library:</b> Komga"
            f"{self._format_link(series_id=series_id)}",
            photo_url=cover_url,
        )

    async def notify_upgrade(
        self,
        series_title: str,
        old_score: int,
        new_score: int,
        *,
        cover_url: str | None = None,
        series_id: int | None = None,
    ) -> None:
        safe_series = html.escape(series_title[:300])
        await self.send(
            f"<b>{safe_series}</b>\n"
            "<i>Upgrade Available</i>\n\n"
            f"<b>Score:</b> {old_score} → {new_score}"
            f"{self._format_link(series_id=series_id)}",
            photo_url=cover_url,
        )

    async def notify_manual_required(
        self,
        series_title: str,
        reason: str,
        *,
        cover_url: str | None = None,
        series_id: int | None = None,
    ) -> None:
        safe_series = html.escape(series_title[:300])
        safe_reason = html.escape(reason[:800])
        await self.send(
            f"<b>{safe_series}</b>\n"
            "<i>Manual Action Required</i>\n\n"
            f"<b>Reason:</b> {safe_reason}"
            f"{self._format_link(series_id=series_id)}",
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

    async def _post_photo_bytes(
        self,
        photo_bytes: bytes,
        caption: str,
        *,
        parse_mode: str | None = "HTML",
    ) -> None:
        url = f"https://api.telegram.org/bot{self._bot_token}/sendPhoto"
        data: dict[str, str] = {"chat_id": self._chat_id, "caption": caption}
        if parse_mode:
            data["parse_mode"] = parse_mode
        files = {"photo": ("cover.jpg", photo_bytes, "image/jpeg")}
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, data=data, files=files)
            resp.raise_for_status()

    @staticmethod
    async def _fetch_padded_cover(photo_url: str) -> bytes | None:
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.get(photo_url.strip())
                resp.raise_for_status()
                if len(resp.content) > _MAX_COVER_BYTES:
                    return None
                return await asyncio.to_thread(_render_padded_cover, resp.content)
        except Exception:
            return None

    async def send(
        self,
        text: str,
        *,
        parse_mode: str | None = "HTML",
        photo_url: str | None = None,
    ) -> None:
        if _is_valid_photo_url(photo_url) and len(text) <= 1024:
            if self._client is None:
                padded = await self._fetch_padded_cover(photo_url.strip())
                if padded:
                    try:
                        await self._post_photo_bytes(padded, text, parse_mode=parse_mode)
                        return
                    except httpx.HTTPStatusError:
                        pass
                    except httpx.HTTPError as exc:
                        raise RuntimeError(
                            f"Telegram notification failed: {self._sanitize_error(exc)}"
                        ) from None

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
