import asyncio
import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select, update

from app.main import app
from app.models import (
    DndSuppression,
    Event,
    Followup,
    Lead,
    Message,
    Seller,
    SellerSettings,
    UsageMonthly,
    WaTemplate,
)
from app.services.guards import this_month
from app.services.llm import Llm
from app.services.templates import EXAMPLE, TEMPLATES, example_for, one_line, render
from app.services.whatsapp import Account, Document, MetaWhatsApp, MockWhatsApp, WhatsAppError
from app.worker import (
    alert_seller_of_reply,
    process_lead,
    queue_due_followups,
    score_and_reply,
    send_followup,
    sync_seller_templates,
    sync_waiting_templates,
    tell_owner_of_setup,
)
from tests.conftest import SIGNUP
from tests.test_intake import address, change, push, rows

ACCOUNT = {"wa_phone_id": "111111", "wa_waba_id": "222222", "wa_token": "EAAsecrettoken123"}
BUYER = "+919999999999"


class FakeWhatsApp(MockWhatsApp):
    def __init__(self):
        self.sent = []
        self.documents = []
        self.error = None
        self.during_send = None
        self.alerts = []
        self.alert_error = None

    async def send_template(self, account, to, name, language, values, document=None):
        if account.phone_id == "platform":
            return await self.alert(to, name, values)
        self.sent.append((account, to, name, values))
        self.documents.append(document)
        if self.during_send:
            await self.during_send()
        if self.error:
            raise self.error
        return f"wamid.{len(self.sent)}"

    async def alert(self, to, name, values):
        if self.alert_error:
            raise self.alert_error
        self.alerts.append((to, name, values))
        return f"alert.{len(self.alerts)}"


class Outbox(list):
    works = True

    async def send(self, to, subject, body):
        if self.works:
            self.append((to, subject, body))
        return self.works


@pytest.fixture
def wa(client):
    app.state.whatsapp = FakeWhatsApp()
    return app.state.whatsapp


@pytest.fixture
def ctx(wa):
    return {
        "sessionmaker": app.state.sessionmaker,
        "whatsapp": wa,
        "redis": app.state.redis,
        "llm": Llm([], Decimal(95)),
        "email": Outbox(),
    }


async def run_jobs(ctx):
    jobs = {
        "process_lead": process_lead,
        "score_and_reply": score_and_reply,
        "send_followup": send_followup,
        "alert_seller_of_reply": alert_seller_of_reply,
        "sync_seller_templates": sync_seller_templates,
        "tell_owner_of_setup": tell_owner_of_setup,
    }
    for job in await app.state.redis.queued_jobs():
        await jobs[job.function](ctx, *job.args)
    await app.state.redis.flushdb()


@pytest.fixture
async def connected(seller, ctx):
    assert (await seller.post("/onboarding/wa/connect", json=ACCOUNT)).status_code == 204
    await run_jobs(ctx)
    return seller


async def receive_lead(client, ctx, **changes):
    assert (await client.post(await address(client), json=push(**changes))).status_code == 200
    await run_jobs(ctx)


async def post_event(client, value, field="messages", secret="test-app-secret"):
    body = json.dumps({"entry": [{"id": "1", "changes": [{"field": field, "value": value}]}]})
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    headers = {"x-hub-signature-256": f"sha256={signature}"}
    return await client.post("/webhooks/whatsapp", content=body, headers=headers)


async def reply(client, text="Yes", id="wamid.in1", phone_id="111111", **changes):
    message = {"from": BUYER[1:], "id": id, "type": "text", "text": {"body": text}} | changes
    message = {k: v for k, v in message.items() if v is not None}
    r = await post_event(client, {"metadata": {"phone_number_id": phone_id}, "messages": [message]})
    assert r.status_code == 200, r.text


async def first_replies():
    return [f for f in await rows(Followup) if f.kind == "first_reply"]


async def schedule(kind="quote_d2", lead=None):
    lead = lead or (await rows(Lead))[0]
    async with app.state.sessionmaker() as db:
        due = func.now() + timedelta(days=1)
        db.add(Followup(lead_id=lead.id, seller_id=lead.seller_id, kind=kind, due_at=due))
        await db.commit()


async def due_now(ctx):
    async with app.state.sessionmaker() as db:
        await db.execute(
            update(Followup).where(Followup.status == "scheduled").values(due_at=func.now())
        )
        await db.commit()
    await queue_due_followups(ctx)
    await run_jobs(ctx)


