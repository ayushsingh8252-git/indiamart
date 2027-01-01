"""The "Connect WhatsApp" button, against a fake Meta. Nothing here reaches the real one."""

import json
import logging
import time

import httpx
import pytest

from app.config import get_settings
from app.main import app
from app.models import Event, Followup, Lead, Message, Seller
from app.security import decrypt
from app.services.whatsapp import MetaWhatsApp, WhatsAppError, pin_for
from app.worker import check_whatsapp
from tests.conftest import SIGNUP
from tests.test_intake import change, rows
from tests.test_whatsapp import (  # noqa: F401  fixtures
    BUYER,
    connected,
    ctx,
    due_now,
    first_replies,
    post_event,
    receive_lead,
    reply,
    wa,
)

DONE = {"code": "one-time-code", "phone_id": "111111", "waba_ids": ["222222"]}
NUMBER = {"id": "111111", "display_phone_number": "+91 98250 12345"}


class FakeMeta:
    """Answers like Meta. `answers` replaces the answer of one address, once per entry."""

    def __init__(self):
        self.requests, self.answers = [], {}
        self.state = {"is_on_biz_app": True, "platform_type": "CLOUD_API"}

    def __call__(self, request):
        path = request.url.path.removeprefix("/v26.0/")
        self.requests.append((request.method, path, request))
        if self.answers.get(path):
            answer = self.answers[path].pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return httpx.Response(
            200,
            json={
                "oauth/access_token": {"access_token": "EAAbusiness", "token_type": "bearer"},
                "222222/phone_numbers": {"data": [NUMBER]},
                "333333/phone_numbers": {"data": []},
                "111111": self.state,
            }.get(path, {"success": True}),
        )

    @property
    def paths(self):
        return [path for _, path, _ in self.requests]


def error(code, status=400):
    return httpx.Response(status, json={"error": {"code": code}})


@pytest.fixture
def meta():
    return FakeMeta()


@pytest.fixture
async def client_of(meta):
    client = MetaWhatsApp("v26.0", "42", httpx.MockTransport(meta), app_secret="shh")
    yield client
    await client.close()


# --- What we ask Meta


async def test_a_number_from_the_business_app(meta, client_of):
    account, number = await client_of.sign_up("the-code", "111111", ["222222"], "123456")
    assert account == ("111111", "222222", "EAAbusiness") and number == "+91 98250 12345"
    assert meta.paths == [
        "oauth/access_token", "222222/phone_numbers", "222222/subscribed_apps", "111111",
    ]  # fmt: skip
    asked = meta.requests[0][2]
    assert dict(asked.url.params) == {
        "client_id": "42", "client_secret": "shh", "code": "the-code",
    }  # fmt: skip
    assert "authorization" not in asked.headers
    assert all(r.headers["authorization"] == "Bearer EAAbusiness" for _, _, r in meta.requests[1:])


async def test_a_new_number_is_registered(meta, client_of):
    meta.state = {"is_on_biz_app": False, "platform_type": "NOT_APPLICABLE"}
    await client_of.sign_up("c", "111111", ["222222"], "012345")
    method, path, request = meta.requests[-1]
    assert (method, path) == ("POST", "111111/register")
    assert json.loads(request.content) == {"messaging_product": "whatsapp", "pin": "012345"}


async def test_the_account_that_holds_the_number_is_used(meta, client_of):
    account, _ = await client_of.sign_up("c", "111111", ["333333", "222222"], "1")
    assert account.waba_id == "222222"
    with pytest.raises(WhatsAppError):  # a number that this login does not control
        await client_of.sign_up("c", "999999", ["222222"], "1")


async def test_short_hiccups_are_repeated(meta, client_of):
    meta.answers["oauth/access_token"] = [httpx.ConnectError("x"), error(4)]
    await client_of.sign_up("c", "111111", ["222222"], "1")
    assert meta.paths.count("oauth/access_token") == 3
    meta.answers["oauth/access_token"] = [error(100)]  # the code is too old or used
    with pytest.raises(WhatsAppError):
        await client_of.sign_up("c", "111111", ["222222"], "1")
    assert meta.paths.count("oauth/access_token") == 4
    meta.answers["oauth/access_token"] = [httpx.Response(200, json={})]
    with pytest.raises(WhatsAppError):
        await client_of.sign_up("c", "111111", ["222222"], "1")


