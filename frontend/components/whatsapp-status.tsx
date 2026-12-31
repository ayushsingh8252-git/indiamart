import { CircleAlert, CircleCheck, Clock } from "lucide-react";

import { getWhatsApp } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";

function stateOf(status: string) {
  if (status === "APPROVED") return "approved";
  return ["PENDING", "IN_APPEAL"].includes(status) ? "waiting" : "rejected";
}

export async function WhatsAppStatus({ number }: { number: string | null }) {
  const [t, { templates }] = await Promise.all([getTranslator(), getWhatsApp()]);
  const states = templates.map(({ status }) => stateOf(status));
  const overall = (["waiting", "rejected"] as const).find((s) => states.includes(s)) ?? "approved";
  return (
    <>
      <p className="flex gap-2 rounded-lg bg-success/10 p-3">
        <CircleCheck aria-hidden className="size-6 shrink-0 text-success" />
        <span>
          {t("whatsapp.connected")} <strong className="whitespace-nowrap">{number}</strong>
        </span>
      </p>
      <p>{t(`whatsapp.messages.${overall}`)}</p>
      <details className="rounded-lg border border-border px-4 py-1">
        <summary className="min-h-11 cursor-pointer py-2.5 font-medium">
          {t("whatsapp.messages.title")}
        </summary>
        <p className="mb-3 text-muted-foreground">{t("whatsapp.messages.hint")}</p>
        <ul className="mb-4 flex flex-col gap-3">
          {templates.map(({ name, status }) => {
            const state = stateOf(status);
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
      </details>
    </>
  );
}
