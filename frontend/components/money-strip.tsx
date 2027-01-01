import { CircleCheck, Clock } from "lucide-react";
import Link from "next/link";

import type { Numbers } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { cn, rupees } from "@/lib/utils";

/** What LeadLocker brought in, and what buyers still owe. */
export async function MoneyStrip({ money }: { money: Numbers["money"] }) {
  const t = await getTranslator();
  return (
    <section
      aria-label={t("nav.payments")}
      className="grid grid-cols-2 divide-x divide-border rounded-lg border border-border bg-background shadow-sm"
    >
      <div className="flex flex-col justify-between gap-1 p-4">
        <p className="flex gap-2 leading-snug text-muted-foreground">
          <CircleCheck aria-hidden className="size-5 shrink-0 text-success" />
          {t("numbers.recovered")}
        </p>
        <p data-recovered className="text-2xl font-bold text-foreground lg:text-3xl">
          {rupees(money.recovered)}
        </p>
      </div>
      <Link
        href="/payments?show=late"
        className="flex flex-col justify-between gap-1 p-4 hover:bg-primary/5 focus-visible:outline-2 focus-visible:outline-ring"
      >
        <span className="flex gap-2 leading-snug text-muted-foreground">
          <Clock
            aria-hidden
            className={cn("size-5 shrink-0", money.overdue > 0 && "text-accent")}
          />
          {t("numbers.overdue")}
        </span>
        <span className="text-2xl font-bold lg:text-3xl">{rupees(money.overdue)}</span>
      </Link>
      {money.invoices === 0 && (
        <p className="col-span-2 border-t border-border px-4 py-3 text-muted-foreground">
          {t("numbers.recovered.none")}
        </p>
      )}
    </section>
  );
}
