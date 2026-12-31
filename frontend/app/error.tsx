"use client";

import { CircleAlert } from "lucide-react";

import { useT } from "@/components/i18n-provider";
import { Button } from "@/components/ui/button";

export default function ErrorPage() {
  const t = useT();
  return (
    <main className="mx-auto max-w-md p-4">
      <section
        role="alert"
        className="mt-6 rounded-lg border border-border bg-background p-6 shadow-sm"
      >
        <CircleAlert aria-hidden className="size-6 text-destructive" />
        <h1 className="mt-3 text-2xl font-bold">{t("error.page.title")}</h1>
        <p className="mt-2 text-muted-foreground">{t("error.connect")}</p>
        <Button className="mt-5 w-full" onClick={() => location.reload()}>
          {t("error.retry")}
        </Button>
      </section>
    </main>
  );
}
