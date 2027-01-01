import { FileText } from "lucide-react";

import { Fold } from "@/components/fold";
import type { LeadDetail } from "@/lib/api";
import { dateTime } from "@/lib/dates";
import { getLang, getTranslator, type MessageKey } from "@/lib/i18n";
import { OUTCOMES } from "@/lib/options";
import { cn } from "@/lib/utils";

const SHOWN = 3; // the latest messages; older ones open with a tap

function reasonKey(reason: string): MessageKey {
  return `reason.${OUTCOMES.find((known) => known === reason) ?? "failed"}`;
}

export async function Thread({ messages }: { messages: LeadDetail["messages"] }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  if (!messages.length) return <p className="text-muted-foreground">{t("lead.thread.none")}</p>;
  const earlier = messages.slice(0, -SHOWN);
  const bubbles = (some: LeadDetail["messages"]) => (
    <ol className="flex flex-col gap-3">
      {some.map(({ id, direction, body, has_pdf, sent_at }) => {
        const ours = direction === "out";
        return (
          <li
            key={id}
            className={cn(
              "max-w-[85%] rounded-lg p-3",
              ours ? "self-end bg-primary/10" : "self-start bg-secondary",
            )}
          >
            <p className="break-words whitespace-pre-wrap">{body || t("lead.thread.media")}</p>
            {has_pdf && (
              <p className="mt-1 flex items-center gap-2 font-medium">
                <FileText aria-hidden className="size-5 text-primary" />
                {t("quote.attached")}
              </p>
            )}
            <p className="mt-1 text-muted-foreground">
              {t(ours ? "lead.from_you" : "lead.from_buyer")} · {dateTime(sent_at, lang)}
            </p>
          </li>
        );
      })}
    </ol>
  );
  return (
    <>
      {earlier.length > 0 && (
        <Fold plain title={t("lead.thread.earlier").replace("{count}", String(earlier.length))}>
          {bubbles(earlier)}
        </Fold>
      )}
      {bubbles(messages.slice(-SHOWN))}
    </>
  );
}

/** Payment reminders are planned again after each reply. Shows the cancelled ones only if nothing replaced them. */
export function withoutReplaced(followups: LeadDetail["followups"]) {
  return followups.filter(
    (f, i) =>
      !f.invoice_id ||
      f.status !== "cancelled" ||
      !followups.some(
        (other, j) =>
          other.invoice_id === f.invoice_id &&
          other.kind === f.kind &&
          (other.status !== "cancelled" || j > i),
      ),
  );
}

export async function Reminders({ followups }: { followups: LeadDetail["followups"] }) {
  const [t, lang] = await Promise.all([getTranslator(), getLang()]);
  if (!followups.length) {
    return <p className="text-muted-foreground">{t("lead.reminders.none")}</p>;
  }
  return (
    <ul className="flex flex-col divide-y divide-border">
      {followups.map(({ kind, status, due_at, sent_at, cancelled_reason }, i) => (
        <li key={i} className="py-3 first:pt-0 last:pb-0">
          <div className="flex flex-wrap justify-between gap-x-4">
            <span className="font-medium">{t(`kind.${kind}`)}</span>
            <span>
              {t(
                kind === "voice_call" && status === "sent"
                  ? "followup.called"
                  : `followup.${status}`,
              )}
            </span>
          </div>
          <p className="text-muted-foreground">
            {cancelled_reason
              ? t(
                  reasonKey(
                    kind === "voice_call" && status === "failed" ? "call_failed" : cancelled_reason,
                  ),
                )
              : dateTime(sent_at ?? due_at, lang)}
          </p>
        </li>
      ))}
    </ul>
  );
}
