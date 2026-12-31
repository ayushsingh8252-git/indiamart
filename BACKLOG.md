# Backlog

Not being built now.

- **Billing (Phase 10):** postponed by the owner.
- **CI (spec Section 10):** not assigned to any phase in the build order. Suggested before Phase 3. Automatic deployment also needs a server and its SSH key.
- **Database backups:** not in the spec. Needed before the first paying seller.
- **HTTPS in front of the containers:** not in the build order. IndiaMART and Meta both need a public HTTPS address before going live.
- **Email provider:** not named in the spec. Login links and the daily "no leads" alert need one before going live.
- **Email verification at sign-up:** not in the spec. Without it, someone can sign up with an address they do not own.
- **SMS alerts to sellers (MSG91):** need a DLT-approved template.
- **Score reasons in Hindi:** they are stored as English text.
- **Hindi and Gujarati messages to buyers:** templates are in English only. Each language needs its own approval from Meta.
- **Quotes forwarded on WhatsApp (spec Phase 7.5):** the seller forwards the PDF to a LeadLocker number.
- **Quote validity date:** a `quotes.valid_until` column, so the day 7 text can say "valid till".
- **A switch for quote reminders:** `quote_chase_enabled` works, but there is no settings page yet.
- **Reading scanned quotes:** needs OCR.
- **A switch for payment reminders:** `payment_reminder_enabled` works, but there is no settings page yet.
- **Part payments:** an invoice is either paid or not. The buyer's message is passed on to the seller.
- **Changing an invoice:** today it must be deleted and added again.
- **AI calls in Hindi and Gujarati:** the script is in English only.
- **A switch for AI calls:** today only the command `app.voice_access`. Belongs in the admin dashboard (Phase 12).
- **Consent records for calls:** the DLT rules ask for them. The time of the IndiaMART enquiry is already stored.
