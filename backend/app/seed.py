"""Fill a demo account with sample leads. Only works with WHATSAPP_BACKEND=mock.

docker compose exec api python -m app.seed

Creates demo@example.com with the password "demo-leadlocker". Running it again starts fresh.
"""

import asyncio
import random
import secrets
import shutil
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import delete, func, select, update

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.models import (
    Call,
    CallConsent,
    Event,
    Followup,
    Invoice,
    InvoiceIntent,
    Lead,
    Message,
    Quote,
    Seller,
    SellerSettings,
    WaTemplate,
)
from app.sample_pdf import make_pdf
from app.security import encrypt, hash_password
from app.services.call_answers import by_rules as read_answers
from app.services.call_answers import outcome_of
from app.services.calls import CALL_BACK, cost_of, put_on_lead
from app.services.guards import (
    CALL_AFTER,
    CALL_HOURS,
    CHASES,
    IST,
    PAY_STEPS,
    QUOTE_CHASES,
    REMINDER_HOURS,
    VOICE_CALL,
    this_month,
)
from app.services.invoices import SEND_AT
from app.services.outbound import cancel_followups
from app.services.scoring import Enquiry, by_rules, finish
from app.services.templates import TEMPLATES, invoice_values, render, template_values
from app.services.voice import SCRIPT, MockVoice, script_lines

EMAIL, PASSWORD = "demo@example.com", "demo-leadlocker"
LEADS, UNTOUCHED, REPLIED = 40, 17, 9
CATALOGUE = """Caustic soda flakes, ₹42-48 per kg
Soda ash, ₹30 per kg
Bleaching powder, ₹22 per kg
Hydrochloric acid, ₹8 per litre"""

NAMES = """Prabhat Verma|Kiran Shah|Imran Sheikh|Neha Joshi|Suresh Patel|Farida Khan|Ramesh Iyer
Anjali Desai|Vikram Singh|Pooja Mehta|Harish Nair|Zoya Ansari|Dinesh Yadav|Meena Kumari
IndiaMART Buyer|Rohit Agarwal""".replace("\n", "|").split("|")
PLACES = [
    ("Vadodara", "Gujarat"),
    ("Surat", "Gujarat"),
    ("Ahmedabad", "Gujarat"),
    ("Mumbai", "Maharashtra"),
    ("Pune", "Maharashtra"),
    ("Indore", "Madhya Pradesh"),
    ("Noida", "Uttar Pradesh"),
    ("Chennai", "Tamil Nadu"),
]
PRODUCTS = ["Caustic Soda Flakes", "Soda Ash", "Bleaching Powder", "Hydrochloric Acid"]
TEXTS = [
    "I need {q} kg of {p}. Urgent requirement, please call.",
    "Looking for {p}, quantity {q} kg, for our factory in {c}.",
    "Please send your best price for {p}.",
    "मुझे {p} चाहिए, {q} किलो, {c} में डिलीवरी।",
    "We buy {p} every month, around {q} kg. Share details.",
    "What is the price of {p}?",
]
REPLIES = [
    "Yes, please send the quote",
    "Need delivery by next week",
    "हाँ, रेट भेजिए",
    "Can you do a better price?",
]


def in_reminder_hours(due: datetime) -> datetime:
    local = due.astimezone(IST)
    if local.hour in REMINDER_HOURS:
        return due
    opening = local.replace(hour=REMINDER_HOURS.start, minute=0, second=0)
    return opening if local < opening else opening + timedelta(days=1)


def in_call_hours(at: datetime) -> datetime:
    local = at.astimezone(IST)
    if local.hour in CALL_HOURS:
        return at
    opening = local.replace(hour=CALL_HOURS.start, minute=0, second=0)
    return opening if local < opening else opening + timedelta(days=1)


