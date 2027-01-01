import {
  Clock,
  IndianRupee,
  MessageSquareReply,
  PhoneIncoming,
  TriangleAlert,
  UserRoundPlus,
} from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { changeInvoice, updateLead } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { CallLink } from "@/components/contact-links";
import { TestCall } from "@/components/calls";
import { ScoreBadge } from "@/components/lead-badges";
import { Row, RowButtons, RowTitle } from "@/components/row";
import { buttonVariants } from "@/components/ui/button";
import type { Task } from "@/lib/api";
import { answerText } from "@/lib/calls";
import { dayOnly, timeAgo } from "@/lib/dates";
import { getLang, getTranslator, type MessageKey } from "@/lib/i18n";
import { cn, rupees } from "@/lib/utils";

async function Buttons({ task }: { task: Task }) {
  const { kind, lead, invoice } = task;
  const t = await getTranslator();
  const money = (action: "paid" | "unpaid", submit: MessageKey, variant?: "secondary") =>
    invoice && (
      <ActionForm action={changeInvoice} submit={submit} variant={variant}>
        <input type="hidden" name="id" value={invoice.id} />
        <input type="hidden" name="do" value={action} />
      </ActionForm>
    );
  if (kind === "check_payment") {
    return (
      <>
        {money("paid", "task.received")}
        {money("unpaid", "task.not_received", "secondary")}
      </>
    );
  }
  return (
    <>
      {lead.buyer_phone ? (
        <CallLink id={lead.id} phone={lead.buyer_phone} />
      ) : (
        <Link href={`/leads/${lead.id}`} className={buttonVariants()}>
          {t("task.open")}
        </Link>
      )}
      {kind === "overdue" ? (
        money("paid", "task.received", "secondary")
      ) : (
        <ActionForm action={updateLead} submit="task.done" variant="secondary">
          <input type="hidden" name="id" value={lead.id} />
          <input type="hidden" name="do" value="done" />
        </ActionForm>
      )}
    </>
  );
}

async function About({ task }: { task: Task }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  const { kind, lead, invoice, said, answers, simulated } = task;
  const lines: ReactNode[] = [];
  if (invoice) {
    lines.push(
      <>
        <strong className="text-xl">{rupees(invoice.amount)}</strong> · {t("invoice.name")}{" "}
        {invoice.invoice_number}
        {kind === "overdue" && ` · ${t("invoice.due")}: ${dayOnly(invoice.due_date, lang)}`}
      </>,
    );
  }
  if (kind === "check_payment") lines.push(t("task.check_bank"));
  if (kind === "call_back") {
    if (simulated) lines.push(<TestCall key="test" />);
    const known = (["quantity", "city", "needed_by"] as const).flatMap((name) => {
      const value = answers[name];
      return value ? [answerText(t, name, value)] : [];
    });
    lines.push([lead.product_asked, ...known].filter(Boolean).join(" · "));
  }
  if (kind === "new_lead") {
    lines.push(lead.requirement_text || lead.product_asked || t("lead.no_requirement"));
  }
  if (said && kind !== "check_payment") lines.push(`“${said}”`);
  return lines.filter(Boolean).map((line, i) => (
    <p key={i} className="line-clamp-3 break-words">
      {line}
    </p>
  ));
}

const ICONS = {
  call_back: PhoneIncoming,
  dispute: TriangleAlert,
  reply: MessageSquareReply,
  check_payment: IndianRupee,
  overdue: Clock,
  new_lead: UserRoundPlus,
};

export async function Tasks({ tasks }: { tasks: Task[] }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  return (
    <ul className="flex flex-col gap-3">
      {tasks.map((task) => {
        const { kind, lead, invoice, at } = task;
        const place = kind === "new_lead" && lead.buyer_city;
        const Icon = ICONS[kind];
        const urgent = kind === "dispute" || kind === "overdue";
        return (
          <Row key={`${lead.id} ${kind} ${invoice?.id}`} data-task={kind}>
            <div className="flex min-w-0 flex-1 flex-col gap-2">
              <div className="flex items-center gap-3">
                <span
                  aria-hidden
                  className={cn(
                    "flex size-11 shrink-0 items-center justify-center rounded-full",
                    urgent ? "bg-accent/20" : "bg-primary/10 text-primary",
                  )}
                >
                  <Icon className="size-5" />
                </span>
                <RowTitle href={`/leads/${lead.id}`}>
                  {t(`task.${kind}`).replace("{name}", () => lead.buyer_name ?? t("lead.no_name"))}
                </RowTitle>
              </div>
              <div className="flex min-w-0 flex-col gap-1 lg:pl-14">
                <About task={task} />
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-muted-foreground">
                  {lead.tier === "hot" && kind === "new_lead" && <ScoreBadge lead={lead} />}
                  {kind !== "overdue" && (
                    <span>
                      {place && `${place} · `}
                      {timeAgo(at, lang)}
                    </span>
                  )}
                </div>
              </div>
            </div>
            <RowButtons>
              <Buttons task={task} />
            </RowButtons>
          </Row>
        );
      })}
    </ul>
  );
}
