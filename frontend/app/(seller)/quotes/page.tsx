import { FilePlus, FileText } from "lucide-react";
import Link from "next/link";

import { changeQuote } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { CallLink } from "@/components/contact-links";
import { Filters } from "@/components/filters";
import { Card } from "@/components/page";
import { Pager, readPage } from "@/components/pager";
import { buttonVariants } from "@/components/ui/button";
import { getQuotes, type QuoteRow } from "@/lib/api";
import { dateTime, timeAgo } from "@/lib/dates";
import { getLang, getTranslator } from "@/lib/i18n";
import { QUOTE_FILTERS } from "@/lib/options";
import { cn, rupees } from "@/lib/utils";

async function QuoteCard({ quote }: { quote: QuoteRow }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  const { lead, status } = quote;
  const open = status !== "won" && status !== "lost";
  return (
    <li
      data-quote={status}
      className="grid gap-3 rounded-lg border border-border bg-background p-4 shadow-sm lg:grid-cols-[minmax(0,1fr)_20rem] lg:items-center lg:gap-6"
    >
      <div className="flex min-w-0 flex-col gap-1">
        <div className="flex items-center justify-between gap-3">
          <Link
            href={`/quotes/${quote.id}`}
            className="flex min-h-11 min-w-0 items-center text-lg font-bold text-primary underline underline-offset-4"
          >
            <span className="min-w-0 break-words">{lead.buyer_name ?? t("lead.no_name")}</span>
          </Link>
          <span
            className={cn(
              "shrink-0 rounded-lg border px-2.5 py-1",
              status === "won" || (open && status !== "sent")
                ? "border-success bg-success/10 font-medium"
                : "border-border",
            )}
          >
            {t(`quote.status.${status}`)}
          </span>
        </div>
        <p className="break-words">
          {quote.amount !== null && (
            <>
              <strong className="text-xl">{rupees(quote.amount)}</strong> ·{" "}
            </>
          )}
          {lead.product_asked}
        </p>
        <p className="text-muted-foreground">
          {quote.quote_number && `${t("quote.name")} ${quote.quote_number} · `}
          {timeAgo(quote.sent_at, lang)}
        </p>
        {quote.next_reminder && (
          <p className="text-muted-foreground">
            {t("reminder.next")}: {dateTime(quote.next_reminder, lang)}
          </p>
        )}
      </div>
      {open && (
        <div className="grid grid-cols-2 items-end gap-2">
          {lead.buyer_phone ? <CallLink id={lead.id} phone={lead.buyer_phone} /> : <span />}
          <ActionForm action={changeQuote} submit="lead.won" variant="secondary">
            <input type="hidden" name="id" value={quote.id} />
            <input type="hidden" name="do" value="won" />
          </ActionForm>
        </div>
      )}
    </li>
  );
}

export default async function QuotesPage({
  searchParams,
}: {
  searchParams: Promise<{ show?: string; page?: string }>;
}) {
  const search = await searchParams;
  const show = QUOTE_FILTERS.find((f) => f === search.show) ?? "all";
  const page = readPage(search.page);
  const [t, { quotes, total, pages }] = await Promise.all([getTranslator(), getQuotes(show, page)]);
  const link = (to: number) => `/quotes?show=${show}&page=${to}`;
  const none = show === "all" && total === 0;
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
      {!none && (
        <Filters
          current={show}
          choices={QUOTE_FILTERS.map((value) => ({
            value,
            label: t(`quotes.show.${value}`),
            href: value === "all" ? "/quotes" : `/quotes?show=${value}`,
          }))}
        />
      )}
      {quotes.length > 0 ? (
        <ul className="flex flex-col gap-3">
          {quotes.map((quote) => (
            <QuoteCard key={quote.id} quote={quote} />
          ))}
        </ul>
      ) : (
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
