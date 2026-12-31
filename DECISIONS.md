# Decisions

Where the spec was unclear, outdated or in conflict, this is what we do instead.
"Approved" means the owner chose it when asked. "Default" means it was in the approved plan and can still be changed.

## Approved

| Topic | Decision | Why |
|---|---|---|
| Next.js | 16, not 14 | Version 14 stopped getting routine security fixes in October 2025 |
| Usage and budget caps | `usage_monthly` table with fractional rupees | One scoring call costs about ₹0.01. Whole-rupee columns would stay at 0 and the cap would never trigger. The `*_budget_used` columns stay but are unused |
| Extra tables and columns | `auth_tokens`, `webhook_inbox`, `wa_templates`, `billing`, `leads.automation_paused`, `followups.quote_id`, `followups.invoice_id`, unique indexes | Needed by features the spec asks for but its data model leaves out |
| WhatsApp template category | Neutral wording, submitted as UTILITY. Store the category Meta assigns and count the ₹500 cap at that rate | Meta decides the category, and is likely to treat sales follow-ups as MARKETING |

## Defaults for later phases

| Phase | Topic | Decision |
|---|---|---|
| 2 | IndiaMART address | `/webhooks/indiamart/{secret}`, not `?s=`. Lead fields are inside a `RESPONSE` object |
| 2 | Quantity | IndiaMART documents no quantity field, so read it only from the message text |
| 2 | Errors | A bad payload gets 200. If the payload cannot be stored, return 503 so IndiaMART retries and the lead is not lost |
| 3 | Matching replies | By receiving number and buyer phone, plus the quoted message ID when present. Cancels follow-ups on all that buyer's leads with that seller |
| 3 | STOP replies | Also block future WhatsApp messages to that number |
| 4 | Price in the first reply | Must appear word for word in the seller's catalogue text. Otherwise send a version without a price |
| 4 | Rule-based score with no quantity | 45 (Warm), not 40. 40 would be Cold and break "unsure = Warm" |
| 4 | Gemini fallback | Choose a current model. `gemini-2.0-flash` had a published shutdown date of 1 June 2026 |
| 5 | Seller alerts | Need an approved template on the platform number |
| 8 | Reply to a payment reminder | Cancels every follow-up. A promised date then creates new reminders after it |
| 8 | Buyer says "paid" | Mark the invoice paid, as the spec says, and give the seller a one-tap undo |
| 9 | When to call | 4 hours after the first follow-up with no reply. The spec gives three timings; Section 1 wins |
| 12 | Landing page | "17 of 40" is shown as an example. "Works with" is plain text, with no logos until permission is given |

## Phase 2

- **Order of work:** save the raw payload, answer, then let the worker create the lead. If the queue is down, a check every minute finds saved leads that were not processed.
- **What IndiaMART gets back:** 200 for anything saved, even if unreadable. 503 if saving failed, so it sends the lead again. 404 for an address that belongs to no seller.
- **Raw payloads** are deleted 30 days after processing. Unprocessed ones are kept.
- **Repeated leads** are ignored and not logged as events.
- **"Test connection"** turns green for anything IndiaMART sends in the last 60 seconds, including tests and repeats. The spec says "a lead", but a repeat proves the connection too.
- **Events** hold no buyer details at all, not even hashed ones.
- **The seller's secret address** is hidden in the API log, and database errors are logged without values.
- **"No leads" email to sellers:** built, daily at 09:00 IST. It repeats each day until leads return or a week has passed. It needs an email provider.
- **"No leads at all" email to the owner** (spec Section 2): moved to Phase 12 with the admin dashboard.

## Phase 1

- **Tables:** the spec's first four (sellers, leads, messages, followups), plus `seller_settings`, `auth_tokens` and `usage_monthly`. `leads.automation_paused` is included now, not in Phase 2, to avoid a second migration.
- **Login cookie:** lasts 30 days. The browser only talks to the web app, which passes the cookie to the API.
- **Logging out** clears the cookie in that browser. It does not end sessions on other devices.
- **Login links** work once, for 15 minutes, and need a tap on a button. Email scanners open links automatically and would otherwise use them up.
- **Limits:** 10 login tries and 3 login links per email every 15 minutes.
- **Delivery states:** choosing none means all of India.
- **WhatsApp step:** only saves the number. Connecting to Meta is Phase 3.
- **Owner name:** in the data model but not in the spec's sign-up form, so nothing collects it yet. Voice calls (Phase 9) need it.

## Phase 0

- **Job queue:** arq only. The spec also names BullMQ, which is for Node.
- **TypeScript 5.9:** version 7 is out, but its compatibility with this Next.js setup was not tested.
- **Test tools in the image:** only in the `dev` build. `prod` is the default when `BUILD_TARGET` is not set.
- **Language choice:** kept in a cookie, so pages arrive from the server already in the right language.
