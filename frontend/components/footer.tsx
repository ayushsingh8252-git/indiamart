import Link from "next/link";

import { HelpLink } from "@/components/help-link";
import { getTranslator } from "@/lib/i18n";

export async function Footer() {
  const t = await getTranslator();
  return (
    <footer className="flex flex-wrap items-center justify-center gap-x-6 gap-y-2 p-4 pb-8">
      <Link
        href="/privacy"
        className="inline-flex min-h-11 items-center font-medium text-primary underline"
      >
        {t("privacy.title")}
      </Link>
      <HelpLink />
    </footer>
  );
}
