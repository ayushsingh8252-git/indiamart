import Link from "next/link";

import { openMagicLink } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { Card, Page } from "@/components/page";
import { getTranslator } from "@/lib/i18n";

// Needs a tap: email scanners open links, which would use up a one-time link
export default async function VerifyPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string | string[] }>;
}) {
  const { token } = await searchParams;
  const t = await getTranslator();
  return (
    <Page>
      <Card>
        <h1 className="text-2xl font-bold">{t("verify.title")}</h1>
        <ActionForm action={openMagicLink} submit="login.submit">
          <input type="hidden" name="token" value={typeof token === "string" ? token : ""} />
        </ActionForm>
        <Link href="/login" className="py-2 text-center font-medium text-primary underline">
          {t("verify.back")}
        </Link>
      </Card>
    </Page>
  );
}
