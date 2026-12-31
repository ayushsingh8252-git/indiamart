"""The messages buyers receive. Meta must approve each one before it can be sent.

Wording stays factual: Meta bills persuasive text at the marketing rate, about 7 times more.
To change a text, raise VERSION, because an approved template keeps its old wording.
"""

import logging
import re
from datetime import date
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Invoice, Lead, Seller, WaTemplate
from app.sample_pdf import make_pdf
from app.security import decrypt
from app.services.guards import PAY_STEPS
from app.services.whatsapp import Account, Document, WhatsApp, WhatsAppError

log = logging.getLogger("arq.worker")

VERSION = 1
LANGUAGE = "en"
EXAMPLE = ["Prabhat", "Caustic Soda Flakes", "Asha Chemicals"]
EXAMPLE_PRICE = "₹42-48 per kg"
EXAMPLE_INVOICE = [
    "Prabhat", "Asha Chemicals", "INV-17", "₹24,780", "15 Jan 2027", "https://example.com/pay/17",
]  # fmt: skip
# Meta looks at a sample before approving a message with a file
SAMPLE_QUOTE = Document(
    "Quote.pdf",
    make_pdf(["Quotation", "Asha Chemicals", "Caustic Soda Flakes, 500 kg", "Grand Total: 21,000"]),
)
# {{1}} buyer, {{2}} product, {{3}} seller
TEMPLATES = {
    "first_reply": (
        "Hi {{1}}, your IndiaMART enquiry about {{2}} has been received by {{3}}. "
        "Our team will contact you on this number. "
        "You can reply here with the quantity and delivery city. "
        "To stop these messages, reply STOP."
    ),
    # {{4}} price, copied from the seller's own product text
    "first_reply_price": (
        "Hi {{1}}, your IndiaMART enquiry about {{2}} has been received by {{3}}. "
        "The listed price is {{4}}. Our team will confirm the details on this number. "
        "You can reply here with the quantity and delivery city. "
        "To stop these messages, reply STOP."
    ),
    "followup_1": (
        "Hi {{1}}, your IndiaMART enquiry about {{2}} with {{3}} is still open. "
        "Reply YES to receive the full quote, or STOP to close the enquiry."
    ),
    "followup_2": (
        "Hi {{1}}, your IndiaMART enquiry about {{2}} with {{3}} will be closed soon. "
        "Reply YES to keep it open, or STOP to close it now."
    ),
    "quote_d2": (
        "Hi {{1}}, did you receive the quote for {{2}} from {{3}}? "
        "Reply YES to confirm, or STOP to end these messages."
    ),
    "quote_d2_pdf": (
        "Hi {{1}}, did you receive the quote for {{2}} from {{3}}? A copy is attached. "
        "Reply YES to confirm, or STOP to end these messages."
    ),
    "quote_d4": (
        "Hi {{1}}, do you have any questions about the quote for {{2}} from {{3}}? "
        "Reply here if price or delivery is an issue, or STOP to end these messages."
    ),
    "quote_d7": (
        "Hi {{1}}, the quote for {{2}} from {{3}} is waiting for your answer. "
        "Reply YES to go ahead, or STOP to end these messages."
    ),
    "quote_d7_pdf": (
        "Hi {{1}}, the quote for {{2}} from {{3}} is waiting for your answer. "
        "A copy is attached. Reply YES to go ahead, or STOP to end these messages."
    ),
    # {{4}} the date written on the quote
    "quote_d7_valid": (
        "Hi {{1}}, the quote for {{2}} from {{3}} is valid till {{4}}. "
        "Reply YES to go ahead, or STOP to end these messages."
    ),
    "quote_d7_valid_pdf": (
        "Hi {{1}}, the quote for {{2}} from {{3}} is valid till {{4}}. "
        "A copy is attached. Reply YES to go ahead, or STOP to end these messages."
    ),
    "quote_d14": (
        "Hi {{1}}, the quote for {{2}} from {{3}} will be closed now. "
        "Reply YES if you still need it, or STOP to end these messages."
    ),
    # {{1}} buyer, {{2}} seller, {{3}} invoice number, {{4}} amount, {{5}} due date, {{6}} link
    "pay_before_due": (
        "Hi {{1}}, a reminder from {{2}}: invoice {{3}} for {{4}} is due on {{5}}. "
        "How to pay: {{6}}\n"
        "Reply here if you have a question, or STOP to end these messages."
    ),
    "pay_on_due": (
        "Hi {{1}}, the due date of invoice {{3}} from {{2}} for {{4}} is {{5}}. "
        "How to pay: {{6}}\n"
        "Reply PAID if you have already paid, or STOP to end these messages."
    ),
    "pay_7d": (
        "Hi {{1}}, invoice {{3}} from {{2}} for {{4}} was due on {{5}} and is not marked as paid. "
        "How to pay: {{6}}\n"
        "Please reply with your payment date, or PAID if you have already paid. "
        "Reply STOP to end these messages."
    ),
    "pay_15d": (
        "Hi {{1}}, invoice {{3}} from {{2}} for {{4}} is still open. It was due on {{5}}. "
        "How to pay: {{6}}\n"
        "The accounts team needs a payment date. Please reply with a date, "
        "or PAID if you have already paid. Reply STOP to end these messages."
    ),
}
# These carry the quote as a file, which needs a template of its own
PDF_TEMPLATES = {"quote_d2_pdf", "quote_d7_pdf", "quote_d7_valid_pdf"}


