import base64
from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Read from environment variables. Startup fails if a required one is missing or unusable."""

    # Validation errors reach the logs, so they must not echo secret values
    model_config = {"extra": "ignore", "hide_input_in_errors": True}

    database_url: str = Field(min_length=1)
    redis_url: str = Field(min_length=1)
    jwt_secret: str = Field(min_length=32)
    fernet_key: str
    # Address sellers open in the browser. https:// also makes the login cookie secure-only
    public_base_url: str = Field(pattern=r"^https?://")
    # "log" writes sign-in links to the worker log, so never use it on a server
    email_backend: Literal["disabled", "log"] = "disabled"
    # "mock" pretends to send, so never use it on a server
    whatsapp_backend: Literal["disabled", "mock", "meta"] = "disabled"
    meta_app_secret: str = ""
    meta_verify_token: str = ""
    meta_graph_version: str = Field(default="v26.0", pattern=r"^v\d+\.\d+$")

    @property
    def app_secret(self) -> str:
        """Proves that incoming WhatsApp events really come from Meta."""
        return self.meta_app_secret or ("mock" if self.whatsapp_backend == "mock" else "")

    @model_validator(mode="after")
    def check_meta(self) -> Self:
        if self.whatsapp_backend == "meta" and not (
            self.meta_app_secret and self.meta_verify_token
        ):
            raise ValueError("WHATSAPP_BACKEND=meta needs META_APP_SECRET and META_VERIFY_TOKEN")
        return self

    @field_validator("fernet_key")
    @classmethod
    def check_fernet_key(cls, value: str) -> str:
        try:
            valid = len(base64.urlsafe_b64decode(value)) == 32
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("FERNET_KEY must be 32 bytes in url-safe base64")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
