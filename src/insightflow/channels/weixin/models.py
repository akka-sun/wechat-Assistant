from enum import StrEnum

from pydantic import AnyHttpUrl, BaseModel, Field, SecretStr, model_validator


class WeixinMessageType(StrEnum):
    TEXT = "text"
    UNSUPPORTED = "unsupported"
    GROUP = "group"


class WeixinCredentials(BaseModel):
    account_id: str = Field(min_length=1, max_length=128)
    token: SecretStr
    base_url: AnyHttpUrl = AnyHttpUrl("https://ilinkai.weixin.qq.com")


class WeixinMessage(BaseModel):
    message_id: str = Field(min_length=1, max_length=256)
    peer_id: str = Field(min_length=1, max_length=256)
    message_type: WeixinMessageType
    text: str | None = None

    @model_validator(mode="after")
    def validate_text_content(self) -> "WeixinMessage":
        if self.message_type is WeixinMessageType.TEXT and not (self.text or "").strip():
            raise ValueError("text messages require non-empty text")
        return self


class WeixinUpdate(BaseModel):
    cursor: str = Field(min_length=1)
    context_token: str = Field(min_length=1)
    message: WeixinMessage


class WeixinUpdateBatch(BaseModel):
    cursor: str = Field(min_length=1)
    updates: list[WeixinUpdate] = Field(default_factory=list)
