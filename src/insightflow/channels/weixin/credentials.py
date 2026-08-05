import json
import os
from pathlib import Path

from insightflow.channels.weixin.models import WeixinCredentials


class CredentialStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> WeixinCredentials | None:
        if not self.path.exists():
            return None
        return WeixinCredentials.model_validate_json(self.path.read_text(encoding="utf-8"))

    def save(self, credentials: WeixinCredentials) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        payload = credentials.model_dump(mode="json")
        payload["token"] = credentials.token.get_secret_value()
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        temporary.replace(self.path)
