# Decisions

Where the spec was unclear, outdated or in conflict, this is what we do instead.
"Approved" means the owner chose it when asked. "Default" means it was in the approved plan and can still be changed.

## Approved

| Topic | Decision | Why |
|---|---|---|
| Next.js | 16, not 14 | Version 14 stopped getting routine security fixes in October 2025 |
| Usage and budget caps | `usage_monthly` table with fractional rupees | One scoring call costs about ₹0.01. Whole-rupee columns would stay at 0 and the cap would never trigger. The `*_budget_used` columns stay but are unused |
| Extra tables and columns | `auth_tokens`, `webhook_inbox`, `wa_templates`, `billing`, `leads.automation_paused`, `followups.quote_id`, `followups.invoice_id`, unique indexes | Needed by features the spec asks for but its data model leaves out |
| `leads.query_type`, `leads.buyer_state` | Added | IndiaMART sends both. The first says how the lead came in; the second makes the delivery-state check exact |
| Catalogue views | No automatic WhatsApp message; the lead is still saved | These people only looked at a catalogue, so "your enquiry" would be untrue |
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
| 9 | When to call | Changed in step 3: 4 hours after the first message with no reply |
| 12 | Landing page | "17 of 40" is shown as an example. "Works with" is plain text, with no logos until permission is given |

## Screens, after the six steps

- **Connecting IndiaMART** is a guide with one thing per screen. The steps follow IndiaMART's help page of 1 June 2026, which only describes the website, so sellers are told to use that and not the app. The last screen looks for the test lead by itself.
- **The pictures are drawings** until real screenshots are added (see README). They say so, and do not copy IndiaMART's logo or colours.
- **"Do it for me"** opens a WhatsApp chat with us with the question already written. The seller's secret address is not in it, and the page says never to send an OTP.
- **One choice on the Leads page:** best first, not contacted or newest. Before, a filter and an order could be combined, which was two things to understand.
- **Search** looks at name, city, product and number, in any way the number is written. A search goes through all leads, not only the chosen list. What was typed stays out of the API log, because it is often a buyer's name or number.
- **Quotes and payments** are searched in the same way, and also by quote or invoice number.
- **Undo for "Done"** works for 10 minutes and puts back what the tap changed: the task, "not contacted" and the status. The entry in the log stays, renamed to `seller_contact_undone`, so nothing counts it as contact. Calls and WhatsApp messages cannot be undone, because they did happen.
- **Closed leads come last** and no longer say "Call first".
- **25 items per page**, not 50, in every list.
- **A message after each tap** says what happened. Done, won, lost and paid can be undone from it. Undoing "won" or "lost" does not bring back cancelled reminders; undoing "paid" starts them again the next day.
- **₹ recovered** is at the top of Today, next to late payments. The tasks follow directly below.
- **Video placeholders** (asked for in the spec) are gone until there is a video.
- **States are round, buttons are square.** Before, both had a border and looked alike.

## Step 6 after Phase 9: privacy, deletion and launch polish

