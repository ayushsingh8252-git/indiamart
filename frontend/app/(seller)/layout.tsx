import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { AutoRefresh } from "@/components/auto-refresh";
import { Shell } from "@/components/shell";
import { homeFor, requireSeller } from "@/lib/api";

export default async function SellerLayout({ children }: { children: ReactNode }) {
  const seller = await requireSeller();
  if (seller.onboarding_step !== "done") redirect(homeFor(seller));
  return (
    <Shell seller={seller}>
      <AutoRefresh />
      {children}
    </Shell>
  );
}
