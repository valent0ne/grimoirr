"""SABnzbd async API client with optional self-signed TLS support."""

import math
from urllib.parse import quote, quote_plus

import httpx
from pydantic import BaseModel


class SabnzbdItem(BaseModel):
    nzo_id: str
    name: str
    status: str
    size: str = ""
    percentage: int = 0
    storage: str | None = None
    fail_message: str | None = None
    category: str | None = None
    rate_bps: int = 0


class SabnzbdClient:
    """Async client for SABnzbd queue and history management."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        verify_ssl: bool = True,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._verify_ssl = verify_ssl
        self._client = client

    async def get_queue(self) -> list[SabnzbdItem]:
        data = await self._call({"mode": "queue"})
        queue = data.get("queue", {})
        slots = queue.get("slots", [])
        queue_status = str(queue.get("status", "")).lower()
        try:
            kbpersec = float(queue.get("kbpersec", 0) or 0)
        except (TypeError, ValueError):
            kbpersec = 0.0
        queue_rate_bps = (
            int(kbpersec * 1024)
            if (
                queue_status == "downloading"
                and math.isfinite(kbpersec)
                and kbpersec > 0
                and math.isfinite(kbpersec * 1024)
            )
            else 0
        )
        assigned_speed = False
        items: list[SabnzbdItem] = []
        for slot in slots:
            slot_status = str(slot.get("status", ""))
            slot_rate = 0
            if not assigned_speed and queue_rate_bps > 0 and slot_status.lower() == "downloading":
                slot_rate = queue_rate_bps
                assigned_speed = True
            items.append(
                SabnzbdItem(
                    nzo_id=str(slot.get("nzo_id", "")),
                    name=str(slot.get("filename", "")),
                    status=slot_status,
                    size=str(slot.get("size", "")),
                    percentage=int(float(slot.get("percentage", 0) or 0)),
                    category=slot.get("cat") or slot.get("category") or None,
                    rate_bps=slot_rate,
                )
            )
        return items

    async def get_history(self, limit: int = 30) -> list[SabnzbdItem]:
        data = await self._call({"mode": "history", "limit": str(limit)})
        slots = data.get("history", {}).get("slots", [])
        return [
            SabnzbdItem(
                nzo_id=str(slot.get("nzo_id", "")),
                name=str(slot.get("name", "")),
                status=str(slot.get("status", "")),
                size=str(slot.get("size", "")),
                percentage=100 if slot.get("status") == "Completed" else 0,
                storage=slot.get("storage") or None,
                fail_message=slot.get("fail_message") or None,
                category=slot.get("category") or None,
            )
            for slot in slots
        ]

    async def delete_item(
        self, nzo_id: str, *, history: bool = False, delete_files: bool = True
    ) -> bool:
        params = {
            "mode": "history" if history else "queue",
            "name": "delete",
            "value": nzo_id,
            "del_files": "1" if delete_files else "0",
        }
        data = await self._call(params)
        return bool(data.get("status", False))

    async def _call(self, params: dict[str, str]) -> dict:
        query = {**params, "output": "json", "apikey": self._api_key}
        url = f"{self._base_url}/api"
        try:
            if self._client is not None:
                resp = await self._client.get(url, params=query)
                resp.raise_for_status()
                data = resp.json()
            else:
                async with httpx.AsyncClient(timeout=20.0, verify=self._verify_ssl) as client:
                    resp = await client.get(url, params=query)
                    resp.raise_for_status()
                    data = resp.json()
        except httpx.HTTPError as exc:
            sanitized = str(exc)
            if self._api_key:
                for variant in (
                    self._api_key,
                    quote_plus(self._api_key),
                    quote(self._api_key, safe=""),
                ):
                    if variant:
                        sanitized = sanitized.replace(variant, "***")
            raise RuntimeError(f"SABnzbd request failed: {sanitized}") from None
        if data.get("status") is False and data.get("error"):
            raise RuntimeError(f"SABnzbd API error: {data['error']}")
        return data
