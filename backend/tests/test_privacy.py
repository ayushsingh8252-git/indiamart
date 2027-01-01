"""Deleting accounts, buyers and old leads, and what an account that is closing may still do."""

import csv
import io
import logging
from datetime import UTC, date, datetime, timedelta

import pytest
import sentry_sdk
from sqlalchemy import func, select, text, update

from app import delete_buyer, monitoring
from app.config import Settings, get_settings
from app.main import app
from app.models import (
    AuthToken,
    DndSuppression,
    Event,
    Followup,
    Invoice,
    Lead,
    Message,
    Quote,
    Seller,
    WebhookInbox,
)
from app.services.guards import IST
from app.worker import (
    alert_seller_of_reply,
    delete_old_details,
    tell_seller_of_deletion,
    warn_before_deletion,
)
from tests.conftest import SIGNUP
from tests.test_calls import silent  # noqa: F401
from tests.test_intake import address, change, push, rows
from tests.test_invoices import add
from tests.test_quotes import files, no_old_files, quote_for_lead  # noqa: F401
from tests.test_whatsapp import (  # noqa: F401  fixtures
    BUYER,
    connected,
    ctx,
    due_now,
    receive_lead,
    reply,
    run_jobs,
    wa,
)

SURE = {"sure": True}


async def close(client):
    assert (await client.post("/account/delete", json=SURE)).status_code == 204
    await app.state.redis.flushdb()


async def asked(days):
    await change(Seller, deletion_requested_at=func.now() - timedelta(days=days))


async def other_seller(client):
    client.cookies.clear()
    r = await client.post("/auth/signup", json=SIGNUP | {"email": "other@example.com"})
    assert r.status_code == 204


async def left_over():
    """Every table that still has rows."""
    async with app.state.sessionmaker() as db:
        names = await db.scalars(
            text("select tablename from pg_tables where schemaname = 'public'")
        )
        found = {}
        for name in names.all():
            count = await db.scalar(text(f'select count(*) from "{name}"'))
            if count and name != "alembic_version":
                found[name] = count
        return found


# --- Closing an account


async def test_closing_stops_everything_at_once(connected, wa, ctx):
    await receive_lead(connected, ctx)
    sent = len(wa.sent)
    await close(connected)
    assert {f.status for f in await rows(Followup)} == {"sent", "cancelled"}
    cancelled = {f.cancelled_reason for f in await rows(Followup) if f.status == "cancelled"}
    assert cancelled == {"account_closing"}
    await receive_lead(connected, ctx, UNIQUE_QUERY_ID="late")  # IndiaMART still gets its 200
    assert len(await rows(Lead)) == 1
    assert len(wa.sent) == sent


async def test_a_message_planned_in_the_last_moment_is_blocked(connected, wa, ctx):
    await receive_lead(connected, ctx)
    sent = len(wa.sent)
    await asked(0)
    await due_now(ctx)
    assert len(wa.sent) == sent
    assert "account_closing" in {f.cancelled_reason for f in await rows(Followup)}


async def test_no_calls_while_closing(silent, ctx):
    from tests.test_calls import due_now as call_now
    from tests.test_calls import the_call

    await asked(0)
    await call_now(ctx, "voice_call")
    assert (await the_call()).cancelled_reason == "account_closing"


