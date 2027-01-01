"use client";

import { MessageCircle, Phone } from "lucide-react";
import { startTransition } from "react";

import { contacted } from "@/app/actions";
import { useT } from "@/components/i18n-provider";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type Props = { id: string; phone: string; className?: string };

const record = (id: string, via: "call" | "whatsapp") => () => {
  // If this fails the call still goes ahead; the lead just stays on the Today list
  startTransition(() => contacted(id, via).catch(() => {}));
};

/** Opens the phone, and records that the lead has been contacted. */
export function CallLink({ id, phone, className }: Props) {
  const t = useT();
  return (
    <a
      href={`tel:${phone}`}
      onClick={record(id, "call")}
      className={cn(buttonVariants(), "px-3", className)}
    >
      <Phone aria-hidden className="size-5" />
      {t("lead.call")}
    </a>
  );
}

export function WhatsAppLink({ id, phone, className }: Props) {
  const t = useT();
  return (
    <a
      href={`https://wa.me/${phone.replace(/\D/g, "")}`}
      target="_blank"
      rel="noreferrer"
      onClick={record(id, "whatsapp")}
      className={cn(buttonVariants({ variant: "secondary" }), "px-3", className)}
    >
      <MessageCircle aria-hidden className="size-5 text-success" />
      {t("lead.whatsapp")}
    </a>
  );
}
