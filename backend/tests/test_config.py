import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.mark.parametrize(
    "name", ["DATABASE_URL", "REDIS_URL", "JWT_SECRET", "FERNET_KEY", "PUBLIC_BASE_URL"]
)
@pytest.mark.parametrize("value", [None, ""])
def test_missing_or_empty_secret_stops_startup(monkeypatch, name, value):
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()


def test_bad_key_is_rejected_without_leaking_it(monkeypatch):
    monkeypatch.setenv("FERNET_KEY", "my-secret-but-wrong")
    with pytest.raises(ValidationError) as error:
        Settings()
    assert "my-secret-but-wrong" not in str(error.value)


@pytest.mark.parametrize("missing", ["META_APP_ID", "META_APP_SECRET", "META_VERIFY_TOKEN"])
def test_real_whatsapp_needs_its_secrets(monkeypatch, missing):
    monkeypatch.setenv("WHATSAPP_BACKEND", "meta")
    monkeypatch.setenv("VOICE_BACKEND", "disabled")
    Settings()
    monkeypatch.setenv(missing, "")
    with pytest.raises(ValidationError):
        Settings()


def test_pretended_calls_never_reach_real_leads(monkeypatch):
    monkeypatch.setenv("WHATSAPP_BACKEND", "meta")
    with pytest.raises(ValidationError, match="VOICE_BACKEND"):
        Settings()
