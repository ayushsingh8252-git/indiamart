import { CircleCheck, Inbox, SearchX } from "lucide-react";
import Link from "next/link";

import { Filters } from "@/components/filters";
import { LeadList } from "@/components/lead-list";
import { Card } from "@/components/page";
import { Pager, readPage } from "@/components/pager";
import { Search } from "@/components/search";
import { buttonVariants } from "@/components/ui/button";
import { getLeads, getNumbers } from "@/lib/api";
import { getTranslator, titled, type MessageKey } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export const generateMetadata = titled("nav.leads");

type Params = { filter?: string; sort?: string; page?: string; q?: string };

async function Empty({
  show,
  anyLeads,
}: {
  show: "search" | "untouched" | "all";
  anyLeads: boolean;
}) {
  const t = await getTranslator();
  const Icon = !anyLeads ? Inbox : { search: SearchX, untouched: CircleCheck, all: Inbox }[show];
  const [title, body] = (
    !anyLeads
      ? ["dashboard.empty.title", "dashboard.empty.body"]
      : {
          search: ["leads.search.none", "leads.search.none.body"],
          untouched: ["untouched.none.title", "untouched.none.body"],
          all: ["leads.none.title", null],
        }[show]
  ) as [MessageKey, MessageKey | null];
  return (
    <Card>
      <Icon
        aria-hidden
        strokeWidth={1.25}
        className={cn(
          "mx-auto size-16",
          anyLeads && show === "untouched" ? "text-success" : "text-primary",
        )}
      />
      <h2 className="text-center text-lg font-bold">{t(title)}</h2>
      {body && <p className="text-center text-muted-foreground">{t(body)}</p>}
      <Link href={anyLeads ? "/leads" : "/onboarding/im"} className={buttonVariants()}>
        {t(anyLeads ? "leads.all" : "dashboard.empty.fix")}
      </Link>
    </Card>
  );
}

export default async function LeadsPage({ searchParams }: { searchParams: Promise<Params> }) {
  const search = await searchParams;
  const q = String(search.q ?? "")
    .trim()
    .slice(0, 100);
  // One choice instead of a filter and an order: a search looks through everything
  const show = q
    ? "search"
    : search.filter === "untouched"
      ? "untouched"
      : search.sort === "newest"
        ? "newest"
        : "best";
  const page = readPage(search.page);
  const query = new URLSearchParams({
    untouched: String(show === "untouched"),
    sort: show === "newest" ? "newest" : "score",
    page: String(page),
    q,
  });
  const [t, numbers, { leads, total, pages }] = await Promise.all([
    getTranslator(),
    getNumbers(),
    getLeads(query),
  ]);
  const own = {
    search: { q },
    untouched: { filter: "untouched" },
    newest: { sort: "newest" },
    best: {},
  };
  const link = (to: number) =>
    `/leads?${new URLSearchParams({ ...own[show], page: String(to) } as Record<string, string>)}`;

  return (
    <>
      <h1 className="text-2xl font-bold">{t("leads.title")}</h1>
      {numbers.total > 0 && (
        <div className="flex flex-col gap-3 lg:flex-row-reverse lg:items-center lg:justify-between">
          <div className="lg:w-96">
            <Search value={q} />
          </div>
          {q ? (
            <p role="status" className="font-medium">
              {t("leads.found").replace("{count}", String(total))}
            </p>
          ) : (
            <Filters
              current={show}
              choices={[
                { value: "best", label: t("leads.sort.score"), href: "/leads" },
                {
                  value: "untouched",
                  label: t("leads.untouched"),
                  href: "/leads?filter=untouched",
                  count: numbers.untouched,
                },
                { value: "newest", label: t("leads.sort.newest"), href: "/leads?sort=newest" },
              ]}
            />
          )}
        </div>
      )}
      {leads.length > 0 ? (
        <LeadList leads={leads} />
      ) : (
        <Empty
          show={show === "search" || (show === "untouched" && page === 1) ? show : "all"}
          anyLeads={numbers.total > 0}
        />
      )}
      {leads.length > 0 && <Pager page={page} pages={pages} link={link} />}
    </>
  );
}
