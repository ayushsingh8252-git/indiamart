import { CallLink, WhatsAppLink } from "@/components/contact-links";
import { ScoreBadge, StatusLabel } from "@/components/lead-badges";
import { Avatar, Row, RowButtons, RowTitle } from "@/components/row";
import type { Lead } from "@/lib/api";
import { timeAgo } from "@/lib/dates";
import { getLang, getTranslator } from "@/lib/i18n";

export async function LeadList({ leads }: { leads: Lead[] }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  return (
    <ul className="flex flex-col gap-3">
      {leads.map((lead) => (
        <Row key={lead.id} data-lead={lead.id}>
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            <div className="flex items-center gap-3">
              <Avatar name={lead.buyer_name} />
              <div className="min-w-0">
                <RowTitle href={`/leads/${lead.id}`}>
                  {lead.buyer_name ?? t("lead.no_name")}
                </RowTitle>
                <p className="text-muted-foreground">
                  {[lead.buyer_city, timeAgo(lead.created_at, lang)].filter(Boolean).join(" · ")}
                </p>
              </div>
            </div>
            <p className="line-clamp-2 break-words lg:pl-14">
              {lead.requirement_text || lead.product_asked || t("lead.no_requirement")}
            </p>
            <div className="flex flex-wrap items-center gap-2 lg:pl-14">
              <ScoreBadge lead={lead} />
              <StatusLabel status={lead.status} />
              {lead.is_repeat && <span className="text-muted-foreground">{t("lead.repeat")}</span>}
            </div>
          </div>
          {lead.buyer_phone && !["won", "lost", "spam"].includes(lead.status) && (
            <RowButtons>
              <CallLink id={lead.id} phone={lead.buyer_phone} />
              <WhatsAppLink id={lead.id} phone={lead.buyer_phone} />
            </RowButtons>
          )}
        </Row>
      ))}
    </ul>
  );
}
