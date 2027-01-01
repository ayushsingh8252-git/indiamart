# Before AI calls may reach real buyers

**Today no buyer is phoned.** The connection to Sarvam exists but is locked: without the date of the operator's confirmation in `VOICE_DECLARED_ON`, only your own test phones can be called. This page lists what LeadLocker's owner must do before entering that date.

This is a working checklist, not legal advice. The rules changed in 2026 and may change again, so have the answers confirmed in writing by the phone operator.

## Checklist

| # | To do | Who | Done |
|---|---|---|---|
| 1 | Open an account with Sarvam: [sarvam_setup.md](sarvam_setup.md) | Owner | ☐ |
| 2 | Ask which number type is right for these calls (see "Which number") | Owner, with the provider's operator | ☐ |
| 3 | Register LeadLocker's business as a sender on the operator's DLT portal, if the operator asks for it | Owner | ☐ |
| 4 | Declare to the operator that the calls are automated and made by AI, with the numbers they come from | Owner | ☐ |
| 5 | Ask who must be registered: LeadLocker, each seller, or both | Owner | ☐ |
| 6 | Ask whether an enquiry on IndiaMART counts as the buyer's enquiry to that seller, also for bought leads | Owner | ☐ |
| 7 | Get access to the national Do Not Disturb register, or have the operator check each number | Owner | ☐ |
| 8 | Keep the written confirmations of points 2 to 7 | Owner | ☐ |
| 9 | Test the calls with your own phone: [sarvam_setup.md](sarvam_setup.md), part 4 | Owner | ☐ |
| 10 | Enter the date of the confirmation from point 4 in `VOICE_DECLARED_ON` | Owner, last of all | ☐ |

Undeclared automated calls count as spam, and the numbers can be blocked.

## Declaration to the operator

Text to adapt for point 4:

> We make automated voice calls using AI to people who sent a written enquiry about a product through IndiaMART. Each person is called at most once for each enquiry, within 7 days of it, between 10:00 and 19:00, for at most 2 minutes. The call says in its first sentence that it is handled by an AI assistant. It asks for the quantity, place, date, budget and type of order. It does not quote prices or sell anything. The calls come from these numbers: ________.

## Which number

The Stage 2 plan asked for a number starting with 1600. From what we found, that series is only for banks, insurers, other financial firms and the government. The newer 1601 series starts with utilities, couriers and logistics, and is given directly to those companies. Neither seems to fit LeadLocker, so ask the operator (point 2).

Sarvam rents out ordinary numbers of the 11, 79 and 80 series. The number goes into `SARVAM_PHONE_NUMBER`.

## What LeadLocker already does

| Rule | How |
|---|---|
| Only after a written enquiry | Stored in `call_consents`: IndiaMART's enquiry number, type and time. Phone enquiries and catalogue views never lead to a call |
| Within 7 days of the enquiry | Checked just before dialing |
| Once for each lead | The database refuses a second call |
| 10:00 to 19:00 | Checked just before dialing. A call that falls outside waits for 10:00 |
| Do Not Disturb | Every number in `dnd_suppression` is skipped. If Sarvam reports that a number is on the national register, it is added. **The register itself is not loaded yet** (point 7) |
| "Do not call me" | The number goes on the seller's list at once, and reminders stop |
| Says that it is an AI | First sentence of every call |
| Two minutes | The maximum length set in Sarvam. If a call ever runs over, all AI calls stop until the owner allows them again |
| Each action is recorded | In `events`, without names or phone numbers |

## Showing the records to an auditor

The enquiry behind each call:

```sh
docker compose exec postgres psql -U leadlocker -d leadlocker -c "select s.company_name, c.enquiry_id, c.query_type, c.enquired_at, k.started_at as called_at, k.status, k.provider from calls k join call_consents c on c.lead_id = k.lead_id join sellers s on s.id = k.seller_id order by k.started_at desc limit 100"
```

Enquiry types: `W` is a direct enquiry, `B` a bought lead, `WA` an enquiry on WhatsApp. `mock` as provider means the call was simulated.

Calls and enquiries are deleted together with their lead: 24 months after the last contact, or earlier if the buyer or the seller asks for deletion. Ask the operator whether proof of an enquiry must be kept longer, and export the list above regularly if so.

## Sources

- TRAI press release 113/2026: the 1601 series
- TRAI press release 119/2026, 18 September 2026: automated and AI calls must be declared; an enquiry allows contact for 7 days and must be in writing and provable
