import { IndianRupee } from "lucide-react";
import Link from "next/link";

import { changeInvoice } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { CallLink } from "@/components/contact-links";
import { Filters } from "@/components/filters";
import { OneTapInvoice } from "@/components/one-tap-invoice";
import { MoneyStrip } from "@/components/money-strip";
import { Card } from "@/components/page";
import { Pager, readPage } from "@/components/pager";
import { Pill } from "@/components/pill";
import { Avatar, Row, RowButtons, RowTitle } from "@/components/row";
import { Found, readSearch, Search } from "@/components/search";
import { buttonVariants } from "@/components/ui/button";
import { getInvoices, getNumbers, getSuggested, type InvoiceRow } from "@/lib/api";
import { dateTime, dayOnly } from "@/lib/dates";
import { getLang, getTranslator, titled } from "@/lib/i18n";
import { INVOICE_FILTERS } from "@/lib/options";
import { rupees } from "@/lib/utils";

export const generateMetadata = titled("nav.payments");

async function InvoiceCard({ invoice }: { invoice: InvoiceRow }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  const { lead, status, days_late: late } = invoice;
  const label =
    late > 0 && status === "unpaid"
      ? t(late === 1 ? "payments.late.one" : "payments.late").replace("{days}", String(late))
      : t(`invoice.status.${status}`);
  return (
    <Row data-invoice={invoice.invoice_number}>
      <div className="flex min-w-0 flex-1 gap-3">
        <Avatar name={lead.buyer_name} />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className="flex items-baseline justify-between gap-3">
            <RowTitle href={`/payments/${invoice.id}`}>
              {lead.buyer_name ?? t("lead.no_name")}
            </RowTitle>
            <strong className="shrink-0 text-lg">{rupees(invoice.amount)}</strong>
          </div>
          <p className="break-words text-muted-foreground">
            {t("invoice.name")} {invoice.invoice_number}
          </p>
          <p className="text-muted-foreground">
            {t("invoice.due")}: {dayOnly(invoice.due_date, lang)}
          </p>
          {invoice.next_reminder && (
            <p className="text-muted-foreground">
              {t("reminder.next")}: {dateTime(invoice.next_reminder, lang)}
            </p>
          )}
          <div className="mt-0.5">
            <Pill
              tone={
                status === "paid" ? "good" : late > 0 || status === "disputed" ? "warn" : "plain"
              }
            >
              {label}
            </Pill>
          </div>
        </div>
      </div>
      {status !== "paid" ? (
        <RowButtons>
          {lead.buyer_phone ? <CallLink id={lead.id} phone={lead.buyer_phone} /> : <span />}
          <ActionForm action={changeInvoice} submit="task.received" variant="secondary">
            <input type="hidden" name="id" value={invoice.id} />
            <input type="hidden" name="do" value="paid" />
          </ActionForm>
        </RowButtons>
      ) : (
        // Keeps the amounts of all rows in one line
        <span className="hidden w-80 shrink-0 lg:block" />
      )}
    </Row>
  );
}

export default async function PaymentsPage({
  searchParams,
}: {
  searchParams: Promise<{ show?: string; page?: string; q?: string }>;
}) {
  const search = await searchParams;
  const q = readSearch(search.q);
  // A search looks through all of them, whatever was chosen before
  const show = (!q && INVOICE_FILTERS.find((f) => f === search.show)) || "all";
  const page = readPage(search.page);
  const [t, { invoices, total, pages }, suggested, numbers] = await Promise.all([
    getTranslator(),
    getInvoices(show, page, q),
    getSuggested(),
    getNumbers(),
  ]);
  const none = !q && show === "all" && total === 0;
  return (
    <>
      <h1 className="text-2xl font-bold">{t("nav.payments")}</h1>
      {!none && !q && <MoneyStrip money={numbers.money} />}
      {!q &&
        show === "all" &&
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
      {!none && <Search page="/payments" hint="payments.search" value={q} />}
      {q ? (
        <Found total={total} page="/payments" all="payments.all" />
      ) : (
        !none && (
          <Filters
            current={show}
            choices={INVOICE_FILTERS.map((value) => ({
              value,
              label: t(`payments.show.${value}`),
              href: value === "all" ? "/payments" : `/payments?show=${value}`,
            }))}
          />
        )
      )}
      {invoices.length > 0 ? (
        <ul className="flex flex-col gap-3">
          {invoices.map((invoice) => (
            <InvoiceCard key={invoice.id} invoice={invoice} />
          ))}
        </ul>
      ) : q && total === 0 ? null : (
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
      <Pager
        page={page}
        pages={pages}
        link={(to) =>
          `/payments?${new URLSearchParams({ ...(q ? { q } : { show }), page: String(to) })}`
        }
      />
      {!none && !q && (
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
