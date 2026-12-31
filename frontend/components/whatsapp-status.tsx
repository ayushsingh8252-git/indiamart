import { CircleAlert, CircleCheck, Clock } from "lucide-react";

import { getWhatsApp } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";

const WAITING = ["PENDING", "IN_APPEAL"];

export async function WhatsAppStatus({ number }: { number: string | null }) {
  const [t, { templates }] = await Promise.all([getTranslator(), getWhatsApp()]);
  return (
    <>
      <p className="flex gap-2 rounded-lg bg-success/10 p-3">
        <CircleCheck aria-hidden className="size-6 shrink-0 text-success" />
        <span>
          {t("whatsapp.connected")} <strong className="whitespace-nowrap">{number}</strong>
        </span>
      </p>
      <h2 className="text-lg font-bold">{t("whatsapp.messages.title")}</h2>
      <p className="text-muted-foreground">{t("whatsapp.messages.hint")}</p>
      <ul className="flex flex-col gap-3">
        {templates.map(({ name, status }) => {
          const state =
            status === "APPROVED" ? "approved" : WAITING.includes(status) ? "waiting" : "rejected";
          const Icon = { approved: CircleCheck, waiting: Clock, rejected: CircleAlert }[state];
          const color = {
            approved: "text-success",
            waiting: "text-muted-foreground",
            rejected: "text-destructive",
          }[state];
          return (
            <li key={name} data-template={state} className="flex items-center gap-3">
              <Icon aria-hidden className={`size-6 shrink-0 ${color}`} />
              <span className="flex-1">{t(`whatsapp.template.${name}`)}</span>
              <span className="text-muted-foreground">{t(`whatsapp.status.${state}`)}</span>
            </li>
          );
        })}
      </ul>
    </>
  );
}
