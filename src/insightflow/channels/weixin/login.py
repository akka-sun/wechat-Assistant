import asyncio
from pathlib import Path

import httpx

from insightflow.channels.weixin.client import WeixinClient
from insightflow.channels.weixin.credentials import CredentialStore
from insightflow.channels.weixin.models import WeixinCredentials


async def login(data_dir: Path) -> WeixinCredentials:
    placeholder = WeixinCredentials(account_id="pending", token="pending")
    async with httpx.AsyncClient(trust_env=True) as http:
        client = WeixinClient(placeholder, http)
        qr = await client.request_login()
        value = str(qr.get("qrcode") or "")
        url = str(qr.get("qrcode_img_content") or value)
        if not value:
            raise RuntimeError("iLink QR response did not contain qrcode")
        print(f"请使用微信扫描并确认：\n{url}")
        while True:
            status = await client.login_status(value)
            if status.get("status") == "confirmed":
                credentials = WeixinCredentials(
                    account_id=status["ilink_bot_id"],
                    token=status["bot_token"],
                    base_url=status.get("baseurl") or placeholder.base_url,
                )
                CredentialStore(data_dir / "account.json").save(credentials)
                return credentials
            if status.get("status") == "expired":
                raise RuntimeError("二维码已过期，请重新执行登录")
            await asyncio.sleep(1)


def main() -> None:
    from insightflow.config import get_settings

    credentials = asyncio.run(login(Path(get_settings().weixin_data_dir)))
    print(f"微信连接成功，account_id={credentials.account_id}")


if __name__ == "__main__":
    main()
