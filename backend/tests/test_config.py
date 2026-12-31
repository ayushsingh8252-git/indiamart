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