async def test_stop_still_counts_while_closing_and_nobody_is_alerted(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await close(connected)
    await reply(connected, "Yes please")
    await alert_seller_of_reply(ctx, str((await rows(Lead))[0].id))
    assert ctx["email"] == []
    await reply(connected, "STOP", id="wamid.in2")
    assert len(await all_of(DndSuppression)) == 1


async def all_of(model):
    async with app.state.sessionmaker() as db:
        return (await db.scalars(select(model))).all()


async def test_the_box_must_be_ticked(seller):
    for body in ({}, {"sure": False}):
        assert (await seller.post("/account/delete", json=body)).status_code == 422
    assert (await seller.get("/me")).json()["deletes_on"] is None


async def test_coming_back(connected, wa, ctx):
    await close(connected)
    day = (datetime.now(IST) + timedelta(days=30)).date()
    assert date.fromisoformat((await connected.get("/me")).json()["deletes_on"]) == day
    assert (await connected.post("/account/keep")).status_code == 204
    assert (await connected.get("/me")).json()["deletes_on"] is None
    await asked_nothing()
    await delete_old_details(ctx)
    await receive_lead(connected, ctx)
    assert len(wa.sent) == 1  # works as before
    assert [e.type for e in await rows(Event)][1:3] == ["deletion_requested", "deletion_cancelled"]


async def asked_nothing():
    [seller] = await all_of(Seller)
    assert seller.deletion_requested_at is None


async def test_asking_again_does_not_move_the_date(seller):
    await close(seller)
    await asked(10)
    before = (await seller.get("/me")).json()["deletes_on"]
    await close(seller)
    assert (await seller.get("/me")).json()["deletes_on"] == before


@pytest.mark.parametrize(("days", "gone"), [(29.9, False), (30.1, True)])
async def test_deleted_after_30_days_with_everything(connected, wa, ctx, days, gone):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected, await sample_pdf())
    await add(connected)
    await reply(connected, "STOP")
    [pdf] = files()
    folder = pdf.parent.name
    await close(connected)
    await asked(days)
    await delete_old_details(ctx)
    if not gone:
        assert files() and len(await rows(Lead)) == 1
        return
    assert await left_over() == {"events": 1}
    [event] = await rows(Event)
    assert (event.type, event.seller_id, event.payload) == ("account_deleted", None, {})
    assert not files()
    assert not (get_settings().uploads_dir / folder).exists()
    assert (await connected.get("/me")).status_code == 401  # the old login is worthless


async def sample_pdf():
    from app.sample_pdf import make_pdf

    return make_pdf(["Quotation No: Q-1", "Grand Total: Rs. 59,000"])


async def test_other_accounts_are_untouched(connected, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected, await sample_pdf())
    await other_seller(connected)
    async with app.state.sessionmaker() as db:
        await db.execute(
            update(Seller)
            .where(Seller.email == "other@example.com")
            .values(deletion_requested_at=func.now() - timedelta(days=31))
        )
        await db.commit()
    await delete_old_details(ctx)
    [left] = await all_of(Seller)
    assert left.email == "asha@example.com"
    assert len(await rows(Lead)) == 1 and files()


async def test_files_that_cannot_be_deleted_keep_the_account_for_the_next_night(
    connected, ctx, monkeypatch
):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected, await sample_pdf())
    await asked(31)

    def fail(path):
        raise OSError("disk")

    with monkeypatch.context() as patch:
        patch.setattr("app.services.privacy.shutil.rmtree", fail)
        await delete_old_details(ctx)
    assert len(await all_of(Seller)) == 1
    await delete_old_details(ctx)
    assert await all_of(Seller) == []


async def test_emails_about_the_deletion(seller, ctx):
    await close(seller)
    [asha] = await all_of(Seller)
    await tell_seller_of_deletion(ctx, str(asha.id))
    [(to, _, body)] = ctx["email"]
    day = f"{datetime.now(IST) + timedelta(days=30):%d %B %Y}"
    assert to == "asha@example.com" and day in body and "/account" in body
    await warn_before_deletion(ctx)
    assert len(ctx["email"]) == 1  # too early
    await asked(28.1)
    await warn_before_deletion(ctx)
    await warn_before_deletion(ctx)
    assert len(ctx["email"]) == 2  # once


async def test_days_can_be_changed(seller, ctx, monkeypatch):
    monkeypatch.setattr(get_settings(), "account_deletion_days", 365)
    await close(seller)
    await asked(31)
    await delete_old_details(ctx)
    assert len(await all_of(Seller)) == 1


# --- One buyer


async def only_lead():
    return (await rows(Lead))[0]