async def test_our_secret_is_not_logged(meta, client_of, caplog):
    with caplog.at_level(logging.INFO):
        await client_of.sign_up("the-code", "111111", ["222222"], "1")
    assert "shh" not in caplog.text and "the-code" not in caplog.text


def test_the_pin():
    pins = {pin_for("secret", str(n)) for n in range(200)}
    assert all(len(pin) == 6 and pin.isdigit() for pin in pins) and len(pins) > 190
    assert pin_for("secret", "1") == pin_for("secret", "1") != pin_for("other", "1")


# --- The button


async def test_signing_up(seller, meta, client_of, ctx):  # noqa: F811
    app.state.whatsapp = client_of
    r = await seller.post("/onboarding/wa/signup", json=DONE)
    assert r.status_code == 204, r.text
    [saved] = await rows(Seller)
    assert (saved.wa_phone_id, saved.wa_number) == ("111111", "+919825012345")
    assert decrypt(saved.wa_token) == "EAAbusiness" and decrypt(saved.wa_waba_id) == "222222"
    assert saved.onboarding_step == "catalogue"
    [event] = [e for e in await rows(Event) if e.type == "wa_connected"]
    assert event.payload == {"by": "signup"}
    assert [j.function for j in await app.state.redis.queued_jobs()] == ["sync_seller_templates"]
    page = (await seller.get("/whatsapp")).json()
    assert (page["connected"], page["expired"], page["card"]) == (True, False, "unknown")
    assert "EAAbusiness" not in json.dumps(page)


@pytest.mark.parametrize(
    ("path", "answer", "reason"),
    [
        ("oauth/access_token", error(100), "wa_signup_failed"),
        ("222222/phone_numbers", error(200), "wa_signup_failed"),
        ("111111/register", error(133005), "wa_pin"),
    ],
)
async def test_when_signing_up_fails(seller, meta, client_of, path, answer, reason):
    app.state.whatsapp = client_of
    meta.state = {}
    meta.answers[path] = [answer]
    r = await seller.post("/onboarding/wa/signup", json=DONE)
    assert (r.status_code, r.json()["detail"]) == (400, reason)
    assert (await seller.get("/whatsapp")).json()["connected"] is False


@pytest.mark.parametrize(
    "changes",
    [{"phone_id": "1/../2"}, {"waba_ids": []}, {"waba_ids": ["12345?x"]}, {"code": ""}],
)
async def test_odd_details_are_refused(seller, changes):
    assert (await seller.post("/onboarding/wa/signup", json=DONE | changes)).status_code == 422


async def test_only_for_signed_in_sellers_and_free_numbers(connected):  # noqa: F811
    await connected.post("/auth/signup", json=SIGNUP | {"email": "b@example.com"})
    r = await connected.post("/onboarding/wa/signup", json=DONE)
    assert (r.status_code, r.json()["detail"]) == (409, "wa_taken")
    connected.cookies.clear()
    assert (await connected.post("/onboarding/wa/signup", json=DONE)).status_code == 401


async def test_when_the_button_is_shown(seller, monkeypatch):
    async def button():
        return (await seller.get("/whatsapp")).json()["signup"]

    monkeypatch.setattr(get_settings(), "whatsapp_backend", "mock")
    assert (await button())["simulated"] is True
    monkeypatch.setattr(get_settings(), "whatsapp_backend", "meta")
    assert await button() is None  # Meta has not approved us yet
    monkeypatch.setattr(get_settings(), "meta_signup_config_id", "777")
    assert await button() == {
        "app_id": "123", "config_id": "777", "version": "v26.0", "simulated": False,
    }  # fmt: skip
    monkeypatch.setattr(get_settings(), "whatsapp_backend", "disabled")
    assert await button() is None


# --- The seller's card at Meta


async def test_a_missing_card_waits_and_is_shown(connected, wa, ctx):  # noqa: F811
    wa.error = WhatsAppError(131042)
    await receive_lead(connected, ctx)
    [first] = await first_replies()
    assert first.status == "scheduled"  # goes out once the card is there
    assert (await connected.get("/whatsapp")).json()["card"] == "needed"
    assert (await connected.get("/today")).json()["problem"] == "whatsapp_card"
    wa.error = None
    await due_now(ctx)
    assert (await connected.get("/whatsapp")).json()["card"] == "ok"
    assert (await connected.get("/today")).json()["problem"] != "whatsapp_card"


