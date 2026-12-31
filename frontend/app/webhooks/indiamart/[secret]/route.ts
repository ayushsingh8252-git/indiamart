import { forward } from "@/lib/forward";

export async function POST(request: Request, { params }: { params: Promise<{ secret: string }> }) {
  const { secret } = await params;
  return forward(request, `/webhooks/indiamart/${encodeURIComponent(secret)}`, 5_000);
}