async def event_types():
    """Without the connection itself, which the fixture makes."""
    return [e.type for e in await rows(Event) if e.type != "wa_connected"]


# --- The whole path


async def test_lead_gets_a_reply_and_buyer_answer_cancels_everything(connected, wa, ctx):
    await receive_lead(connected, ctx)
    [(account, to, name, values)] = wa.sent
    assert account == Account(*ACCOUNT.values())
    assert (to, name) == (BUYER, "leadlocker_first_reply_v1")
    assert values == ["Prabhat", "Caustic Soda Flakes", "Asha Chemicals"]
    [lead] = await rows(Lead)
    assert lead.status == "first_sent" and lead.first_contacted_at
    [message] = await rows(Message)
    assert (message.direction, message.wa_message_id) == ("out", "wamid.1")
    assert "enquiry about Caustic Soda Flakes" in message.body

    for kind in ("quote_d2", "pay_7d"):
        await schedule(kind)
    await reply(connected, "Yes, need 500 kg")

    [lead] = await rows(Lead)
    assert lead.status == "replied" and lead.first_reply_at
    followups = {f.kind: (f.status, f.cancelled_reason) for f in await rows(Followup)}
    assert followups.pop("first_reply") == ("sent", None)
    assert len(followups) == 5
    assert set(followups.values()) == {("cancelled", "buyer_replied")}
    assert [m.body for m in await rows(Message) if m.direction == "in"] == ["Yes, need 500 kg"]

    await due_now(ctx)
    assert len(wa.sent) == 1
    assert await event_types() == [
        "lead_received", "scored", "followup_scheduled", "wa_sent",
        *["followup_scheduled"] * 3, "wa_received", "seller_notified",
    ]  # fmt: skip
    log = json.dumps([e.payload for e in await rows(Event)])
    assert "999999" not in log and "500 kg" not in log


# --- Stop rule


