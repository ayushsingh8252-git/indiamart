"""Fill a demo account with sample leads. Only works with WHATSAPP_BACKEND=mock.

docker compose exec api python -m app.seed

Creates demo@example.com with the password "demo-leadlocker". Running it again starts fresh.
"""

import asyncio
import random
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.models import Event, Followup, Lead, Message, Seller, SellerSettings, WaTemplate
from app.security import encrypt, hash_password
from app.services.guards import CHASES, IST, this_month
from app.services.scoring import Enquiry, by_rules, finish
from app.services.templates import TEMPLATES, render, template_values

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
        db.add(SellerSettings(seller_id=seller.id))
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
                due = sent + delay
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
            if kind == "replied":
                lead.first_reply_at, lead.status = replied, "replied"
                db.add(
                    Message(
                        **ids,
                        direction="in",
                        channel="whatsapp",
                        body=rng.choice(REPLIES),
                        sent_at=replied,
                    )
                )
        await db.commit()
        count = await db.scalar(
            select(func.count()).select_from(Lead).where(Lead.seller_id == seller.id)
        )
    await engine.dispose()
    print(f"{count} sample leads. Log in at {settings.public_base_url}/login")
    print(f"Email: {EMAIL}   Password: {PASSWORD}")


if __name__ == "__main__":
    asyncio.run(main())
