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
- **A switch for quote reminders:** `quote_chase_enabled` works, but there is no settings page yet.
- **Reading scanned quotes:** needs OCR.
- **A switch for payment reminders:** `payment_reminder_enabled` works, but there is no settings page yet.
- **Part payments:** an invoice is either paid or not. The buyer's message is passed on to the seller.
- **Changing an invoice:** today it must be deleted and added again.
- **Terms of use:** only the privacy policy exists. A lawyer should write them before billing starts.
- **Ending the WhatsApp connection at Meta when an account is deleted:** our key is deleted, but the seller must remove LeadLocker in their WhatsApp Business app.
- **Error reports from the web pages:** Sentry covers the API and the worker only.
- **Deleted details in backups:** once there are backups, they must expire too, and the privacy policy must say when.
- **Real screenshots in the IndiaMART guide:** drawings for now. Also check the steps with a real seller account, and whether they work in a phone's browser.
- **Video guide:** not recorded yet. The "coming soon" boxes were removed, because they made the product look unfinished.
- **Search for AI calls:** leads, quotes and payments can be searched.
- **AI calls in Gujarati and other languages:** the assistant speaks Hindi and English.
- **National Do Not Disturb register:** calls respect our own list, but the register itself is not loaded. See `docs/dlt_setup.md`.
