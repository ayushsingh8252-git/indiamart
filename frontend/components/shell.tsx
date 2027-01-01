import { LogOut, MessageCircle, Package, PhoneOutgoing, Plug, UserRound } from "lucide-react";
import type { ReactNode } from "react";

import { logout, toggleLang } from "@/app/actions";
import { HelpLink } from "@/components/help-link";
import { Logo } from "@/components/logo";
import { MobileMenu } from "@/components/mobile-menu";
import { NavLink, navItem } from "@/components/nav-link";
import { Pill } from "@/components/pill";
import { Tabs } from "@/components/tabs";
import { Button } from "@/components/ui/button";
import type { Seller } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";

/** What a seller needs only now and then. */
async function SetUp() {
  const t = await getTranslator();
  return (
    <nav aria-label={t("nav.settings")} className="flex flex-col gap-1">
      <p className="px-3 pb-1 text-muted-foreground">{t("nav.settings")}</p>
      <NavLink href="/onboarding/im">
        <Plug aria-hidden className="size-5 shrink-0" />
        {t("onboarding.im.title")}
      </NavLink>
      <NavLink href="/onboarding/wa">
        <MessageCircle aria-hidden className="size-5 shrink-0" />
        {t("onboarding.wa.title")}
      </NavLink>
      <NavLink href="/onboarding/catalogue">
        <Package aria-hidden className="size-5 shrink-0" />
        {t("nav.products")}
      </NavLink>
      <NavLink href="/account">
        <UserRound aria-hidden className="size-5 shrink-0" />
        {t("account.title")}
      </NavLink>
      <form action={logout} className="mt-4 border-t border-border pt-4">
        <button className={navItem}>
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
      <a
        href="#page"
        className="sr-only z-40 rounded-lg bg-primary px-4 py-3 font-medium text-white focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        {t("nav.skip")}
      </a>
      <aside className="sticky top-0 hidden h-dvh w-64 shrink-0 overflow-y-auto border-r border-border bg-background p-4 lg:block">
        <div className="px-2 pb-6">
          <Logo name={t("app.name")} />
        </div>
        <Tabs place="side" />
        <div className="mt-4 border-t border-border pt-4">
          <SetUp />
        </div>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-10 flex items-center gap-2 border-b border-border bg-background px-4 py-2 lg:px-6">
          <MobileMenu>
            <NavLink href="/calls">
              <PhoneOutgoing aria-hidden className="size-5 shrink-0" />
              {t("nav.calls")}
            </NavLink>
            <SetUp />
            <HelpLink className="mt-4 w-full sm:hidden" />
          </MobileMenu>
          <span className="min-w-0 truncate font-bold">{seller.company_name}</span>
          <Pill tone="brand">{t(`plan.${seller.plan}`)}</Pill>
          <div className="ml-auto flex shrink-0 gap-2">
            <HelpLink className="hidden sm:inline-flex" />
            <form action={toggleLang}>
              <Button variant="secondary" className="px-3">
                {t("language.switch")}
              </Button>
            </form>
          </div>
        </header>
        <main id="page" className="mx-auto flex max-w-6xl flex-col gap-4 p-4 pb-28 lg:p-6">
          {children}
        </main>
      </div>
      <Tabs place="bottom" />
    </div>
  );
}