async def test_deleting_a_buyer(connected, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected, await sample_pdf())
    await receive_lead(connected, ctx, UNIQUE_QUERY_ID="second")
    await receive_lead(connected, ctx, UNIQUE_QUERY_ID="x", SENDER_MOBILE="+91-9888888888")
    await reply(connected, "STOP")
    lead = await only_lead()
    r = await connected.post(f"/leads/{lead.id}/delete-buyer", json=SURE)
    assert r.status_code == 204
    [left] = await rows(Lead)
    assert left.buyer_phone == "+919888888888"
    assert not files()
    [raw] = await rows(WebhookInbox)  # IndiaMART's copies too
    assert "9888888888" in raw.raw
    assert {m.lead_id for m in await rows(Message)} == {left.id}
    assert {e.lead_id for e in await rows(Event)} == {left.id, None}
    assert (await rows(Event))[-1].payload == {"leads": 2}
    assert len(await all_of(DndSuppression)) == 1  # "no more messages" is remembered
    assert (await connected.get("/today")).status_code == 200


async def test_a_buyer_without_a_number(connected, ctx):
    for name in ("one", "two"):
        await receive_lead(connected, ctx, UNIQUE_QUERY_ID=name, SENDER_MOBILE="")
    lead = await only_lead()
    await connected.post(f"/leads/{lead.id}/delete-buyer", json=SURE)
    assert len(await rows(Lead)) == 1 and len(await rows(WebhookInbox)) == 1


async def test_not_while_a_message_goes_out(connected, ctx):
    await receive_lead(connected, ctx)
    await change(Followup, status="sending", sent_at=func.now())
    lead = await only_lead()
    r = await connected.post(f"/leads/{lead.id}/delete-buyer", json=SURE)
    assert (r.status_code, r.json()["detail"]) == (409, "busy")
    assert len(await rows(Lead)) == 1


async def test_nobody_else_can_delete_or_download(connected, ctx):
    await receive_lead(connected, ctx)
    lead = await only_lead()
    await other_seller(connected)
    r = await connected.post(f"/leads/{lead.id}/delete-buyer", json=SURE)
    assert r.status_code == 404
    assert BUYER[-5:] not in (await connected.get("/account/leads.csv")).text
    connected.cookies.clear()
    for path in ("/account/delete", "/account/keep", f"/leads/{lead.id}/delete-buyer"):
        assert (await connected.post(path, json=SURE)).status_code == 401
    assert (await connected.get("/account/leads.csv")).status_code == 401


async def test_the_owners_command_reaches_every_seller(connected, ctx):
    await receive_lead(connected, ctx)
    await other_seller(connected)
    await receive_lead(connected, ctx)
    assert len(await rows(Lead)) == 2
    assert await delete_buyer.delete_everywhere(app.state.sessionmaker, BUYER) == 2
    assert await rows(Lead) == [] and await rows(WebhookInbox) == []


# --- 24 months

OLD = timedelta(days=731)


async def test_old_leads_are_deleted(connected, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected, await sample_pdf())
    long_ago = func.now() - OLD
    await change(Lead, created_at=long_ago)
    await delete_old_details(ctx)
    assert len(await rows(Lead)) == 1  # a message went out today
    await change(Message, sent_at=long_ago)
    await delete_old_details(ctx)
    assert len(await rows(Lead)) == 1  # the quote is new
    await change(Quote, sent_at=long_ago)
    await delete_old_details(ctx)
    assert await rows(Lead) == [] and not files()


async def test_a_new_invoice_keeps_an_old_lead(connected, ctx):
    await receive_lead(connected, ctx)
    await add(connected)
    await change(Lead, created_at=func.now() - OLD)
    await change(Message, sent_at=func.now() - OLD)
    await delete_old_details(ctx)
    assert len(await rows(Invoice)) == 1


async def test_old_events_go_but_a_stop_of_all_calls_stays(seller, ctx):
    [asha] = await all_of(Seller)
    async with app.state.sessionmaker() as db:
        for seller_id, kind in ((asha.id, "lead_received"), (None, "calls_stopped")):
            db.add(Event(seller_id=seller_id, type=kind, created_at=datetime.now(UTC) - OLD))
        db.add(Event(seller_id=asha.id, type="wa_sent"))
        db.add(AuthToken(token_hash="x", seller_id=asha.id, expires_at=datetime.now(UTC) - OLD))
        await db.commit()
    await delete_old_details(ctx)
    assert [e.type for e in await rows(Event)] == ["calls_stopped", "wa_sent"]
    assert await all_of(AuthToken) == []


