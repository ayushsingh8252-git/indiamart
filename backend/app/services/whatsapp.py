"""Talks to WhatsApp. Only services/outbound.py may send, because it applies the guards."""

import logging
import uuid
from typing import NamedTuple, Protocol

import httpx

from app.config import Settings

log = logging.getLogger("arq.worker")

# Meta's codes for "busy, try later"
RETRY_CODES = {2, 4, 80007, 130429, 131056, 133004}


class WhatsAppError(Exception):
    def __init__(self, code: int | None = None, retry: bool = False):
        super().__init__(f"code={code} retry={retry}")
        self.code = code
        self.retry = retry


class Account(NamedTuple):
    phone_id: str
    waba_id: str
    token: str


class Document(NamedTuple):
    """A PDF."""

    filename: str
    data: bytes


class RemoteTemplate(NamedTuple):
    meta_id: str
    status: str
    category: str


class WhatsApp(Protocol):
    async def connect(self, account: Account) -> str: ...
    async def list_templates(self, account: Account) -> dict[str, RemoteTemplate]: ...
    async def create_template(
        self,
        account: Account,
        name: str,
        language: str,
        body: str,
        example: list[str],
        sample: Document | None = None,
    ) -> RemoteTemplate: ...
    async def send_template(
        self,
        account: Account,
        to: str,
        name: str,
        language: str,
        values: list[str],
        document: Document | None = None,
    ) -> str: ...
    async def close(self) -> None: ...


