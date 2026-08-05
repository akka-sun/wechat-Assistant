import pytest
from pydantic import ValidationError

from insightflow.channels.weixin.models import (
    WeixinCredentials,
    WeixinMessage,
    WeixinMessageType,
    WeixinUpdate,
)


def test_text_update_is_validated() -> None:
    update = WeixinUpdate.model_validate(
        {
            "cursor": "cursor-2",
            "context_token": "ctx-1",
            "message": {
                "message_id": "msg-1",
                "peer_id": "peer-1",
                "message_type": "text",
                "text": "research Anthropic agent roles",
            },
        }
    )

    assert update.message.message_type is WeixinMessageType.TEXT
    assert update.message.text == "research Anthropic agent roles"
    assert update.context_token == "ctx-1"


def test_text_message_rejects_missing_text() -> None:
    with pytest.raises(ValidationError, match="text messages require non-empty text"):
        WeixinMessage(
            message_id="msg-1",
            peer_id="peer-1",
            message_type=WeixinMessageType.TEXT,
        )


def test_credentials_hide_token_from_repr() -> None:
    credentials = WeixinCredentials(account_id="bot-1", token="secret-token")

    assert "secret-token" not in repr(credentials)
    assert str(credentials.base_url) == "https://ilinkai.weixin.qq.com/"
