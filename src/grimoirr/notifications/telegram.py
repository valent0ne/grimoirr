"""Async Telegram Bot notification client with Seerr-style HTML formatting and cover photos."""

import asyncio
import html
import ipaddress
import logging
import re
import socket
import struct
from dataclasses import dataclass
from typing import NoReturn
from urllib.parse import ParseResult, quote, quote_plus, urljoin, urlparse

import httpx
import pymupdf

logger = logging.getLogger(__name__)

DEFAULT_PARSE_MODE = "HTML"
TELEGRAM_API_BASE = "https://api.telegram.org/bot"
METHOD_SEND_PHOTO = "sendPhoto"
METHOD_SEND_MESSAGE = "sendMessage"
HTTP_BAD_REQUEST = httpx.codes.BAD_REQUEST

TELEGRAM_POST_TIMEOUT = 15.0
TELEGRAM_UPLOAD_TIMEOUT = 20.0
COVER_FETCH_TIMEOUT = 10.0
COVER_TOTAL_TIMEOUT = 15.0
COVER_CHUNK_SIZE = 65536

ALLOWED_COVER_CONTENT_TYPES = frozenset(
    {"", "application/octet-stream", "binary/octet-stream"}
)
REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
MAX_COVER_BYTES = 10 * 1024 * 1024
MAX_REDIRECTS = 3
MAX_CAPTION_LENGTH = 1024
MAX_MESSAGE_LENGTH = 4096


class PublicUrlValidator:
    """Validates credential-free HTTP(S) URLs and rejects non-global DNS targets."""

    @staticmethod
    def _parse_http_url(url: str | None) -> ParseResult | None:
        if not url:
            return None
        try:
            parsed = urlparse(url.strip())
            # Accessing parsed.port validates port syntax and range (0-65535).
            _ = parsed.port
        except ValueError:
            return None
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            return None
        return parsed

    def is_valid_http_url(self, url: str | None) -> bool:
        return self._parse_http_url(url) is not None

    def is_public_host(self, hostname: str) -> bool:
        """Return True if all DNS-resolved addresses for hostname are globally routable."""
        try:
            infos = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
        except OSError:
            return False
        if not infos:
            return False
        for info in infos:
            raw_ip = info[4][0]
            try:
                ip = ipaddress.ip_address(raw_ip)
            except ValueError:
                return False
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
            if not ip.is_global:
                return False
        return True

    def is_public_http_url(self, url: str | None) -> bool:
        """Return True only when url is a credential-free public http(s) URL."""
        parsed = self._parse_http_url(url)
        if parsed is None or not parsed.hostname:
            return False
        return self.is_public_host(parsed.hostname)


