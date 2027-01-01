import { CircleCheck, FlaskConical, PhoneOutgoing } from "lucide-react";
import Link from "next/link";

import { switchCalls } from "@/app/actions";
import { Fold } from "@/components/fold";
import { ActionForm } from "@/components/action-form";
import { CallResult, TestCall } from "@/components/calls";
import { CallLink } from "@/components/contact-links";
import { Filters } from "@/components/filters";
import { Card } from "@/components/page";
import { Pager, readPage } from "@/components/pager";
import { Avatar, Row, RowTitle } from "@/components/row";
import { getCalls, type CallRow } from "@/lib/api";
import { ANSWERS, answerText } from "@/lib/calls";
import { dateTime } from "@/lib/dates";
import { getLang, getTranslator, titled } from "@/lib/i18n";
import { CALL_FILTERS } from "@/lib/options";

export const generateMetadata = titled("nav.calls");

type State = Pick<
  Awaited<ReturnType<typeof getCalls>>,
  "on" | "available" | "simulated" | "planned" | "next_call"
>;

async function Switch({ on, available, simulated, planned, next_call }: State) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  return (
    <Card>
      <h2 className="flex items-center gap-2 text-lg font-bold">
        {on && available && <CircleCheck aria-hidden className="size-6 shrink-0 text-success" />}
        {t(!available ? "calls.switch.title" : on ? "calls.on" : "calls.off")}
      </h2>
      {available && !on && <p>{t("calls.switch.title")}.</p>}
      <p>{t("calls.switch.body")}</p>
      {available && simulated && (
        <p data-simulated className="flex gap-3 rounded-lg border-2 border-accent bg-accent/10 p-3">
          <FlaskConical aria-hidden className="size-6 shrink-0 text-accent" />
          {t("calls.simulated")}
        </p>
      )}
      {on && available && next_call && (
        <p>
          {t("calls.planned")
            .replace("{count}", String(planned))
            .replace("{time}", dateTime(next_call, lang))}
        </p>
      )}
      <Fold title={t("calls.how")}>
        <ul className="flex list-disc flex-col gap-2 pl-5">
          {(["when", "once", "ai", "price"] as const).map((point) => (
            <li key={point}>{t(`calls.how.${point}`)}</li>
          ))}
        </ul>
      </Fold>
      {available ? (
        <ActionForm
          action={switchCalls}
          submit={on ? "calls.turn_off" : "calls.turn_on"}
          variant={on ? "secondary" : undefined}
        >
          <input type="hidden" name="on" value={on ? "no" : "yes"} />
          {!on && <p className="text-muted-foreground">{t("calls.new_only")}</p>}
        </ActionForm>
      ) : (
        <p className="rounded-lg bg-surface p-3 font-medium">{t("calls.soon")}</p>
      )}
    </Card>
  );
}

async function CallItem({ call }: { call: CallRow }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  const { lead, answers } = call;
  const known = ANSWERS.slice(0, 3).flatMap((name) => {
    const value = answers[name];
    return value ? [answerText(t, name, value)] : [];
  });
  return (
    <Row data-call={call.outcome ?? call.status}>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div className="flex items-center gap-3">
          <Avatar name={lead.buyer_name} />
          <RowTitle href={`/calls/${call.id}`}>{lead.buyer_name ?? t("lead.no_name")}</RowTitle>
        </div>
        <div className="flex min-w-0 flex-col items-start gap-1 lg:pl-14">
          <p className="break-words">
            {[lead.product_asked, ...known].filter(Boolean).join(" · ")}
          </p>
          <p className="text-muted-foreground">{dateTime(call.started_at, lang)}</p>
          <CallResult call={call} />
          {call.simulated && <TestCall />}
        </div>
      </div>
      {lead.buyer_phone && call.outcome !== "no_calls" && call.outcome !== "not_interested" && (
        <CallLink id={lead.id} phone={lead.buyer_phone} className="relative lg:w-40" />
      )}
    </Row>
  );
}

export default async function CallsPage({
  searchParams,
}: {
  searchParams: Promise<{ show?: string; page?: string }>;
}) {
  const search = await searchParams;
  const show = CALL_FILTERS.find((f) => f === search.show) ?? "all";
  const page = readPage(search.page);
  const [t, { calls, total, pages, ...state }] = await Promise.all([
    getTranslator(),
    getCalls(show, page),
  ]);
  const none = show === "all" && total === 0;
  const hint = !state.available ? "soon" : state.on ? "on" : "off";
  return (
    <>
      <h1 className="text-2xl font-bold">{t("nav.calls")}</h1>
      <Switch {...state} />
      {!none && (
        <Filters
          current={show}
          choices={CALL_FILTERS.map((value) => ({
            value,
            label: t(`calls.show.${value}`),
            href: value === "all" ? "/calls" : `/calls?show=${value}`,
          }))}
        />
      )}
      {calls.length > 0 ? (
        <ul className="flex flex-col gap-3">
          {calls.map((call) => (
            <CallItem key={call.id} call={call} />
          ))}
        </ul>
      ) : (
        <Card>
          <PhoneOutgoing aria-hidden strokeWidth={1.25} className="mx-auto size-16 text-primary" />
          <h2 className="text-center text-lg font-bold">
            {t(none ? "calls.none.title" : "leads.none.title")}
          </h2>
          {none && <p className="text-center text-muted-foreground">{t(`calls.none.${hint}`)}</p>}
        </Card>
      )}
      <Pager page={page} pages={pages} link={(to) => `/calls?show=${show}&page=${to}`} />
    </>
  );
}
