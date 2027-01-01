import { Download, LogOut } from "lucide-react";
import Link from "next/link";

import { deleteAccount, keepAccount, logout } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { Confirm } from "@/components/confirm";
import { Footer } from "@/components/footer";
import { Card, Page } from "@/components/page";
import { Button, buttonVariants } from "@/components/ui/button";
import { getLegal, homeFor, requireSeller } from "@/lib/api";
import { dayOnly } from "@/lib/dates";
import { getLang, getTranslator } from "@/lib/i18n";

export default async function AccountPage() {
  const [t, lang, seller, legal] = await Promise.all([
    getTranslator(),
    getLang(),
    requireSeller(),
    getLegal(),
  ]);
  const download = (
    <Card>
      <h2 className="text-lg font-bold">{t("account.download.title")}</h2>
      <p>{t("account.download.body")}</p>
      {/* Not a Link: this is a file, not a page */}
      <a href="/account/leads" download className={buttonVariants({ variant: "secondary" })}>
        <Download aria-hidden className="size-5" />
        {t("account.download.button")}
      </a>
    </Card>
  );
  const leave = (
    <form action={logout}>
      <Button variant="secondary" className="w-full">
        <LogOut aria-hidden className="size-5" />
        {t("logout")}
      </Button>
    </form>
  );

  if (seller.deletes_on) {
    return (
      <Page footer={<Footer />}>
        <h1 className="text-2xl font-bold">{t("account.closing.title")}</h1>
        <section
          data-closing
          className="flex flex-col gap-4 rounded-lg border-2 border-accent bg-accent/10 p-5"
        >
          <p className="text-lg font-medium">
            {t("account.closing.date").replace("{date}", dayOnly(seller.deletes_on, lang))}
          </p>
          <p>{t("account.closing.body")}</p>
          <ActionForm action={keepAccount} submit="account.keep" />
        </section>
        {download}
        {leave}
      </Page>
    );
  }
  return (
    <Page footer={<Footer />}>
      <Link
        href={homeFor(seller)}
        className="inline-flex min-h-11 items-center self-start font-medium text-primary underline"
      >
        {t("onboarding.home")}
      </Link>
      <h1 className="text-2xl font-bold">{t("account.title")}</h1>
      <Card>
        <dl className="grid gap-3">
          <div>
            <dt className="text-muted-foreground">{t("field.company_name")}</dt>
            <dd className="break-words">{seller.company_name}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t("field.email")}</dt>
            <dd className="break-words">{seller.email}</dd>
          </div>
        </dl>
      </Card>
      {download}
      {leave}
      <details className="rounded-lg border border-border bg-background px-4 py-1">
        <summary className="min-h-11 cursor-pointer py-2.5 font-medium">
          {t("account.delete.title")}
        </summary>
        <div className="mt-2 mb-4 flex flex-col gap-4">
          <ul className="flex list-disc flex-col gap-2 pl-5">
            <li>{t("account.delete.now")}</li>
            <li>{t("account.delete.later").replace("{days}", String(legal.days))}</li>
            <li>{t("account.delete.back")}</li>
          </ul>
          <ActionForm action={deleteAccount} submit="account.delete.button" variant="danger">
            <Confirm>{t("account.delete.sure")}</Confirm>
          </ActionForm>
        </div>
      </details>
    </Page>
  );
}
