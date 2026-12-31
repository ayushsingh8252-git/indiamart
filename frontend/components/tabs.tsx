"use client";

import { CalendarCheck, FileText, Inbox, IndianRupee, PhoneOutgoing } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { useT } from "@/components/i18n-provider";
import { cn } from "@/lib/utils";

const TABS = [
  { href: "/dashboard", label: "nav.today", Icon: CalendarCheck },
  { href: "/leads", label: "nav.leads", Icon: Inbox },
  { href: "/quotes", label: "nav.quotes", Icon: FileText },
  { href: "/payments", label: "nav.payments", Icon: IndianRupee },
] as const;
// On a phone this one is in the menu: five tabs would be too narrow to read
const CALLS = { href: "/calls", label: "nav.calls", Icon: PhoneOutgoing } as const;

/** The main pages: along the bottom on a phone, at the side on a computer. */
export function Tabs({ place }: { place: "bottom" | "side" }) {
  const t = useT();
  const path = usePathname();
  const bottom = place === "bottom";
  return (
    <nav
      aria-label={t("nav.main")}
      className={
        bottom
          ? "fixed inset-x-0 bottom-0 z-20 grid grid-cols-4 border-t border-border bg-background pb-[env(safe-area-inset-bottom)] lg:hidden"
          : "flex flex-col gap-1"
      }
    >
      {(bottom ? TABS : [...TABS, CALLS]).map(({ href, label, Icon }) => {
        const active = path === href || path.startsWith(`${href}/`);
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex items-center font-medium focus-visible:outline-2 focus-visible:outline-ring",
              bottom
                ? "min-h-16 flex-col justify-center gap-0.5 border-t-4 border-transparent px-1 text-center leading-tight"
                : "min-h-11 gap-3 rounded-lg px-3 hover:bg-secondary",
              active && (bottom ? "border-primary text-primary" : "bg-primary/10 text-primary"),
            )}
          >
            <Icon aria-hidden className={cn("shrink-0", bottom ? "size-6" : "size-5 text-primary")} />
            {t(label)}
          </Link>
        );
      })}
    </nav>
  );
}
