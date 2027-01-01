"""Error reports to Sentry, switched on by SENTRY_DSN. They must not contain personal details."""

from typing import Any

import sentry_sdk
from sentry_sdk.integrations.logging import unignore_logger

from app.config import Settings

KEPT = {
    "event_id", "timestamp", "level", "platform", "logger", "release", "environment", "sdk",
    "transaction", "exception", "logentry", "contexts", "fingerprint", "modules",
}  # fmt: skip


def without_details(event: dict[str, Any], hint: dict[str, Any] | None = None) -> dict[str, Any]:
    """Keeps what went wrong and where; drops addresses, cookies, texts and values."""
    clean = {key: value for key, value in event.items() if key in KEPT}
    if "contexts" in clean:
        clean["contexts"] = {k: v for k, v in clean["contexts"].items() if k in ("runtime", "os")}
    for error in (clean.get("exception") or {}).get("values") or []:
        error["value"] = ""  # the message may quote a phone number
        error.pop("mechanism", None)
        for frame in (error.get("stacktrace") or {}).get("frames") or []:
            frame.pop("vars", None)
    if "logentry" in clean:  # the text as it is in the code, without what was filled in
        clean["logentry"] = {"message": clean["logentry"].get("message", "")}
    return clean


def start_monitoring(settings: Settings) -> None:
    if not settings.sentry_dsn:
        return
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        include_local_variables=False,
        max_request_body_size="never",
        max_breadcrumbs=0,
        before_send=without_details,
    )
    # Sentry mutes this logger for the sake of arq itself, but our own errors go there as well
    unignore_logger("arq.worker")
