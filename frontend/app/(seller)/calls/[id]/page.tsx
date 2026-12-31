import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";

import { CallAnswers, CallResult, TestCall } from "@/components/calls";
import { CallLink, WhatsAppLink } from "@/components/contact-links";
import { Card } from "@/components/page";
import { buttonVariants } from "@/components/ui/button";
import { getCall } from "@/lib/api";
import { dateTime } from "@/lib/dates";
import { getLang, getTranslator } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export default async function CallPage({ params }: { params: Promise<{ id: string }> }) {
  const [t, lang, call] = await Promise.all([
    getTranslator(),
    getLang(),
    params.then(({ id }) => getCall(id)),
  ]);
  if (!call) notFound();
  const { lead, turns, seconds } = call;
  const length = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  return (
    <>
      <Link
        href="/calls"
        className="inline-flex min-h-11 items-center gap-2 self-start font-medium text-primary underline"
      >
        <ArrowLeft aria-hidden className="size-5" />
        {t("calls.back")}
      </Link>
      <div>
        <h1 className="text-2xl font-bold break-words">{lead.buyer_name ?? t("lead.no_name")}</h1>
        <p className="text-muted-foreground">
          {[lead.product_asked, lead.buyer_city].filter(Boolean).join(" · ")}
        </p>
      </div>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card>
          {call.simulated && <TestCall />}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <CallResult call={call} />
            <span className="text-muted-foreground">
              {dateTime(call.started_at, lang)}
              {seconds > 0 && ` · ${length} ${t("call.minutes")}`}
            </span>
          </div>
          {Object.keys(call.answers).length > 0 && (
            <h2 className="text-lg font-bold">{t("call.needs")}</h2>
          )}
          <CallAnswers call={call} />
          {lead.buyer_phone && call.outcome !== "no_calls" && (
            <div className="grid grid-cols-2 gap-2">
              <CallLink id={lead.id} phone={lead.buyer_phone} />
              <WhatsAppLink id={lead.id} phone={lead.buyer_phone} />
            </div>
          )}
          <Link href={`/leads/${lead.id}`} className={buttonVariants({ variant: "secondary" })}>
            {t("task.open")}
          </Link>
        </Card>
        {turns.length > 0 && (
          <Card>
            <h2 className="text-lg font-bold">{t("call.said")}</h2>
            <ol className="flex flex-col gap-3">
              {turns.map(([who, text], i) => (
                <li
                  key={i}
                  className={cn(
                    "max-w-[85%] rounded-lg p-3",
                    who === "ai" ? "self-end bg-primary/10" : "self-start bg-surface",
                  )}
                >
                  <p className="font-medium">
                    {t(who === "ai" ? "call.from_ai" : "lead.from_buyer")}
                  </p>
                  <p className="break-words">{text}</p>
                </li>
              ))}
            </ol>
          </Card>
        )}
      </div>
    </>
  );
}
