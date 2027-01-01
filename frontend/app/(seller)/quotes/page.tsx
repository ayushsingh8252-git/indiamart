import { FilePlus, FileText } from "lucide-react";
import Link from "next/link";

import { changeQuote } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { CallLink } from "@/components/contact-links";
import { Filters } from "@/components/filters";
import { Card } from "@/components/page";
import { Pager, readPage } from "@/components/pager";
import { Pill } from "@/components/pill";
import { Avatar, Row, RowButtons, RowTitle } from "@/components/row";
import { Found, readSearch, Search } from "@/components/search";
import { buttonVariants } from "@/components/ui/button";
import { getQuotes, type QuoteRow } from "@/lib/api";
import { dateTime, timeAgo } from "@/lib/dates";
import { getLang, getTranslator, titled } from "@/lib/i18n";
import { QUOTE_FILTERS } from "@/lib/options";
import { cn, rupees } from "@/lib/utils";

export const generateMetadata = titled("nav.quotes");

async function QuoteCard({ quote }: { quote: QuoteRow }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  const { lead, status } = quote;
  const open = status !== "won" && status !== "lost";
  return (
    <Row data-quote={status}>
      <div className="flex min-w-0 flex-1 gap-3">
        <Avatar name={lead.buyer_name} />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className="flex items-baseline justify-between gap-3">
            <RowTitle href={`/quotes/${quote.id}`}>{lead.buyer_name ?? t("lead.no_name")}</RowTitle>
            {quote.amount !== null && (
              <strong className="shrink-0 text-lg">{rupees(quote.amount)}</strong>
            )}
          </div>
          {lead.product_asked && <p className="break-words">{lead.product_asked}</p>}
          <p className="text-muted-foreground">
            {quote.quote_number && `${t("quote.name")} ${quote.quote_number} · `}
            {timeAgo(quote.sent_at, lang)}
          </p>
          {quote.next_reminder && (
            <p className="text-muted-foreground">
              {t("reminder.next")}: {dateTime(quote.next_reminder, lang)}
            </p>
          )}
          <div className="mt-0.5">
            <Pill tone={status === "won" || (open && status !== "sent") ? "good" : "plain"}>
              {t(`quote.status.${status}`)}
            </Pill>
          </div>
        </div>
      </div>
      {open ? (
        <RowButtons>
          {lead.buyer_phone ? <CallLink id={lead.id} phone={lead.buyer_phone} /> : <span />}
          <ActionForm action={changeQuote} submit="lead.won" variant="secondary">
            <input type="hidden" name="id" value={quote.id} />
            <input type="hidden" name="do" value="won" />
          </ActionForm>
        </RowButtons>
      ) : (
        // Keeps the amounts of all rows in one line
        <span className="hidden w-80 shrink-0 lg:block" />
      )}
    </Row>
  );
}

export default async function QuotesPage({
  searchParams,
}: {
  searchParams: Promise<{ show?: string; page?: string; q?: string }>;
}) {
  const search = await searchParams;
  const q = readSearch(search.q);
  // A search looks through all of them, whatever was chosen before
  const show = (!q && QUOTE_FILTERS.find((f) => f === search.show)) || "all";
  const page = readPage(search.page);
  const [t, { quotes, total, pages }] = await Promise.all([
    getTranslator(),
    getQuotes(show, page, q),
  ]);
  const link = (to: number) =>
    `/quotes?${new URLSearchParams({ ...(q ? { q } : { show }), page: String(to) })}`;
  const none = !q && show === "all" && total === 0;
  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-2xl font-bold">{t("nav.quotes")}</h1>
        {!none && (
          <Link href="/quotes/new" className={cn(buttonVariants(), "px-3")}>
            <FilePlus aria-hidden className="size-5" />
            {t("nav.quote")}
          </Link>
        )}
      </div>
      {!none && <Search page="/quotes" hint="quotes.search" value={q} />}
      {q ? (
        <Found total={total} page="/quotes" all="quotes.all" />
      ) : (
        !none && (
          <Filters
            current={show}
            choices={QUOTE_FILTERS.map((value) => ({
              value,
              label: t(`quotes.show.${value}`),
              href: value === "all" ? "/quotes" : `/quotes?show=${value}`,
            }))}
          />
        )
      )}
      {quotes.length > 0 ? (
        <ul className="flex flex-col gap-3">
          {quotes.map((quote) => (
            <QuoteCard key={quote.id} quote={quote} />
          ))}
        </ul>
      ) : q && total === 0 ? null : (
        <Card>
          <FileText aria-hidden strokeWidth={1.25} className="mx-auto size-16 text-primary" />
          <h2 className="text-center text-lg font-bold">
            {t(none ? "quotes.none.title" : "leads.none.title")}
          </h2>
          {none && (
            <>
              <p className="text-center text-muted-foreground">{t("quotes.none.body")}</p>
              <Link href="/quotes/new" className={buttonVariants()}>
                {t("numbers.quotes.none")}
              </Link>
            </>
          )}
        </Card>
      )}
      <Pager page={page} pages={pages} link={link} />
    </>
  );
}