async def test_reply_covers_all_enquiries_from_that_buyer_to_that_seller_only(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await receive_lead(connected, ctx, UNIQUE_QUERY_ID="2")
    await receive_lead(connected, ctx, UNIQUE_QUERY_ID="3", SENDER_MOBILE="+91-8888888888")
    await connected.post("/auth/signup", json=SIGNUP | {"email": "b@example.com"})
    await connected.post("/onboarding/wa/connect", json=ACCOUNT | {"wa_phone_id": "333333"})
    await receive_lead(connected, ctx)
    leads = await rows(Lead)
    for lead in leads:
        await schedule(lead=lead)
    await reply(connected)
    cancelled = {f.lead_id for f in await rows(Followup) if f.status == "cancelled"}
    first_seller = leads[0].seller_id
    assert cancelled == {
        lead.id for lead in leads if lead.seller_id == first_seller and lead.buyer_phone == BUYER
    }
    assert len(cancelled) == 2


async def test_reply_while_sending_does_not_block_or_get_lost(connected, wa, ctx):
    wa.during_send = lambda: reply(connected)
    await asyncio.wait_for(receive_lead(connected, ctx), 5)
    [lead] = await rows(Lead)
    assert lead.status == "replied" and lead.first_reply_at
    [followup] = await first_replies()
    assert followup.status == "sent"


async def test_reply_during_a_failed_send_prevents_the_retry(connected, wa, ctx):
    wa.during_send = lambda: reply(connected)
    wa.error = WhatsAppError(130429, retry=True)
    await receive_lead(connected, ctx)
    [followup] = await first_replies()
    assert followup.status == "failed"


async def test_reply_and_send_at_the_same_moment(connected, wa, ctx):
    """Whoever gets there first, nothing goes out after the reply is saved."""
    await receive_lead(connected, ctx)
    for i in range(10):
        async with app.state.sessionmaker() as db:
            await db.execute(update(Lead).values(first_reply_at=None, status="new"))
            lead = await db.scalar(select(Lead))
            followup = Followup(
                lead_id=lead.id, seller_id=lead.seller_id, kind="first_reply", due_at=func.now()
            )
            db.add(followup)
            await db.commit()
        before = len(wa.sent)
        await asyncio.gather(
            reply(connected, id=f"wamid.race{i}"), send_followup(ctx, str(followup.id))
        )
        async with app.state.sessionmaker() as db:
            status = (await db.get(Followup, followup.id)).status
        assert (status, len(wa.sent) - before) in {("sent", 1), ("cancelled", 0)}


async def test_repeated_delivery_of_a_reply_is_ignored(connected, ctx):
    await receive_lead(connected, ctx)
    await asyncio.gather(*(reply(connected) for _ in range(5)))
    assert (await event_types()).count("wa_received") == 1
    assert len([m for m in await rows(Message) if m.direction == "in"]) == 1


@pytest.mark.parametrize(
    ("changes", "body"),
    [
        ({"type": "button", "button": {"text": "YES", "payload": "x"}}, "YES"),
        ({"type": "image", "image": {"id": "1", "caption": "this one"}}, "this one"),
        ({"type": "audio", "audio": {"id": "1"}}, "[audio]"),
        ({"type": "reaction", "reaction": {"emoji": "👍"}}, "[reaction]"),
        (
            {"type": "interactive", "interactive": {"button_reply": {"id": "1", "title": "OK"}}},
            "OK",
        ),
        ({"type": "unsupported"}, "[unsupported]"),
        ({"from": None, "from_user_id": "IN.123", "context": {"id": "wamid.1"}}, "Yes"),
        ({"from": "918888888888", "context": {"id": "wamid.1"}}, "Yes"),
    ],
)
async def test_every_kind_of_reply_stops_followups(connected, ctx, changes, body):
    await receive_lead(connected, ctx)
    await schedule()
    await reply(connected, **changes)
    [message] = [m for m in await rows(Message) if m.direction == "in"]
    assert message.body == body
    assert "scheduled" not in {f.status for f in await rows(Followup)}


@pytest.mark.parametrize("text", ["STOP", " stop. ", "Unsubscribe", "बंद करो"])
async def test_stop_blocks_future_messages(connected, wa, ctx, text):
    await receive_lead(connected, ctx)
    await reply(connected, text)
    assert (await rows(Lead))[0].status == "lost"
    assert [d.phone for d in await rows(DndSuppression)] == [BUYER]
    await receive_lead(connected, ctx, UNIQUE_QUERY_ID="2")
    assert len(wa.sent) == 1
    assert "buyer_opted_out" in {f.cancelled_reason for f in await rows(Followup)}


async def test_stop_inside_a_sentence_is_not_an_opt_out(connected, ctx):
    await receive_lead(connected, ctx)
    await reply(connected, "Don't stop, send the quote")
    assert await rows(DndSuppression) == []


async def test_strangers_and_unknown_numbers_are_ignored(connected, ctx):
    await receive_lead(connected, ctx)
    await reply(connected, **{"from": "917777777777"})
    await reply(connected, phone_id="999")
    await reply(connected, **{"from": None})
    await reply(connected, type="system")
    assert (await rows(Lead))[0].first_reply_at is None


# --- Guards


async def spam(db):
    await db.execute(update(Lead).values(tier="spam"))


async def pause_lead(db):
    await db.execute(update(Lead).values(automation_paused=True))


async def pause_seller(db):
    await db.execute(update(SellerSettings).values(paused=True))


async def landline(db):
    await db.execute(update(Lead).values(buyer_phone="+912652345678"))


async def foreign(db):
    await db.execute(update(Lead).values(buyer_phone="+14155550100"))


async def disconnect(db):
    await db.execute(update(Seller).values(wa_token=None))


async def spend_budget(db):
    seller_id = await db.scalar(select(Seller.id))
    db.add(
        UsageMonthly(
            seller_id=seller_id, month=this_month(), kind="whatsapp", cost_rupees=Decimal("499.9")
        )
    )


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        (spam, "lead_spam"),
        (pause_lead, "lead_paused"),
        (pause_seller, "seller_paused"),
        (landline, "not_an_indian_mobile"),
        (foreign, "not_an_indian_mobile"),
        (disconnect, "whatsapp_not_connected"),
        (spend_budget, "budget_hit"),
    ],
)
async def test_guard_prevents_sending(connected, wa, ctx, prepare, reason):
    async with app.state.sessionmaker() as db:
        seller_id = await db.scalar(select(Seller.id))
        lead = Lead(seller_id=seller_id, im_lead_id="1", buyer_phone=BUYER)
        db.add(lead)
        await db.flush()
        db.add(
            Followup(lead_id=lead.id, seller_id=seller_id, kind="first_reply", due_at=func.now())
        )
        await prepare(db)
        await db.commit()
    await due_now(ctx)
    assert wa.sent == []
    [followup] = await first_replies()
    assert (followup.status, followup.cancelled_reason) == ("cancelled", reason)
    assert (await rows(Lead))[0].first_contacted_at is None
    expected = "budget_hit" if reason == "budget_hit" else "followup_cancelled"
    assert await event_types() == [expected]


