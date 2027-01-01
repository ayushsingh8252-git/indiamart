import { LogOut, MessageCircle, Package, PhoneOutgoing, Plug, UserRound } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { logout, toggleLang } from "@/app/actions";
import { HelpLink } from "@/components/help-link";
import { MobileMenu } from "@/components/mobile-menu";
import { Tabs } from "@/components/tabs";
import { Button } from "@/components/ui/button";
import type { Seller } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";

const item =
  "flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-lg px-3 font-medium hover:bg-secondary focus-visible:outline-2 focus-visible:outline-ring";

/** What a seller needs only now and then. */
async function SetUp() {
  const t = await getTranslator();
  return (
    <nav aria-label={t("nav.settings")} className="flex flex-col gap-1">
      <p className="px-3 pb-1 text-muted-foreground">{t("nav.settings")}</p>
      <Link href="/onboarding/im" className={item}>
        <Plug aria-hidden className="size-5 text-primary" />
        {t("onboarding.im.title")}
      </Link>
      <Link href="/onboarding/wa" className={item}>
        <MessageCircle aria-hidden className="size-5 text-primary" />
        {t("onboarding.wa.title")}
      </Link>
      <Link href="/onboarding/catalogue" className={item}>
        <Package aria-hidden className="size-5 text-primary" />
        {t("nav.products")}
      </Link>
      <Link href="/account" className={item}>
        <UserRound aria-hidden className="size-5 text-primary" />
        {t("account.title")}
      </Link>
      <form action={logout} className="mt-4 border-t border-border pt-4">
        <button className={item}>
          <LogOut aria-hidden className="size-5 text-muted-foreground" />
          {t("logout")}
        </button>
      </form>
    </nav>
  );
}

export async function Shell({ seller, children }: { seller: Seller; children: ReactNode }) {
  const t = await getTranslator();
  return (
    <div className="lg:flex">
      <aside className="sticky top-0 hidden h-dvh w-64 shrink-0 overflow-y-auto border-r border-border bg-background p-4 lg:block">
        <p className="px-3 pb-6 text-xl font-bold text-primary">{t("app.name")}</p>
        <Tabs place="side" />
        <div className="mt-4 border-t border-border pt-4">
          <SetUp />
        </div>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-10 flex items-center gap-2 border-b border-border bg-background px-4 py-2 lg:px-6">
          <MobileMenu>
            <Link href="/calls" className={`${item} mb-4`}>
              <PhoneOutgoing aria-hidden className="size-5 text-primary" />
              {t("nav.calls")}
            </Link>
            <SetUp />
            <HelpLink className="mt-4 w-full sm:hidden" />
          </MobileMenu>
          <span className="min-w-0 truncate font-bold">{seller.company_name}</span>
          <span className="shrink-0 rounded-lg border border-primary px-2 py-0.5 text-primary">
            {t(`plan.${seller.plan}`)}
          </span>
          <div className="ml-auto flex shrink-0 gap-2">
            <HelpLink className="hidden sm:inline-flex" />
            <form action={toggleLang}>
              <Button variant="secondary" className="px-3">
                {t("language.switch")}
              </Button>
            </form>
          </div>
        </header>
        <main className="mx-auto flex max-w-6xl flex-col gap-4 p-4 pb-28 lg:p-6">{children}</main>
      </div>
      <Tabs place="bottom" />
    </div>
  );
}
