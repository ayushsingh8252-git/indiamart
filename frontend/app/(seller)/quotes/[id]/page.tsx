import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";

import { changeQuote } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { CallLink, WhatsAppLink } from "@/components/contact-links";
import { LoseForm } from "@/components/lose-form";
import { OneTapInvoice } from "@/components/one-tap-invoice";
import { Card } from "@/components/page";
import { QuoteItem } from "@/components/quotes";
import { Reminders, Thread } from "@/components/story";
import { buttonVariants } from "@/components/ui/button";
import { getQuote } from "@/lib/api";
import { getTranslator, type MessageKey } from "@/lib/i18n";

export default async function QuotePage({ params }: { params: Promise<{ id: string }> }) {
  const [t, found] = await Promise.all([getTranslator(), params.then(({ id }) => getQuote(id))]);
  if (!found) notFound();
  const { quote, lead, followups, messages, suggested_invoice } = found;
  const open = quote.status !== "won" && quote.status !== "lost";
  const button = (action: "won" | "delete", submit: MessageKey) => (
    <ActionForm action={changeQuote} submit={submit} variant="secondary">
      <input type="hidden" name="id" value={quote.id} />
      <input type="hidden" name="do" value={action} />
    </ActionForm>
  );
  return (
    <>
      <Link
        href="/quotes"
        className="inline-flex min-h-11 items-center gap-2 self-start font-medium text-primary underline"
      >
        <ArrowLeft aria-hidden className="size-5" />
        {t("quotes.back")}
      </Link>
      <div>
        <h1 className="text-2xl font-bold break-words">{lead.buyer_name ?? t("lead.no_name")}</h1>
        <p className="text-muted-foreground">
          {[lead.product_asked, lead.buyer_city].filter(Boolean).join(" · ")}
        </p>
      </div>
      {suggested_invoice?.amount && (
        <OneTapInvoice quoteId={quote.id} invoice={suggested_invoice} />
      )}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card>
          <ul>
            <QuoteItem quote={quote} />
          </ul>
          {open && (
            <>
              <div className="grid grid-cols-2 gap-2">
                {lead.buyer_phone && (
                  <>
                    <CallLink id={lead.id} phone={lead.buyer_phone} />
                    <WhatsAppLink id={lead.id} phone={lead.buyer_phone} />
                  </>
                )}
              </div>
              {button("won", "lead.won")}
              <details className="rounded-lg border border-border px-4 py-1">
                <summary className="min-h-11 cursor-pointer py-2.5 font-medium">
                  {t("lead.more")}
                </summary>
                <div className="mt-2 mb-4 flex flex-col gap-6">
                  <LoseForm leadId={lead.id} />
                  {quote.status === "sent" && button("delete", "quote.delete")}
                </div>
              </details>
            </>
          )}
        </Card>
        <div className="flex min-w-0 flex-col gap-4">
          <Card>
            <h2 className="text-lg font-bold">{t("lead.reminders")}</h2>
            <Reminders followups={followups} />
          </Card>
          <Card>
            <h2 className="text-lg font-bold">{t("lead.thread")}</h2>
            <Thread messages={messages} />
            <Link
              href={`/leads/${lead.id}`}
              className={buttonVariants({ variant: "secondary" })}
            >
              {t("task.open")}
            </Link>
          </Card>
        </div>
      </div>
    </>
  );
}
