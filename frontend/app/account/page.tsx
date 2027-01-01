import { Download, LogOut } from "lucide-react";

import { deleteAccount, keepAccount, logout } from "@/app/actions";
import { Fold } from "@/components/fold";
import { ActionForm } from "@/components/action-form";
import { Confirm } from "@/components/confirm";
import { Footer } from "@/components/footer";
import { Card, Page, SetUpPage } from "@/components/page";
import { Button, buttonVariants } from "@/components/ui/button";
import { getLegal, requireSeller } from "@/lib/api";
import { dayOnly } from "@/lib/dates";
import { getLang, getTranslator, titled } from "@/lib/i18n";

export const generateMetadata = titled("account.title");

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
    <SetUpPage seller={seller} footer={<Footer />}>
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
      <Fold title={t("account.delete.title")}>
        <div className="flex flex-col gap-4">
          <ul className="flex list-disc flex-col gap-2 pl-5">
            <li>{t("account.delete.now")}</li>
            <li>{t("account.delete.later").replace("{days}", String(legal.days))}</li>
            <li>{t("account.delete.back")}</li>
          </ul>
          <ActionForm action={deleteAccount} submit="account.delete.button" variant="danger">
            <Confirm>{t("account.delete.sure")}</Confirm>
          </ActionForm>
        </div>
      </Fold>
    </SetUpPage>
  );
}