- **Two new columns in `sellers`:** `deletion_requested_at`, needed for the 30 days approved by the owner, and `last_seen_at`. The spec asks for "last login", but a login lasts 30 days, so the last visit says more. It is exact to the hour.
- **Deleting an account:** messages, calls and alerts stop at once, and planned ones are cancelled. IndiaMART still gets its 200, but new leads are not stored. A buyer's STOP still counts. Until the day, logging in leads only to "Keep my account", a download and logging out.
- **No password is asked,** only a tick: sellers who use login links may not know it. An email goes out at once and again two days before, once there is an email provider.
- **After 30 days everything goes,** including PDFs, transcripts, consents and events. One event without any details remains. The number of days is `ACCOUNT_DELETION_DAYS`.
- **To be checked by a lawyer:** Rule 8(3) of the DPDP Rules 2025 seems to ask for personal data and logs to be kept for at least a year after use, from May 2027. That does not fit with deleting after 30 days, or at a buyer's request.
- **Deleting one buyer** covers all of their leads with that seller and IndiaMART's raw copies. A wish to get no messages or calls is kept, or we could not respect it. Buyers who write to LeadLocker: `python -m app.delete_buyer`.
- **24 months** count from the last message, quote, invoice or call, not from the day of the lead. Old events go too, except the stop of all AI calls.
- **Limits per internet address:** 20 sign-ups, 60 logins, 20 login links and 30 opened links in 15 minutes. Generous, because many phones in India share one address. IndiaMART's address has no limit: refusing leads could make it switch the feed off.
- **Sentry** covers the API and the worker, not the web pages. Everything that could be personal is removed: messages, addresses, cookies and values.
- **The landing page** says "Example" above its numbers. "Works with" is text without logos, and says that LeadLocker belongs to neither company.
- **`/admin`** only shows things. The password is `ADMIN_PASSWORD`, any user name works, and the page does not exist without it. Nothing about buyers is shown.
- **Monthly income** is the number of paying sellers times ₹1,999. It stays ₹0 until billing exists.
- **Our cost** leaves out WhatsApp messages to buyers, because Meta bills each seller directly.
- **"May leave"** means: deleting the account, not seen for a week, or no leads for a week. Sellers in their first week do not count.
- **Emails to the owner:** the week every Monday at 9:10, and sellers without leads every day at 9:05, only if there are any.

## Step 5 after Phase 9: one-button WhatsApp

- **Meta's Embedded Signup, version 5.** Sellers can keep the WhatsApp Business app on their phone. The same button also works for a new number.
- **The button needs `META_SIGNUP_CONFIG_ID`.** Without it, sellers see "Set it up for me" as before. That way stays, folded, as help.
- **Said before the tap, not after:** WhatsApp switches off broadcast lists and disappearing messages, and logs the computer out once.
- **We do not ask for old chats or contacts.** Meta offers them for 24 hours; LeadLocker does not need them, and they are private.
- **The WhatsApp PIN** of a new number is calculated from `FERNET_KEY` and the number's ID instead of stored, so there is no new column.
- **The payment card:** Meta bills each seller directly. It only tells us about a missing card by refusing a message, so the screen asks for the card until the first message has gone out. A refused message waits up to 24 hours for it.
- **The seller disconnects in WhatsApp:** Meta's notice may be old, so the worker tries the connection first. Only if Meta refuses it is the connection deleted and the seller told.
- **Messages the seller writes on the phone** count as contact, like tapping "WhatsApp" in LeadLocker. The text is not stored, and planned reminders go on until the buyer answers.
- **Nothing changes in the database.**

## Step 4 after Phase 9: Sarvam

- **Locked by a date.** `VOICE_BACKEND=sarvam` alone only reaches the numbers in `VOICE_TEST_NUMBERS`. Buyers can be called once `VOICE_DECLARED_ON` holds the day the operator confirmed the declaration.
- **Two minutes:** Sarvam has no way to hang up from outside, so the limit is a setting of its agent. If a call lasts more than 121 seconds, all AI calls stop until the owner allows them again. One second is tolerated, because the length is rounded up.
- **The same stop applies** if the assistant does not say that it is an AI, names a price, a buyer is called twice, or Sarvam refuses a call. A false alarm only delays calls; a missed one breaks Section 1. Planned calls wait, and sellers see "not ready".
- **The stop is kept in `events`**, without a table of its own.
- **Real length and cost are stored**, even above two minutes. So the ₹300 can be passed by the one call that runs over.
- **New column `calls.provider_call_id`**, from the owner's Stage 2 schema.
- **No second attempt after a timeout or a server error:** the phone may be ringing. Its cost stays counted until a result comes.
- **Lost results** are looked up at Sarvam after 4 minutes. A call is closed after 10, but a later result is still used.
- **Questions are recognised by keywords**, because the real assistant uses its own words and Sarvam sends an English translation. What Sarvam's own model found is only used if the buyer said it.
- **First sentence in Hindi** for buyers in Hindi-speaking states, Gujarat and Maharashtra, otherwise English. After that the assistant follows the buyer.
- **National Do Not Disturb:** if Sarvam reports it, the number is blocked for calls by all sellers. WhatsApp answers to the buyer's own enquiry go on.

