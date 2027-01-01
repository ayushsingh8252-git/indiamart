import type { ReactNode } from "react";

import { Avatar } from "@/components/row";
import type { Buyer } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";

/** The top of every page about one buyer. */
export async function BuyerTitle({
  buyer,
  children,
}: {
  buyer: Pick<Buyer, "buyer_name" | "buyer_city" | "product_asked">;
  children?: ReactNode;
}) {
  const t = await getTranslator();
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <Avatar name={buyer.buyer_name} large />
        <div className="flex min-w-0 flex-col gap-1">
          <h1 className="text-2xl leading-tight font-bold break-words">
            {buyer.buyer_name ?? t("lead.no_name")}
          </h1>
          <p className="break-words text-muted-foreground">
            {[buyer.product_asked, buyer.buyer_city].filter(Boolean).join(" · ")}
          </p>
        </div>
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}
