import "server-only";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";

import type { Step } from "@/lib/options";

const BASE = process.env.API_INTERNAL_URL ?? "http://localhost:8000";
const SESSION = "session";

export type Seller = {
  email: string;
  company_name: string;
  plan: "trial" | "starter" | "growth";
  onboarding_step: Step | "done";
  wa_number: string | null;
  catalogue_text: string | null;
  delivery_states: string[];
  min_order_value: number | null;
  indiamart_url: string;
  leads_received: number;
};

/** Calls the API as the current seller. Throws only if the API cannot be reached. */
export async function api(path: string, body?: unknown): Promise<Response> {
  const session = (await cookies()).get(SESSION)?.value;
  return fetch(BASE + path, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      "content-type": "application/json",
      ...(session && { cookie: `${SESSION}=${session}` }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
    signal: AbortSignal.timeout(10_000),
  });
}

/** Passes the login cookie from the API on to the browser. */
export async function saveSession(response: Response) {
  const header = response.headers.getSetCookie().find((c) => c.startsWith(`${SESSION}=`));
  if (!header) throw new Error("The API did not start a session");
  (await cookies()).set(SESSION, header.slice(SESSION.length + 1).split(";")[0], {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    secure: /;\s*secure/i.test(header),
    maxAge: Number(/max-age=(\d+)/i.exec(header)?.[1]),
  });
}

export async function clearSession() {
  (await cookies()).delete(SESSION);
}

export const getSeller = cache(async (): Promise<Seller | null> => {
  if (!(await cookies()).has(SESSION)) return null;
  const response = await api("/me");
  if (response.status === 401) return null;
  if (!response.ok) throw new Error(`GET /me returned ${response.status}`);
  return response.json();
});

export async function requireSeller(): Promise<Seller> {
  return (await getSeller()) ?? redirect("/login");
}

export function homeFor(seller: Seller): string {
  return seller.onboarding_step === "done" ? "/dashboard" : `/onboarding/${seller.onboarding_step}`;
}

export async function redirectIfLoggedIn() {
  const seller = await getSeller();
  if (seller) redirect(homeFor(seller));
}

export type WhatsApp = {
  connected: boolean;
  templates: { name: "first_reply" | "first_reply_price" | "followup_1" | "followup_2"; status: string }[];
};

export const getWhatsApp = cache(async (): Promise<WhatsApp> => {
  const response = await api("/whatsapp");
  if (!response.ok) throw new Error(`GET /whatsapp returned ${response.status}`);
  return response.json();
});
