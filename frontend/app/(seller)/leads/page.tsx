import { CircleCheck, Inbox } from "lucide-react";
import Link from "next/link";

import { LeadList } from "@/components/lead-list";
import { Card } from "@/components/page";
import { buttonVariants } from "@/components/ui/button";
import { getLeads, getNumbers } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { cn } from "@/lib/utils";

type Search = { filter?: string; sort?: string; page?: string };

async function Empty({ untouched, anyLeads }: { untouched: boolean; anyLeads: boolean }) {
  const t = await getTranslator();
  const Icon = untouched ? CircleCheck : Inbox;
  const title = !anyLeads
    ? "dashboard.empty.title"
    : untouched
      ? "untouched.none.title"
      : "leads.none.title";
  return (
    <Card>
      <Icon
        aria-hidden
        strokeWidth={1.25}
        className={cn("mx-auto size-16", untouched ? "text-success" : "text-primary")}
      />
      <h2 className="text-center text-lg font-bold">{t(title)}</h2>
      {(!anyLeads || untouched) && (
        <p className="text-center text-muted-foreground">
          {t(anyLeads ? "untouched.none.body" : "dashboard.empty.body")}
        </p>
      )}
      <Link href={anyLeads ? "/leads" : "/onboarding/im"} className={buttonVariants()}>
        {t(anyLeads ? "leads.all" : "dashboard.empty.fix")}
      </Link>
    </Card>
  );
}

export default async function LeadsPage({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const untouched = search.filter === "untouched";
  const newest = search.sort === "newest";
  const page = Math.min(Math.max(Math.trunc(Number(search.page)) || 1, 1), 10_000);
  const query = new URLSearchParams({
    untouched: String(untouched),
    sort: newest ? "newest" : "score",
    page: String(page),
  });
  const [t, numbers, { leads, pages }] = await Promise.all([
    getTranslator(),
    getNumbers(),
    getLeads(query),
  ]);

  const link = (change: Search) => {
    const next = {
      ...(untouched && { filter: "untouched" }),
      ...(newest && { sort: "newest" }),
      ...change,
    };
    const params = new URLSearchParams(Object.entries(next).filter(([, value]) => value));
    return params.size ? `/leads?${params}` : "/leads";
  };
  const tab = (active: boolean) =>
    cn(buttonVariants({ variant: active ? "default" : "secondary" }), "px-3 text-center");

  return (
    <>
      <h1 className="text-2xl font-bold">{t("leads.title")}</h1>
      {numbers.total > 0 && (
        <div className="flex flex-col gap-3 lg:flex-row lg:justify-between">
          <div className="grid grid-cols-2 gap-2">
            <Link
              href={link({ filter: undefined })}
              aria-current={untouched ? undefined : "true"}
              className={tab(!untouched)}
            >
              {t("leads.all")}
            </Link>
            <Link
              href={link({ filter: "untouched" })}
              aria-current={untouched ? "true" : undefined}
              className={tab(untouched)}
            >
              {t("leads.untouched")}
            </Link>
          </div>
          <div className="flex flex-wrap items-center gap-x-4">
            <span className="text-muted-foreground">{t("leads.sort")}:</span>
            {([undefined, "newest"] as const).map((sort) => {
              const active = newest === (sort === "newest");
              return (
                <Link
                  key={sort ?? "score"}
                  href={link({ sort })}
                  aria-current={active ? "true" : undefined}
                  className={cn(
                    "inline-flex min-h-11 items-center",
                    active ? "font-bold" : "text-primary underline",
                  )}
                >
                  {t(`leads.sort.${sort ?? "score"}`)}
                </Link>
              );
            })}
          </div>
        </div>
      )}
      {leads.length > 0 ? (
        <LeadList leads={leads} />
      ) : (
        <Empty untouched={untouched && page === 1} anyLeads={numbers.total > 0} />
      )}
      {pages > 1 && leads.length > 0 && (
        <nav className="flex items-center justify-between gap-2">
          {page > 1 ? (
            <Link
              href={link({ page: String(page - 1) })}
              className={buttonVariants({ variant: "secondary" })}
            >
              {t("leads.previous")}
            </Link>
          ) : (
            <span />
          )}
          <span>
            {t("leads.pages").replace("{page}", String(page)).replace("{pages}", String(pages))}
          </span>
          {page < pages ? (
            <Link
              href={link({ page: String(page + 1) })}
              className={buttonVariants({ variant: "secondary" })}
            >
              {t("leads.next")}
            </Link>
          ) : (
            <span />
          )}
        </nav>
      )}
    </>
  );
}
