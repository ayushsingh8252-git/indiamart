import { ArrowLeft, CircleCheck } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { deleteBuyer, sendNow, updateLead } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { CallCard } from "@/components/calls";
import { Confirm } from "@/components/confirm";
import { CallLink, WhatsAppLink } from "@/components/contact-links";
import { Invoices } from "@/components/invoices";
import { Quotes } from "@/components/quotes";
import { ScoreBadge, StatusLabel } from "@/components/lead-badges";
import { Card } from "@/components/page";
import { LoseForm } from "@/components/lose-form";
import { OneTapInvoice } from "@/components/one-tap-invoice";
import { Reminders, Thread, withoutReplaced } from "@/components/story";
import { getLead, type LeadDetail } from "@/lib/api";
import { dateTime } from "@/lib/dates";
import { getLang, getTranslator, type MessageKey } from "@/lib/i18n";
import { rupees } from "@/lib/utils";

async function Actions({ lead }: { lead: LeadDetail }) {
  const t = await getTranslator();
  const id = <input type="hidden" name="id" value={lead.id} />;
  const simple = (action: string, submit: MessageKey, variant?: "secondary") => (
    <ActionForm key={action} action={updateLead} submit={submit} variant={variant}>
      {id}
      <input type="hidden" name="do" value={action} />
    </ActionForm>
  );
  const remove = (
    <details className="rounded-lg border border-border px-4 py-1">
      <summary className="min-h-11 cursor-pointer py-2.5 font-medium">{t("buyer.delete")}</summary>
      <div className="mt-2 mb-4 flex flex-col gap-4">
        <p>{t("buyer.delete.body")}</p>
        <ActionForm action={deleteBuyer} submit="buyer.delete.button" variant="danger">
          {id}
          <Confirm>{t("buyer.delete.sure")}</Confirm>
        </ActionForm>
      </div>
    </details>
  );
  if (["won", "lost", "spam"].includes(lead.status)) {
    return (
      <>
        <p>{t(lead.status === "won" ? "lead.closed.won" : "lead.closed")}</p>
        {simple("reopen", "lead.reopen", "secondary")}
        {remove}
      </>
    );
  }
  return (
    <>
      {lead.automation_paused && <p>{t("lead.paused")}</p>}
      <details className="rounded-lg border border-border px-4 py-1">
        <summary className="min-h-11 cursor-pointer py-2.5 font-medium">{t("lead.more")}</summary>
        <div className="mt-2 mb-4 flex flex-col gap-4">
          {/* Stays visible after a click, to show whether it was sent */}
          {!lead.automation_paused && !lead.first_reply_at && (
            <ActionForm action={sendNow} submit="lead.send" disabled={!lead.can_send}>
              {id}
              {!lead.can_send && <p>{t("error.nothing_to_send")}</p>}
            </ActionForm>
          )}
          {simple("won", "lead.won", "secondary")}
          {lead.automation_paused
            ? simple("resume", "lead.resume", "secondary")
            : simple("pause", "lead.pause", "secondary")}
          <details className="rounded-lg border border-border px-4 py-1">
            <summary className="min-h-11 cursor-pointer py-2.5 font-medium">{t("lead.lost")}</summary>
            <div className="mt-2 mb-4">
              <LoseForm leadId={lead.id} />
            </div>
          </details>
          {remove}
        </div>
      </details>
    </>
  );
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  );
}

