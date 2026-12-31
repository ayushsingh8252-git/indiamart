import Link from "next/link";

import { updateLead } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { ContactLinks } from "@/components/contact-links";
import { ScoreBadge, StatusLabel } from "@/components/lead-badges";
import { buttonVariants } from "@/components/ui/button";
import type { Lead } from "@/lib/api";
import { timeAgo } from "@/lib/dates";
import { getLang, getTranslator } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export async function LeadList({ leads }: { leads: Lead[] }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  return (
    <ul className="flex flex-col gap-3">
      {leads.map((lead) => (
        <li
          key={lead.id}
          data-lead={lead.id}
          className="grid gap-3 rounded-lg border border-border bg-background p-4 shadow-sm lg:grid-cols-[minmax(0,1fr)_auto] lg:items-center lg:gap-6"
        >
          <div className="flex min-w-0 flex-col gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <ScoreBadge lead={lead} />
              <StatusLabel status={lead.status} />
              {lead.is_repeat && <span className="text-muted-foreground">{t("lead.repeat")}</span>}
            </div>
            <Link
              href={`/leads/${lead.id}`}
              className="flex min-h-11 flex-wrap items-center gap-x-2 text-lg font-bold break-words text-primary underline underline-offset-4"
            >
              {lead.buyer_name ?? t("lead.no_name")}
              {lead.buyer_city && (
                <span className="font-normal text-muted-foreground">{lead.buyer_city}</span>
              )}
            </Link>
            <p className="line-clamp-2 break-words">
              {lead.requirement_text || lead.product_asked || t("lead.no_requirement")}
            </p>
            <p className="flex flex-wrap gap-x-4 text-muted-foreground">
              {lead.buyer_phone && <span>{lead.buyer_phone}</span>}
              <span>
                {t("lead.received")}: {timeAgo(lead.created_at, lang)}
              </span>
              <span>
                {lead.first_contacted_at
                  ? `${t("lead.touched")}: ${timeAgo(lead.first_contacted_at, lang)}`
                  : t("lead.untouched")}
              </span>
            </p>
          </div>
          <div className="grid grid-cols-2 gap-2 lg:w-72">
            {lead.buyer_phone && <ContactLinks id={lead.id} phone={lead.buyer_phone} />}
            {!["won", "lost", "spam"].includes(lead.status) && (
              <>
                <Link
                  href={`/leads/${lead.id}#quotes`}
                  className={cn(buttonVariants({ variant: "secondary" }), "px-3 text-center")}
                >
                  {t("quote.add")}
                </Link>
                <ActionForm action={updateLead} submit="lead.won" variant="secondary">
                  <input type="hidden" name="id" value={lead.id} />
                  <input type="hidden" name="do" value="won" />
                </ActionForm>
              </>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}
