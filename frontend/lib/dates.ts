import type { Lang } from "@/lib/i18n";

const locale = { en: "en-IN", hi: "hi-IN" };

const UNITS = [
  ["day", 86_400],
  ["hour", 3600],
  ["minute", 60],
] as const;

export function timeAgo(date: string, lang: Lang): string {
  const seconds = (new Date(date).getTime() - Date.now()) / 1000;
  const format = new Intl.RelativeTimeFormat(locale[lang], { numeric: "auto" });
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) return format.format(Math.trunc(seconds / size), unit);
  }
  return format.format(0, "second");
}

export function dateTime(date: string, lang: Lang): string {
  return new Intl.DateTimeFormat(locale[lang], {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "Asia/Kolkata",
  }).format(new Date(date));
}

export function day(date: string, lang: Lang): string {
  return new Intl.DateTimeFormat(locale[lang], {
    dateStyle: "medium",
    timeZone: "Asia/Kolkata",
  }).format(new Date(date));
}

/** For a day without a time, such as "2027-01-05". */
export function dayOnly(date: string, lang: Lang): string {
  return new Intl.DateTimeFormat(locale[lang], {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(date));
}

/** As "2027-01-05", so that it can be compared with a due date. */
export function todayInIndia(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
}
