import Link from "next/link";

import { signup } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { Card, Page } from "@/components/page";
import { Field, Input, Select } from "@/components/ui/field";
import { redirectIfLoggedIn } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { CATEGORIES } from "@/lib/options";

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
          <Field label={t("field.city")}>
            <Input name="city" autoComplete="address-level2" maxLength={120} required />
          </Field>
          <Field label={t("field.category")}>
            <Select name="category" defaultValue="" required>
              <option value="" disabled>
                {t("field.category.choose")}
              </option>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {t(`category.${c}`)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("field.email")}>
            <Input name="email" type="email" autoComplete="email" required />
          </Field>
          <Field label={t("field.password")} hint={t("field.password.hint")}>
            <Input
              name="password"
              type="password"
              autoComplete="new-password"
              minLength={8}
              maxLength={128}
              required
            />
          </Field>
        </ActionForm>
      </Card>
      <p className="text-center">
        {t("signup.have_account")}{" "}
        <Link href="/login" className="inline-block py-2 font-medium text-primary underline">
          {t("login.submit")}
        </Link>
      </p>
    </Page>
  );
}
