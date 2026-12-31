import { addInvoice, changeInvoice, sendReminder } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { Card } from "@/components/page";
import { Field, Input } from "@/components/ui/field";
import type { Invoice, LeadDetail } from "@/lib/api";
import { dayOnly, todayInIndia } from "@/lib/dates";
import { getLang, getTranslator, type MessageKey } from "@/lib/i18n";
import type { InvoiceAction } from "@/lib/options";
import { cn, rupees } from "@/lib/utils";

const summary = "min-h-11 cursor-pointer py-2.5 font-medium";

async function InvoiceItem({ invoice, planned }: { invoice: Invoice; planned: boolean }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  const { status } = invoice;
  const overdue = status === "unpaid" && invoice.due_date < todayInIndia();
  const id = <input type="hidden" name="id" value={invoice.id} />;
  const button = (action: InvoiceAction, submit: MessageKey, variant?: "secondary") => (
    <ActionForm key={action} action={changeInvoice} submit={submit} variant={variant}>
      {id}
      <input type="hidden" name="do" value={action} />
    </ActionForm>
  );
  return (
    <li className="flex flex-col gap-3 py-4 first:pt-0">
      <div>
        <div className="flex flex-wrap items-baseline justify-between gap-x-4">
          <span className="min-w-0 font-medium break-words">
            {t("invoice.name")} {invoice.invoice_number}
          </span>
          <span className="text-xl font-bold">{rupees(invoice.amount)}</span>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <span className="text-muted-foreground">
            {t("invoice.due")}: {dayOnly(invoice.due_date, lang)}
          </span>
          <span
            className={cn(
              "rounded-lg border-2 px-2 font-medium",
              status === "paid" && "border-success bg-success/10",
              (overdue || status === "disputed") && "border-accent bg-accent/10",
            )}
          >
            {t(`invoice.status.${overdue ? "overdue" : status}`)}
          </span>
        </div>
      </div>
      {status === "paid" && (
        <>
          <p>{t("invoice.paid.check")}</p>
          {button("unpaid", "invoice.undo", "secondary")}
        </>
      )}
      {status === "disputed" && (
        <>
          <p>{t("invoice.disputed.body")}</p>
          {button("paid", "invoice.mark_paid")}
          {button("unpaid", "invoice.restart", "secondary")}
        </>
      )}
      {status === "unpaid" && (
        <>
          {button("paid", "invoice.mark_paid")}
          {planned ? (
            <ActionForm action={sendReminder} submit="invoice.send" variant="secondary">
              {id}
            </ActionForm>
          ) : (
            <>
              <p>{t("invoice.stopped")}</p>
              {button("restart", "invoice.restart", "secondary")}
            </>
          )}
        </>
      )}
      {status !== "paid" && (
        <details>
          <summary className={summary}>{t("invoice.mistake")}</summary>
          <div className="mt-2">{button("delete", "invoice.delete", "secondary")}</div>
        </details>
      )}
    </li>
  );
}

export async function Invoices({ lead }: { lead: LeadDetail }) {
  const t = await getTranslator();
  const { invoices, followups } = lead;
  const closed = lead.status === "lost" || lead.status === "spam";
  if (closed && !invoices.length) return null;
  const quote = lead.quotes.find((q) => q.lost_reason !== "replaced");
  const planned = new Set(
    followups.filter((f) => f.status === "scheduled").map((f) => f.invoice_id),
  );
  return (
    <div id="payments" className="scroll-mt-20">
      <Card>
        <h2 className="text-lg font-bold">{t("invoice.title")}</h2>
        {invoices.length > 0 && (
          <ul className="flex flex-col divide-y divide-border">
            {invoices.map((invoice) => (
              <InvoiceItem key={invoice.id} invoice={invoice} planned={planned.has(invoice.id)} />
            ))}
          </ul>
        )}
        {!closed && (
          // A new key closes the form once the new invoice is in the list
          <details
            key={invoices[0]?.id ?? "first"}
            className="rounded-lg border border-border px-4 py-1"
          >
            <summary className={summary}>
              {t(invoices.length ? "invoice.add_new" : "invoice.add")}
            </summary>
            <div className="mt-2 mb-4">
              <ActionForm action={addInvoice} submit="invoice.submit">
                <p className="text-muted-foreground">{t("invoice.hint")}</p>
                {lead.status !== "won" && <p>{t("invoice.wins")}</p>}
                <input type="hidden" name="lead_id" value={lead.id} />
                <Field label={t("invoice.number")}>
                  <Input name="invoice_number" maxLength={40} required />
                </Field>
                <Field label={t("invoice.amount")}>
                  <Input
                    name="amount"
                    inputMode="numeric"
                    placeholder="59000"
                    defaultValue={invoices.length ? "" : (quote?.amount ?? "")}
                    required
                  />
                </Field>
                <Field label={t("invoice.due_date")}>
                  <Input name="due_date" type="date" required />
                </Field>
                <Field label={t("invoice.link")} hint={t("invoice.link.hint")}>
                  <Input name="payment_link" type="url" maxLength={300} placeholder="https://" />
                </Field>
              </ActionForm>
            </div>
          </details>
        )}
      </Card>
    </div>
  );
}
