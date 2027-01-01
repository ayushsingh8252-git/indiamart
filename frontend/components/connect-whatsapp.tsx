import { CreditCard, ExternalLink, FlaskConical, Smartphone, TriangleAlert, UserRound } from "lucide-react";

import { ConnectButton } from "@/components/connect-button";
import { buttonVariants } from "@/components/ui/button";
import type { WhatsApp } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const MANAGER = "https://business.facebook.com/wa/manage/home/";

export async function ConnectWhatsApp({
  signup,
  again,
}: {
  signup: NonNullable<WhatsApp["signup"]>;
  again: boolean;
}) {
  const t = await getTranslator();
  return (
    <section data-connect className="flex flex-col gap-4">
      {again ? (
        <p className="flex gap-3 rounded-lg border-2 border-accent bg-accent/10 p-3">
          <TriangleAlert aria-hidden className="size-6 shrink-0 text-accent" />
          {t("whatsapp.signup.again")}
        </p>
      ) : (
        <p>{t("whatsapp.signup.intro")}</p>
      )}
      <div>
        <p className="font-medium">{t("whatsapp.signup.need")}</p>
        <ul className="mt-2 flex flex-col gap-2">
          <li className="flex gap-3">
            <Smartphone aria-hidden className="size-6 shrink-0 text-primary" />
            {t("whatsapp.signup.need.phone")}
          </li>
          <li className="flex gap-3">
            <UserRound aria-hidden className="size-6 shrink-0 text-primary" />
            {t("whatsapp.signup.need.facebook")}
          </li>
        </ul>
      </div>
      <p className="rounded-lg bg-surface p-3">{t("whatsapp.signup.know.lists")}</p>
      {signup.simulated && (
        <p className="flex gap-3 rounded-lg border-2 border-accent bg-accent/10 p-3">
          <FlaskConical aria-hidden className="size-6 shrink-0 text-accent" />
          {t("whatsapp.signup.simulated")}
        </p>
      )}
      <ConnectButton signup={signup} />
      <details className="rounded-lg border border-border px-4 py-1">
        <summary className="min-h-11 cursor-pointer py-2.5 font-medium">
          {t("whatsapp.signup.know")}
        </summary>
        <ul className="mt-2 mb-4 flex list-disc flex-col gap-2 pl-5">
          {(["app", "computer", "normal", "cost"] as const).map((point) => (
            <li key={point}>{t(`whatsapp.signup.know.${point}`)}</li>
          ))}
        </ul>
      </details>
    </section>
  );
}

/** Meta bills each seller directly, so only the seller can add the card. */
export async function PaymentCard({ needed }: { needed: boolean }) {
  const t = await getTranslator();
  return (
    <section
      data-card={needed ? "needed" : "unknown"}
      className={cn(
        "flex flex-col gap-3 rounded-lg p-4",
        needed ? "border-2 border-accent bg-accent/10" : "border border-border",
      )}
    >
      <h2 className="flex gap-3 font-bold">
        <CreditCard aria-hidden className="size-6 shrink-0 text-primary" />
        {t("whatsapp.card.title")}
      </h2>
      <p>{t(needed ? "whatsapp.card.needed" : "whatsapp.card.body")}</p>
      <a
        href={MANAGER}
        target="_blank"
        rel="noreferrer"
        className={buttonVariants({ variant: needed ? "default" : "secondary" })}
      >
        <ExternalLink aria-hidden className="size-5" />
        {t("whatsapp.card.button")}
      </a>
    </section>
  );
}
