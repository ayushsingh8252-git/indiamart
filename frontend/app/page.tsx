import { CircleAlert, CircleCheck } from "lucide-react";

import { toggleLang } from "@/app/actions";
import { Button } from "@/components/ui/button";
import { getTranslator } from "@/lib/i18n";

async function isApiUp(): Promise<boolean> {
  try {
    const url = `${process.env.API_INTERNAL_URL ?? "http://localhost:8000"}/health`;
    return (await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(5000) })).ok;
  } catch {
    return false;
  }
}

export default async function Home() {
  const t = await getTranslator();
  const up = await isApiUp();
  const Icon = up ? CircleCheck : CircleAlert;

  return (
    <>
      <header className="flex items-center justify-between border-b border-border bg-background px-4 py-2">
        <span className="text-xl font-bold text-primary">{t("app.name")}</span>
        <form action={toggleLang}>
          <Button variant="secondary">{t("language.switch")}</Button>
        </form>
      </header>
      <main className="mx-auto max-w-md p-4">
        <section
          data-status={up ? "ok" : "error"}
          className="mt-6 rounded-lg border border-border bg-background p-6 shadow-sm"
        >
          <Icon aria-hidden className={`size-6 ${up ? "text-success" : "text-destructive"}`} />
          <h1 className="mt-3 text-2xl font-bold">
            {t(up ? "status.ok.title" : "status.error.title")}
          </h1>
          <p className="mt-2 text-muted-foreground">
            {t(up ? "status.ok.body" : "status.error.body")}
          </p>
          {!up && (
            <form className="mt-5">
              <Button className="w-full">{t("status.retry")}</Button>
            </form>
          )}
        </section>
      </main>
    </>
  );
}