export default async function LeadPage({ params }: { params: Promise<{ id: string }> }) {
  const [t, lang, lead] = await Promise.all([
    getTranslator(),
    getLang(),
    params.then(({ id }) => getLead(id)),
  ]);
  if (!lead) notFound();
  const recovered = lead.invoices.filter((invoice) => invoice.recovered);
  const wonQuote = lead.quotes.find((quote) => quote.status === "won");
  const place = [lead.buyer_city, lead.buyer_state].filter(Boolean).join(", ");

  return (
    <>
      <Link
        href="/leads"
        className="inline-flex min-h-11 items-center gap-2 self-start font-medium text-primary underline"
      >
        <ArrowLeft aria-hidden className="size-5" />
        {t("lead.back")}
      </Link>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="min-w-0 text-2xl font-bold break-words">
          {lead.buyer_name ?? t("lead.no_name")}
        </h1>
        <StatusLabel status={lead.status} />
        {lead.is_repeat && <span className="text-muted-foreground">{t("lead.repeat")}</span>}
      </div>
      {recovered.map((invoice) => (
        <p
          key={invoice.id}
          className="flex gap-3 rounded-lg border-2 border-success bg-success/10 p-4 text-lg"
        >
          <CircleCheck aria-hidden className="size-6 shrink-0 text-success" />
          <span>
            <strong>{t("lead.recovered").replace("{amount}", rupees(invoice.amount))}</strong>{" "}
            {invoice.paid_at &&
              t("lead.recovered.on").replace("{date}", dateTime(invoice.paid_at, lang))}
          </span>
        </p>
      ))}
      <Card>
        <h2 className="text-lg font-bold">{t("lead.requirement")}</h2>
        <p className="break-words whitespace-pre-wrap">
          {lead.requirement_text || t("lead.no_requirement")}
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <ScoreBadge lead={lead} />
          <span className="min-w-0 break-words text-muted-foreground">{lead.score_reason}</span>
        </div>
      </Card>
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="flex min-w-0 flex-col gap-4">
          <Card>
            <h2 className="text-lg font-bold">{t("lead.details")}</h2>
            <dl className="grid gap-3 sm:grid-cols-2">
              {lead.product_asked && (
                <Detail label={t("lead.product")}>{lead.product_asked}</Detail>
              )}
              <Detail label={t("lead.quantity")}>
                {lead.quantity_text ?? t("lead.no_quantity")}
              </Detail>
              {place && <Detail label={t("lead.place")}>{place}</Detail>}
              {lead.buyer_phone && <Detail label={t("lead.phone")}>{lead.buyer_phone}</Detail>}
              {lead.buyer_email && <Detail label={t("lead.email")}>{lead.buyer_email}</Detail>}
              <Detail label={t("lead.received")}>{dateTime(lead.created_at, lang)}</Detail>
              <Detail label={t("lead.touched")}>
                {lead.first_contacted_at
                  ? dateTime(lead.first_contacted_at, lang)
                  : t("lead.untouched")}
              </Detail>
            </dl>
          </Card>
          {lead.call && <CallCard call={lead.call} />}
          <Card>
            <h2 className="text-lg font-bold">{t("lead.thread")}</h2>
            <Thread messages={lead.messages} />
          </Card>
          <Card>
            <h2 className="text-lg font-bold">{t("lead.reminders")}</h2>
            <Reminders followups={withoutReplaced(lead.followups)} />
          </Card>
        </div>
        {/* On a phone the actions come first */}
        <div className="order-first flex min-w-0 flex-col gap-4 lg:order-none">
          <Card>
            <h2 className="text-lg font-bold">{t("lead.actions")}</h2>
            {lead.buyer_phone && (
              <div className="grid grid-cols-2 gap-2">
                <CallLink id={lead.id} phone={lead.buyer_phone} />
                <WhatsAppLink id={lead.id} phone={lead.buyer_phone} />
              </div>
            )}
            <Actions lead={lead} />
          </Card>
          {/* Once the order is won, getting paid matters most */}
          {wonQuote && lead.suggested_invoice?.amount && (
            <OneTapInvoice quoteId={wonQuote.id} invoice={lead.suggested_invoice} />
          )}
          {lead.status === "won" && <Invoices lead={lead} />}
          <Quotes lead={lead} />
          {lead.status !== "won" && <Invoices lead={lead} />}
        </div>
      </div>
    </>
  );
}
