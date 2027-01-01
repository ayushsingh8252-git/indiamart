import { CircleCheck } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { deleteBuyer, sendNow, updateLead } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { BackLink } from "@/components/back-link";
import { CallCard } from "@/components/calls";
import { Confirm } from "@/components/confirm";
import { CallLink, WhatsAppLink } from "@/components/contact-links";
import { Invoices } from "@/components/invoices";
import { Quotes } from "@/components/quotes";
import { ScoreBadge, StatusLabel } from "@/components/lead-badges";
import { BuyerTitle } from "@/components/buyer-title";
import { Card } from "@/components/page";
import { Fold } from "@/components/fold";
import { LoseForm } from "@/components/lose-form";
import { OneTapInvoice } from "@/components/one-tap-invoice";
import { Reminders, Thread, withoutReplaced } from "@/components/story";
import { getLead, type LeadDetail } from "@/lib/api";
import { dateTime } from "@/lib/dates";
import { getLang, getTranslator, type MessageKey } from "@/lib/i18n";
import { phoneText, rupees } from "@/lib/utils";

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
    <Fold title={t("buyer.delete")}>
      <div className="flex flex-col gap-4">
        <p>{t("buyer.delete.body")}</p>
        <ActionForm action={deleteBuyer} submit="buyer.delete.button" variant="danger">
          {id}
          <Confirm>{t("buyer.delete.sure")}</Confirm>
        </ActionForm>
      </div>
    </Fold>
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
      {simple("won", "lead.won", "secondary")}
      <Fold title={t("lead.more")}>
        <div className="flex flex-col gap-4">
          {/* Stays visible after a click, to show whether it was sent */}
          {!lead.automation_paused && !lead.first_reply_at && (
            <ActionForm action={sendNow} submit="lead.send" disabled={!lead.can_send}>
              {id}
              {!lead.can_send && <p>{t("error.nothing_to_send")}</p>}
            </ActionForm>
          )}
          {lead.automation_paused
            ? simple("resume", "lead.resume", "secondary")
            : simple("pause", "lead.pause", "secondary")}
          <Fold title={t("lead.lost")}>
            <div>
              <LoseForm leadId={lead.id} />
            </div>
          </Fold>
          {remove}
        </div>
      </Fold>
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
      <BackLink href="/leads">{t("lead.back")}</BackLink>
      <BuyerTitle buyer={lead}>
        <StatusLabel status={lead.status} />
        <ScoreBadge lead={lead} />
        {lead.is_repeat && <span className="text-muted-foreground">{t("lead.repeat")}</span>}
      </BuyerTitle>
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
      {/* On a phone one column, in the order that matters; on a computer the actions are beside it */}
      <div className="flex flex-col gap-4 lg:grid lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] lg:items-start">
        <div className="contents min-w-0 flex-col gap-4 lg:flex">
          <Card className="order-1">
            <h2 className="text-lg font-bold">{t("lead.requirement")}</h2>
            <p className="break-words whitespace-pre-wrap">
              {lead.requirement_text || t("lead.no_requirement")}
            </p>
            <dl className="grid grid-cols-2 gap-3 border-t border-border pt-4">
              <Detail label={t("lead.quantity")}>
                {lead.quantity_text ?? t("lead.no_quantity")}
              </Detail>
              {place && <Detail label={t("lead.place")}>{place}</Detail>}
            </dl>
          </Card>
          {lead.call && (
            <div className="order-3">
              <CallCard call={lead.call} />
            </div>
          )}
          <Card className="order-5">
            <h2 className="text-lg font-bold">{t("lead.thread")}</h2>
            <Thread messages={lead.messages} />
          </Card>
          <Fold className="order-7" title={t("lead.reminders")}>
            <Reminders followups={withoutReplaced(lead.followups)} />
          </Fold>
          <Fold className="order-8" title={t("lead.details")}>
            <dl className="grid gap-3 sm:grid-cols-2">
              {lead.buyer_phone && (
                <Detail label={t("lead.phone")}>{phoneText(lead.buyer_phone)}</Detail>
              )}
              {lead.buyer_email && <Detail label={t("lead.email")}>{lead.buyer_email}</Detail>}
              <Detail label={t("lead.received")}>{dateTime(lead.created_at, lang)}</Detail>
              <Detail label={t("lead.touched")}>
                {lead.first_contacted_at
                  ? dateTime(lead.first_contacted_at, lang)
                  : t("lead.untouched")}
              </Detail>
            </dl>
          </Fold>
        </div>
        <div className="contents min-w-0 flex-col gap-4 lg:flex">
          <Card className="order-2">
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
            <div className="order-3">
              <OneTapInvoice quoteId={wonQuote.id} invoice={lead.suggested_invoice} />
            </div>
          )}
          {lead.status === "won" && (
            <div className="order-4">
              <Invoices lead={lead} />
            </div>
          )}
          <div className="order-6">
            <Quotes lead={lead} />
          </div>
          {lead.status !== "won" && (
            <div className="order-6">
              <Invoices lead={lead} />
            </div>
          )}
        </div>
      </div>
    </>
  );
}
