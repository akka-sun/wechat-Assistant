import base64
import secrets
import uuid
from typing import Any

import httpx

from insightflow.channels.weixin.models import (
    WeixinCredentials,
    WeixinMessage,
    WeixinMessageType,
    WeixinUpdate,
    WeixinUpdateBatch,
)

APP_CLIENT_VERSION = str((2 << 16) | (2 << 8))


class WeixinError(RuntimeError):
    pass


class SessionExpiredError(WeixinError):
    pass


class RateLimitError(WeixinError):
    pass


class WeixinClient:
    def __init__(self, credentials: WeixinCredentials, http: httpx.AsyncClient) -> None:
        self.credentials = credentials
        self._http = http

    def _headers(self, *, authenticated: bool = True) -> dict[str, str]:
        uin = base64.b64encode(str(secrets.randbits(32)).encode()).decode()
        headers = {
            "iLink-App-Id": "bot",
            "iLink-App-ClientVersion": APP_CLIENT_VERSION,
            "X-WECHAT-UIN": uin,
            "AuthorizationType": "ilink_bot_token",
        }
        if authenticated:
            headers["Authorization"] = f"Bearer {self.credentials.token.get_secret_value()}"
        return headers

    async def _post(self, endpoint: str, payload: dict[str, Any], timeout: float) -> dict:
        payload = {**payload, "base_info": {"channel_version": "2.2.0"}}
        try:
            response = await self._http.post(
                f"{str(self.credentials.base_url).rstrip('/')}/{endpoint}",
                json=payload,
                headers=self._headers(),
                timeout=timeout,
            )
            response.raise_for_status()
        except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPStatusError) as exc:
            raise WeixinError(f"iLink {endpoint} request failed") from exc
        data = response.json()
        code = data.get("errcode", data.get("ret", 0))
        if code == -14:
            raise SessionExpiredError("iLink session expired; QR login is required")
        if code == -2:
            raise RateLimitError("iLink request was rate limited")
        if code not in {0, None}:
            raise WeixinError(f"iLink {endpoint} returned error code {code}")
        return data

    async def get_updates(
        self, cursor: str, *, timeout_seconds: float
    ) -> WeixinUpdateBatch:
        data = await self._post(
            "ilink/bot/getupdates",
            {"get_updates_buf": cursor},
            timeout_seconds + 5,
        )
        next_cursor = str(data.get("get_updates_buf") or cursor or "initial")
        return WeixinUpdateBatch(
            cursor=next_cursor,
            updates=[self._normalize(raw, next_cursor) for raw in data.get("msgs", [])],
        )

    async def send_text(
        self,
        peer_id: str,
        text: str,
        context_token: str,
        *,
        client_id: str | None = None,
    ) -> None:
        if not text.strip():
            raise ValueError("text must not be empty")
        await self._post(
            "ilink/bot/sendmessage",
            {"msg": {
                "from_user_id": "",
                "to_user_id": peer_id,
                "client_id": client_id or str(uuid.uuid4()),
                "message_type": 2,
                "message_state": 2,
                "context_token": context_token,
                "item_list": [{"type": 1, "text_item": {"text": text}}],
            }},
            15,
        )

    async def get_typing_ticket(self, peer_id: str, context_token: str) -> str:
        data = await self._post(
            "ilink/bot/getconfig",
            {"ilink_user_id": peer_id, "context_token": context_token},
            15,
        )
        ticket = str(data.get("typing_ticket") or "")
        if not ticket:
            raise WeixinError("iLink getconfig returned no typing ticket")
        return ticket

    async def send_typing(self, peer_id: str, ticket: str, *, active: bool) -> None:
        await self._post(
            "ilink/bot/sendtyping",
            {
                "ilink_user_id": peer_id,
                "typing_ticket": ticket,
                "status": 1 if active else 2,
            },
            15,
        )

    @staticmethod
    def _normalize(raw: dict, cursor: str) -> WeixinUpdate:
        text = next(
            (str(item.get("text_item", {}).get("text") or "")
             for item in raw.get("item_list", []) if item.get("type") == 1),
            "",
        )
        group = bool(raw.get("room_id") or raw.get("chat_room_id"))
        message_type = (
            WeixinMessageType.GROUP if group else
            WeixinMessageType.TEXT if text.strip() else WeixinMessageType.UNSUPPORTED
        )
        return WeixinUpdate(
            cursor=cursor,
            context_token=str(raw.get("context_token") or "missing"),
            message=WeixinMessage(
                message_id=str(raw.get("message_id") or uuid.uuid4()),
                peer_id=str(raw.get("from_user_id") or "unknown"),
                message_type=message_type,
                text=text or None,
            ),
        )

    async def request_login(self, bot_type: str = "3") -> dict:
        response = await self._http.get(
            f"{str(self.credentials.base_url).rstrip('/')}/ilink/bot/get_bot_qrcode",
            params={"bot_type": bot_type},
            headers=self._headers(authenticated=False),
            timeout=35,
        )
        response.raise_for_status()
        return response.json()

    async def login_status(self, qrcode: str) -> dict:
        response = await self._http.get(
            f"{str(self.credentials.base_url).rstrip('/')}/ilink/bot/get_qrcode_status",
            params={"qrcode": qrcode},
            headers=self._headers(authenticated=False),
            timeout=35,
        )
        response.raise_for_status()
        return response.json()