def meta_name(name: str) -> str:
    """Prefixed, so it cannot clash with templates the seller already has."""
    return f"leadlocker_{name}_v{VERSION}"


def example_for(name: str) -> list[str]:
    if name in PAY_STEPS:
        return EXAMPLE_INVOICE
    if name.startswith("quote_d7_valid"):
        return [*EXAMPLE, "15 Jan 2027"]
    return [*EXAMPLE, EXAMPLE_PRICE] if name == "first_reply_price" else EXAMPLE


def one_line(value: str | None, default: str) -> str:
    """Meta rejects line breaks in values, and a long value would drown the message."""
    return " ".join((value or "").split())[:60].strip() or default


def template_values(lead: Lead, seller: Seller) -> list[str]:
    # "IndiaMART Buyer" is what IndiaMART sends when it does not know the name
    name = None if lead.buyer_name == "IndiaMART Buyer" else lead.buyer_name
    return [
        one_line(name, "there"),
        one_line(lead.product_asked, "your requirement"),
        one_line(seller.company_name, "the seller"),
    ]


def rupees(amount: int) -> str:
    """₹1,18,000: the last three digits, then groups of two."""
    text = str(amount)
    head, tail = text[:-3], text[-3:]
    groups = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
    return f"₹{groups},{tail}" if head else f"₹{tail}"


def indian_date(day: date) -> str:
    return f"{day.day} {day:%b %Y}"


def invoice_values(lead: Lead, seller: Seller, invoice: Invoice) -> list[str]:
    name, _, company = template_values(lead, seller)
    return [
        name,
        company,
        one_line(invoice.invoice_number, "-"),
        rupees(invoice.amount),
        indian_date(invoice.due_date),
        invoice.payment_link or "please see the invoice",
    ]


def render(name: str, values: list[str]) -> str:
    return fill(TEMPLATES[name], values)


def fill(text: str, values: list[str]) -> str:
    # One pass, so that a value containing "{{2}}" stays as it is
    return re.sub(r"\{\{(\d+)\}\}", lambda m: values[int(m[1]) - 1], text)


def account_for(seller: Seller) -> Account | None:
    if not (seller.wa_phone_id and seller.wa_waba_id and seller.wa_token):
        return None
    waba_id, token = decrypt(seller.wa_waba_id), decrypt(seller.wa_token)
    if waba_id is None or token is None:
        log.error("Cannot read WhatsApp details of seller %s: was FERNET_KEY changed?", seller.id)
        return None
    return Account(seller.wa_phone_id, waba_id, token)


async def sync_templates(
    sessionmaker: async_sessionmaker[AsyncSession], whatsapp: WhatsApp, seller_id: UUID
) -> None:
    """Creates missing templates and records what Meta decided. Safe to repeat."""
    async with sessionmaker() as db:
        seller = await db.get(Seller, seller_id)
        account = account_for(seller) if seller else None
    if account is None:
        return
    try:
        remote = await whatsapp.list_templates(account)
    except WhatsAppError as exc:
        log.warning("Could not list templates of seller %s: %s", seller_id, exc)
        return
    for name, body in TEMPLATES.items():
        template = remote.get(meta_name(name))
        if template is None:
            try:
                template = await whatsapp.create_template(
                    account,
                    meta_name(name),
                    LANGUAGE,
                    body,
                    example_for(name),
                    SAMPLE_QUOTE if name in PDF_TEMPLATES else None,
                )
            except WhatsAppError as exc:
                log.warning("Could not create %s for seller %s: %s", name, seller_id, exc)
                continue
        async with sessionmaker() as db:
            # The seller may have connected a different number in the meantime
            current = await db.scalar(
                select(Seller.wa_phone_id).where(Seller.id == seller_id).with_for_update(read=True)
            )
            if current != account.phone_id:
                return
            values = template._asdict() | {"language": LANGUAGE}
            await db.execute(
                insert(WaTemplate)
                .values(seller_id=seller_id, name=name, **values)
                .on_conflict_do_update(
                    index_elements=["seller_id", "name"], set_=values | {"updated_at": func.now()}
                )
            )
            await db.commit()
