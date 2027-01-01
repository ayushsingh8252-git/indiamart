import Link from "next/link";
import type { ReactNode } from "react";

import { toggleLang } from "@/app/actions";
import { Logo } from "@/components/logo";
import { Shell } from "@/components/shell";
import { Button } from "@/components/ui/button";
import type { Seller } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export async function Page({
  children,
  wide,
  footer,
}: {
  children: ReactNode;
  wide?: boolean;
  footer?: ReactNode;
}) {
  const t = await getTranslator();
  return (
    <>
      <header className="flex items-center justify-between border-b border-border bg-background px-4 py-2">
        <Link href="/" className="inline-flex min-h-11 items-center">
          <Logo name={t("app.name")} />
        </Link>
        <form action={toggleLang}>
          <Button variant="secondary" className="px-3">
            {t("language.switch")}
          </Button>
        </form>
      </header>
      <main
        className={cn("mx-auto flex flex-col gap-4 p-4 pb-10", wide ? "max-w-4xl" : "max-w-md")}
      >
        {children}
      </main>
      {footer}
    </>
  );
}

/** Set-up pages: with the menu once the set-up is done, without it before that. */
export function SetUpPage({
  seller,
  footer,
  children,
}: {
  seller: Seller;
  footer?: ReactNode;
  children: ReactNode;
}) {
  if (seller.onboarding_step !== "done" || seller.deletes_on) {
    return <Page footer={footer}>{children}</Page>;
  }
  return (
    <Shell seller={seller}>
      <div className="flex w-full max-w-xl flex-col gap-4">
        {children}
        {footer}
      </div>
    </Shell>
  );
}

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <section
      className={cn(
        "flex flex-col gap-4 rounded-lg border border-border bg-background p-4 shadow-sm sm:p-5",
        className,
      )}
    >
      {children}
    </section>
  );
}
