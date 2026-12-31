import logging
from typing import Protocol

from app.config import Settings

log = logging.getLogger("arq.worker")


class EmailSender(Protocol):
    async def send(self, to: str, subject: str, body: str) -> bool:
        """Whether it was sent."""
        ...


class LogEmail:
    """Development only: writes emails, including sign-in links, to the worker log."""

    async def send(self, to: str, subject: str, body: str) -> bool:
        log.info("EMAIL to=%s subject=%s\n%s", to, subject, body)
        return True


class DisabledEmail:
    async def send(self, to: str, subject: str, body: str) -> bool:
        log.error("Email not sent: no email provider is set up")
        return False


def make_email_sender(settings: Settings) -> EmailSender:
    return LogEmail() if settings.email_backend == "log" else DisabledEmail()
