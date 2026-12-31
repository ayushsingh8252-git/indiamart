import Link from "next/link";

import { Card, Page } from "@/components/page";
import { buttonVariants } from "@/components/ui/button";
import { redirectIfLoggedIn } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";

// The full landing page comes in Phase 12
export default async function Home() {
  await redirectIfLoggedIn();
  const t = await getTranslator();
  return (
    <Page>
      <Card>
        <h1 className="text-2xl font-bold">{t("app.description")}</h1>
        <Link href="/signup" className={buttonVariants()}>
          {t("signup.submit")}
        </Link>
        <Link href="/login" className={buttonVariants({ variant: "secondary" })}>
          {t("login.submit")}
        </Link>
      </Card>
    </Page>
  );
}