class MetaWhatsApp:
    def __init__(
        self, version: str, app_id: str = "", transport: httpx.AsyncBaseTransport | None = None
    ):
        self._app_id = app_id
        self._http = httpx.AsyncClient(
            base_url=f"https://graph.facebook.com/{version}/", timeout=10, transport=transport
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def _call(
        self,
        method: str,
        path: str,
        account: Account,
        headers: dict[str, str] | None = None,
        repeatable: bool = False,
        **kwargs,
    ) -> dict:
        headers = {"authorization": f"Bearer {account.token}"} | (headers or {})
        try:
            response = await self._http.request(method, path, headers=headers, **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise WhatsAppError(retry=True) from None
        except httpx.HTTPError:
            # The message may have gone out. Trying again could send it twice
            raise WhatsAppError(retry=repeatable) from None
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.is_success and isinstance(data, dict):
            return data
        error = data.get("error") if isinstance(data, dict) else None
        error = error if isinstance(error, dict) else {}
        code = error.get("code")
        retry = (
            response.status_code == 429 or code in RETRY_CODES or error.get("is_transient") is True
        )
        raise WhatsAppError(code, retry)

    async def connect(self, account: Account) -> str:
        """Checks that the token controls this number, then asks Meta to send us its messages."""
        numbers = await self._call(
            "GET",
            f"{account.waba_id}/phone_numbers",
            account,
            params={"fields": "id,display_phone_number", "limit": 100},
        )
        for number in numbers.get("data", []):
            if number.get("id") == account.phone_id:
                await self._call("POST", f"{account.waba_id}/subscribed_apps", account)
                return number["display_phone_number"]
        raise WhatsAppError()

    async def list_templates(self, account: Account) -> dict[str, RemoteTemplate]:
        found: dict[str, RemoteTemplate] = {}
        params = {"fields": "id,name,status,category", "limit": 100}
        for _ in range(100):
            page = await self._call(
                "GET", f"{account.waba_id}/message_templates", account, params=params
            )
            for t in page.get("data", []):
                found[t["name"]] = RemoteTemplate(t["id"], t["status"], t["category"])
            paging = page.get("paging", {})
            if "next" not in paging:
                break
            params["after"] = paging["cursors"]["after"]
        return found

    async def create_template(
        self,
        account: Account,
        name: str,
        language: str,
        body: str,
        example: list[str],
        sample: Document | None = None,
    ) -> RemoteTemplate:
        components: list[dict] = [
            {"type": "BODY", "text": body, "example": {"body_text": [example]}}
        ]
        if sample:
            handle = await self._upload_sample(account, sample)
            header = {"type": "HEADER", "format": "DOCUMENT"}
            components.insert(0, header | {"example": {"header_handle": [handle]}})
        data = await self._call(
            "POST",
            f"{account.waba_id}/message_templates",
            account,
            json={
                "name": name,
                "language": language,
                "category": "UTILITY",
                "parameter_format": "positional",
                "components": components,
            },
        )
        return RemoteTemplate(data["id"], data["status"], data["category"])

    async def _upload_sample(self, account: Account, sample: Document) -> str:
        """Samples go to the app, not to the phone number."""
        auth = {"authorization": f"OAuth {account.token}"}
        session = await self._call(
            "POST",
            f"{self._app_id}/uploads",
            account,
            headers=auth,
            params={
                "file_name": sample.filename,
                "file_length": len(sample.data),
                "file_type": "application/pdf",
            },
        )
        uploaded = await self._call(
            "POST",
            f"/{session['id']}",  # "upload:..." without the slash looks like a full address
            account,
            headers=auth | {"file_offset": "0"},
            content=sample.data,
        )
        return uploaded["h"]

    async def send_template(
        self,
        account: Account,
        to: str,
        name: str,
        language: str,
        values: list[str],
        document: Document | None = None,
    ) -> str:
        components: list[dict] = [
            {"type": "body", "parameters": [{"type": "text", "text": v} for v in values]}
        ]
        if document:
            # Nothing has been sent at this point, so a failure here may be tried again
            media = await self._call(
                "POST",
                f"{account.phone_id}/media",
                account,
                repeatable=True,
                data={"messaging_product": "whatsapp", "type": "application/pdf"},
                files={"file": (document.filename, document.data, "application/pdf")},
            )
            file = {"id": media["id"], "filename": document.filename}
            header = {"type": "header", "parameters": [{"type": "document", "document": file}]}
            components.insert(0, header)
        data = await self._call(
            "POST",
            f"{account.phone_id}/messages",
            account,
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to.removeprefix("+"),
                "type": "template",
                "template": {
                    "name": name,
                    "language": {"code": language},
                    "components": components,
                },
            },
        )
        return data["messages"][0]["id"]


class MockWhatsApp:
    """Sends nothing. Accepts any account and approves every template at once."""

    async def close(self) -> None:
        pass

    async def connect(self, account: Account) -> str:
        return "+91 98765 43210"

    async def list_templates(self, account: Account) -> dict[str, RemoteTemplate]:
        return {}

    async def create_template(
        self,
        account: Account,
        name: str,
        language: str,
        body: str,
        example: list[str],
        sample: Document | None = None,
    ) -> RemoteTemplate:
        return RemoteTemplate(uuid.uuid4().hex, "APPROVED", "UTILITY")

    async def send_template(
        self,
        account: Account,
        to: str,
        name: str,
        language: str,
        values: list[str],
        document: Document | None = None,
    ) -> str:
        extra = " with a PDF" if document else ""
        log.info("MOCK WhatsApp: %s%s to a number ending %s", name, extra, to[-2:])
        return f"mock.{uuid.uuid4().hex}"


class DisabledWhatsApp(MockWhatsApp):
    async def connect(self, account: Account) -> str:
        raise WhatsAppError()

    async def create_template(self, *args) -> RemoteTemplate:
        raise WhatsAppError()

    async def send_template(self, *args) -> str:
        raise WhatsAppError()


def make_whatsapp(settings: Settings) -> WhatsApp:
    if settings.whatsapp_backend == "meta":
        return MetaWhatsApp(settings.meta_graph_version, settings.meta_app_id)
    return MockWhatsApp() if settings.whatsapp_backend == "mock" else DisabledWhatsApp()


def platform_account(settings: Settings) -> Account | None:
    """LeadLocker's own number, which writes to sellers."""
    if settings.whatsapp_backend == "mock":
        return Account("platform", "platform", "mock")
    details = Account(
        settings.platform_wa_phone_id, settings.platform_wa_waba_id, settings.platform_wa_token
    )
    return details if settings.whatsapp_backend == "meta" and all(details) else None
