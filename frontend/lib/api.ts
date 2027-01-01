import "server-only";

import { cookies, headers as requestHeaders } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";

import type { CallFilter, Category, InvoiceFilter, QuoteFilter, Step } from "@/lib/options";

const BASE = process.env.API_INTERNAL_URL ?? "http://localhost:8000";
const SESSION = "session";
export const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export type Seller = {
  email: string;
  company_name: string;
  category: Category;
  plan: "trial" | "starter" | "growth";
  onboarding_step: Step | "done";
  wa_number: string | null;
  catalogue_text: string | null;
  delivery_states: string[];
  min_order_value: number | null;
  indiamart_url: string;
  /** Only while the account is being closed. */
  deletes_on: string | null;
};

/** Calls the API as the current seller. `body` is sent as JSON, or as a form if it is one. Throws only if the API cannot be reached. */
export async function api(
  path: string,
  body?: unknown,
  timeout = 10_000,
  more?: Record<string, string>,
): Promise<Response> {
  const session = (await cookies()).get(SESSION)?.value;
  // The last address is the one our own web server saw; earlier ones can be made up
  const address = (await requestHeaders()).get("x-forwarded-for")?.split(",").at(-1)?.trim();
  const isForm = body instanceof FormData; // fetch sets the content type of a form
  return fetch(BASE + path, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      ...(!isForm && { "content-type": "application/json" }),
      ...(session && { cookie: `${SESSION}=${session}` }),
      ...(address && { "x-client-ip": address }),
      ...more,
    },
    body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
    cache: "no-store",
    signal: AbortSignal.timeout(timeout),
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
  if (seller.deletes_on) return "/account";
  return seller.onboarding_step === "done" ? "/dashboard" : `/onboarding/${seller.onboarding_step}`;
}

export async function redirectIfLoggedIn() {
  const seller = await getSeller();
  if (seller) redirect(homeFor(seller));
}

export type Numbers = {
  total: number;
  received: number;
  touched_quickly: number;
  replies: number;
  untouched: number;
  calls: { placed: number; qualified: number };
  quotes: { sent: number; chased: number; replied: number; won: number };
  money: {
    invoices: number;
    paid: number;
    unpaid: number;
    late: number;
    recovered: number;
    overdue: number;
    overdue_paid: number;
  };
};

export type LeadStatus =
  | "new" | "scored" | "first_sent" | "replied" | "qualified" | "quote_sent"
  | "negotiating" | "won" | "lost" | "spam";
export type Tier = "hot" | "warm" | "cold" | "spam";

export type Lead = {
  id: string;
  buyer_name: string | null;
  buyer_phone: string | null;
  buyer_city: string | null;
  product_asked: string | null;
  requirement_text: string | null;
  status: LeadStatus;
  score: number | null;
  tier: Tier | null;
  score_reason: string | null;
  is_repeat: boolean;
  first_contacted_at: string | null;
  created_at: string;
};

export type LeadDetail = Lead & {
  buyer_email: string | null;
  buyer_state: string | null;
  quantity_text: string | null;
  automation_paused: boolean;
  first_reply_at: string | null;
  can_send: boolean;
  messages: {
    id: string;
    direction: "in" | "out";
    body: string | null;
    has_pdf: boolean;
    sent_at: string;
  }[];
  call: Call | null;
  followups: {
    kind: "first_reply" | "chase_d1" | "chase_d3" | "chase_d7"
      | "quote_d2" | "quote_d4" | "quote_d7" | "quote_d14"
      | "pay_before_due" | "pay_on_due" | "pay_7d" | "pay_15d" | "voice_call";
    invoice_id: string | null;
    status: "scheduled" | "sending" | "sent" | "cancelled" | "failed";
    due_at: string;
    sent_at: string | null;
    cancelled_reason: string | null;
  }[];
  quotes: Quote[];
  invoices: Invoice[];
  suggested_invoice: SuggestedInvoice | null;
};

export type Buyer = Pick<
  Lead,
  "id" | "buyer_name" | "buyer_phone" | "buyer_city" | "product_asked" | "status"
>;

export type SuggestedInvoice = { invoice_number: string; amount: number | null; due_date: string };

export type QuoteRow = Quote & {
  lead: Buyer;
  reminders_left: number;
  next_reminder: string | null;
};

export type InvoiceRow = Invoice & { lead: Buyer; days_late: number; next_reminder: string | null };

export type Call = {
  id: string;
  status: "dialing" | "completed" | "capped" | "no_answer" | "busy" | "failed";
  outcome: "qualified" | "unclear" | "not_interested" | "no_calls" | null;
  started_at: string;
  seconds: number;
  /** Nobody was phoned. */
  simulated: boolean;
  answers: Partial<Record<"quantity" | "city" | "needed_by" | "budget" | "order_type", string>>;
};

export type CallRow = Call & { lead: Buyer };

export type Invoice = {
  id: string;
  invoice_number: string;
  amount: number;
  due_date: string;
  status: "unpaid" | "paid" | "disputed";
  paid_at: string | null;
  recovered: boolean;
};