## Step 3 after Phase 9: calls

This follows the owner's Stage 2 prompt. Where it differs:

- **When:** 4 hours after the first message, as Stage 2 asks (before: 4 hours after the day 1 reminder). Outside 10:00–19:00 the call waits for the next 10:00. Stage 2 would drop it, but its own build notes also say "call will be placed after 10 AM".
- **Still simulated.** No real provider can be switched on. Simulated calls carry a "Test call" label everywhere, because their answers are made up. They cannot be combined with the real WhatsApp, so that made-up answers never land on real leads.
- **The seller has one switch** and no budget field. The ₹300 cap still applies inside. Turning it off cancels planned calls at once; turning it on applies to new leads.
- **`calls`** holds one row per lead, and the database refuses a second one. What was said is stored there turn by turn, so `voice_transcripts` is not needed. There is no phone number in it, because full numbers belong only in `leads`.
- **Old calls** were copied from `messages`, which stays as it was. Its `call_*` columns are no longer used.
- **`call_consents`** records the written IndiaMART enquiry behind each call. No record, or an enquiry older than 7 days, means no call. Phone enquiries and catalogue views are not in writing.
- **Results:** details found, unclear, not interested, no more calls. Only "details found" changes the lead's status, as Stage 2 asks. After an unclear talk the seller is still asked to call, because the assistant has promised it.
- **"Not interested" and "do not call me"** do not alert the seller.
- **Names:** the planned call stays `voice_call`, a skipped one `call_skipped`, and the paths have no `/api`.
- **Results by webhook:** `/webhooks/voice/{call}/{token}`. The token belongs to one call, because Sarvam does not sign these messages. A wrong token gets 401, and a second report changes nothing. It is ready for step 4; the simulation does not need it.
- **A call that never reports back** is closed after 10 minutes. Its cost stays counted, because it may have taken place.
- **On a phone, "AI calls" is in the menu.** Five tabs would be too narrow to read. Calls that need the seller appear on Today anyway.

## Step 2 after Phase 9: quotes and payments

This follows the owner's Stage 1 prompt. Where it differs:

- **Addresses keep the existing style:** `POST /quotes/{id}/won` instead of `PATCH`, no `/api` prefix, "Payments" instead of "Invoices" on screen.
- **"₹ recovered" counts at once,** not after a day, and only within 30 days of our first reminder.
- **"Cheque sent"** is left to the seller. A cheque in the post is not money received.
- **An invoice that is already late** gets the "overdue" text the next morning, not "due today".
- **Reminder texts** stay neutral. The day 7 text names the "valid till" date if there is one; it does not offer to hold the price. Its two new versions need approval from Meta.
- **"Valid till" from a PDF:** only a written date is used. "Valid for 15 days" does not say from when.
- **After a promise,** the next reminder goes out the day after the promised date.
- **One-tap invoice:** `INV-` and the quote number, the quote's amount, due in 15 days. The buyer sees that number, so the screen shows it before the tap.
- **`invoice_intents.dispute_reason`** holds the buyer's own words. A model never writes it.
- **Deleting a quote** is possible until the buyer answers.
- **Seller marks a problem:** it does not appear on Today for 3 days, because the seller already knows.
- **PDF preview:** a link opens the PDF. Phones often cannot show a PDF inside a page.
- **`templates/status.json`** is an overview for people. Each seller's real approvals are in `wa_templates`.

## Step 1 after Phase 9: the simple experience

The order of work changed on 31 December 2026: simple experience, quotes and payments, calls, Sarvam, one-button WhatsApp, then privacy and launch. Billing (Phase 10) is postponed.

