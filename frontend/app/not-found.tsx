import Link from "next/link";

import { Card, Page } from "@/components/page";
import { buttonVariants } from "@/components/ui/button";
import { getTranslator } from "@/lib/i18n";

export default async function NotFound() {
  const t = await getTranslator();
  return (
    <Page>
      <Card>
        <h1 className="text-2xl font-bold">{t("not_found.title")}</h1>
        <Link href="/" className={buttonVariants()}>
          {t("not_found.fix")}
        </Link>
      </Card>
    </Page>
  );
}