export type Quote = {
  id: string;
  quote_number: string | null;
  amount: number | null;
  status: "sent" | "replied" | "negotiating" | "won" | "lost";
  lost_reason: string | null;
  sent_at: string;
  valid_until: string | null;
  has_pdf: boolean;
};

async function get<T>(path: string): Promise<T> {
  const response = await api(path);
  if (response.status === 401) redirect("/login");
  if (!response.ok) throw new Error(`GET ${path} returned ${response.status}`);
  return response.json();
}

export const getNumbers = () => get<Numbers>("/dashboard");

export type Task = {
  kind: "call_back" | "dispute" | "reply" | "check_payment" | "overdue" | "new_lead";
  at: string;
  lead: Lead;
  invoice: Pick<Invoice, "id" | "invoice_number" | "amount" | "due_date"> | null;
  said: string | null;
  answers: Call["answers"];
  simulated: boolean;
};

export type Problem =
  | "indiamart" | "indiamart_quiet" | "whatsapp" | "whatsapp_setup" | "whatsapp_expired"
  | "whatsapp_card"
  | "whatsapp_waiting" | "rejected" | "paused" | "budget";

export const getToday = (everything: boolean) =>
  get<{ tasks: Task[]; total: number; problem: Problem | null }>(`/today?everything=${everything}`);

export const getLeads = (query: URLSearchParams) =>
  get<{ leads: Lead[]; total: number; pages: number }>(`/leads?${query}`);

export const getQuotes = (show: QuoteFilter, page: number, q: string) =>
  get<{ quotes: QuoteRow[]; total: number; pages: number }>(`/quotes?show=${show}&page=${page}&q=${encodeURIComponent(q)}`);

export const getInvoices = (show: InvoiceFilter, page: number, q: string) =>
  get<{ invoices: InvoiceRow[]; total: number; pages: number }>(
    `/invoices?show=${show}&page=${page}&q=${encodeURIComponent(q)}`,
  );

export const getCalls = (show: CallFilter, page: number) =>
  get<{
    calls: CallRow[];
    total: number;
    pages: number;
    planned: number;
    next_call: string | null;
    on: boolean;
    available: boolean;
    simulated: boolean;
  }>(`/calls?show=${show}&page=${page}`);

/** Won quotes without an invoice. */
export const getSuggested = () =>
  get<{ quote_id: string; lead: Buyer; invoice: SuggestedInvoice }[]>("/invoices/suggested");

/** Null if there is no such thing, or it belongs to someone else. */
async function getOne<T>(kind: "leads" | "quotes" | "invoices" | "calls", id: string): Promise<T | null> {
  if (!UUID.test(id)) return null;
  const response = await api(`/${kind}/${id}`);
  if (response.status === 401) redirect("/login");
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`GET /${kind}/{id} returned ${response.status}`);
  return response.json();
}

export const getLead = (id: string) => getOne<LeadDetail>("leads", id);

export const getCall = (id: string) =>
  getOne<CallRow & { turns: ["ai" | "buyer", string][] }>("calls", id);

type Story = { lead: Buyer; followups: LeadDetail["followups"]; messages: LeadDetail["messages"] };

export const getQuote = (id: string) =>
  getOne<Story & { quote: Quote; suggested_invoice: SuggestedInvoice | null }>("quotes", id);

export const getInvoice = (id: string) =>
  getOne<
    Story & {
      invoice: Invoice;
      days_late: number;
      answers: {
        raw_reply: string | null;
        intent: "paid" | "promise_date" | "dispute" | "unknown";
        promise_date: string | null;
        parsed_at: string;
      }[];
    }
  >("invoices", id);

export type Legal = { name: string; address: string; email: string; days: number };

/** What the privacy policy has to name; the same for everyone. */
export const getLegal = cache(async (): Promise<Legal> => {
  const response = await api("/legal");
  if (!response.ok) throw new Error(`GET /legal returned ${response.status}`);
  return response.json();
});

export type WhatsApp = {
  connected: boolean;
  expired: boolean;
  /** Meta needs the seller's payment card. "unknown" until the first message was sent. */
  card: "ok" | "needed" | "unknown";
  signup: { app_id: string; config_id: string; version: string; simulated: boolean } | null;
  templates: {
    name:
      | "first_reply" | "first_reply_price" | "followup_1" | "followup_2" | "quote_d2"
      | "quote_d2_pdf" | "quote_d4" | "quote_d7" | "quote_d7_pdf" | "quote_d7_valid"
      | "quote_d7_valid_pdf" | "quote_d14"
      | "pay_before_due" | "pay_on_due" | "pay_7d" | "pay_15d";
    status: string;
  }[];
};

export const getWhatsApp = cache(async (): Promise<WhatsApp> => {
  const response = await api("/whatsapp");
  if (!response.ok) throw new Error(`GET /whatsapp returned ${response.status}`);
  return response.json();
});