@dataclass(frozen=True)
class CoverPosterRenderer:
    """Renders covers centered on a blurred uniform JPEG canvas matching Seerr posters."""

    canvas_width: int = 800
    canvas_height: int = 1000
    blur_width: int = 48
    blur_height: int = 60
    scrim_opacity: float = 0.18
    jpeg_quality: int = 90
    max_pixels: int = 25_000_000
    max_dim: int = 8192

    def __post_init__(self) -> None:
        if (
            self.canvas_width <= 0
            or self.canvas_height <= 0
            or self.blur_width <= 0
            or self.blur_height <= 0
            or self.max_pixels <= 0
            or self.max_dim <= 0
        ):
            raise ValueError("CoverPosterRenderer dimensions and limits must be positive")
        if not (0.0 <= self.scrim_opacity <= 1.0):
            raise ValueError("scrim_opacity must be between 0.0 and 1.0")
        if not (1 <= self.jpeg_quality <= 100):
            raise ValueError("jpeg_quality must be between 1 and 100")

    @staticmethod
    def _probe_image_dimensions(data: bytes) -> tuple[int, int] | None:
        """Inspect PNG/GIF/WebP/JPEG headers for (width, height) without full pixel decode."""
        n = len(data)
        if n < 10:
            return None
        # PNG
        if n >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
            return struct.unpack(">II", data[16:24])
        # GIF
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", data[6:10])
        # WebP
        if n >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            chunk = data[12:16]
            if chunk == b"VP8X":
                w = int.from_bytes(data[24:27], "little") + 1
                h = int.from_bytes(data[27:30], "little") + 1
                return w, h
            if chunk == b"VP8L" and n >= 25:
                b0, b1, b2, b3 = data[21:25]
                w = 1 + (((b1 & 0x3F) << 8) | b0)
                h = 1 + (((b3 & 0x0F) << 10) | (b2 << 2) | ((b1 & 0xC0) >> 6))
                return w, h
            if chunk == b"VP8 " and n >= 30 and data[23:26] == b"\x9d\x01\x2a":
                w, h = struct.unpack("<HH", data[26:30])
                return w & 0x3FFF, h & 0x3FFF
            return None
        # JPEG
        if data[:2] == b"\xff\xd8":
            idx = 2
            sof_markers = {
                0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
            }
            while idx + 4 <= n:
                if data[idx] != 0xFF:
                    idx += 1
                    continue
                while idx < n and data[idx] == 0xFF:
                    idx += 1
                if idx >= n:
                    break
                marker = data[idx]
                idx += 1
                if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                    continue
                if idx + 2 > n:
                    break
                seg_len = struct.unpack(">H", data[idx : idx + 2])[0]
                if seg_len < 2 or idx + seg_len > n:
                    break
                if marker in sof_markers and seg_len >= 7:
                    h, w = struct.unpack(">HH", data[idx + 3 : idx + 7])
                    return w, h
                idx += seg_len
        return None

    def _dimensions_valid(self, width: int, height: int) -> bool:
        return (
            0 < width <= self.max_dim
            and 0 < height <= self.max_dim
            and (width * height) <= self.max_pixels
        )

    def _build_blurred_backdrop(self, src_pix: pymupdf.Pixmap, src_w: int, src_h: int) -> bytes:
        blur_doc = pymupdf.open()
        try:
            blur_scale = max(self.blur_width / src_w, self.blur_height / src_h)
            blur_draw_w = src_w * blur_scale
            blur_draw_h = src_h * blur_scale
            bx0 = (self.blur_width - blur_draw_w) / 2.0
            by0 = (self.blur_height - blur_draw_h) / 2.0
            blur_page = blur_doc.new_page(width=self.blur_width, height=self.blur_height)
            blur_page.insert_image(
                pymupdf.Rect(bx0, by0, bx0 + blur_draw_w, by0 + blur_draw_h),
                pixmap=src_pix,
                keep_proportion=False,
            )
            return blur_page.get_pixmap(alpha=False).tobytes("png")
        finally:
            blur_doc.close()

    def render(self, image_bytes: bytes) -> bytes | None:
        """Render image_bytes centered on a blurred 4:5 JPEG canvas, or None if invalid."""
        if not image_bytes:
            return None
        probed = self._probe_image_dimensions(image_bytes)
        if probed is not None and not self._dimensions_valid(probed[0], probed[1]):
            return None
        doc = pymupdf.open()
        src_pix: pymupdf.Pixmap | None = None
        try:
            src_pix = pymupdf.Pixmap(image_bytes)
            src_w, src_h = src_pix.width, src_pix.height
            if not self._dimensions_valid(src_w, src_h):
                return None
            if src_pix.colorspace is not None and src_pix.n - src_pix.alpha > 3:
                src_pix = pymupdf.Pixmap(pymupdf.csRGB, src_pix)

            blur_png = self._build_blurred_backdrop(src_pix, src_w, src_h)
            page = doc.new_page(width=self.canvas_width, height=self.canvas_height)
            full_rect = pymupdf.Rect(0, 0, self.canvas_width, self.canvas_height)
            page.insert_image(full_rect, stream=blur_png, keep_proportion=False)
            page.draw_rect(full_rect, color=None, fill=(0, 0, 0), fill_opacity=self.scrim_opacity)

            scale = min(self.canvas_width / src_w, self.canvas_height / src_h)
            draw_w = src_w * scale
            draw_h = src_h * scale
            x0 = (self.canvas_width - draw_w) / 2.0
            y0 = (self.canvas_height - draw_h) / 2.0
            target = pymupdf.Rect(x0, y0, x0 + draw_w, y0 + draw_h)
            page.insert_image(target, pixmap=src_pix, keep_proportion=False)
            src_pix = None
            pix = page.get_pixmap(alpha=False)
            return pix.tobytes("jpeg", jpg_quality=self.jpeg_quality)
        except (pymupdf.mupdf.FzErrorBase, RuntimeError, ValueError, OSError) as exc:
            logger.debug("Cover render failed: %s", exc)
            return None
        finally:
            src_pix = None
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
        cover_renderer: CoverPosterRenderer | None = None,
        url_validator: PublicUrlValidator | None = None,
    ) -> None:
        self._bot_token = bot_token
        self._chat_id = chat_id
        self._base_url = base_url.strip().rstrip("/") if base_url else None
        self._client = client
        self._cover_renderer = cover_renderer or CoverPosterRenderer()
        self._url_validator = url_validator or PublicUrlValidator()

    def _format_link(
        self,
        *,
        series_id: int | None = None,
        label: str = "View Media in Grimoirr",
    ) -> str:
        if not self._url_validator.is_valid_http_url(self._base_url):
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
                    sanitized = re.sub(re.escape(variant), "***", sanitized, flags=re.IGNORECASE)
        return sanitized

    def _raise_telegram_error(self, exc: Exception) -> NoReturn:
        raise RuntimeError(f"Telegram notification failed: {self._sanitize_error(exc)}") from None

    async def _request_telegram(
        self,
        method: str,
        *,
        timeout: float,
        json_payload: dict[str, object] | None = None,
        data: dict[str, str] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
    ) -> None:
        url = f"{TELEGRAM_API_BASE}{self._bot_token}/{method}"
        kwargs: dict[str, object] = {}
        if json_payload is not None:
            kwargs["json"] = json_payload
        if data is not None:
            kwargs["data"] = data
        if files is not None:
            kwargs["files"] = files
        if self._client is not None:
            resp = await self._client.post(url, **kwargs)
            resp.raise_for_status()
            return
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, **kwargs)
            resp.raise_for_status()

    async def _post(self, method: str, payload: dict[str, object]) -> None:
        await self._request_telegram(method, timeout=TELEGRAM_POST_TIMEOUT, json_payload=payload)

    async def _post_photo_bytes(
        self,
        photo_bytes: bytes,
        caption: str,
        *,
        parse_mode: str | None = DEFAULT_PARSE_MODE,
    ) -> None:
        data: dict[str, str] = {"chat_id": self._chat_id, "caption": caption}
        if parse_mode:
            data["parse_mode"] = parse_mode
        files = {"photo": ("cover.jpg", photo_bytes, "image/jpeg")}
        await self._request_telegram(
            METHOD_SEND_PHOTO, timeout=TELEGRAM_UPLOAD_TIMEOUT, data=data, files=files
        )

    async def _try_send_photo(self, coro) -> bool:
        """Execute a sendPhoto call; return False on HTTP 400 so caller can fall back."""
        try:
            await coro
            return True
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != HTTP_BAD_REQUEST:
                self._raise_telegram_error(exc)
            return False
        except httpx.HTTPError as exc:
            self._raise_telegram_error(exc)

    async def _download_and_render_cover(
        self, client: httpx.AsyncClient, photo_url: str
    ) -> bytes | None:
        current_url = photo_url.strip()
        for _ in range(MAX_REDIRECTS + 1):
            if not await asyncio.to_thread(self._url_validator.is_public_http_url, current_url):
                return None
            async with client.stream("GET", current_url, follow_redirects=False) as resp:
                if resp.status_code in REDIRECT_STATUS_CODES:
                    location = (resp.headers.get("location") or "").strip()
                    if not location:
                        return None
                    current_url = urljoin(current_url, location)
                    continue
                resp.raise_for_status()
                ctype = (resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
                if not (ctype.startswith("image/") or ctype in ALLOWED_COVER_CONTENT_TYPES):
                    return None
                cl_header = (resp.headers.get("content-length") or "").strip()
                if cl_header.isascii() and cl_header.isdigit() and int(cl_header) > MAX_COVER_BYTES:
                    return None
                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes(chunk_size=COVER_CHUNK_SIZE):
                    total += len(chunk)
                    if total > MAX_COVER_BYTES:
                        return None
                    chunks.append(chunk)
                return await asyncio.to_thread(self._cover_renderer.render, b"".join(chunks))
        return None

    async def _fetch_cover_poster(self, photo_url: str) -> bytes | None:
        try:
            if self._client is not None:
                return await asyncio.wait_for(
                    self._download_and_render_cover(self._client, photo_url),
                    timeout=COVER_TOTAL_TIMEOUT,
                )
            async with httpx.AsyncClient(
                timeout=COVER_FETCH_TIMEOUT, follow_redirects=False
            ) as client:
                return await asyncio.wait_for(
                    self._download_and_render_cover(client, photo_url),
                    timeout=COVER_TOTAL_TIMEOUT,
                )
        except (httpx.HTTPError, TimeoutError, OSError, RuntimeError, ValueError) as exc:
            logger.debug("Cover fetch skipped for notification: %s", self._sanitize_error(exc))
            return None

    async def send(
        self,
        text: str,
        *,
        parse_mode: str | None = DEFAULT_PARSE_MODE,
        photo_url: str | None = None,
    ) -> None:
        if photo_url and len(text) <= MAX_CAPTION_LENGTH:
            clean_url = photo_url.strip()
            if await asyncio.to_thread(self._url_validator.is_public_http_url, clean_url):
                padded = await self._fetch_cover_poster(clean_url)
                if padded and await self._try_send_photo(
                    self._post_photo_bytes(padded, text, parse_mode=parse_mode)
                ):
                    return

                photo_payload: dict[str, object] = {
                    "chat_id": self._chat_id,
                    "photo": clean_url,
                    "caption": text,
                }
                if parse_mode:
                    photo_payload["parse_mode"] = parse_mode
                if await self._try_send_photo(self._post(METHOD_SEND_PHOTO, photo_payload)):
                    return

        payload: dict[str, object] = {
            "chat_id": self._chat_id,
            "disable_web_page_preview": True,
        }
        if len(text) > MAX_MESSAGE_LENGTH:
            # Drop parse_mode if truncating to avoid cutting mid-tag or mid-entity.
            payload["text"] = text[:MAX_MESSAGE_LENGTH]
        else:
            payload["text"] = text
            if parse_mode:
                payload["parse_mode"] = parse_mode
        try:
            await self._post(METHOD_SEND_MESSAGE, payload)
        except httpx.HTTPError as exc:
            self._raise_telegram_error(exc)
