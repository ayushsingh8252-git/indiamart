import { FileText } from "lucide-react";

import { addQuote, setQuoteAmount } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { Card } from "@/components/page";
import { PdfInput } from "@/components/pdf-input";
import { Field, Input } from "@/components/ui/field";
import type { LeadDetail, Quote } from "@/lib/api";
import { dateTime, dayOnly } from "@/lib/dates";
import { getLang, getTranslator } from "@/lib/i18n";
import { cn, rupees } from "@/lib/utils";

const summary = "min-h-11 cursor-pointer py-2.5 font-medium";

export async function QuoteItem({ quote }: { quote: Quote }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  const replaced = quote.lost_reason === "replaced";
  const amountForm = (
    <ActionForm action={setQuoteAmount} submit="quote.save_amount" variant="secondary">
      <input type="hidden" name="id" value={quote.id} />
      <Field label={t("quote.amount")}>
        <Input name="amount" inputMode="numeric" defaultValue={quote.amount ?? ""} required />
      </Field>
      <Field label={t("quote.valid_until")} hint={t("quote.valid_until.hint")}>
        <Input name="valid_until" type="date" defaultValue={quote.valid_until ?? ""} />
      </Field>
    </ActionForm>
  );
  return (
    <li className={cn("flex flex-col gap-2 py-4 first:pt-0", replaced && "text-muted-foreground")}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <span className="min-w-0 font-medium break-words">
          {t("quote.name")} {quote.quote_number}
        </span>
        {quote.amount !== null && (
          <span className={cn(!replaced && "text-xl font-bold")}>
            {rupees(quote.amount)}
          </span>
        )}
      </div>
      <p>{t(replaced ? "quote.status.replaced" : `quote.status.${quote.status}`)}</p>
      <p className="text-muted-foreground">
        {t("quote.sent_on")}: {dateTime(quote.sent_at, lang)}
      </p>
      {quote.valid_until && !replaced && (
        <p className="text-muted-foreground">
          {t("quote.valid_until")}: {dayOnly(quote.valid_until, lang)}
        </p>
      )}
      {quote.has_pdf && (
        <a
          href={`/quotes/${quote.id}/pdf`}
          target="_blank"
          rel="noreferrer"
          className="inline-flex min-h-11 items-center gap-2 self-start font-medium text-primary underline"
        >
          <FileText aria-hidden className="size-5" />
          {t("quote.open_pdf")}
        </a>
      )}
      {!replaced &&
        (quote.amount === null ? (
          <div className="flex flex-col gap-3 rounded-lg border-2 border-accent p-3">
            <p>{t("quote.no_amount")}</p>
            {amountForm}
          </div>
        ) : (
          <details>
            <summary className={summary}>{t("quote.change_amount")}</summary>
            <div className="mt-2">{amountForm}</div>
          </details>
        ))}
    </li>
  );
}

export async function Quotes({ lead }: { lead: LeadDetail }) {
  const t = await getTranslator();
  const closed = ["won", "lost", "spam"].includes(lead.status);
  const form = (
    <ActionForm action={addQuote} submit="quote.submit">
      <p className="text-muted-foreground">{t("quote.hint")}</p>
      <input type="hidden" name="lead_id" value={lead.id} />
      <Field label={t("quote.file")} hint={t("quote.file.hint")}>
        <PdfInput />
      </Field>
      <Field label={t("quote.amount")} hint={t("quote.amount.hint")}>
        <Input name="amount" inputMode="numeric" placeholder="59000" />
      </Field>
      <Field label={t("quote.number")} hint={t("onboarding.optional")}>
        <Input name="quote_number" maxLength={40} />
      </Field>
      <Field label={t("quote.valid_until")} hint={t("quote.valid_until.hint")}>
        <Input name="valid_until" type="date" />
      </Field>
    </ActionForm>
  );
  return (
    <div id="quotes" className="scroll-mt-20">
      <Card>
        <h2 className="text-lg font-bold">{t("quote.title")}</h2>
        {lead.quotes.length > 0 ? (
          <ul className="flex flex-col divide-y divide-border">
            {lead.quotes.map((quote) => (
              <QuoteItem key={quote.id} quote={quote} />
            ))}
          </ul>
        ) : (
          closed && <p className="text-muted-foreground">{t("quote.none")}</p>
        )}
        {!closed && (
          // A new key closes the form once the new quote is in the list
          <details
            key={lead.quotes[0]?.id ?? "first"}
            className="rounded-lg border border-border px-4 py-1"
          >
            <summary className={summary}>
              {t(lead.quotes.length ? "quote.add_new" : "quote.add")}
            </summary>
            <div className="mt-2 mb-4">{form}</div>
          </details>
        )}
      </Card>
    </div>
  );
}
