import Link from "next/link";

import { login, requestMagicLink } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { Fold } from "@/components/fold";
import { Card, Page } from "@/components/page";
import { PasswordInput } from "@/components/password-input";
import { Field, Input } from "@/components/ui/field";
import { redirectIfLoggedIn } from "@/lib/api";
import { getTranslator, titled } from "@/lib/i18n";

export const generateMetadata = titled("login.title");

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
            <PasswordInput
              name="password"
              autoComplete="current-password"
              maxLength={128}
              required
            />
          </Field>
        </ActionForm>
      </Card>
      <Fold title={t("magic.title")}>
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
      </Fold>
      <p className="text-center">
        {t("login.no_account")}{" "}
        <Link
          href="/signup"
          className="inline-flex min-h-11 items-center font-medium text-primary underline"
        >
          {t("signup.submit")}
        </Link>
      </p>
    </Page>
  );
}
