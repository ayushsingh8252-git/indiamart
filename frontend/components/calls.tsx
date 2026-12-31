import { FlaskConical } from "lucide-react";
import Link from "next/link";

import { Card } from "@/components/page";
import { buttonVariants } from "@/components/ui/button";
import type { Call } from "@/lib/api";
import { ANSWERS, answerText, resultKey } from "@/lib/calls";
import { dateTime } from "@/lib/dates";
import { getLang, getTranslator } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** Nobody may mistake a simulated call for a real one. */
export async function TestCall() {
  const t = await getTranslator();
  return (
    <span className="inline-flex items-center gap-2 font-medium" data-test-call>
      <FlaskConical aria-hidden className="size-5 shrink-0 text-accent" />
      {t("call.test")}
    </span>
  );
}

export async function CallResult({ call }: { call: Call }) {
  const t = await getTranslator();
  return (
    <span
      data-result={call.outcome ?? call.status}
      className={cn(
        "inline-block rounded-lg border-2 border-border px-2 font-medium",
        call.outcome === "qualified" && "border-success bg-success/10",
      )}
    >
      {t(resultKey(call))}
    </span>
  );
}

export async function CallAnswers({ call }: { call: Call }) {
  const t = await getTranslator();
  const known = ANSWERS.filter((name) => call.answers[name]);
  if (!known.length) return null;
  return (
    <dl className="grid gap-3 sm:grid-cols-2">
      {known.map((name) => (
        <div key={name}>
          <dt className="text-muted-foreground">{t(`call.${name}`)}</dt>
          <dd className="text-lg font-medium break-words">
            {answerText(t, name, call.answers[name] ?? "")}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** On the page of a lead that the AI assistant has called. */
export async function CallCard({ call }: { call: Call }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  return (
    <Card>
      <h2 className="text-lg font-bold">{t("call.title")}</h2>
      {call.simulated && <TestCall />}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <CallResult call={call} />
        <span className="text-muted-foreground">{dateTime(call.started_at, lang)}</span>
      </div>
      <CallAnswers call={call} />
      {call.outcome && (
        <Link href={`/calls/${call.id}`} className={buttonVariants({ variant: "secondary" })}>
          {t("call.transcript")}
        </Link>
      )}
    </Card>
  );
}
