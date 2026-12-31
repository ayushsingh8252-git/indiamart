"use client";

import { MessageCircle, Phone } from "lucide-react";
import { startTransition } from "react";

import { contacted } from "@/app/actions";
import { useT } from "@/components/i18n-provider";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** Opens the phone or WhatsApp, and records that the lead has been contacted. */
export function ContactLinks({ id, phone }: { id: string; phone: string }) {
  const t = useT();
  const record = (via: "call" | "whatsapp") => () => {
    // If this fails the call still goes ahead; the lead just stays on the untouched list
    startTransition(() => contacted(id, via).catch(() => {}));
  };
  return (
    <>
      <a href={`tel:${phone}`} onClick={record("call")} className={cn(buttonVariants(), "px-3")}>
        <Phone aria-hidden className="size-5" />
        {t("lead.call")}
      </a>
      <a
        href={`https://wa.me/${phone.replace(/\D/g, "")}`}
        target="_blank"
        rel="noreferrer"
        onClick={record("whatsapp")}
        className={cn(buttonVariants({ variant: "secondary" }), "px-3")}
      >
        <MessageCircle aria-hidden className="size-5" />
        {t("lead.whatsapp")}
      </a>
    </>
  );
}
