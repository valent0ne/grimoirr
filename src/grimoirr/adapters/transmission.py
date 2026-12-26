"""Transmission RPC async client with automatic 409 session-id handshake."""

import httpx
from pydantic import BaseModel, Field

SESSION_HEADER = "X-Transmission-Session-Id"


class TransmissionTorrent(BaseModel):
    id: int
    name: str
    percent_done: float
    total_size: int = 0
    peers_sending: int = 0
    rate_download: int = 0
    download_dir: str = ""
    added_date: int | None = None
    status: int | None = None
    labels: list[str] = Field(default_factory=list)


class TransmissionClient:
    """Async client for Transmission JSON-RPC."""

    def __init__(
        self,
        rpc_url: str,
        username: str | None = None,
        password: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._rpc_url = rpc_url
        self._auth = (username, password) if username is not None and password is not None else None
        self._client = client
        self._session_id: str = ""

    async def list_torrents(self, ids: list[int] | None = None) -> list[TransmissionTorrent]:
        args: dict[str, object] = {
            "fields": [
                "id",
                "name",
                "percentDone",
                "totalSize",
                "peersSendingToUs",
                "rateDownload",
                "downloadDir",
                "addedDate",
                "status",
                "labels",
            ]
        }
        if ids is not None:
            args["ids"] = ids
        data = await self._call("torrent-get", args)
        raw = data.get("arguments", {}).get("torrents", [])
        return [
            TransmissionTorrent(
                id=int(t["id"]),
                name=str(t.get("name", "")),
                percent_done=float(t.get("percentDone", 0.0)),
                total_size=int(t.get("totalSize", 0)),
                peers_sending=int(t.get("peersSendingToUs", 0)),
                rate_download=int(t.get("rateDownload", 0)),
                download_dir=str(t.get("downloadDir", "")),
                added_date=int(t["addedDate"]) if t.get("addedDate") is not None else None,
                status=int(t["status"]) if t.get("status") is not None else None,
                labels=[str(lbl) for lbl in (t.get("labels") or [])],
            )
            for t in raw
        ]

    async def remove_torrents(self, ids: list[int], *, delete_local_data: bool = True) -> None:
        await self._call(
            "torrent-remove",
            {"ids": ids, "delete-local-data": delete_local_data},
        )

    async def _call(self, method: str, arguments: dict[str, object]) -> dict:
        payload = {"method": method, "arguments": arguments}
        if self._client is not None:
            return await self._post_with_handshake(self._client, payload)
        async with httpx.AsyncClient(timeout=25.0) as client:
            return await self._post_with_handshake(client, payload)

    async def _post_with_handshake(self, client: httpx.AsyncClient, payload: dict) -> dict:
        for _ in range(2):
            headers = {SESSION_HEADER: self._session_id} if self._session_id else {}
            resp = await client.post(
                self._rpc_url,
                json=payload,
                headers=headers,
                auth=self._auth,
            )
            if resp.status_code == 409:
                self._session_id = resp.headers.get(SESSION_HEADER, "")
                continue
            resp.raise_for_status()
            data = resp.json()
            if data.get("result") != "success":
                raise RuntimeError(f"Transmission RPC error: {data.get('result')}")
            return data
        raise RuntimeError("Transmission RPC session handshake failed after retry.")
