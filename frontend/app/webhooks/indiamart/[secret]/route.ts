const API = process.env.API_INTERNAL_URL ?? "http://localhost:8000";

/** Passes leads to the API untouched, so sellers only ever see one web address. */
export async function POST(request: Request, { params }: { params: Promise<{ secret: string }> }) {
  const { secret } = await params;
  try {
    const response = await fetch(`${API}/webhooks/indiamart/${encodeURIComponent(secret)}`, {
      method: "POST",
      body: request.body,
      duplex: "half",
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    } as RequestInit);
    return new Response(await response.text(), {
      status: response.status,
      headers: { "content-type": "application/json" },
    });
  } catch {
    // Not saved: a 503 makes IndiaMART send the lead again
    return Response.json({ detail: "try_again" }, { status: 503 });
  }
}