- **The first screen is "Today"**, a list of what the seller should do now. The numbers from spec Section 6 are folded below it; "₹ recovered" stays visible.
- **No new table.** The list is worked out from `events`, the invoices and the untouched leads of the last 30 days.
- **Order:** a buyer who expects a call, a payment problem, answers, hot new leads, payments to check, late payments, other new leads. One task per lead at a time.
- **Tapping Call or WhatsApp counts as done**, even if nobody picks up. Otherwise the list would only shrink if sellers kept it tidy by hand. Late payments and payment problems come back after 3 days.
- **"Is the money in your bank?"** stays until the seller answers it. A phone call does not clear it.
- **"Everything is working"** means: IndiaMART has sent something, no 3-day silence, WhatsApp connected and not expired, first reply approved, not paused, budget left.
- **Scores are words:** "Call first", "Good", "Low". The number is still stored and used for the order.
- **Sign-up asks four things.** What the seller sells moved to the products step, as an option. The city is not asked, because nothing used it.
- **WhatsApp:** the seller gives only the number. `OWNER_EMAIL` gets a message, and the owner connects it. Without that address there is only an error line in the worker log.

## Phase 9

- **Only a simulated phone provider.** The settings do not accept a real one. Sarvam or Bolna is added once the DLT registration is done and one is chosen. A new provider only has to dial, wait, hang up and return the transcript.
- **When:** changed in step 3, see above.
- **Who:** hot and warm leads of sellers with calls allowed. A reply, a quote, "won" or "lost" cancels the call.
- **All rules are checked again just before dialing:** DND list, 10:00–19:00, budget, 50 calls a day per seller, pauses. The last call starts at 18:57, so that it is over by 19:00.
- **Two-minute limit:** our own clock hangs up 120 seconds after the buyer picks up, whatever the provider does. It rings for at most 45 seconds.
- **One attempt per lead,** even if the call fails or our server stops. The same buyer is also not called again within 7 days for another lead of that seller.
- **Budget:** the price of a full two minutes is set aside before each call and the unused part is returned, so the ₹300 cannot be exceeded. The simulation counts ₹3.50 a minute.
- **Script:** the AI disclosure comes first, to fit in the first 5 seconds. The last line is the one from Section 1, without the owner's name, which nobody has entered. If a product name contains a price, it is left out.
- **Answers** must be in the buyer's own words. Rules read them first; AI only fills gaps. They appear on the lead and in the score reason. The score itself does not change.
- **After an answered call** the enquiry reminders stop, and the seller is alerted, because the assistant has promised a call back. The spec does not mention this alert.
- **"Don't call me"** puts the buyer on that seller's DND list for calls and stops the reminders.
- **Tables:** a planned call is a row in `followups` (`voice_call`). Since step 3, what came out of it is in `calls`.
- **At most 5 calls at once,** so that calls never delay first replies.

## Phase 8

- **Adding an invoice marks the lead as won.** Enquiry and quote reminders stop, payment reminders continue.
- **Every reply stops all reminders first.** After that:
  - "Paid" marks the invoice as paid. The seller is told to check the bank and can undo it.
  - A promise with one clear date, at most 90 days ahead, plans new reminders from the day after it.
  - A dispute stops the reminders until the seller restarts them.
  - Anything else also leaves them stopped, and the seller is asked to decide.
- **"Paid" is read strictly**, because it adds to the ₹ recovered. Part payments, cheques, questions, "will pay" and amounts that do not match are left to the seller.
- **AI is only asked when simple rules are unsure.** It can suggest what the buyer means, but dates come from the buyer's own words, and it cannot overrule signs of doubt in the text.
- **Several unpaid invoices:** "paid" and disputes count only if it is clear which invoice is meant. A promise covers all of them.
- **₹ recovered** counts invoices paid within 30 days after our first payment reminder reached WhatsApp. Reminders that WhatsApp reports as undelivered do not count. The dashboard shows this month.
- **Late payments** shows what is overdue now and what was collected late this month. The spec's "paid in 10 days" has no clear meaning, so it is not used.
- **Reminders go out at 10:00 IST.** If an invoice is already late when it is added, the "due soon" texts are skipped and the late ones are at least 8 days apart.
- **Message texts** are neutral and contain no threats. Without a payment link they say "please see the invoice".
- **Invoices can be deleted** to correct typing mistakes, but not while they are marked as paid.

