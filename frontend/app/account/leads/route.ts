import { redirect } from "next/navigation";

import { api } from "@/lib/api";

/** The seller's own leads, for Excel. */
export async function GET() {
  const response = await api("/account/leads.csv", undefined, 30_000);
  if (!response.ok) redirect(response.status === 401 ? "/login" : "/account");
  return new Response(response.body, {
    headers: {
      "content-type": "text/csv; charset=utf-8",
      "content-disposition": 'attachment; filename="leadlocker-leads.csv"',
      "cache-control": "private, no-store",
    },
  });
}
