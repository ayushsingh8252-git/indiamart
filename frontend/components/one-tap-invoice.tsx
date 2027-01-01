import { changeQuote } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import type { SuggestedInvoice } from "@/lib/api";
import { dayOnly } from "@/lib/dates";
import { getLang, getTranslator } from "@/lib/i18n";
import { rupees } from "@/lib/utils";

/** An order is won: one tap creates the invoice and starts the payment reminders. */
export async function OneTapInvoice({
  quoteId,
  invoice,
  buyer,
}: {
  quoteId: string;
  invoice: SuggestedInvoice;
  buyer?: string;
}) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  return (
    <section
      data-suggested={invoice.invoice_number}
      className="flex flex-col gap-3 rounded-lg border-2 border-success bg-background p-4 shadow-sm"
    >
      <h2 className="text-lg font-bold">
        {buyer ? t("onetap.title.buyer").replace("{name}", () => buyer) : t("onetap.title")}
      </h2>
      <p>
        <strong className="text-xl">{rupees(invoice.amount ?? 0)}</strong> · {t("invoice.name")}{" "}
        {invoice.invoice_number} · {t("invoice.due")}: {dayOnly(invoice.due_date, lang)}
      </p>
      <div className="sm:max-w-xs">
        <ActionForm action={changeQuote} submit="onetap.submit">
          <input type="hidden" name="id" value={quoteId} />
          <input type="hidden" name="do" value="invoice" />
        </ActionForm>
      </div>
      <p className="text-muted-foreground">{t("onetap.hint")}</p>
    </section>
  );
}
