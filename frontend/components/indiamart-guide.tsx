import { ArrowRight, ExternalLink, MessageCircle } from "lucide-react";
import Link from "next/link";

import { nextStep } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { ConnectionTest } from "@/components/connection-test";
import { CopyField } from "@/components/copy-field";
import { GuidePicture } from "@/components/guide-picture";
import { Card } from "@/components/page";
import { buttonVariants } from "@/components/ui/button";
import type { Seller } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const PARTS = [1, 2, 3, 4, 5, 6] as const;
type Part = (typeof PARTS)[number];

export const readPart = (value: unknown): Part => PARTS.find((p) => String(p) === value) ?? 1;

/** One thing at a time. The part is in the address, so switching to IndiaMART and back loses nothing. */
export async function IndiamartGuide({ part, seller }: { part: Part; seller: Seller }) {
  const t = await getTranslator();
  const address = (variant?: "secondary") => (
    <CopyField
      label={t("onboarding.im.address")}
      value={seller.indiamart_url}
      button="copy.button"
      variant={variant}
    />
  );
  const to = (other: number) => `/onboarding/im?part=${other}`;
  return (
    <Card>
      <div className="flex flex-col gap-1">
        <p data-part={part} className="text-muted-foreground">
          {t("guide.part").replace("{part}", String(part)).replace("{total}", String(PARTS.length))}
        </p>
        <h2 className="text-xl font-bold">{t(`guide.im.${part}.title`)}</h2>
      </div>
      <p>{t(`guide.im.${part}.body`)}</p>
      <GuidePicture part={part} alt={t(`guide.im.${part}.body`)} />
      {part === 1 && address()}
      {part === 2 && (
        <a
          href="https://seller.indiamart.com"
          target="_blank"
          rel="noreferrer"
          className={buttonVariants({ variant: "secondary" })}
        >
          <ExternalLink aria-hidden className="size-5" />
          {t("guide.im.open")}
        </a>
      )}
      {part === 4 && (
        <>
          <CopyField
            label={t("guide.im.name")}
            value="LeadLocker"
            button="guide.im.name.copy"
            variant="secondary"
          />
          {address("secondary")}
        </>
      )}
      {part === 6 && (
        <>
          {address("secondary")}
          <ConnectionTest />
          <ActionForm action={nextStep} submit="onboarding.continue">
            <input type="hidden" name="step" value="im" />
          </ActionForm>
        </>
      )}
      <div className={cn("grid gap-2", part > 1 && part < 6 && "grid-cols-2")}>
        {part > 1 && (
          <Link href={to(part - 1)} className={buttonVariants({ variant: "secondary" })}>
            {t("onboarding.back")}
          </Link>
        )}
        {part < 6 && (
          <Link
            href={to(part + 1)}
            className={buttonVariants({ variant: part === 1 ? "secondary" : "default" })}
          >
            {t("leads.next")}
            <ArrowRight aria-hidden className="size-5" />
          </Link>
        )}
      </div>
    </Card>
  );
}

/** Opens a WhatsApp chat with us, with the question already written. Hidden until we have a number. */
export async function DoItForMe({ company }: { company: string }) {
  const number = process.env.SUPPORT_WHATSAPP;
  if (!number) return null;
  const t = await getTranslator();
  const text = t("guide.help.message").replace("{company}", () => company);
  return (
    <Card>
      <h2 className="text-lg font-bold">{t("guide.help.title")}</h2>
      <p>{t("guide.help.body")}</p>
      <a
        href={`https://wa.me/${number}?text=${encodeURIComponent(text)}`}
        target="_blank"
        rel="noreferrer"
        className={buttonVariants({ variant: "secondary" })}
      >
        <MessageCircle aria-hidden className="size-5 text-success" />
        {t("guide.help.button")}
      </a>
      <p className="text-muted-foreground">{t("guide.help.otp")}</p>
    </Card>
  );
}