async def test_a_card_problem_reported_later(connected, ctx):  # noqa: F811
    await receive_lead(connected, ctx)
    failed = {"id": "wamid.1", "status": "failed", "errors": [{"code": 131042}]}
    await post_event(connected, {"metadata": {"phone_number_id": "111111"}, "statuses": [failed]})
    assert (await connected.get("/whatsapp")).json()["card"] == "needed"


# --- The seller disconnects in WhatsApp


async def removed(client, event="PARTNER_REMOVED", waba_id="222222"):
    value = {"event": event, "waba_info": {"waba_id": waba_id}}
    assert (await post_event(client, value, field="account_update")).status_code == 200
    return [job.function for job in await app.state.redis.queued_jobs()]


async def test_a_disconnected_seller_is_told(connected, wa, ctx, monkeypatch):  # noqa: F811
    async def refuse(account):
        raise WhatsAppError(200)

    await app.state.redis.flushdb()
    assert await removed(connected, waba_id="999") == []
    assert await removed(connected, event="PARTNER_ADDED") == []
    assert await removed(connected) == ["check_whatsapp"]
    [seller] = await rows(Seller)
    await check_whatsapp(ctx, str(seller.id))  # an old notice: everything still works
    assert (await connected.get("/whatsapp")).json()["connected"] is True
    monkeypatch.setattr(wa, "connect", refuse)
    await check_whatsapp(ctx, str(seller.id))
    await check_whatsapp(ctx, str(seller.id))
    [seller] = await rows(Seller)
    assert (seller.wa_token, seller.wa_phone_id, seller.wa_waba_id) == (None, None, None)
    assert [name for _, name, _ in wa.alerts] == ["leadlocker_seller_whatsapp_expired_v1"]
    await app.state.redis.flushdb()
    await receive_lead(connected, ctx)
    assert (await connected.get("/today")).json()["problem"] == "whatsapp"


@pytest.mark.parametrize("trouble", [WhatsAppError(), WhatsAppError(4, retry=True)])
async def test_nobody_is_disconnected_because_meta_is_busy(
    connected, wa, ctx, monkeypatch, trouble
):  # noqa: F811
    async def fail(account):
        raise trouble

    monkeypatch.setattr(wa, "connect", fail)
    await check_whatsapp(ctx, str((await rows(Seller))[0].id))
    assert (await connected.get("/whatsapp")).json()["connected"] is True


# --- The seller writes from the phone


async def write(client, at=None, **changes):
    message = {"from": "1", "to": BUYER[1:], "id": "wamid.own", "type": "text"}
    message |= {"timestamp": str(int(at or time.time() + 1)), "text": {"body": "Secret offer"}}
    value = {"metadata": {"phone_number_id": "111111"}, "message_echoes": [message | changes]}
    assert (await post_event(client, value, field="smb_message_echoes")).status_code == 200


async def noted():
    return [e.payload for e in await rows(Event) if e.type == "seller_contacted"]


async def test_writing_from_the_phone_counts_as_contact(connected, ctx):  # noqa: F811
    await receive_lead(connected, ctx)
    await change(Lead, first_contacted_at=None, status="scored")
    await write(connected)
    await write(connected)
    assert await noted() == [{"via": "whatsapp", "app": True}]
    [lead] = await rows(Lead)
    assert lead.first_contacted_at and lead.status == "first_sent"
    # It is not an answer from the buyer, and what was written is nowhere
    planned = {f.kind: f.status for f in await rows(Followup)}
    assert planned["chase_d1"] == "scheduled" and lead.first_reply_at is None
    assert "Secret offer" not in str([m.body for m in await rows(Message)])


async def test_an_answer_from_the_phone_clears_the_task(connected, ctx):  # noqa: F811
    await receive_lead(connected, ctx)
    await reply(connected, "Yes, send the price")
    assert (await connected.get("/today")).json()["tasks"]
    await write(connected, at=time.time() - 3600)  # an old message, delivered late
    assert (await connected.get("/today")).json()["tasks"]
    await write(connected)
    assert (await connected.get("/today")).json()["tasks"] == []


@pytest.mark.parametrize(
    "changes",
    [{"to": None}, {"to": "919800000000"}, {"to": ["x"]}, {"timestamp": None}, {"timestamp": "x"}],
)
async def test_odd_or_unrelated_messages_change_nothing(connected, ctx, changes):  # noqa: F811
    await receive_lead(connected, ctx)
    await write(connected, **changes)
    assert await noted() == []
