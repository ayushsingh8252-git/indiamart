import { CircleCheck, Inbox, MessageSquareReply, PhoneOutgoing, Timer } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Health } from "@/components/health";
import { Card } from "@/components/page";
import { Tasks } from "@/components/tasks";
import { buttonVariants } from "@/components/ui/button";
import { getNumbers, getToday, type Numbers } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { rupees } from "@/lib/utils";

function Tile({ label, icon, children }: { label: string; icon?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col justify-between gap-2 rounded-lg border border-border bg-background p-4 shadow-sm">
      <dt className="flex items-start gap-2 text-muted-foreground">
        {icon}
        {label}
      </dt>
      <dd>{children}</dd>
    </div>
  );
}

async function NumberTiles({ numbers }: { numbers: Numbers }) {
  const t = await getTranslator();
  const { received, touched_quickly, replies, quotes, money, calls } = numbers;
  const icon = "mt-0.5 size-5 shrink-0 text-primary";
  const big = "text-3xl font-bold lg:text-4xl";
  return (
    <>
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        <Tile label={t("numbers.received")} icon={<Inbox aria-hidden className={icon} />}>
          <span className={big}>{received}</span>
        </Tile>
        <Tile label={t("numbers.quick")} icon={<Timer aria-hidden className={icon} />}>
          <span className={big}>
            {received ? `${Math.round((touched_quickly / received) * 100)}%` : "–"}
          </span>
          <span className="block text-muted-foreground">
            {t("numbers.quick.detail")
              .replace("{count}", String(touched_quickly))
              .replace("{total}", String(received))}
          </span>
        </Tile>
        <div className="col-span-2 grid lg:col-span-1">
          <Tile
            label={t("numbers.replies")}
            icon={<MessageSquareReply aria-hidden className={icon} />}
          >
            <span className={big}>{replies}</span>
          </Tile>
        </div>
      </dl>
      {calls.placed > 0 && (
        <dl className="grid">
          <Tile
            label={t("nav.calls")}
            icon={<PhoneOutgoing aria-hidden className={icon} />}
          >
            <span className="block">
              {t("calls.month")
                .replace("{placed}", String(calls.placed))
                .replace("{details}", String(calls.qualified))}
            </span>
            <Link
              href="/calls"
              className="inline-flex min-h-11 items-center font-medium text-primary underline"
            >
              {t("calls.see")}
            </Link>
          </Tile>
        </dl>
      )}
      <dl className="grid gap-3 lg:grid-cols-[2fr_1fr]">
        <Tile label={t("numbers.quotes")}>
          {quotes.sent > 0 ? (
            <ul className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {(["sent", "chased", "replied", "won"] as const).map((key) => (
                <li key={key}>
                  <span className="text-2xl font-bold">{quotes[key]}</span>{" "}
                  {t(`numbers.quotes.${key}`)}
                </li>
              ))}
            </ul>
          ) : (
            <Link
              href="/quotes/new"
              className="inline-flex min-h-11 items-center font-medium text-primary underline"
            >
              {t("numbers.quotes.none")}
            </Link>
          )}
        </Tile>
        <Tile label={t("numbers.overdue")}>
          <span className="block">
            <span className="text-2xl font-bold">{rupees(money.overdue)}</span>{" "}
            {t("numbers.overdue.open")}
          </span>
          <span className="block">
            <span className="text-2xl font-bold">{rupees(money.overdue_paid)}</span>{" "}
            {t("numbers.overdue.paid")}
          </span>
        </Tile>
      </dl>
    </>
  );
}

async function Recovered({ money }: { money: Numbers["money"] }) {
  const t = await getTranslator();
  return (
    <section className="rounded-lg border-2 border-success bg-background p-4 shadow-sm">
      <h2 className="font-medium">{t("numbers.recovered")}</h2>
      <p className="text-4xl font-bold text-success">{rupees(money.recovered)}</p>
      <p className="text-muted-foreground">
        {t(money.invoices ? "numbers.recovered.how" : "numbers.recovered.none")}
      </p>
      <Link
        href="/payments"
        className="inline-flex min-h-11 items-center font-medium text-primary underline"
      >
        {money.overdue > 0
          ? t("numbers.late").replace("{amount}", rupees(money.overdue))
          : t("nav.payments")}
      </Link>
    </section>
  );
}

async function NoLeads({ connected }: { connected: boolean }) {
  const t = await getTranslator();
  return (
    <Card>
      <Inbox aria-hidden strokeWidth={1.25} className="mx-auto size-16 text-primary" />
      <h2 className="text-center text-lg font-bold">{t("dashboard.empty.title")}</h2>
      <p className="text-center text-muted-foreground">
        {t(connected ? "dashboard.empty.ready" : "dashboard.empty.body")}
      </p>
      {!connected && (
        <Link href="/onboarding/im" className={buttonVariants()}>
          {t("dashboard.empty.fix")}
        </Link>
      )}
    </Card>
  );
}

export default async function TodayPage({
  searchParams,
}: {
  searchParams: Promise<{ show?: string }>;
}) {
  const everything = (await searchParams).show === "all";
  const [t, numbers, { tasks, total, problem }] = await Promise.all([
    getTranslator(),
    getNumbers(),
    getToday(everything),
  ]);
  const title = <h1 className="text-2xl font-bold">{t("nav.today")}</h1>;

  if (numbers.total === 0) {
    return (
      <>
        {title}
        {problem !== "indiamart" && <Health problem={problem} />}
        <NoLeads connected={problem !== "indiamart"} />
      </>
    );
  }
  return (
    <>
      {title}
      <Health problem={problem} />
      {tasks.length > 0 ? (
        <section className="flex flex-col gap-3">
          <h2 className="text-lg font-bold">{t("today.todo").replace("{count}", String(total))}</h2>
          <Tasks tasks={tasks} />
          {total > tasks.length && (
            <Link
              href="/dashboard?show=all"
              scroll={false}
              className={buttonVariants({ variant: "secondary" })}
            >
              {t("today.more").replace("{count}", String(total - tasks.length))}
            </Link>
          )}
        </section>
      ) : (
        <Card>
          <CircleCheck aria-hidden strokeWidth={1.25} className="mx-auto size-16 text-success" />
          <h2 className="text-center text-lg font-bold">{t("today.none.title")}</h2>
          <p className="text-center text-muted-foreground">{t("today.none.body")}</p>
        </Card>
      )}
      <Recovered money={numbers.money} />
      <details className="rounded-lg border border-border bg-background px-4 py-1">
        <summary className="min-h-11 cursor-pointer py-2.5 font-medium">{t("today.numbers")}</summary>
        <div className="mt-2 mb-4 flex flex-col gap-3">
          <NumberTiles numbers={numbers} />
        </div>
      </details>
    </>
  );
}
