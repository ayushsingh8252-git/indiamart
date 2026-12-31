"""Asks Meta to approve the alerts that LeadLocker sends to sellers. Run again to see the status.

docker compose exec api python -m app.setup_platform
"""

import asyncio

from app.config import get_settings
from app.services.alerts import SELLER_EXAMPLES, SELLER_TEMPLATES
from app.services.templates import LANGUAGE, meta_name
from app.services.whatsapp import WhatsAppError, make_whatsapp, platform_account


async def main() -> None:
    settings = get_settings()
    account = platform_account(settings)
    if account is None:
        raise SystemExit("Set PLATFORM_WA_PHONE_ID, PLATFORM_WA_WABA_ID and PLATFORM_WA_TOKEN")
    whatsapp = make_whatsapp(settings)
    try:
        existing = await whatsapp.list_templates(account)
        for name, body in SELLER_TEMPLATES.items():
            template = existing.get(meta_name(name)) or await whatsapp.create_template(
                account, meta_name(name), LANGUAGE, body, SELLER_EXAMPLES[name]
            )
            print(f"{name}: {template.status}, {template.category}")
    except WhatsAppError as exc:
        raise SystemExit(f"WhatsApp refused: {exc}") from None
    finally:
        await whatsapp.close()


if __name__ == "__main__":
    asyncio.run(main())