# --- The download


async def test_download(connected, ctx):
    await receive_lead(
        connected, ctx, SENDER_NAME="=HYPERLINK(1)", QUERY_MESSAGE='प्रभात, "500 kg"\nsoon'
    )
    r = await connected.get("/account/leads.csv")
    assert r.content.startswith(b"\xef\xbb\xbf")
    [row] = csv.DictReader(io.StringIO(r.content.decode("utf-8-sig")))
    assert row["Buyer"] == "'=HYPERLINK(1)"
    assert row["Mobile"] == "99999 99999"
    assert row["Enquiry"] == 'प्रभात, "500 kg"\nsoon'
    for _ in range(9):
        await connected.get("/account/leads.csv")
    assert (await connected.get("/account/leads.csv")).status_code == 429


async def test_what_the_policy_names(client, monkeypatch):
    assert (await client.get("/legal")).json()["days"] == 30
    monkeypatch.setattr(get_settings(), "business_name", "Lead Co")
    assert (await client.get("/legal")).json()["name"] == "Lead Co"


# --- Limits for one address on the internet


async def test_sign_ups_from_one_address(client):
    async def join(number, **headers):
        body = SIGNUP | {"email": f"a{number}@example.com"}
        return (await client.post("/auth/signup", json=body, headers=headers)).status_code

    here = {"x-client-ip": "203.0.113.5"}
    assert [await join(i, **here) for i in range(21)] == [204] * 20 + [429]
    assert await join(30, **{"x-client-ip": "203.0.113.6"}) == 204
    keys = [key.decode() for key in await app.state.redis.keys("limit:*")]
    assert keys and not any("203.0" in key for key in keys)


@pytest.mark.parametrize(
    ("path", "body", "maximum"),
    [
        ("/auth/login", {"password": "wrong"}, 60),
        ("/auth/magic-link", {}, 20),
        ("/auth/magic-link/verify", {"token": "x"}, 30),
    ],
)
async def test_trying_many_accounts_from_one_address(client, path, body, maximum):
    async def attempt(i):
        data = body | {"email": f"b{i}@example.com"}
        r = await client.post(path, json=data, headers={"x-client-ip": "203.0.113.7"})
        return r.status_code

    assert 429 not in [await attempt(i) for i in range(maximum)]
    assert await attempt(999) == 429


# --- Error reports


def test_reports_hold_no_personal_details(monkeypatch):
    secret, seen, clean = "+919812345678", [], monitoring.without_details
    monkeypatch.setattr(
        monitoring, "without_details", lambda event, hint: seen.append(clean(event))
    )
    dsn = {"sentry_dsn": "https://key@example.invalid/1"}
    monitoring.start_monitoring(get_settings().model_copy(update=dsn))
    try:
        sentry_sdk.set_user({"id": secret})
        sentry_sdk.set_extra("args", [secret])
        for name in ("arq.worker", "uvicorn.error"):
            logging.getLogger(name).error("No email for %s", secret)
        try:
            raise ValueError(f"bad number {secret}")
        except ValueError:
            sentry_sdk.capture_exception()
    finally:
        sentry_sdk.init(dsn=None)
    assert len(seen) == 3
    assert secret not in str(seen)
    assert "No email for %s" in str(seen[0]) and "ValueError" in str(seen[2])


def test_reports_are_off_by_default(monkeypatch):
    started = []
    monkeypatch.setattr(monitoring.sentry_sdk, "init", lambda **kw: started.append(kw))
    settings = get_settings()
    monitoring.start_monitoring(settings)
    assert started == []
    monitoring.start_monitoring(settings.model_copy(update={"sentry_dsn": "https://k@x.invalid/1"}))
    assert started[0]["before_send"] is monitoring.without_details


def test_settings(monkeypatch):
    monkeypatch.setenv("ACCOUNT_DELETION_DAYS", "")
    assert Settings().account_deletion_days == 30
    monkeypatch.setenv("ADMIN_PASSWORD", "short")
    with pytest.raises(ValueError, match="admin_password"):
        Settings()
