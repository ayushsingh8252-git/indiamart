import { Flame, Snowflake, Sun, TriangleAlert } from "lucide-react";

import { Pill } from "@/components/pill";
import type { Lead } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";

const TIERS = {
  hot: { Icon: Flame, tone: "strong" },
  warm: { Icon: Sun, tone: "brand" },
  cold: { Icon: Snowflake, tone: "plain" },
  spam: { Icon: TriangleAlert, tone: "plain" },
} as const;
const CLOSED = ["won", "lost", "spam"];

/** How good the lead is. Nothing for a closed one: "call first" would be wrong there. */
export async function ScoreBadge({ lead }: { lead: Lead }) {
  if (CLOSED.includes(lead.status)) return null;
  const t = await getTranslator();
  if (!lead.tier) return <span className="text-muted-foreground">{t("lead.no_score")}</span>;
  const { Icon, tone } = TIERS[lead.tier];
  return (
    <Pill data-tier={lead.tier} tone={tone}>
      <Icon aria-hidden className="size-4" />
      {t(`tier.${lead.tier}`)}
    </Pill>
  );
}

export async function StatusLabel({ status }: { status: Lead["status"] }) {
  const t = await getTranslator();
  return (
    <Pill tone={status === "replied" || status === "won" ? "good" : "plain"}>
      {t(`status.${status}`)}
    </Pill>
  );
}
