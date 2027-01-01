import { FileText, IndianRupee, MessageCircle } from "lucide-react";
import Link from "next/link";

import { toggleLang } from "@/app/actions";
import { Footer } from "@/components/footer";
import { Logo } from "@/components/logo";
import { Card } from "@/components/page";
import { Button, buttonVariants } from "@/components/ui/button";
import { redirectIfLoggedIn } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { STEPS } from "@/lib/options";
import { cn } from "@/lib/utils";

const CARDS = [
  { name: "leads", Icon: MessageCircle },
  { name: "quotes", Icon: FileText },
  { name: "payments", Icon: IndianRupee },
] as const;
// The example: 40 leads, of which 17 were never answered
const LEADS = 40;
const MISSED = 17;

export default async function Home() {
  await redirectIfLoggedIn();
  const t = await getTranslator();
  const start = (
    <Link href="/signup" className={cn(buttonVariants(), "w-full text-lg sm:w-auto sm:px-10")}>
      {t("landing.start")}
    </Link>
  );
  return (
    <>
      <header className="flex items-center gap-2 border-b border-border bg-background px-4 py-2 lg:px-8">
        <span className="mr-auto flex">
          <Logo name={t("app.name")} />
        </span>
        <form action={toggleLang}>
          <Button variant="secondary" className="px-2.5 whitespace-nowrap sm:px-3">
            {t("language.switch")}
          </Button>
        </form>
        <Link href="/login" className={cn(buttonVariants({ variant: "secondary" }), "px-2.5 whitespace-nowrap sm:px-3")}>
          {t("landing.login")}
        </Link>
      </header>
      <main className="mx-auto flex max-w-5xl flex-col gap-10 p-4 pt-8 lg:pt-14">
        <section className="grid items-center gap-8 lg:grid-cols-2">
          <div className="flex flex-col gap-5">
            <h1 className="text-3xl font-bold text-balance lg:text-5xl lg:leading-tight">
              {t("landing.hero.paid")}{" "}
              <span className="underline decoration-accent decoration-4 underline-offset-4">
                {t("landing.hero.missed")}
              </span>{" "}
              <span className="text-primary">{t("landing.hero.fix")}</span>
            </h1>
            <p className="text-lg">{t("landing.intro")}</p>
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
              {start}
              <span className="text-center text-muted-foreground">{t("landing.minutes")}</span>
            </div>
          </div>
          <figure className="rounded-lg border border-border bg-background p-5 shadow-sm">
            <p className="mb-4 text-muted-foreground">{t("landing.example")}</p>
            <div aria-hidden className="grid grid-cols-10 gap-2">
              {Array.from({ length: LEADS }, (_, i) => (
                <span
                  key={i}
                  className={cn(
                    "aspect-square rounded-full",
                    i < LEADS - MISSED ? "bg-primary" : "border-4 border-accent",
                  )}
                />
              ))}
            </div>
            <figcaption className="mt-4 flex flex-wrap gap-x-6 gap-y-2">
              <span className="flex items-center gap-2">
                <span aria-hidden className="size-4 rounded-full bg-primary" />
                {t("landing.example.answered")}
              </span>
              <span className="flex items-center gap-2 font-bold">
                <span aria-hidden className="size-4 rounded-full border-4 border-accent" />
                {t("landing.example.missed")}
              </span>
            </figcaption>
          </figure>
        </section>
        <section className="grid gap-4 md:grid-cols-3">
          {CARDS.map(({ name, Icon }) => (
            <Card key={name}>
              <span
                aria-hidden
                className="flex size-12 items-center justify-center rounded-full bg-primary/10 text-primary"
              >
                <Icon className="size-6" />
              </span>
              <h2 className="text-xl font-bold">{t(`landing.${name}.title`)}</h2>
              <p>{t(`landing.${name}.body`)}</p>
            </Card>
          ))}
        </section>
        <section className="flex flex-col gap-4">
          <h2 className="text-2xl font-bold">{t("landing.start.title")}</h2>
          <ol className="grid gap-4 md:grid-cols-3">
            {STEPS.map((step, i) => (
              <li key={step} className="flex items-center gap-3 text-lg">
                <span
                  aria-hidden
                  className="flex size-11 shrink-0 items-center justify-center rounded-full bg-primary font-bold text-white"
                >
                  {i + 1}
                </span>
                {t(`landing.start.${step}`)}
              </li>
            ))}
          </ol>
        </section>
        <section className="flex flex-col items-center gap-4 text-center">
          <h2 className="text-2xl font-bold">{t("landing.end")}</h2>
          {start}
          <p className="text-muted-foreground">{t("landing.works_with")}</p>
        </section>
      </main>
      <Footer />
    </>
  );
}
