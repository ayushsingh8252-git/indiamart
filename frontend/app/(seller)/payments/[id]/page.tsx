import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";

import { CallLink, WhatsAppLink } from "@/components/contact-links";
import { InvoiceItem } from "@/components/invoices";
import { Card } from "@/components/page";
import { Reminders, Thread, withoutReplaced } from "@/components/story";
import { buttonVariants } from "@/components/ui/button";
import { getInvoice } from "@/lib/api";
import { dateTime, dayOnly } from "@/lib/dates";
import { getLang, getTranslator } from "@/lib/i18n";

export default async function PaymentPage({ params }: { params: Promise<{ id: string }> }) {
  const [t, lang, found] = await Promise.all([
    getTranslator(),
    getLang(),
    params.then(({ id }) => getInvoice(id)),
  ]);
  if (!found) notFound();
  const { invoice, lead, followups, messages, answers } = found;
  const planned = followups.some((f) => f.status === "scheduled");
  return (
    <>
      <Link
        href="/payments"
        className="inline-flex min-h-11 items-center gap-2 self-start font-medium text-primary underline"
      >
        <ArrowLeft aria-hidden className="size-5" />
        {t("payments.back")}
      </Link>
      <div>
        <h1 className="text-2xl font-bold break-words">{lead.buyer_name ?? t("lead.no_name")}</h1>
        <p className="text-muted-foreground">
          {[lead.product_asked, lead.buyer_city].filter(Boolean).join(" · ")}
        </p>
      </div>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-4">
          <Card>
            <div className="grid grid-cols-2 gap-2">
              {lead.buyer_phone && (
                <>
                  <CallLink id={lead.id} phone={lead.buyer_phone} />
                  <WhatsAppLink id={lead.id} phone={lead.buyer_phone} />
                </>
              )}
            </div>
            <InvoiceItem invoice={invoice} planned={planned} alone />
          </Card>
          {answers.length > 0 && (
            <Card>
              <h2 className="text-lg font-bold">{t("answers.title")}</h2>
              <ul className="flex flex-col divide-y divide-border">
                {answers.map(({ raw_reply, intent, promise_date, parsed_at }) => (
                  <li key={parsed_at} data-intent={intent} className="py-3 first:pt-0 last:pb-0">
                    <p className="font-medium">
                      {t(`answers.${intent}`)}
                      {promise_date && `: ${dayOnly(promise_date, lang)}`}
                    </p>
                    {raw_reply && <p className="break-words">“{raw_reply}”</p>}
                    <p className="text-muted-foreground">{dateTime(parsed_at, lang)}</p>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
        <div className="flex min-w-0 flex-col gap-4">
          <Card>
            <h2 className="text-lg font-bold">{t("lead.reminders")}</h2>
            <Reminders followups={withoutReplaced(followups)} />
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