async def test_catalogue_view_is_saved_but_not_messaged(connected, wa, ctx):
    await receive_lead(connected, ctx, QUERY_TYPE="BIZ")
    assert len(await rows(Lead)) == 1
    assert await rows(Followup) == wa.sent == []


async def test_waits_for_template_approval_then_sends(connected, wa, ctx):
    await change(WaTemplate, status="PENDING")
    await receive_lead(connected, ctx)
    [followup] = await first_replies()
    assert (followup.status, wa.sent) == ("scheduled", [])
    template = next(t for t in await rows(WaTemplate) if t.name == "first_reply")
    value = {"message_template_id": template.meta_id, "event": "APPROVED"}
    await post_event(connected, value, "message_template_status_update")
    await due_now(ctx)
    assert len(wa.sent) == 1


async def test_gives_up_on_approval_after_a_day(connected, wa, ctx):
    await change(WaTemplate, status="REJECTED")
    await receive_lead(connected, ctx)
    await change(Followup, created_at=func.now() - timedelta(hours=25))
    await due_now(ctx)
    [followup] = await first_replies()
    assert (followup.status, followup.cancelled_reason) == ("cancelled", "template_not_approved")


async def test_hourly_limit_holds_when_sending_in_parallel(connected, wa, ctx, monkeypatch):
    monkeypatch.setattr("app.services.guards.HOURLY_LIMIT", 3)
    async with app.state.sessionmaker() as db:
        seller_id = await db.scalar(select(Seller.id))
        for i in range(8):
            phone = f"+9199999999{i:02}"
            lead = Lead(seller_id=seller_id, im_lead_id=str(i), buyer_phone=phone)
            db.add(lead)
            await db.flush()
            db.add(
                Followup(
                    lead_id=lead.id, seller_id=seller_id, kind="first_reply", due_at=func.now()
                )
            )
        await db.commit()
    await asyncio.gather(*(send_followup(ctx, str(f.id)) for f in await rows(Followup)))
    assert len(wa.sent) == 3
    waiting = [f for f in await first_replies() if f.status == "scheduled"]
    assert len(waiting) == 5  # they go out later


async def test_same_message_is_never_sent_twice(connected, wa, ctx):
    await receive_lead(connected, ctx)
    [followup] = await first_replies()
    await change(Followup, status="scheduled", sent_at=None)
    await asyncio.gather(*(send_followup(ctx, str(followup.id)) for _ in range(5)))
    assert len(wa.sent) == 2  # the first one, and one of the five