async def add_demo_quotes(db, seller: Seller, leads: list[Lead], folder, now) -> None:
    """Quotes for buyers who replied: two waiting, two answered, two won."""
    (folder / str(seller.id)).mkdir(parents=True, exist_ok=True)
    for i, (lead, state) in enumerate(
        zip(leads, ("won", "replied", "replied", "sent", "sent", "won"), strict=False)
    ):
        ids = {"lead_id": lead.id, "seller_id": seller.id}
        amount, number = 18_500 + i * 7_250, f"DC-{101 + i}"
        pdf_url = f"{seller.id}/{uuid4()}.pdf"
        lines = ["QUOTATION", f"Quotation No: {number}", seller.company_name]
        lines += [
            f"To: {lead.buyer_name}, Mobile {lead.buyer_phone}",
            lead.product_asked,
            f"Grand Total Rs. {amount:,}.00",
        ]
        (folder / pdf_url).write_bytes(make_pdf(lines))
        sent_at = lead.first_reply_at + timedelta(minutes=30)
        answered_at = min(sent_at + timedelta(days=2, hours=5), now)
        quote = Quote(
            **ids,
            quote_number=number,
            amount=amount,
            pdf_url=pdf_url,
            status=state,
            sent_at=sent_at,
            valid_until=(sent_at + timedelta(days=30)).date(),
            won_at=answered_at if state == "won" else None,
        )
        db.add(quote)
        await db.flush()
        payload = {"quote_id": str(quote.id), "method": "pdf", "has_amount": True}
        db.add(Event(**ids, type="quote_captured", payload=payload, created_at=sent_at))
        lead.status = {"sent": "quote_sent"}.get(state, state)
        until = now if state == "sent" else answered_at
        for kind, delay in QUOTE_CHASES.items():
            due = in_reminder_hours(sent_at + delay)
            followup = Followup(**ids, quote_id=quote.id, kind=kind, due_at=due)
            db.add(followup)
            if due < until:
                name = f"{kind}_pdf" if f"{kind}_pdf" in TEMPLATES else kind
                followup.status, followup.sent_at = "sent", due
                body = render(name, template_values(lead, seller))
                url = pdf_url if name != kind else None
                message = {"template_name": name, "body": body, "media_url": url, "sent_at": due}
                db.add(Message(**ids, direction="out", channel="whatsapp", **message))
            elif state != "sent":
                followup.status, followup.cancelled_reason = "cancelled", "buyer_replied"
        if state != "sent":
            text = "OK, please send the material" if state == "won" else "Is delivery included?"
            message = {"direction": "in", "channel": "whatsapp", "body": text}
            db.add(Message(**ids, **message, sent_at=answered_at))
            payload = {"quote_id": str(quote.id)}
            db.add(Event(**ids, type="quote_replied", payload=payload, created_at=answered_at))
            received = {"type": "text", "stop": False, "to_quote": True}
            db.add(Event(**ids, type="wa_received", payload=received, created_at=answered_at))
            if state == "won":  # the seller has marked it, so nothing is left to do
                db.add(Event(**ids, type="lead_won", payload={}, created_at=answered_at))


async def add_demo_invoices(db, seller: Seller, leads: list[Lead], now, month) -> None:
    """One paid after a reminder, one overdue, one that is due soon."""
    today = now.astimezone(IST).date()
    link = "https://pay.example.com/inv-203"
    for i, (lead, days, url) in enumerate(
        zip(leads, (-3, -8, 5), (None, None, link), strict=False)
    ):
        ids = {"lead_id": lead.id, "seller_id": seller.id}
        paid_at = max(now - timedelta(hours=2), month) if i == 0 else None
        quote_id = await db.scalar(select(Quote.id).where(Quote.lead_id == lead.id))
        amount = (18_500, 42_300, 27_900)[i]
        invoice = Invoice(
            **ids,
            quote_id=quote_id,
            invoice_number=f"INV-{201 + i}",
            amount=amount,
            due_date=today + timedelta(days=days),
            payment_link=url,
            status="paid" if paid_at else "unpaid",
            paid_at=paid_at,
            paid_amount=amount if paid_at else None,
        )
        db.add(invoice)
        await db.flush()
        lead.status = "won"
        # Added before any reminder went out
        created, payload = now - timedelta(days=14), {"invoice_id": str(invoice.id)}
        db.add(Event(**ids, type="invoice_created", payload=payload, created_at=created))
        for kind, offset in PAY_STEPS.items():
            due = datetime.combine(invoice.due_date + timedelta(days=offset), SEND_AT)
            followup = Followup(**ids, invoice_id=invoice.id, kind=kind, due_at=due)
            db.add(followup)
            if due < (paid_at or now):
                followup.status, followup.sent_at = "sent", due
                body = render(kind, invoice_values(lead, seller, invoice))
                message = {"template_name": kind, "body": body, "sent_at": due}
                db.add(Message(**ids, direction="out", channel="whatsapp", **message))
            elif paid_at:
                followup.status, followup.cancelled_reason = "cancelled", "buyer_replied"
        if paid_at:
            message = {"direction": "in", "channel": "whatsapp", "body": "Payment done"}
            db.add(Message(**ids, **message, sent_at=paid_at))
            payload = {"invoice_id": str(invoice.id), "source": "buyer"}
            db.add(Event(**ids, type="payment_received", payload=payload, created_at=paid_at))
            db.add(
                InvoiceIntent(
                    **ids,
                    invoice_id=invoice.id,
                    raw_reply="Payment done",
                    intent="paid",
                    parsed_at=paid_at,
                )
            )
            payload = {"event_id": 0, "intent": "paid", "invoices": [str(invoice.id)]}
            payload |= {"promised": None, "tell": True}
            db.add(Event(**ids, type="payment_reply", payload=payload, created_at=paid_at))


