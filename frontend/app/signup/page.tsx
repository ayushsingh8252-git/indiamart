import Link from "next/link";

import { signup } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { Card, Page } from "@/components/page";
import { PasswordInput } from "@/components/password-input";
import { Field, Input } from "@/components/ui/field";
import { redirectIfLoggedIn } from "@/lib/api";
import { getTranslator, titled } from "@/lib/i18n";

export const generateMetadata = titled("signup.title");

export default async function SignupPage() {
  await redirectIfLoggedIn();
  const t = await getTranslator();
  return (
    <Page>
      <h1 className="text-2xl font-bold">{t("signup.title")}</h1>
      <Card>
        <ActionForm action={signup} submit="signup.submit">
          <Field label={t("field.company_name")}>
            <Input name="company_name" autoComplete="organization" maxLength={120} required />
          </Field>
          <Field label={t("field.phone")} hint={t("field.phone.hint")}>
            <Input name="phone" type="tel" autoComplete="tel" placeholder="98250 12345" required />
          </Field>
          <Field label={t("field.email")}>
            <Input name="email" type="email" autoComplete="email" required />
          </Field>
          <Field label={t("field.password")} hint={t("field.password.hint")}>
            <PasswordInput
              name="password"
              autoComplete="new-password"
              minLength={8}
              maxLength={128}
              required
            />
          </Field>
          <p>
            {t("signup.privacy")}{" "}
            <Link
              href="/privacy"
              target="_blank"
              className="inline-flex min-h-11 items-center font-medium text-primary underline"
            >
              {t("privacy.title")}
            </Link>
          </p>
        </ActionForm>
      </Card>
      <p className="text-center">
        {t("signup.have_account")}{" "}
        <Link
          href="/login"
          className="inline-flex min-h-11 items-center font-medium text-primary underline"
        >
          {t("login.submit")}
        </Link>
      </p>
    </Page>
  );
}
