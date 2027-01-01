import type { Metadata } from "next";
import { headers } from "next/headers";
import type { ReactNode } from "react";

import { Card, Page } from "@/components/page";
import { api } from "@/lib/api";
import { day } from "@/lib/dates";
import { getLang, getTranslator } from "@/lib/i18n";
import { rupees } from "@/lib/utils";

export const metadata: Metadata = { title: "LeadLocker admin", robots: { index: false } };

type Row = {
  id: string;
  company_name: string;
  phone: string;
  email: string;
  plan: "trial" | "starter" | "growth";
  ready: boolean;
  whatsapp: boolean;
  created_at: string;
  last_seen_at: string | null;
  deletes_at: string | null;
  leads: number;
  cost: number;
  recovered: number;
  risk: "closing" | "not_seen" | "no_leads" | null;
};
type Overview = {
  totals: Record<"sellers" | "paying" | "mrr" | "cost" | "recovered" | "at_risk", number>;
  calls: "open" | "locked" | "stopped";
  calls_simulated: boolean;
  sellers: Row[];
};

/** Reached only with the owner's password: see proxy.ts, and the API checks it again. */
export default async function AdminPage() {
  const given = (await headers()).get("authorization") ?? "";
  const response = await api("/admin", undefined, 15_000, { authorization: given });
  if (!response.ok) throw new Error(`GET /admin returned ${response.status}`);
  const { totals, calls, calls_simulated, sellers }: Overview = await response.json();
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  const tiles: [string, string, string?][] = [
    [t("admin.sellers"), String(totals.sellers)],
    [t("admin.mrr"), rupees(totals.mrr), t("admin.mrr.hint").replace("{count}", String(totals.paying))],
    [t("admin.cost"), rupees(Math.ceil(totals.cost)), t("admin.cost.hint")],
    [t("admin.recovered"), rupees(totals.recovered)],
    [t("admin.at_risk"), String(totals.at_risk)],
  ];
  const detail = (label: string, value: ReactNode) => (
    <div>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="break-words">{value}</dd>
    </div>
  );
  return (
    <Page wide>
      <h1 className="text-2xl font-bold">{t("admin.title")}</h1>
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {tiles.map(([label, value, hint]) => (
          <div key={label} className="rounded-lg border border-border bg-background p-4">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="text-2xl font-bold">{value}</dd>
            {hint && <dd className="text-muted-foreground">{hint}</dd>}
          </div>
        ))}
      </dl>
      <p>{t(calls_simulated && calls === "open" ? "admin.calls.simulated" : `admin.calls.${calls}`)}</p>
      {!sellers.length && <Card>{t("admin.none")}</Card>}
      <ul className="flex flex-col gap-3">
        {sellers.map((seller) => (
          <li
            key={seller.id}
            data-seller={seller.risk ?? "fine"}
            className="rounded-lg border border-border bg-background p-4"
          >
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <h2 className="min-w-0 text-lg font-bold break-words">{seller.company_name}</h2>
              <span className="rounded-lg border border-primary px-2 text-primary">
                {t(`plan.${seller.plan}`)}
              </span>
              {seller.risk && (
                <strong className="rounded-lg bg-accent/20 px-2">{t(`admin.risk.${seller.risk}`)}</strong>
              )}
              {!seller.ready && <span>{t("admin.not_ready")}</span>}
              {!seller.whatsapp && <span>{t("admin.no_whatsapp")}</span>}
            </div>
            <dl className="mt-3 grid grid-cols-2 gap-3 lg:grid-cols-4">
              {detail(t("admin.phone"), seller.phone)}
              {detail(t("field.email"), seller.email)}
              {detail(t("admin.since"), day(seller.created_at, lang))}
              {detail(
                t("admin.seen"),
                seller.last_seen_at ? day(seller.last_seen_at, lang) : t("admin.never"),
              )}
              {detail(t("admin.leads"), seller.leads)}
              {detail(t("admin.recovered"), rupees(seller.recovered))}
              {detail(t("admin.cost"), rupees(Math.ceil(seller.cost)))}
              {seller.deletes_at && detail(t("admin.deletes"), day(seller.deletes_at, lang))}
            </dl>
          </li>
        ))}
      </ul>
    </Page>
  );
}
