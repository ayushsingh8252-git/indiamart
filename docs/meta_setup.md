# Setting up the real WhatsApp

Sellers connect their WhatsApp with one button. Before the button works, Meta must approve LeadLocker as a **Tech Provider**. This page is for LeadLocker's owner. Sellers never see it.

The connection was built from Meta's documentation (read on 1 January 2027) and tested against an imitation of Meta. It has not been used with the real one yet, so do part 5 carefully.

## 1. Become a Tech Provider

Start with this: it needs Meta's approval, twice.

1. Create a [Meta app](https://developers.facebook.com/apps) with the WhatsApp use case, and connect your business portfolio.
2. Under **Use cases > Customize > Tech Provider onboarding**, verify your business. Meta asks for the name, address, phone, email, website and perhaps documents.
3. Then start the **App Review** for advanced access to `whatsapp_business_messaging` and `whatsapp_business_management`. Meta asks for:
   - an app icon, a category and a **privacy policy on your website** (LeadLocker's is at `https://YOUR-DOMAIN/privacy`. First fill in `BUSINESS_NAME`, `BUSINESS_ADDRESS` and `PRIVACY_EMAIL`. If Meta asks for data deletion instructions, give `https://YOUR-DOMAIN/privacy#delete`)
   - a video of a message that is sent from the app and arrives in WhatsApp
   - a video of a message template being created

## 2. Settings of the Meta app

Under **Facebook Login for Business > Settings**:

- Turn on: Client OAuth login, Web OAuth login, Enforce HTTPS, Embedded Browser OAuth Login, Strict Mode for redirect URIs, Login with the JavaScript SDK.
- Enter your `https://` address under **Allowed domains** and **Valid OAuth redirect URIs**. Otherwise the button fails.

Under **Facebook Login for Business > Configurations**, create a configuration:

| Setting | Value |
|---|---|
| Login variation | WhatsApp Embedded Signup |
| Product | WhatsApp Cloud API only. Each extra product adds questions for the seller |
| Token expiration | **Never**, if it is offered. With 60 days, every seller must connect again every two months |

Copy the configuration ID.

## 3. Messages from Meta

Under **WhatsApp > Configuration**, enter `https://YOUR-DOMAIN/webhooks/whatsapp` and your `META_VERIFY_TOKEN`. Subscribe to:

| Field | Needed for |
|---|---|
| `messages` | Buyers' answers and failed deliveries |
| `message_template_status_update`, `template_category_update` | Approval and price of the texts |
| `account_update` | Noticing that a seller has disconnected LeadLocker |
| `smb_message_echoes` | Noticing that a seller has written to a buyer on the phone |

Leave `history` and `smb_app_state_sync` off. They would send us old chats and contacts, which LeadLocker does not need.

## 4. Settings in `.env`

```sh
WHATSAPP_BACKEND=meta
META_APP_ID=
META_APP_SECRET=
META_VERIFY_TOKEN=
META_SIGNUP_CONFIG_ID=
```

Calls cannot stay simulated with the real WhatsApp, so also set `VOICE_BACKEND=disabled` or `sarvam`. Then run `docker compose up -d`. The button appears in the WhatsApp step.

Keep `FERNET_KEY` safe. Without it the connections are lost, and so are the WhatsApp PINs of new numbers.

## 5. Test it

Before the App Review is done, people with a role in the Meta app (**App roles > Roles**) can already use the button. Try with a number you can do without:

- [ ] A number that is used in the WhatsApp Business app. It must keep working on the phone afterwards
- [ ] A new number without WhatsApp
- [ ] On an Android phone in Chrome, because most sellers will do it there
- [ ] Close Facebook's window halfway. The page must say that the steps were not finished
- [ ] Send a test lead without a payment card. "WhatsApp needs your card" must appear
- [ ] Add the card. The message must go out within about 30 minutes
- [ ] Answer a buyer from the phone. The task must disappear from "Today"
- [ ] In the app, choose **Settings > Account > Business Platform > Disconnect Account**. LeadLocker must say that WhatsApp is not connected

## What to ask Meta

- Can Indian numbers stay in the WhatsApp Business app while connected? Meta's pages name no country limits, but they do not confirm India either.
- Meta writes that chats and contacts must be fetched within 24 hours, "otherwise they must be offboarded". We read this as: otherwise they can no longer be fetched. If it means that the number gets disconnected, LeadLocker must be changed.

## What sellers pay

Meta charges each automatic message to the seller's own card. Messages that the seller writes in the WhatsApp Business app stay free. Sellers add the card in [WhatsApp Manager](https://business.facebook.com/wa/manage/home/); LeadLocker shows a button for it.

## If a seller cannot connect

| What the seller sees | Cause |
|---|---|
| "This number is already registered on WhatsApp" (from Facebook) | It is on normal WhatsApp. Move it to the free WhatsApp Business app first |
| "This number isn't eligible yet" (from Facebook) | Keep using it in the WhatsApp Business app, and try again later |
| "This number has a WhatsApp PIN" | The number was used with another provider. Two-step verification must be turned off there |
| "The Facebook window could not open" | An ad blocker, or a browser inside another app. Use Chrome |
| "WhatsApp could not be connected" | The worker or API log has Meta's error code |
