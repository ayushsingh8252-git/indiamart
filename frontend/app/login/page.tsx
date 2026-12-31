import Link from "next/link";

import { login, requestMagicLink } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { Card, Page } from "@/components/page";
import { Field, Input } from "@/components/ui/field";
import { redirectIfLoggedIn } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";

export default async function LoginPage() {
  await redirectIfLoggedIn();
  const t = await getTranslator();
  return (
    <Page>
      <h1 className="text-2xl font-bold">{t("login.title")}</h1>
      <Card>
        <ActionForm action={login} submit="login.submit">
          <Field label={t("field.email")}>
            <Input name="email" type="email" autoComplete="email" required />
          </Field>
          <Field label={t("field.password")}>
            <Input
              name="password"
              type="password"
              autoComplete="current-password"
              maxLength={128}
              required
            />
          </Field>
        </ActionForm>
      </Card>
      <Card>
        <h2 className="text-lg font-bold">{t("magic.title")}</h2>
        <ActionForm
          action={requestMagicLink}
          submit="magic.submit"
          variant="secondary"
          done={<p role="status">{t("magic.sent")}</p>}
        >
          <Field label={t("field.email")}>
            <Input name="email" type="email" autoComplete="email" required />
          </Field>
        </ActionForm>
      </Card>
      <p className="text-center">
        {t("login.no_account")}{" "}
        <Link href="/signup" className="inline-flex min-h-11 items-center font-medium text-primary underline">
          {t("signup.submit")}
        </Link>
      </p>
    </Page>
  );
}
