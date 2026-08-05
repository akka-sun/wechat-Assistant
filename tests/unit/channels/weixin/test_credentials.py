from insightflow.channels.weixin.credentials import CredentialStore
from insightflow.channels.weixin.models import WeixinCredentials


def test_store_round_trip_is_atomic(tmp_path) -> None:
    store = CredentialStore(tmp_path / "account.json")
    credentials = WeixinCredentials(account_id="bot-1", token="secret")

    store.save(credentials)

    assert store.load() == credentials
    assert not (tmp_path / "account.tmp").exists()


def test_missing_store_returns_none(tmp_path) -> None:
    assert CredentialStore(tmp_path / "missing.json").load() is None
