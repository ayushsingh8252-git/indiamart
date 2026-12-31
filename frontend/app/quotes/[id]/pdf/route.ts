import { notFound } from "next/navigation";

import { api, UUID } from "@/lib/api";

/** The API checks that this quote belongs to the seller who is logged in. */
export async function GET(_: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!UUID.test(id)) notFound();
  const response = await api(`/quotes/${id}/pdf`);
  if (!response.ok) notFound();
  return new Response(response.body, {
    headers: {
      "content-type": "application/pdf",
      "content-disposition": 'inline; filename="quote.pdf"',
      "x-content-type-options": "nosniff",
      "cache-control": "private, no-store",
    },
  });
}
