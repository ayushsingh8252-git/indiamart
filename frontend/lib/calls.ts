import type { MessageKey } from "@/lib/i18n";

const known = {
  needed_by: ["this_week", "this_month", "later"],
  order_type: ["one_time", "regular"],
} as const;

/** An answer from the AI call in the seller's language. */
export function answerText(t: (key: MessageKey) => string, name: string, value: string): string {
  const choices = name === "needed_by" || name === "order_type" ? known[name] : [];
  const choice = choices.find((c) => c === value);
  return choice ? t(`call.answer.${choice}`) : value;
}
