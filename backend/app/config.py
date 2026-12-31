import base64
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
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
    # Gets an email when a seller asks for WhatsApp to be connected
    owner_email: str = ""
    # "mock" pretends to send, so never use it on a server
    whatsapp_backend: Literal["disabled", "mock", "meta"] = "disabled"
    # AI calls. "mock" phones nobody. No real provider until the DLT registration is done
    voice_backend: Literal["disabled", "mock"] = "disabled"
    meta_app_id: str = Field(default="", pattern=r"^\d*$")  # to upload the sample PDF
    meta_app_secret: str = ""
    meta_verify_token: str = ""
    # LeadLocker's own WhatsApp number, which alerts sellers. Without it, alerts go by email
    platform_wa_phone_id: str = ""
    platform_wa_waba_id: str = ""
    platform_wa_token: str = ""
    uploads_dir: Path = Path("/var/leadlocker/uploads")
    meta_graph_version: str = Field(default="v26.0", pattern=r"^v\d+\.\d+$")

    # Lead scoring. Without keys, leads are scored by simple rules
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    groq_requests_per_minute: int = Field(default=10, ge=1)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    # For the monthly budget only; set a little high, so the cap is reached early, not late
    rupees_per_usd: Decimal = Field(default=Decimal(95), gt=0)

    @field_validator("groq_model", "gemini_model", mode="before")
    @classmethod
    def empty_means_default(cls, value: str, info) -> str:
        return value or cls.model_fields[info.field_name].default

    @property
    def app_secret(self) -> str:
        """Proves that incoming WhatsApp events really come from Meta."""
        return self.meta_app_secret or ("mock" if self.whatsapp_backend == "mock" else "")

    @model_validator(mode="after")
    def check_meta(self) -> Self:
        if self.whatsapp_backend == "meta" and not (
            self.meta_app_id and self.meta_app_secret and self.meta_verify_token
        ):
            raise ValueError(
                "WHATSAPP_BACKEND=meta needs META_APP_ID, META_APP_SECRET and META_VERIFY_TOKEN"
            )
        if self.whatsapp_backend == "meta" and self.voice_backend == "mock":
            # Pretended calls would put invented answers on real leads
            raise ValueError("VOICE_BACKEND=mock cannot be used with WHATSAPP_BACKEND=meta")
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