async def test_crash_while_sending_is_not_repeated(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await change(Followup, status="sending", sent_at=func.now() - timedelta(minutes=11))
    await queue_due_followups(ctx)
    await run_jobs(ctx)
    [followup] = await first_replies()
    assert (followup.status, followup.cancelled_reason) == ("failed", "interrupted")
    assert len(wa.sent) == 1


# --- Cost


@pytest.mark.parametrize(("category", "cost"), [("UTILITY", "0.1150"), ("MARKETING", "0.8631")])
async def test_cost_follows_the_category_meta_chose(connected, ctx, category, cost):
    if category == "MARKETING":
        for template in await rows(WaTemplate):
            value = {"message_template_id": template.meta_id, "new_category": "UTILITY"}
            notice = value | {"correct_category": "MARKETING"}
            await post_event(connected, notice, "template_category_update")
            assert {t.category for t in await rows(WaTemplate)} >= {"UTILITY"}
            done = value | {"previous_category": "UTILITY", "new_category": "MARKETING"}
            await post_event(connected, done, "template_category_update")
    await receive_lead(connected, ctx)
    [usage] = await rows(UsageMonthly)
    assert (usage.units, usage.cost_rupees) == (1, Decimal(cost))


async def test_rejected_send_costs_nothing_and_leaves_lead_untouched(connected, wa, ctx):
    wa.error = WhatsAppError(132001)
    await receive_lead(connected, ctx)
    [usage] = await rows(UsageMonthly)
    assert (usage.units, usage.cost_rupees) == (0, 0)
    [followup] = await first_replies()
    assert (followup.status, followup.cancelled_reason) == ("failed", "meta_132001")
    [lead] = await rows(Lead)
    assert (lead.status, lead.first_contacted_at) == ("scored", None)


async def test_busy_whatsapp_is_retried(connected, wa, ctx):
    wa.error = WhatsAppError(130429, retry=True)
    await receive_lead(connected, ctx)
    assert (await first_replies())[0].status == "scheduled"
    wa.error = None
    await due_now(ctx)
    assert (await first_replies())[0].status == "sent"
    assert (await rows(UsageMonthly))[0].units == 1


async def test_undelivered_message_makes_the_lead_untouched_again(connected, ctx):
    await receive_lead(connected, ctx)
    await schedule()
    value = {
        "metadata": {"phone_number_id": "111111"},
        "statuses": [{"id": "wamid.1", "status": "failed", "errors": [{"code": 131026}]}],
    }
    for _ in range(2):
        assert (await post_event(connected, value)).status_code == 200
    [lead] = await rows(Lead)
    assert (lead.status, lead.first_contacted_at) == ("scored", None)
    assert {f.kind: f.cancelled_reason for f in await rows(Followup)} == {
        "first_reply": "meta_131026",
        **dict.fromkeys(("chase_d1", "chase_d3", "chase_d7", "quote_d2"), "undeliverable"),
    }
    assert (await event_types()).count("wa_failed") == 1


# --- Incoming events are really from Meta


async def test_events_need_a_valid_signature(connected, ctx):
    value = {"metadata": {"phone_number_id": "111111"}, "messages": []}
    assert (await post_event(connected, value, secret="wrong")).status_code == 401
    assert (await connected.post("/webhooks/whatsapp", json={})).status_code == 401


@pytest.mark.parametrize(
    "body", [b"", b"[]", b"null", b'{"entry": 5}', b'{"entry":[{"changes":1}]}']
)
async def test_odd_signed_bodies_are_harmless(client, body):
    signature = hmac.new(b"test-app-secret", body, hashlib.sha256).hexdigest()
    headers = {"x-hub-signature-256": f"sha256={signature}"}
    r = await client.post("/webhooks/whatsapp", content=body, headers=headers)
    assert r.status_code == 200


async def test_address_confirmation(client):
    query = {
        "hub.mode": "subscribe",
        "hub.challenge": "42",
        "hub.verify_token": "test-verify-token",
    }
    r = await client.get("/webhooks/whatsapp", params=query)
    assert (r.status_code, r.text) == (200, "42")
    r = await client.get("/webhooks/whatsapp", params=query | {"hub.verify_token": "x"})
    assert r.status_code == 403


# --- Connecting


async def test_connecting_stores_secrets_encrypted_and_requests_approval(connected):
    seller = (await rows(Seller))[0]
    assert seller.wa_token.startswith("gAAAA") and seller.wa_waba_id.startswith("gAAAA")
    assert seller.wa_number == "+919876543210"
    status = await connected.get("/whatsapp")
    assert ACCOUNT["wa_token"] not in status.text + (await connected.get("/me")).text
    data = status.json()
    assert data["connected"] is True
    assert [(t["name"], t["status"]) for t in data["templates"]] == [
        (name, "APPROVED") for name in TEMPLATES
    ]


async def test_wrong_details_are_not_saved(seller, wa, monkeypatch):
    async def reject(account):
        raise WhatsAppError(190)

    monkeypatch.setattr(wa, "connect", reject)
    r = await seller.post("/onboarding/wa/connect", json=ACCOUNT)
    assert (r.status_code, r.json()["detail"]) == (400, "wa_rejected")
    assert (await seller.get("/whatsapp")).json()["connected"] is False


async def test_two_sellers_cannot_share_a_number(connected):
    await connected.post("/auth/signup", json=SIGNUP | {"email": "b@example.com"})
    r = await connected.post("/onboarding/wa/connect", json=ACCOUNT)
    assert (r.status_code, r.json()["detail"]) == (409, "wa_taken")


@pytest.mark.parametrize("field", ["wa_phone_id", "wa_waba_id", "wa_token"])
async def test_details_cannot_change_the_address_we_call(seller, field):
    r = await seller.post("/onboarding/wa/connect", json=ACCOUNT | {field: "1234567890/../x?y"})
    assert r.status_code == 422


async def test_lost_template_setup_is_repaired(connected, ctx):
    async with app.state.sessionmaker() as db:
        await db.delete((await db.scalars(select(WaTemplate))).first())
        await db.commit()
    await sync_waiting_templates(ctx)
    await run_jobs(ctx)
    assert len(await rows(WaTemplate)) == len(TEMPLATES)


# --- Message texts


@pytest.mark.parametrize("name", TEMPLATES)
def test_texts_follow_metas_rules(name):
    body = TEMPLATES[name]
    assert len(body) <= 1024 and not body.startswith("{{") and not body.endswith("}}")
    text = render(name, example_for(name))
    assert "{{" not in text and all(value in text for value in example_for(name))
    assert "₹" not in body and "STOP" in text and "\n\n" not in text


def test_values_are_safe():
    assert one_line(" a\n\tb    c ", "x") == "a b c"
    assert one_line(" \n ", "x") == one_line(None, "x") == "x"
    assert len(one_line("y" * 500, "x")) == 60


# --- What we send to Meta

META = Account("111", "222", "token")


def meta(handler):
    return MetaWhatsApp("v26.0", "42", httpx.MockTransport(handler))


async def test_meta_send_request():
    def handler(request):
        assert str(request.url) == "https://graph.facebook.com/v26.0/111/messages"
        assert request.headers["authorization"] == "Bearer token"
        body = json.loads(request.content)
        assert body["to"] == "919999999999"
        assert body["template"] == {
            "name": "t",
            "language": {"code": "en"},
            "components": [
                {
                    "type": "body",
                    "parameters": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}],
                }
            ],
        }
        return httpx.Response(200, json={"messages": [{"id": "wamid.X"}]})

    assert await meta(handler).send_template(META, BUYER, "t", "en", ["a", "b"]) == "wamid.X"


