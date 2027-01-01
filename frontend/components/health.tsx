import { CircleCheck, Clock, TriangleAlert } from "lucide-react";
import Link from "next/link";

import { HelpLink } from "@/components/help-link";
import { buttonVariants } from "@/components/ui/button";
import type { Problem } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const FIX: Partial<Record<Problem, string>> = {
  indiamart: "/onboarding/im",
  indiamart_quiet: "/onboarding/im",
  whatsapp: "/onboarding/wa",
  whatsapp_expired: "/onboarding/wa",
  whatsapp_card: "/onboarding/wa",
};

/** One line that says whether LeadLocker is working, or what to do about it. */
export async function Health({ problem }: { problem: Problem | null }) {
  const t = await getTranslator();
  if (!problem) {
    return (
      <p data-health="ok" className="flex items-center gap-2 text-muted-foreground">
        <CircleCheck aria-hidden className="size-5 shrink-0 text-success" />
        {t("health.ok")}
      </p>
    );
  }
  const waiting = problem === "whatsapp_setup" || problem === "whatsapp_waiting";
  const Icon = waiting ? Clock : TriangleAlert;
  return (
    <section
      data-health={problem}
      className={cn(
        "flex flex-col gap-3 rounded-lg border p-4 sm:flex-row sm:items-center",
        waiting ? "border-border bg-background" : "border-2 border-accent bg-accent/10",
      )}
    >
      <p className="flex flex-1 gap-3">
        <Icon
          aria-hidden
          className={cn("size-6 shrink-0", waiting ? "text-muted-foreground" : "text-accent")}
        />
        {t(`health.${problem}`)}
      </p>
      {FIX[problem] && (
        <Link href={FIX[problem]} className={buttonVariants()}>
          {t("health.fix")}
        </Link>
      )}
      {!waiting && !FIX[problem] && <HelpLink />}
    </section>
  );
}