# What each buyer says, in the order of the questions. None: they did not pick up
DEMO_CALLS = [
    None,
    ("Yes", "No, not interested, we already bought it"),
    MockVoice.ANSWERS,
]


async def add_demo_calls(db, seller: Seller, leads: list[Lead], now) -> None:
    """Three simulated calls, and one that is planned (see app/dev_call.py)."""
    *called, planned = leads
    voice = MockVoice()
    for lead, said in zip(called, DEMO_CALLS[-len(called) :], strict=True):
        ids = {"lead_id": lead.id, "seller_id": seller.id}
        *asked, closing = script_lines(
            SCRIPT, {"seller": seller.company_name, "product": lead.product_asked}
        )
        turns = [t for pair in zip(asked, said or (), strict=False) for t in pair]
        turns = [("buyer" if i % 2 else "ai", text) for i, text in enumerate(turns)]
        turns += [("ai", closing)] if said else []
        answers, seconds = read_answers(turns), 12 * len(said or ())
        outcome = outcome_of(turns, answers)
        at = min(in_call_hours(lead.created_at + CALL_AFTER), now)
        db.add(Followup(**ids, kind=VOICE_CALL, due_at=at, sent_at=at, status="sent"))
        call = Call(
            **ids,
            provider=voice.name,
            status="completed" if said else "no_answer",
            outcome=outcome,
            started_at=at,
            seconds=seconds,
            cost_rupees=cost_of(voice, seconds),
            answers=answers,
            turns=[list(turn) for turn in turns],
        )
        db.add(call)
        await db.flush()
        payload = {"call_id": str(call.id), "status": call.status, "outcome": outcome}
        payload |= {"seconds": seconds, "tell": outcome in CALL_BACK}
        db.add(Event(**ids, type="call_ended", payload=payload, created_at=at))
        if not outcome:
            continue
        if outcome == "qualified":
            put_on_lead(lead, answers, simulated=True)
            lead.status = "qualified"
        await cancel_followups(db, [lead.id], "buyer_answered_call")
        # Reminders that would have come after the call
        await db.execute(
            update(Followup)
            .where(Followup.lead_id == lead.id, Followup.sent_at > at)
            .values(status="cancelled", sent_at=None, cancelled_reason="buyer_answered_call")
        )
        await db.execute(delete(Message).where(Message.lead_id == lead.id, Message.sent_at > at))
    ids = {"lead_id": planned.id, "seller_id": seller.id}
    due = max(planned.created_at + CALL_AFTER, now + timedelta(hours=1))
    db.add(Followup(**ids, kind=VOICE_CALL, due_at=in_call_hours(due)))