async def test_meta_send_with_a_pdf():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/media"):
            assert request.headers["content-type"].startswith("multipart/form-data")
            assert b'name="messaging_product"' in request.content and b"%PDF-x" in request.content
            return httpx.Response(200, json={"id": "77"})
        header, body = json.loads(request.content)["template"]["components"]
        document = {"id": "77", "filename": "Quote.pdf"}
        assert header == {
            "type": "header",
            "parameters": [{"type": "document", "document": document}],
        }
        assert body["type"] == "body"
        return httpx.Response(200, json={"messages": [{"id": "wamid.X"}]})

    pdf = Document("Quote.pdf", b"%PDF-x")
    assert await meta(handler).send_template(META, BUYER, "t", "en", ["a"], pdf) == "wamid.X"
    assert calls == ["/v26.0/111/media", "/v26.0/111/messages"]


@pytest.mark.parametrize("slow,retry", [("/media", True), ("/messages", False)])
async def test_failed_pdf_upload_may_be_repeated_but_a_message_may_not(slow, retry):
    def handler(request):
        if request.url.path.endswith(slow):
            raise httpx.ReadTimeout("")
        return httpx.Response(200, json={"id": "77"})

    with pytest.raises(WhatsAppError) as error:
        await meta(handler).send_template(META, BUYER, "t", "en", [], Document("q", b"x"))
    assert error.value.retry is retry


async def test_meta_template_with_a_sample_pdf():
    def handler(request):
        path = request.url.path
        if path == "/v26.0/42/uploads":
            assert dict(request.url.params) == {
                "file_name": "q.pdf", "file_length": "6", "file_type": "application/pdf",
            }  # fmt: skip
            return httpx.Response(200, json={"id": "upload:abc"})
        if path == "/v26.0/upload:abc":
            assert request.headers["authorization"] == "OAuth token"
            assert (request.headers["file_offset"], request.content) == ("0", b"%PDF-x")
            return httpx.Response(200, json={"h": "4::handle"})
        header = json.loads(request.content)["components"][0]
        assert header == {
            "type": "HEADER", "format": "DOCUMENT", "example": {"header_handle": ["4::handle"]},
        }  # fmt: skip
        return httpx.Response(200, json={"id": "9", "status": "PENDING", "category": "UTILITY"})

    sample = Document("q.pdf", b"%PDF-x")
    created = await meta(handler).create_template(META, "t", "en", "b", EXAMPLE, sample)
    assert created.status == "PENDING"


