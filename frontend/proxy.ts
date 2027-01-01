import { NextResponse, type NextRequest } from "next/server";

const API = process.env.API_INTERNAL_URL ?? "http://localhost:8000";

export const config = { matcher: "/admin" };

/** Makes the browser ask for the owner's password. The API checks it, here and for the data. */
export async function proxy(request: NextRequest) {
  const headers = new Headers();
  const given = request.headers.get("authorization");
  if (given) headers.set("authorization", given);
  const address = request.headers.get("x-forwarded-for")?.split(",").at(-1)?.trim();
  if (address) headers.set("x-client-ip", address);
  let status = 503;
  try {
    const answer = await fetch(`${API}/admin/check`, { headers, cache: "no-store" });
    status = answer.status;
  } catch {
    // Handled below like any other failure
  }
  if (status === 204) return NextResponse.next();
  const ask = { "www-authenticate": 'Basic realm="LeadLocker", charset="UTF-8"' };
  const text: Record<number, string> = {
    401: "Password needed",
    404: "This page does not exist",
    429: "Too many tries. Please wait 15 minutes.",
  };
  return new NextResponse(text[status] ?? "Please try again in a minute", {
    status: status in text ? status : 503,
    headers: status === 401 ? ask : undefined,
  });
}
