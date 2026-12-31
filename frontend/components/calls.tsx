import { Card } from "@/components/page";
import type { Call } from "@/lib/api";
import { dateTime } from "@/lib/dates";
import { getLang, getTranslator, type MessageKey } from "@/lib/i18n";

const known = {
  needed_by: ["this_week", "this_month", "later"],
  order_type: ["one_time", "regular"],
} as const;

/** Shown once the AI assistant has called this buyer. */
export async function Calls({ calls }: { calls: Call[] }) {
  if (!calls.length) return null;
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);

  const text = (name: string, value: string) => {
    const choices = name === "needed_by" || name === "order_type" ? known[name] : [];
    const choice = choices.find((c) => c === value);
    return choice ? t(`call.answer.${choice}`) : value;
  };

  return (
    <Card>
      <h2 className="text-lg font-bold">{t("call.title")}</h2>
      {calls.map((call) => {
        const seconds = call.call_duration_seconds ?? 0;
        const length = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
        const answers = (["quantity", "city", "needed_by", "budget", "order_type"] as const).filter(
          (name) => call.answers[name],
        );
        const outcome: MessageKey = `call.outcome.${call.call_outcome}`;
        return (
          <div key={call.id} className="flex flex-col gap-3">
            <div>
              <p className="font-medium">
                {t(outcome)}
                {call.call_outcome === "answered" && ` · ${length} ${t("call.minutes")}`}
              </p>
              <p className="text-muted-foreground">{dateTime(call.sent_at, lang)}</p>
            </div>
            {answers.length > 0 ? (
              <dl className="grid gap-3 sm:grid-cols-2">
                {answers.map((name) => (
                  <div key={name}>
                    <dt className="text-muted-foreground">{t(`call.${name}`)}</dt>
                    <dd className="break-words">{text(name, call.answers[name] ?? "")}</dd>
                  </div>
                ))}
              </dl>
            ) : (
              call.call_outcome === "answered" && <p>{t("call.no_answers")}</p>
            )}
            {call.call_transcript && (
              <details>
                <summary className="min-h-11 cursor-pointer py-2.5 font-medium">
                  {t("call.transcript")}
                </summary>
                <p className="mt-2 rounded-lg bg-surface p-3 break-words whitespace-pre-wrap">
                  {call.call_transcript}
                </p>
              </details>
            )}
          </div>
        );
      })}
    </Card>
  );
}
