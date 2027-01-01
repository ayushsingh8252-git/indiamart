# LeadLocker

Helps IndiaMART sellers reply to every lead and chase every quote and payment on WhatsApp.

**Status: all phases except billing, which is postponed.** See "Before you open" for what is still needed. Sellers start on a "Today" page that lists who to call and which payments to check, and says whether everything is working. If a good lead does not answer on WhatsApp within 4 hours, an AI assistant can phone the buyer once and note the quantity, city, date, budget and type of order. Locally, calls are simulated: nobody is phoned. Real calls through Sarvam are built but locked. They are off until the seller switches them on. Sellers add invoices, and LeadLocker reminds the buyer 1 day before the due date, on the day, and 7 and 15 days after. It reads answers such as "paid" or "will pay on Monday", and shows the rupees recovered. Sellers also add the quotes they send, by PDF or by hand, and LeadLocker reminds the buyer on days 2, 4, 7 and 14. Sellers see their numbers and leads on a dashboard, and can act on each lead. Each new lead gets a quality score (hot, warm or cold, with a reason), a first WhatsApp reply, and reminders on days 1, 3 and 7. Any answer from the buyer cancels the reminders and alerts the seller. Locally, WhatsApp is simulated.

## Run it

You need Docker with Compose, and Python 3 to generate the secrets.

1. Create `.env` with fresh secrets. This does nothing if `.env` already exists.

   ```sh
   python scripts/make_env.py
   ```

2. Start everything:

   ```sh
   docker compose up --build -d
   ```

3. Open http://localhost:3000. The API health check is at http://localhost:8000/health.

If a port is taken, change `WEB_PORT` or `API_PORT` in `.env` and start again. `PUBLIC_BASE_URL` must use the same port as `WEB_PORT`.

No email provider is connected yet. With `EMAIL_BACKEND=log`, login links appear in `docker compose logs worker`.
Never use `log` on a server: anyone who can read the log could log in as a seller.

Changing `POSTGRES_PASSWORD` after the first start does not change the password of the existing database.
Keep a safe copy of `FERNET_KEY`: without it, saved WhatsApp tokens cannot be read.

## Pictures in the IndiaMART guide

The guide under "Connect IndiaMART" shows drawings until there are real screenshots. To replace them, save your own as `frontend/public/guide/im-2.png` up to `im-6.png` (`.jpg` and `.webp` work too), then run `docker compose up --build -d web`. Cover names, phone numbers and the OTP first: anyone can open these files.

| File | What it should show |
|---|---|
| `im-2` | seller.indiamart.com after login, with Lead Manager |
| `im-3` | the three dots opened, with Push API under Import/Export Leads |
| `im-4` | the form with Other chosen, a name and an address |
| `im-5` | the page that asks for the OTP |
| `im-6` | the test window after "view sample webhook listener" |

The "Do it for me" button appears once `SUPPORT_WHATSAPP` is set in `.env`.

## See the dashboard with sample data

With `WHATSAPP_BACKEND=mock` (the local default):

```sh
docker compose exec api python -m app.seed
```

Then log in as `demo@example.com` with the password `demo-leadlocker`. Running it again replaces that account and its 40 leads.

To try a quote upload, open a lead with a quote, save its PDF, and upload it under "Add a quote".

To try payments, open a lead that is not closed, choose "Add invoice", then "Send reminder now". Answer as the buyer, using the phone number shown on the lead:

```sh
docker compose exec api python -m app.dev_reply +9155501001XX "Payment done"
```

The invoice turns to "Paid" and "₹ recovered this month" goes up. "will pay in 10 days" moves the reminders, and "goods were damaged" stops them.

Under "Payments", a won quote without an invoice needs one tap to start the reminders.

## Try an AI call

With `VOICE_BACKEND=mock` (the local default) nobody is phoned. The "AI calls" page of the sample account shows finished calls, and the switch. One more call is planned. To find it:

```sh
docker compose exec postgres psql -U leadlocker -d leadlocker -c "select l.buyer_name, l.buyer_phone from followups f join leads l on l.id = f.lead_id where f.kind = 'voice_call' and f.status = 'scheduled'"
```

Then make that call now, instead of waiting. This works from 10:00 to 19:00 Indian time, and once per lead:

```sh
docker compose exec api python -m app.dev_call +915550100137
```

Calls are off for new sellers until they turn them on under "AI calls". You can also do it for them:

```sh
docker compose exec api python -m app.voice_access seller@example.com on
```

Real calls are explained in [docs/sarvam_setup.md](docs/sarvam_setup.md), and what must happen before real buyers can be called in [docs/dlt_setup.md](docs/dlt_setup.md). To see whether calls can go out, or to stop all of them:

```sh
docker compose exec api python -m app.calls_lock status   # or stop, resume
```

## Send yourself a test lead

Sign up, copy the address from the "Connect IndiaMART" step, then:

```sh
curl -X POST "PASTE_THE_ADDRESS" -H "content-type: application/json" -d '{"CODE":200,"STATUS":"SUCCESS","RESPONSE":{"UNIQUE_QUERY_ID":"test-1","QUERY_TYPE":"W","SENDER_NAME":"Test Buyer","SENDER_MOBILE":"+91-9999999999","SENDER_CITY":"Surat","QUERY_PRODUCT_NAME":"Caustic Soda","QUERY_MESSAGE":"Need 500 kg"}}'
```

