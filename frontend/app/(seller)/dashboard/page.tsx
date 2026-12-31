import {
  CircleCheck,
  Inbox,
  IndianRupee,
  MessageSquareReply,
  Timer,
  TriangleAlert,
} from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { LeadList } from "@/components/lead-list";
import { Card } from "@/components/page";
import { buttonVariants } from "@/components/ui/button";
import { getLeads, getNumbers, type Numbers } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { cn, rupees } from "@/lib/utils";

type Search = { filter?: string; sort?: string; page?: string };

function Tile({ label, icon, children }: { label: string; icon?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col justify-between gap-2 rounded-lg border border-border bg-background p-4 shadow-sm">
      <dt className="flex items-start gap-2 text-muted-foreground">
        {icon}
        {label}
      </dt>
      <dd>{children}</dd>
    </div>
  );
}

async function NumberTiles({ numbers }: { numbers: Numbers }) {
  const t = await getTranslator();
  const { received, touched_quickly, replies, quotes, money } = numbers;
  const icon = "mt-0.5 size-5 shrink-0 text-primary";
  const big = "text-3xl font-bold lg:text-4xl";
  return (
    <>
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        <div className="col-span-full flex flex-col gap-1 rounded-lg border-2 border-success bg-background p-4 shadow-sm">
          <dt className="flex items-start gap-2 text-lg font-medium">
            <IndianRupee aria-hidden className="mt-0.5 size-6 shrink-0 text-success" />
            {t("numbers.recovered")}
          </dt>
          <dd>
            <span className="block text-4xl font-bold text-success sm:text-5xl">
              {rupees(money.recovered)}
            </span>
            <span className="text-muted-foreground">
              {t(money.invoices ? "numbers.recovered.how" : "numbers.recovered.none")}
            </span>
          </dd>
        </div>
        <Tile label={t("numbers.received")} icon={<Inbox aria-hidden className={icon} />}>
          <span className={big}>{received}</span>
        </Tile>
        <Tile label={t("numbers.quick")} icon={<Timer aria-hidden className={icon} />}>
          <span className={big}>
            {received ? `${Math.round((touched_quickly / received) * 100)}%` : "–"}
          </span>
          <span className="block text-muted-foreground">
            {t("numbers.quick.detail")
              .replace("{count}", String(touched_quickly))
              .replace("{total}", String(received))}
          </span>
        </Tile>
        <div className="col-span-2 grid lg:col-span-1">
          <Tile
            label={t("numbers.replies")}
            icon={<MessageSquareReply aria-hidden className={icon} />}
          >
            <span className={big}>{replies}</span>
          </Tile>
        </div>
      </dl>
      <dl className="grid gap-3 lg:grid-cols-[2fr_1fr]">
        <Tile label={t("numbers.quotes")}>
          {quotes.sent > 0 ? (
            <ul className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {(["sent", "chased", "replied", "won"] as const).map((key) => (
                <li key={key}>
                  <span className="text-2xl font-bold">{quotes[key]}</span>{" "}
                  {t(`numbers.quotes.${key}`)}
                </li>
              ))}
            </ul>
          ) : (
            <Link
              href="/quotes/new"
              className="inline-flex min-h-11 items-center font-medium text-primary underline"
            >
              {t("numbers.quotes.none")}
            </Link>
          )}
        </Tile>
        <Tile label={t("numbers.overdue")}>
          <span className="block">
            <span className="text-2xl font-bold">{rupees(money.overdue)}</span>{" "}
            {t("numbers.overdue.open")}
          </span>
          <span className="block">
            <span className="text-2xl font-bold">{rupees(money.overdue_paid)}</span>{" "}
            {t("numbers.overdue.paid")}
          </span>
        </Tile>
      </dl>
    </>
  );
}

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
      <h3 className="text-center text-lg font-bold">{t(title)}</h3>
      {(!anyLeads || untouched) && (
        <p className="text-center text-muted-foreground">
          {t(anyLeads ? "untouched.none.body" : "dashboard.empty.body")}
        </p>
      )}
      <Link href={anyLeads ? "/dashboard" : "/onboarding/im"} className={buttonVariants()}>
        {t(anyLeads ? "leads.all" : "dashboard.empty.fix")}
      </Link>
    </Card>
  );
}

export default async function DashboardPage({ searchParams }: { searchParams: Promise<Search> }) {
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
    return params.size ? `/dashboard?${params}` : "/dashboard";
  };
  const tab = (active: boolean) =>
    cn(buttonVariants({ variant: active ? "default" : "secondary" }), "px-3 text-center");

  return (
    <>
      <h1 className="sr-only">{t("nav.leads")}</h1>
      {numbers.total > 0 && <NumberTiles numbers={numbers} />}
      {numbers.untouched > 0 && !untouched && (
        <section className="flex flex-col gap-3 rounded-lg border-2 border-accent bg-accent/10 p-4 sm:flex-row sm:items-center">
          <TriangleAlert aria-hidden className="hidden size-6 shrink-0 text-accent sm:block" />
          <div className="flex-1">
            <h2 className="text-lg font-bold">
              {t("untouched.title").replace("{count}", String(numbers.untouched))}
            </h2>
            <p>{t("untouched.body")}</p>
          </div>
          <Link href="/dashboard?filter=untouched" className={buttonVariants()}>
            {t("untouched.show")}
          </Link>
        </section>
      )}
      {numbers.total > 0 && (
        <div className="flex flex-col gap-3">
          <h2 className="text-2xl font-bold">{t("leads.title")}</h2>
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
