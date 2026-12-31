import { IndianRupee } from "lucide-react";
import Link from "next/link";

import { changeInvoice } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { CallLink } from "@/components/contact-links";
import { Filters } from "@/components/filters";
import { OneTapInvoice } from "@/components/one-tap-invoice";
import { Card } from "@/components/page";
import { Pager, readPage } from "@/components/pager";
import { buttonVariants } from "@/components/ui/button";
import { getInvoices, getSuggested, type InvoiceRow } from "@/lib/api";
import { dateTime, dayOnly } from "@/lib/dates";
import { getLang, getTranslator } from "@/lib/i18n";
import { INVOICE_FILTERS } from "@/lib/options";
import { cn, rupees } from "@/lib/utils";

async function InvoiceCard({ invoice }: { invoice: InvoiceRow }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  const { lead, status, days_late: late } = invoice;
  const label =
    late > 0 && status === "unpaid"
      ? t(late === 1 ? "payments.late.one" : "payments.late").replace("{days}", String(late))
      : t(`invoice.status.${status}`);
  return (
    <li
      data-invoice={invoice.invoice_number}
      className="grid gap-3 rounded-lg border border-border bg-background p-4 shadow-sm lg:grid-cols-[minmax(0,1fr)_20rem] lg:items-center lg:gap-6"
    >
      <div className="flex min-w-0 flex-col gap-1">
        <div className="flex items-center justify-between gap-3">
          <Link
            href={`/payments/${invoice.id}`}
            className="flex min-h-11 min-w-0 items-center text-lg font-bold text-primary underline underline-offset-4"
          >
            <span className="min-w-0 break-words">{lead.buyer_name ?? t("lead.no_name")}</span>
          </Link>
          <span
            className={cn(
              "shrink-0 rounded-lg border-2 border-border px-2 font-medium",
              status === "paid" && "border-success bg-success/10",
              (late > 0 || status === "disputed") && "border-accent bg-accent/10",
            )}
          >
            {label}
          </span>
        </div>
        <p>
          <strong className="text-xl">{rupees(invoice.amount)}</strong> · {t("invoice.name")}{" "}
          {invoice.invoice_number}
        </p>
        <p className="text-muted-foreground">
          {t("invoice.due")}: {dayOnly(invoice.due_date, lang)}
        </p>
        {invoice.next_reminder && (
          <p className="text-muted-foreground">
            {t("reminder.next")}: {dateTime(invoice.next_reminder, lang)}
          </p>
        )}
      </div>
      {status !== "paid" && (
        <div className="grid grid-cols-2 items-end gap-2">
          {lead.buyer_phone ? <CallLink id={lead.id} phone={lead.buyer_phone} /> : <span />}
          <ActionForm action={changeInvoice} submit="task.received" variant="secondary">
            <input type="hidden" name="id" value={invoice.id} />
            <input type="hidden" name="do" value="paid" />
          </ActionForm>
        </div>
      )}
    </li>
  );
}

export default async function PaymentsPage({
  searchParams,
}: {
  searchParams: Promise<{ show?: string; page?: string }>;
}) {
  const search = await searchParams;
  const show = INVOICE_FILTERS.find((f) => f === search.show) ?? "all";
  const page = readPage(search.page);
  const [t, { invoices, total, pages }, suggested] = await Promise.all([
    getTranslator(),
    getInvoices(show, page),
    getSuggested(),
  ]);
  const none = show === "all" && total === 0;
  return (
    <>
      <h1 className="text-2xl font-bold">{t("nav.payments")}</h1>
      {show === "all" &&
        page === 1 &&
        suggested.map(({ quote_id, lead, invoice }) =>
          invoice.amount ? (
            <OneTapInvoice
              key={quote_id}
              quoteId={quote_id}
              invoice={invoice}
              buyer={lead.buyer_name ?? t("lead.no_name")}
            />
          ) : null,
        )}
      {!none && (
        <Filters
          current={show}
          choices={INVOICE_FILTERS.map((value) => ({
            value,
            label: t(`payments.show.${value}`),
            href: value === "all" ? "/payments" : `/payments?show=${value}`,
          }))}
        />
      )}
      {invoices.length > 0 ? (
        <ul className="flex flex-col gap-3">
          {invoices.map((invoice) => (
            <InvoiceCard key={invoice.id} invoice={invoice} />
          ))}
        </ul>
      ) : (
        <Card>
          <IndianRupee aria-hidden strokeWidth={1.25} className="mx-auto size-16 text-primary" />
          <h2 className="text-center text-lg font-bold">
            {t(none ? "payments.none.title" : "leads.none.title")}
          </h2>
          {none && (
            <>
              <p className="text-center text-muted-foreground">{t("payments.none.body")}</p>
              <Link href="/leads" className={buttonVariants()}>
                {t("payments.choose")}
              </Link>
            </>
          )}
        </Card>
      )}
      <Pager page={page} pages={pages} link={(to) => `/payments?show=${show}&page=${to}`} />
      {!none && (
        <p>
          {t("payments.other")}{" "}
          <Link
            href="/leads"
            className="inline-flex min-h-11 items-center font-medium text-primary underline"
          >
            {t("payments.choose")}
          </Link>
        </p>
      )}
    </>
  );
}
