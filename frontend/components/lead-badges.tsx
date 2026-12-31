import { Flame, Snowflake, Sun, TriangleAlert } from "lucide-react";

import type { Lead } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const TIERS = {
  hot: { Icon: Flame, color: "bg-accent text-foreground" },
  warm: { Icon: Sun, color: "bg-primary/10 text-primary" },
  cold: { Icon: Snowflake, color: "bg-secondary text-foreground" },
  spam: { Icon: TriangleAlert, color: "bg-secondary text-muted-foreground" },
};

export async function ScoreBadge({ lead }: { lead: Lead }) {
  const t = await getTranslator();
  if (!lead.tier) return <span className="text-muted-foreground">{t("lead.no_score")}</span>;
  const { Icon, color } = TIERS[lead.tier];
  return (
    <span
      data-tier={lead.tier}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-bold whitespace-nowrap",
        color,
      )}
    >
      <Icon aria-hidden className="size-5" />
      {t(`tier.${lead.tier}`)} {lead.score}
    </span>
  );
}

export async function StatusLabel({ status }: { status: Lead["status"] }) {
  const t = await getTranslator();
  const strong = ["replied", "won"].includes(status);
  return (
    <span
      className={cn(
        "inline-block rounded-lg border px-2.5 py-1 whitespace-nowrap",
        strong ? "border-success bg-success/10 font-medium" : "border-border",
      )}
    >
      {t(`status.${status}`)}
    </span>
  );
}
