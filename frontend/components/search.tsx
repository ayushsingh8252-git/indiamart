import { Search as Icon, SearchX, X } from "lucide-react";
import Link from "next/link";

import { Card } from "@/components/page";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { getTranslator, type MessageKey } from "@/lib/i18n";

/** A plain form: it works before the page's scripts have loaded. */
export async function Search({
  page,
  hint,
  value,
}: {
  page: "/leads" | "/quotes" | "/payments";
  hint: MessageKey;
  value: string;
}) {
  const t = await getTranslator();
  return (
    <form action={page} role="search" className="flex w-full gap-2 lg:max-w-96">
      <div className="relative min-w-0 flex-1">
        {/* The key empties the box when the search is cleared */}
        <Input
          key={value}
          name="q"
          type="search"
          enterKeyHint="search"
          maxLength={100}
          defaultValue={value}
          aria-label={t(hint)}
          placeholder={t(hint)}
          className="pr-11 [&::-webkit-search-cancel-button]:hidden"
        />
        {value && (
          <Link
            href={page}
            aria-label={t("leads.search.clear")}
            className="absolute inset-y-0 right-0 flex size-11 items-center justify-center"
          >
            <X aria-hidden className="size-5 text-muted-foreground" />
          </Link>
        )}
      </div>
      <Button aria-label={t("leads.search.button")} className="px-4">
        <Icon aria-hidden className="size-5" />
      </Button>
    </form>
  );
}

export function readSearch(value: string | string[] | undefined): string {
  return String(value ?? "")
    .trim()
    .slice(0, 100);
}

/** How many there are, or what to try if there are none. */
export async function Found({
  total,
  page,
  all,
}: {
  total: number;
  page: string;
  all: MessageKey;
}) {
  const t = await getTranslator();
  return (
    <>
      <p role="status" className="font-medium">
        {t("leads.found").replace("{count}", String(total))}
      </p>
      {total === 0 && (
        <Card>
          <SearchX aria-hidden strokeWidth={1.25} className="mx-auto size-16 text-primary" />
          <h2 className="text-center text-lg font-bold">{t("leads.search.none")}</h2>
          <p className="text-center text-muted-foreground">{t("leads.search.none.body")}</p>
          <Link href={page} className={buttonVariants()}>
            {t(all)}
          </Link>
        </Card>
      )}
    </>
  );
}
