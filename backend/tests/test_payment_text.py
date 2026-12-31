"""What a buyer's answer about an invoice means."""

from datetime import date

import pytest

from app.services.payment_text import by_rules, check, find_date
from app.services.templates import indian_date, rupees

TODAY = date(2026, 12, 31)  # a Thursday
AMOUNT, NUMBER = 24780, "INV-17"


def read(text):
    return by_rules(text, TODAY, AMOUNT, NUMBER)


@pytest.mark.parametrize(
    "text",
    [
        "paid", "PAID", "Paid.", "Paid sir", "Already paid", "Yes, I have paid it today",
        "Payment done", "payment has been made", "Rs 24,780 paid", "₹24,780.00 transferred by NEFT",
        "Paid by UPI, UTR 412345678901", "Invoice INV-17 is paid", "payment kar diya",
        "Payment ho gaya hai ji".replace(" hai", ""), "पेमेंट कर दिया", "भुगतान हो गया",
        "पैसे भेज दिए".replace("दिए", "दिया"), "Paid yesterday evening, please check",
    ],
)  # fmt: skip
def test_clearly_paid(text):
    assert read(text).intent == "paid"


UNCLEAR = [
    "not paid", "paid?", "Is it paid?", "I will pay", "will be paid", "half paid", "Paid 10,000",
    "paid 50%", "advance paid", "cheque sent", "Payment nahi hua", "पेमेंट नहीं हुआ",
    "paid for the other invoice", "Paid INV-18", "done", "ok", "yes", "", "[image]", "[audio]",
    "Payment", "paid except GST", "My boss paid the driver", "payment will be done",
    "kal payment kar diya", "Who should be paid", "unpaid", "paid soon", "I never paid",
    "₹24 paid", "Need 500 kg more", "paid in part",
]  # fmt: skip


@pytest.mark.parametrize("text", UNCLEAR)
def test_doubtful_is_never_paid(text):
    assert read(text).intent != "paid"


@pytest.mark.parametrize(
    "text",
    [t for t in UNCLEAR if t not in
     ("done", "ok", "yes", "", "[image]", "[audio]", "Payment", "My boss paid the driver",
      "Need 500 kg more", "Paid INV-18")]
    + ["Paid INV-18 yesterday", "Need 500 kg more"],
)  # fmt: skip
def test_a_model_cannot_overrule_the_text(text):
    assert check({"intent": "paid"}, text, TODAY, AMOUNT, NUMBER).intent == "other"


def test_a_model_may_understand_other_wording():
    text = "Amount has reached your account sir"
    assert read(text).intent == "other"
    assert check({"intent": "paid"}, text, TODAY, AMOUNT, NUMBER).intent == "paid"
    assert check({"intent": "steal"}, text, TODAY, AMOUNT, NUMBER).intent == "other"
    assert check({}, text, TODAY, AMOUNT, NUMBER).intent == "other"
    # A date must be in the text; the model cannot supply one
    late = "Will do the needful"
    assert check({"intent": "promise"}, late, TODAY, AMOUNT, NUMBER).intent == "other"


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("Paying next week", date(2027, 1, 7)),
        ("will pay tomorrow", date(2027, 1, 1)),
        ("Payment by Monday", date(2027, 1, 4)),
        ("Monday", date(2027, 1, 4)),
        ("ok sir, by 15th", date(2027, 1, 15)),
        ("I will pay on 15 Jan", date(2027, 1, 15)),
        ("Will transfer on January 5th", date(2027, 1, 5)),
        ("we will clear it in 10 days", date(2027, 1, 10)),
        ("2-3 din me payment karenge", date(2027, 1, 3)),
        ("kal payment kar denge", date(2027, 1, 1)),
        ("5 तारीख को भुगतान करेंगे", date(2027, 1, 5)),
        ("अगले हफ्ते पेमेंट कर देंगे", date(2027, 1, 7)),
        ("५ दिन में पेमेंट करेंगे", date(2027, 1, 5)),
        ("INV-17 will be cleared, paying 10/01/2027", date(2027, 1, 10)),
        ("pay today", TODAY),
    ],
)
def test_promises(text, day):
    assert read(text) == ("promise", day)


@pytest.mark.parametrize(
    "text",
    [
        "Can I pay next week?", "Cannot pay next week", "Send 500 kg by Monday",
        "pay on Monday or Tuesday", "will pay", "pay on 31/2", "pay on 15 Dec 2025",
        "pay in 2028-01-01", "The market 5 is closed", "Payment next month",
    ],
)  # fmt: skip
def test_not_a_promise(text):
    assert read(text).intent == "other"


@pytest.mark.parametrize(
    "text",
    ["Dispute", "The goods were damaged", "amount is wrong", "maal kharab hai", "बिल गलत है",
     "I have paid but the invoice is wrong", "Material not received", "we want a refund"],
)  # fmt: skip
def test_disputes(text):
    assert read(text).intent == "dispute"


def test_dates_near_a_year_end():
    assert find_date("month end", date(2027, 2, 3)) == date(2027, 2, 28)
    assert find_date("on the 31st", date(2027, 2, 3)) is None
    assert find_date("Thursday", TODAY) == date(2027, 1, 7)


@pytest.mark.parametrize(
    ("amount", "text"),
    [(5, "₹5"), (999, "₹999"), (1000, "₹1,000"), (24780, "₹24,780"), (118000, "₹1,18,000"),
     (12345678, "₹1,23,45,678"), (2000000000, "₹2,00,00,00,000")],
)  # fmt: skip
def test_rupees(amount, text):
    assert rupees(amount) == text


def test_indian_date():
    assert indian_date(date(2027, 1, 5)) == "5 Jan 2027"
