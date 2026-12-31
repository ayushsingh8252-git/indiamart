import { Inbox } from "lucide-react";
import Link from "next/link";
import { redirect } from "next/navigation";

import { logout } from "@/app/actions";
import { HelpLink } from "@/components/help-link";
import { Card, Page } from "@/components/page";
import { Button, buttonVariants } from "@/components/ui/button";
import { homeFor, requireSeller } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";

// Numbers and the lead list come in Phase 6
export default async function DashboardPage() {
  const seller = await requireSeller();
  if (seller.onboarding_step !== "done") redirect(homeFor(seller));
  const t = await getTranslator();
  return (
    <Page>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="min-w-0 text-2xl font-bold break-words">{seller.company_name}</h1>
        <span className="rounded-lg bg-primary px-3 py-1 text-primary-foreground">
          {t(`plan.${seller.plan}`)}
        </span>
      </div>
      <Card>
        <Inbox aria-hidden className="mx-auto size-16 text-primary" strokeWidth={1.25} />
        {seller.leads_received > 0 ? (
          <>
            <h2 className="text-center text-lg font-bold">
              {t("dashboard.received.title").replace("{count}", String(seller.leads_received))}
            </h2>
            <p className="text-center text-muted-foreground">{t("dashboard.received.body")}</p>
          </>
        ) : (
          <>
            <h2 className="text-center text-lg font-bold">{t("dashboard.empty.title")}</h2>
            <p className="text-center text-muted-foreground">{t("dashboard.empty.body")}</p>
            <Link href="/onboarding/im" className={buttonVariants()}>
              {t("dashboard.empty.fix")}
            </Link>
          </>
        )}
      </Card>
      <HelpLink />
      <form action={logout}>
        <Button variant="secondary" className="w-full">
          {t("logout")}
        </Button>
      </form>
    </Page>
  );
}
