import { forward } from "@/lib/forward";

export async function POST(
  request: Request,
  { params }: { params: Promise<{ call: string; token: string }> },
) {
  const { call, token } = await params;
  return forward(
    request,
    `/webhooks/voice/${encodeURIComponent(call)}/${encodeURIComponent(token)}`,
    20_000,
  );
}