## Phase 7

- **LeadLocker does not send the quote itself.** The seller sends it as before and adds it here. The reminders on days 2 and 7 carry a copy of the PDF, if there is one.
- **What stops quote reminders:** a reply *after* the quote was added. Most quotes go to buyers who have replied before, so an earlier reply cannot count, or no quote would ever be chased. Every reply still cancels everything planned at that moment.
- **Seller alerts:** also sent on the first answer to each quote, not only on the first answer ever.
- **Message texts** are neutral, like the earlier ones. The spec's day 7 text says "valid till {{3}}", but no validity date is stored, and we do not invent one. It would need a new column.
- **Two templates each for days 2 and 7,** with and without a PDF, because Meta fixes this per template. If the PDF one is not approved, the plain one is sent.
- **Reading a PDF:** the total is only used if it is clear. Two different totals, or no label such as "Grand Total", mean the seller is asked. What the seller types wins over the PDF. Scanned PDFs cannot be read.
- **Finding the lead from a PDF:** by mobile number, and only if it matches exactly one buyer. Otherwise the seller adds the quote on the lead's page, and the file is not kept.
- **PDFs are read in a separate process** with limits on time and memory and without our secrets, because a bad file can hang the reader.
- **One current quote per lead.** A new one replaces the old one (`lost_reason = 'replaced'`) and restarts the reminders. Replaced quotes are not counted.
- **"Mark as won" and "Mark as lost"** also apply to the lead's quote.
- **Closed leads** must be opened again before a quote can be added.
- **Limits:** 5 MB per PDF, 60 quotes per 15 minutes.
- **Not tested against Meta:** uploading the sample PDF, and sending a document. Meta's pages confirm the uploads, but we could not find the page for the document part of a template message.

## Phase 6

- **Quiet hours (chosen by the owner):** reminders go out between 9:00 and 20:00 Indian time. One that falls due at night waits until 9:00, although the lead page shows the original time until then. First replies go out at any hour.
- **"Coming soon" (chosen by the owner)** for ₹ recovered, quotes and late payments until those phases are built. Since Phase 7, quotes show real numbers. ₹0 would look like a result.
- **"Untouched"** means no message or call from LeadLocker or the seller, no reply, and not won, lost or spam. The count covers all months; the other numbers cover this month in Indian time.
- **Tapping Call or WhatsApp counts as contact.** We cannot see whether the call was really made.
- **Numbers are counted directly from the leads table.** No cache is needed at this size.
- **"Send follow-up now"** sends the next planned message early, or the first reply if none went out. It ignores quiet hours, because a person decided, but needs an hour since the last message. All other rules still apply.
- **Reopening** a won, lost or spam lead does not bring back its cancelled reminders.
- **A lost or spam lead reopens** when the buyer writes again, unless they wrote STOP.
- **The reason for a lost lead** is kept in `events`, not in a new column.
- **Demo phone numbers** start with +91 55501. Indian mobile numbers never start with 5, so they reach nobody. The sending rules accept them so that the demo works.

## Phase 5

- **Reminder texts (chosen by the owner):** "still open" on days 1 and 3, "will be closed soon" on day 7. Days count from when the first reply was sent.
- **No first reply, no reminders.** If the first reply could not be sent, reminders would make no sense to the buyer.
- **At least 12 hours between messages to one lead,** so reminders do not pile up after an outage.
- **Who triggers an alert:** the first answer from any lead, as Section 1 says ("notify the seller"). Hot leads get the 🔥 text from Section 5.4. Later messages in the same chat and STOP do not alert.
- **10 alerts a day per seller:** the last 3 are kept for hot leads. Days follow Indian time.
- **Alert channels:** WhatsApp from LeadLocker's own number, then email. SMS through MSG91 is not built, because it needs its own DLT template approval.
- **Expired WhatsApp access:** messages wait for up to 24 hours, and the seller is alerted once a day. When they connect again, waiting first replies go out at once.
- **The link in alerts** opens the lead.

## Phase 4