async def test_meta_create_and_list_templates():
    def handler(request):
        if request.method == "POST":
            body = json.loads(request.content)
            assert (body["category"], body["language"]) == ("UTILITY", "en")
            assert body["components"][0]["example"] == {"body_text": [EXAMPLE]}
            data = {"id": "9", "status": "PENDING", "category": "MARKETING"}
        elif "after" not in request.url.params:
            row = {"id": "1", "name": "a", "status": "APPROVED", "category": "UTILITY"}
            data = {"data": [row], "paging": {"next": "x", "cursors": {"after": "c"}}}
        else:
            row = {"id": "2", "name": "b", "status": "PENDING", "category": "UTILITY"}
            data = {"data": [row], "paging": {"cursors": {"after": "d"}}}
        return httpx.Response(200, json=data)

    client = meta(handler)
    created = await client.create_template(META, "t", "en", "Hi", EXAMPLE)
    assert created == ("9", "PENDING", "MARKETING")
    assert set(await client.list_templates(META)) == {"a", "b"}


async def test_meta_connect_checks_the_number_belongs_to_the_account():
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path))
        rows = [{"id": "111", "display_phone_number": "+91 98250 12345"}]
        return httpx.Response(200, json={"data": rows})

    assert await meta(handler).connect(META) == "+91 98250 12345"
    assert calls[-1] == ("POST", "/v26.0/222/subscribed_apps")
    with pytest.raises(WhatsAppError):
        await meta(handler).connect(META._replace(phone_id="999"))


def fail(exception):
    def handler(request):
        raise exception

    return handler


def respond(status, **error):
    return lambda request: httpx.Response(status, json={"error": error})


@pytest.mark.parametrize(
    ("handler", "code", "retry"),
    [
        (respond(400, code=190), 190, False),
        (respond(400, code=130429), 130429, True),
        (respond(429), None, True),
        (respond(500, code=131000, is_transient=True), 131000, True),
        (lambda r: httpx.Response(502, text="<html>"), None, False),
        (fail(httpx.ConnectError("x")), None, True),
        (fail(httpx.ReadTimeout("x")), None, False),  # it may have been sent
    ],
)
async def test_meta_errors(handler, code, retry):
    with pytest.raises(WhatsAppError) as error:
        await meta(handler).send_template(META, BUYER, "t", "en", [])
    assert (error.value.code, error.value.retry) == (code, retry)


# --- STOP applies to one seller


async def test_stop_to_one_seller_does_not_block_another(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await reply(connected, "STOP")
    await connected.post("/auth/signup", json=SIGNUP | {"email": "b@example.com"})
    await connected.post("/onboarding/wa/connect", json=ACCOUNT | {"wa_phone_id": "333333"})
    await receive_lead(connected, ctx)
    assert len(wa.sent) == 2
    await reply(connected, "STOP", id="wamid.in2", phone_id="333333")
    await receive_lead(connected, ctx, UNIQUE_QUERY_ID="2")
    assert len(wa.sent) == 2
    assert len(await rows(DndSuppression)) == 2


async def test_block_without_a_seller_applies_to_everyone(connected, wa, ctx):
    async with app.state.sessionmaker() as db:
        db.add(DndSuppression(phone=BUYER, reason="whatsapp_stop"))
        await db.commit()
    await receive_lead(connected, ctx)
    assert wa.sent == []


# --- Price in the first reply


async def test_first_reply_quotes_the_sellers_own_price(connected, wa, ctx):
    text = "Caustic soda flakes, ₹42-48 per kg\nSoda ash, ₹30 per kg"
    await connected.post("/onboarding/catalogue", json={"catalogue_text": text})
    await receive_lead(connected, ctx)
    [(_, _, name, values)] = wa.sent
    assert name == "leadlocker_first_reply_price_v1"
    assert values[-1] == "₹42-48 per kg"


async def test_no_price_until_that_text_is_approved(connected, wa, ctx):
    text = "Caustic soda flakes, ₹42-48 per kg"
    await connected.post("/onboarding/catalogue", json={"catalogue_text": text})
    async with app.state.sessionmaker() as db:
        await db.execute(
            update(WaTemplate)
            .where(WaTemplate.name == "first_reply_price")
            .values(status="REJECTED")
        )
        await db.commit()
    await receive_lead(connected, ctx)
    assert wa.sent[0][2] == "leadlocker_first_reply_v1"
