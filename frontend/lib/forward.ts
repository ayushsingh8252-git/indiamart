import "server-only";

const API = process.env.API_INTERNAL_URL ?? "http://localhost:8000";

/** Passes an outside service's request to the API untouched, so there is only one web address. */
export async function forward(request: Request, path: string, timeoutMs: number): Promise<Response> {
  const headers = new Headers();
  for (const name of ["content-type", "x-hub-signature-256"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  try {
    const response = await fetch(API + path + new URL(request.url).search, {
      method: request.method,
      headers,
      body: request.body,
      duplex: "half",
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    } as RequestInit);
    return new Response(await response.text(), {
      status: response.status,
      headers: { "content-type": response.headers.get("content-type") ?? "text/plain" },
    });
  } catch {
    // Not handled: a 503 makes the sender try again later
    return Response.json({ detail: "try_again" }, { status: 503 });
  }
}