- **The model's answer is checked, not trusted.** If the reason has a number or a known place the buyer did not mention, the lead becomes Warm with "needs manual review". A made-up place that is not on our list of cities and states could still get through.
- **Done in code, not by the model:** 15 points off outside the delivery states, 5 points extra for repeat buyers, and the tier limits.
- **Spam** needs both the model's opinion and a match with the spec's word list. Without a model, a match and no quantity is enough. A word the seller uses in their own product text ("job work") does not count.
- **Cold leads** still get WhatsApp messages. Only spam does not.
- **Speed before AI:** the first reply waits for the score, so the model gets under 3 seconds in total. If both providers are slow, down or over their limit, simple rules score the lead at once. It is not scored again later. The spec asked to queue such leads, which would delay the reply.
- **Rule-based scores:** 45 without a quantity. With one: 50, plus 10 for a known city and 10 for urgency.
- **Groq limits:** its page lists 10 requests a minute and 100 a day for this model (December 2026). After that, Gemini takes over.
- **AI budget:** ₹200 per seller per month. The dollar rate is set a little high (₹95), so the cap is reached early rather than late. Prices are in `backend/app/services/llm.py`.
- **Price in the first reply:** copied exactly from the seller's product text, and only if one line matches every word of the product and has one price. It is a separate template, `first_reply_price`. Until Meta approves it, the version without a price is sent.
- **Score reasons** are in English only for now.

## Phase 3

- **Message texts** differ from the spec: neutral wording, and the seller's company name, so the buyer knows who is writing. The full texts are in `backend/app/services/templates.py`.
- **No catalogue link in the first reply.** There is no catalogue page to link to.
- **Template names at Meta** are `leadlocker_first_reply_v1` and so on, so they cannot clash with ones the seller already has.
- **Buyer replies** are handled before we answer Meta. If anything fails, Meta sends the event again.
- **What counts as a reply:** everything, including photos, voice notes and reactions.
- **One buyer, several enquiries:** a reply cancels follow-ups for all of that buyer's enquiries with that seller, but only one lead is marked as replied: the one they quoted, or else the latest.
- **STOP** blocks WhatsApp to that number from that seller only (changed in Phase 4 at the owner's request: `dnd_suppression.seller_id`). Rows without a seller apply to everyone. It also marks the lead as lost.
- **A crash during sending** can lose a message but never sends it twice. The spec's follow-up states gain `sending`.
- **Undelivered first replies** (for example, no WhatsApp on that number) turn the lead back to untouched, so the seller sees it.
- **Only Indian mobile numbers** get automatic messages. Prices for other countries are different, so the budget would be wrong.
- **Limits:** 100 messages an hour per seller (extra ones wait) and ₹500 a month (extra ones are cancelled and logged as `budget_hit`).
- **Waiting for approval:** messages wait up to 24 hours for Meta to approve a template, then are cancelled.
- **Prices** of ₹0.115 (utility) and ₹0.8631 (marketing) come from the spec. Check them against Meta's current rate card before going live.

## Phase 2

- **Order of work:** save the raw payload, answer, then let the worker create the lead. If the queue is down, a check every minute finds saved leads that were not processed.
- **What IndiaMART gets back:** 200 for anything saved, even if unreadable. 503 if saving failed, so it sends the lead again. 404 for an address that belongs to no seller.
- **Raw payloads** are deleted 30 days after processing. Unprocessed ones are kept.
- **Repeated leads** are ignored and not logged as events.
- **"Test connection"** turns green for anything IndiaMART sends in the last 10 minutes (60 seconds at first), including tests and repeats. The spec says "a lead", but a repeat proves the connection too.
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
- **Owner name:** in the data model but not in the spec's sign-up form, so nothing collects it yet.

## Phase 0

- **Job queue:** arq only. The spec also names BullMQ, which is for Node.
- **TypeScript 5.9:** version 7 is out, but its compatibility with this Next.js setup was not tested.
- **Test tools in the image:** only in the `dev` build. `prod` is the default when `BUILD_TARGET` is not set.
- **Language choice:** kept in a cookie, so pages arrive from the server already in the right language.
