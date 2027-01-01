import type { Metadata } from "next";
import Link from "next/link";

import { Card, Page } from "@/components/page";
import { getLegal, getSeller, homeFor } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";

const SECTIONS = [
  "who", "seller", "buyer", "why", "helpers", "time", "delete", "stop", "rights", "safety",
  "cookies", "changes",
] as const;
const PLACES = { name: "privacy.place.name", address: "privacy.place.address", email: "privacy.place.email" } as const;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslator();
  return { title: `${t("privacy.title")} - ${t("app.name")}` };
}

export default async function PrivacyPage() {
  const [t, legal, seller] = await Promise.all([getTranslator(), getLegal(), getSeller()]);
  const missing = !legal.name || !legal.address || !legal.email;

  /** Puts the business details into a text. Missing ones stand out, so they are not overlooked. */
  function fill(line: string) {
    return line
      .split(/(\{\w+\})/)
      .map((part, i) => {
        const name = /^\{(\w+)\}$/.exec(part)?.[1];
        if (name === "days") return legal.days;
        if (name !== "name" && name !== "address" && name !== "email") return part;
        if (!legal[name]) {
          return (
            <mark key={i} className="rounded bg-accent/20 px-1">
              [{t(PLACES[name])}]
            </mark>
          );
        }
        return name === "email" ? (
          <a key={i} href={`mailto:${legal.email}`} className="text-primary underline">
            {legal.email}
          </a>
        ) : (
          legal[name]
        );
      });
  }

  return (
    <Page wide>
      <Link
        href={seller ? homeFor(seller) : "/"}
        className="inline-flex min-h-11 items-center self-start font-medium text-primary underline"
      >
        {t(seller ? "onboarding.home" : "not_found.fix")}
      </Link>
      <h1 className="text-2xl font-bold">{t("privacy.title")}</h1>
      {missing && (
        <p data-draft className="rounded-lg border-2 border-accent bg-accent/10 p-4">
          {t("privacy.draft")}
        </p>
      )}
      <p className="text-lg">{t("privacy.short")}</p>
      <Card>
        {SECTIONS.map((section) => (
          <section key={section} id={section} className="flex flex-col gap-2">
            <h2 className="text-lg font-bold">{t(`privacy.${section}.title`)}</h2>
            {t(`privacy.${section}.body`)
              .split("\n")
              .map((line) => (
                <p key={line} data-line className="break-words">
                  {fill(line)}
                </p>
              ))}
          </section>
        ))}
      </Card>
      <p className="text-muted-foreground">{t("privacy.updated")}</p>
    </Page>
  );
}
