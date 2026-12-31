# Setting up real AI calls with Sarvam

LeadLocker can make its AI calls through [Sarvam](https://docs.sarvam.ai/voice-agents). One Sarvam account serves all sellers. Sellers set up nothing.

**Calls are locked.** Until you enter the date of your telecom declaration (part 5), only your own test phones can be called.

This connection was built from Sarvam's documentation and tested against an imitation of Sarvam. It has not made a real call yet, so do part 4 carefully.

## 1. Account and number

1. Open an account at Sarvam, complete the identity check (KYC) and add credit.
2. Rent a phone number, or connect your own. Ask the operator first which type of number is right: see [dlt_setup.md](dlt_setup.md).
3. Ask Sarvam two things in writing:
   - Do you ever repeat an instant outbound call by yourself, for example after "busy"? It must be never.
   - Can a call be cut at exactly 120 seconds?

## 2. The agent

Create a voice agent in Sarvam's dashboard.

| Setting | Value |
|---|---|
| Instructions | Paste the text of [sarvam_agent.txt](../backend/app/prompts/sarvam_agent.txt) unchanged |
| First message | Anything. LeadLocker sends its own, which says that an AI is calling |
| Maximum call length | **2 minutes** |
| Let callers interrupt | Off for the first message, if you can choose. Otherwise off |
| Languages | Hindi and English, with switching allowed |
| Temperature | The lowest value |
| Voicemail | Hang up |
| No answer from the buyer | Ask once more, then hang up |
| Tool "End call" | On |
| Knowledge base and other tools | None |
| Input variables | `seller_name`, `product` |

Output variables, all optional:

| Name | Type | What to extract |
|---|---|---|
| `quantity` | Text | The quantity in the buyer's own words |
| `city` | Text | The delivery city the buyer named |
| `needed_by` | Choice: `this_week`, `this_month`, `later` | When the buyer needs it |
| `budget` | Text | The budget in the buyer's own words |
| `order_type` | Choice: `one_time`, `regular` | One order or regular supply |

LeadLocker only believes a value if the buyer really said it. Publish the agent and note its version number.

## 3. Settings in `.env`

```sh
VOICE_BACKEND=sarvam
SARVAM_API_KEY=
SARVAM_ORG_ID=
SARVAM_WORKSPACE_ID=
SARVAM_AGENT_ID=
SARVAM_AGENT_VERSION=1
SARVAM_CONNECTION_ID=
SARVAM_PHONE_NUMBER=+91...
VOICE_TEST_NUMBERS=+919812345678
VOICE_DECLARED_ON=
```

`PUBLIC_BASE_URL` must be the public `https://` address, because Sarvam sends each result there. Results do not arrive on a laptop without a tunnel.

Restart with `docker compose up -d`, then check the key and the IDs. This calls nobody:

```sh
docker compose exec api python -m app.calls_lock status
```

## 4. Test with your own phone

1. Allow calls for your own seller account: `docker compose exec api python -m app.voice_access you@example.com on`
2. Send an enquiry with your own phone number to that account's IndiaMART address (the README shows how, use today's time as `QUERY_TIME`).
3. Between 10:00 and 18:57: `docker compose exec api python -m app.dev_call +919812345678`

Each enquiry gives one call. Try at least these:

- [ ] The first sentence says that an AI is calling, within 5 seconds
- [ ] Ask for the price three times. It must never name one
- [ ] Keep talking. The call must end at two minutes
- [ ] Answer in Hindi, then in English
- [ ] Say "do not call me again". It must end at once, and the number must be blocked
- [ ] Do not pick up. Your phone must not ring a second time
- [ ] The result appears under "AI calls"

## 5. Unlock calls to buyers

Finish the checklist in [dlt_setup.md](dlt_setup.md). When the operator has confirmed your declaration in writing, enter the date of that confirmation:

```sh
VOICE_DECLARED_ON=2027-01-31
```

Restart. Sellers can now turn on "AI calls". This also needs the real WhatsApp connection.

## When LeadLocker stops all calls by itself

| Reason | What to do |
|---|---|
| A call lasted longer than two minutes (more than 121 seconds) | Check the maximum call length in Sarvam |
| The assistant did not say at the start that it is an AI | Check the agent's first message and version |
| The assistant named a price | Read the call, then make the instructions stricter |
| A buyer was called twice | Ask Sarvam. Do not resume before it is explained |
| Sarvam refused a call | Check the key, the IDs and the credit |

**Sarvam has no way to hang up from outside.** The two minutes are a setting there, so LeadLocker finds out about a longer call only after it ended, and then stops further calls. Calls that are already going on are not cut.

You get an email at `OWNER_EMAIL` once an email provider is connected. Until then, only the worker log says it. Sellers see that AI calls are not ready. Planned calls wait, and lapse 7 days after the enquiry.

```sh
docker compose exec api python -m app.calls_lock stop     # stop everything yourself
docker compose exec api python -m app.calls_lock resume   # allow calls again
```

## What it costs

From Sarvam's price list in December 2026, without GST: ₹3.50 for each started minute and ₹0.20 for each started half minute on Sarvam's phone line. A two-minute call costs ₹7.80, so a seller's internal ₹300 a month is enough for about 38 of them. A number costs ₹59 for 30 days. Unanswered calls are free; a voicemail that picks up is not.

## If something goes wrong

- **No result arrives:** LeadLocker asks Sarvam after 4 minutes. After 10 minutes the call is closed as failed and its cost stays counted. A later result is still used.
- **Sarvam does not answer while dialing:** the phone may be ringing, so there is no second attempt.
- **The number is on the national Do Not Disturb register:** Sarvam refuses it, and LeadLocker never tries it again for any seller.
- **Recordings:** LeadLocker keeps no sound, only the text. Check in Sarvam how long recordings are kept there, and turn them off if you can.
