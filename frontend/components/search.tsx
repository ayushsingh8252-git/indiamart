import { Search as Icon, X } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { getTranslator } from "@/lib/i18n";

/** A plain form: it works before the page's scripts have loaded. */
export async function Search({ value }: { value: string }) {
  const t = await getTranslator();
  return (
    <form action="/leads" role="search" className="flex gap-2">
      <div className="relative min-w-0 flex-1">
        {/* The key empties the box when the search is cleared */}
        <Input
          key={value}
          name="q"
          type="search"
          enterKeyHint="search"
          maxLength={100}
          defaultValue={value}
          aria-label={t("leads.search")}
          placeholder={t("leads.search")}
          className="pr-11 [&::-webkit-search-cancel-button]:hidden"
        />
        {value && (
          <Link
            href="/leads"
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
