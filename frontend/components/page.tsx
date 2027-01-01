import type { ReactNode } from "react";

import { toggleLang } from "@/app/actions";
import { Button } from "@/components/ui/button";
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
        <span className="text-xl font-bold text-primary">{t("app.name")}</span>
        <form action={toggleLang}>
          <Button variant="secondary">{t("language.switch")}</Button>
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

export function Card({ children }: { children: ReactNode }) {
  return (
    <section className="flex flex-col gap-4 rounded-lg border border-border bg-background p-5 shadow-sm">
      {children}
    </section>
  );
}
