import Link from "next/link";

import { buttonVariants } from "@/components/ui/button";
import { getTranslator } from "@/lib/i18n";

/** Shown only if there is more than one page. */
export async function Pager({
  page,
  pages,
  link,
}: {
  page: number;
  pages: number;
  link: (page: number) => string;
}) {
  if (pages <= 1) return null;
  const t = await getTranslator();
  const button = buttonVariants({ variant: "secondary" });
  return (
    <nav aria-label={t("leads.next")} className="flex items-center justify-between gap-2">
      {page > 1 ? (
        <Link href={link(page - 1)} className={button}>
          {t("leads.previous")}
        </Link>
      ) : (
        <span />
      )}
      <span>
        {t("leads.pages").replace("{page}", String(page)).replace("{pages}", String(pages))}
      </span>
      {page < pages ? (
        <Link href={link(page + 1)} className={button}>
          {t("leads.next")}
        </Link>
      ) : (
        <span />
      )}
    </nav>
  );
}

export function readPage(value: string | undefined): number {
  return Math.min(Math.max(Math.trunc(Number(value)) || 1, 1), 10_000);
}
