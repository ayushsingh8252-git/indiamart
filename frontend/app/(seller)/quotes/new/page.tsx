import Link from "next/link";

import { addQuote } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { Card } from "@/components/page";
import { PdfInput } from "@/components/pdf-input";
import { buttonVariants } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { getTranslator } from "@/lib/i18n";

export default async function NewQuotePage() {
  const t = await getTranslator();
  return (
    <div className="flex w-full max-w-xl flex-col gap-4">
      <h1 className="text-2xl font-bold">{t("quote.upload.title")}</h1>
      <Card>
        <p>{t("quote.hint")}</p>
        <ActionForm action={addQuote} submit="quote.submit">
          <Field label={t("quote.file")} hint={t("quote.upload.how")}>
            <PdfInput required />
          </Field>
        </ActionForm>
      </Card>
      <Card>
        <p>{t("quote.upload.other")}</p>
        <Link href="/dashboard" className={buttonVariants({ variant: "secondary" })}>
          {t("leads.all")}
        </Link>
      </Card>
    </div>
  );
}