In PowerShell, use Git Bash for this command. The same `UNIQUE_QUERY_ID` is only stored once. An AI call also needs `"QUERY_TIME":"YYYY-MM-DD HH:MM:SS"`, the time of the enquiry.
The real IndiaMART needs a public `https://` address, so it cannot reach your computer.

## Try WhatsApp without a Meta account

With `WHATSAPP_BACKEND=mock` (the local default) nothing is really sent.

1. In the WhatsApp step, press "Connect WhatsApp". In this mode it does not open Facebook and pretends to connect a number.
2. Send a test lead as above. The reply is stored as if it had been sent.
3. Pretend the buyer answered:

   ```sh
   docker compose exec api python -m app.dev_reply +919999999999 "Yes, need 500 kg"
   ```

## When a seller asks for WhatsApp

With the "Connect WhatsApp" button ([docs/meta_setup.md](docs/meta_setup.md)), sellers connect it themselves. Without it, or if they want help, they enter their number and tap "Set it up for me". Put your own address in `OWNER_EMAIL` to be told by email (this needs an email provider; locally the email appears in the worker log). The IDs and token go under "I have my WhatsApp details from Meta" in that seller's account.

## Your own page

Set `ADMIN_PASSWORD` in `.env` (12 characters or more), restart, and open `/admin`. Any user name works. It shows every seller, their last visit, your costs, the rupees recovered, and who may leave. With `OWNER_EMAIL` and an email provider you also get a weekly report, and a note when sellers get no leads.

## Privacy and deletion

The privacy policy is at `/privacy`. It shows marked placeholders until `BUSINESS_NAME`, `BUSINESS_ADDRESS` and `PRIVACY_EMAIL` are filled in. Have a lawyer read it.

- **A seller leaves:** "Your account", then "Delete my account". Everything stops at once and is deleted after 30 days. Until then they can log in and come back.
- **A buyer asks a seller:** "Delete this buyer" on the lead.
- **A buyer writes to you:** this deletes them for every seller:

  ```sh
  docker compose exec api python -m app.delete_buyer +919812345678
  ```

- **Old leads** are deleted 24 months after the last contact.

To get error reports, put the DSN of a [Sentry](https://sentry.io) project in `SENTRY_DSN`. The reports hold no names, numbers or messages.

## Before you open

1. A server with a public `https://` address, and daily database backups. The proxy in front must set `X-Forwarded-For`, or the limits against guessing passwords count everyone as one visitor.
2. An email provider. Without it, login links and warnings are not sent.
3. The business details above, and a lawyer's look at the privacy policy.
4. Meta's approval: [docs/meta_setup.md](docs/meta_setup.md).
5. Before AI calls: [docs/dlt_setup.md](docs/dlt_setup.md).

## Turn on AI scoring

Put a key from [Groq](https://console.groq.com) in `GROQ_API_KEY`, and one for Gemini, the fallback, in `GEMINI_API_KEY`. Then restart with `docker compose up -d`. Without keys, leads are scored by simple rules.

Phone numbers and email addresses are removed from a buyer's text before it is sent. Use paid keys: Google may use free-tier text to improve its products.

## Use the real WhatsApp

Not tested against Meta yet. You need a Meta app, a verified business and a public `https://` address. The whole way, including the button for sellers, is in [docs/meta_setup.md](docs/meta_setup.md). In short:

1. In `.env`, set `WHATSAPP_BACKEND=meta`, `META_APP_ID`, `META_APP_SECRET` and `META_VERIFY_TOKEN` (any random text).
2. In the Meta app's WhatsApp webhook settings, enter `https://YOUR-DOMAIN/webhooks/whatsapp` and the same verify token.
3. Subscribe to `messages`, `message_template_status_update` and `template_category_update`.
4. Each seller's access token must come from this same Meta app. Otherwise buyer replies never arrive.

### LeadLocker's own number

Sellers are alerted from a WhatsApp number that belongs to LeadLocker, not to them. Fill in the three `PLATFORM_WA_` values in `.env`, restart, then ask Meta to approve the alert texts:

```sh
docker compose exec api python -m app.setup_platform
```

Run it again to see whether they are approved. Until then, alerts go by email, once an email provider is connected.

## Containers

| Name | What it does |
|---|---|
| `web` | Next.js pages |
| `api` | FastAPI. Applies database migrations when it starts |
| `worker` | Background jobs (arq) |
| `postgres` | Data |
| `redis` | Job queue, saved to disk |

Only `web` and `api` are reachable from the host, and only on localhost.

## Common commands

```sh
docker compose exec api pytest                                 # tests, in their own database; needs the worker running
docker compose logs -f api worker                              # logs
docker compose exec api alembic current                        # database version
```

To add a migration, run this in `backend/`, then edit the new file:

```sh
uv run alembic revision -m "describe the change"
```

Rebuild with `docker compose up --build -d` after any code change.

On a server, set `BUILD_TARGET=prod` in `.env` to leave out the tests and test tools.

## Where things are

- `backend/app/`: API and worker
- `backend/migrations/`: database changes
- `frontend/app/`, `frontend/components/`: pages and components
- `frontend/i18n/`: all user-facing text, English and Hindi. The build fails if Hindi is missing a key
- `docs/meta_setup.md`: the real WhatsApp, and the button with which sellers connect it
- `docs/sarvam_setup.md`: real AI calls through Sarvam
- `docs/dlt_setup.md`: what to do before AI calls may reach real buyers
- `DECISIONS.md`: choices made where the spec was unclear, wrong or in conflict
- `BACKLOG.md`: ideas not being built now