async def main() -> None:
    settings = get_settings()
    if settings.whatsapp_backend != "mock":
        raise SystemExit("This only works with WHATSAPP_BACKEND=mock")
    rng = random.Random(40)
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as db:
        old = await db.scalar(select(Seller.id).where(Seller.email == EMAIL))
        if old:
            await db.execute(delete(Event).where(Event.seller_id == old))
            await db.execute(delete(Seller).where(Seller.id == old))
            shutil.rmtree(settings.uploads_dir / str(old), ignore_errors=True)
        seller = Seller(
            email=EMAIL,
            password_hash=await hash_password(PASSWORD),
            company_name="Demo Chemicals",
            phone="+915550100000",
            city="Vadodara",
            category="chemicals",
            indiamart_webhook_secret=secrets.token_urlsafe(24),
            wa_phone_id="5550100",
            wa_waba_id=encrypt("5550100"),
            wa_token=encrypt("demo-token"),
            wa_number="+915550100000",
            catalogue_text=CATALOGUE,
            delivery_states=["Gujarat", "Maharashtra", "Madhya Pradesh"],
            onboarding_step="done",
        )
        db.add(seller)
        await db.flush()
        db.add(SellerSettings(seller_id=seller.id, voice_enabled=True))
        for name in TEMPLATES:
            db.add(
                WaTemplate(
                    seller_id=seller.id,
                    name=name,
                    language="en",
                    meta_id=f"demo-{name}",
                    status="APPROVED",
                    category="UTILITY",
                )
            )

        now = datetime.now(UTC)
        first = this_month()
        month = datetime(first.year, first.month, 1, tzinfo=IST)
        kinds = ["untouched"] * UNTOUCHED + ["replied"] * REPLIED
        kinds += ["waiting"] * (LEADS - len(kinds))
        rng.shuffle(kinds)
        answered: list[Lead] = []
        silent: list[Lead] = []
        for i, kind in enumerate(kinds):
            created = month + (now - month) * ((i + rng.random()) / LEADS)
            city, state = rng.choice(PLACES)
            product = rng.choice(PRODUCTS)
            text = rng.choice(TEXTS).format(p=product, q=rng.choice([50, 200, 500, 1000]), c=city)
            enquiry = Enquiry(
                text, product, city, state, True, False, "chemicals", CATALOGUE,
                seller.delivery_states, None,
            )  # fmt: skip
            score = finish(by_rules(enquiry), enquiry)
            lead = Lead(
                seller_id=seller.id,
                im_lead_id=f"demo-{i}",
                buyer_name=rng.choice(NAMES),
                # Indian mobiles never start with 5, so the Call button reaches nobody
                buyer_phone=f"+9155501001{i:02}",
                buyer_city=city,
                buyer_state=state,
                requirement_text=text,
                product_asked=product,
                quantity_text=score.quantity,
                query_type="W",
                score=score.score,
                tier=score.tier,
                score_reason=score.reason,
                status="scored",
                created_at=created,
            )
            db.add(lead)
            await db.flush()
            db.add(
                CallConsent(
                    lead_id=lead.id,
                    seller_id=seller.id,
                    source="indiamart",
                    enquiry_id=lead.im_lead_id,
                    query_type="W",
                    enquired_at=created,
                )
            )
            if kind == "untouched":
                continue
            ids = {"lead_id": lead.id, "seller_id": seller.id}
            sent = created + timedelta(seconds=rng.randint(1, 3))
            lead.first_contacted_at, lead.status = sent, "first_sent"
            values = template_values(lead, seller)
            history = [("first_reply", sent)]
            replied = min(created + timedelta(hours=rng.randint(1, 60)), now)
            until = replied if kind == "replied" else now
            for chase, delay in CHASES.items():
                due = in_reminder_hours(sent + delay)
                if due < until:
                    history.append((chase, due))
                else:
                    status = "cancelled" if kind == "replied" else "scheduled"
                    reason = "buyer_replied" if kind == "replied" else None
                    db.add(
                        Followup(
                            **ids, kind=chase, due_at=due, status=status, cancelled_reason=reason
                        )
                    )
            for step, at in history:
                name = {"first_reply": "first_reply", "chase_d7": "followup_2"}.get(
                    step, "followup_1"
                )
                db.add(Followup(**ids, kind=step, due_at=at, sent_at=at, status="sent"))
                db.add(
                    Message(
                        **ids,
                        direction="out",
                        channel="whatsapp",
                        template_name=name,
                        body=render(name, values),
                        sent_at=at,
                    )
                )
            # Numbers ending in 8 and 9 do not answer the demo
            if (
                kind == "waiting"
                and lead.buyer_phone[-1] not in "89"
                and lead.tier in ("hot", "warm")
            ):
                silent.append(lead)
            if kind == "replied":
                lead.first_reply_at, lead.status = replied, "replied"
                answered.append(lead)
                payload = {"type": "text", "stop": False, "to_quote": False}
                db.add(Event(**ids, type="wa_received", payload=payload, created_at=replied))
                db.add(
                    Message(
                        **ids,
                        direction="in",
                        channel="whatsapp",
                        body=rng.choice(REPLIES),
                        sent_at=replied,
                    )
                )
        await add_demo_quotes(db, seller, [*answered[:5], answered[7]], settings.uploads_dir, now)
        await add_demo_invoices(db, seller, [answered[0], *answered[5:7]], now, month)
        if len(silent) > 1:
            await add_demo_calls(db, seller, silent[-4:], now)
        await db.commit()
        count = await db.scalar(
            select(func.count()).select_from(Lead).where(Lead.seller_id == seller.id)
        )
    await engine.dispose()
    print(f"{count} sample leads. Log in at {settings.public_base_url}/login")
    print(f"Email: {EMAIL}   Password: {PASSWORD}")


if __name__ == "__main__":
    asyncio.run(main())
