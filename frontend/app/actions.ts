"use server";

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { api, clearSession, requireSeller, saveSession, UUID } from "@/lib/api";
import { getLang, type MessageKey } from "@/lib/i18n";
import {
  INVOICE_ACTIONS,
  LOST_REASONS,
  OUTCOMES,
  STEPS,
  type InvoiceAction,
  type Step,
} from "@/lib/options";

/** A short message at the bottom of the screen. */
export type Toast = {
  text: MessageKey;
  undo?: { kind: "lead" | "done" | "invoice"; id: string };
};
export type FormState = {
  error?: MessageKey;
  notice?: MessageKey;
  done?: boolean;
  toast?: Toast;
};

const ERRORS: Record<string, MessageKey> = {
  email_taken: "error.email_taken",
  wrong_login: "error.wrong_login",
  too_many_attempts: "error.too_many_attempts",
  bad_link: "error.bad_link",
  email: "error.email",
  password: "error.password",
  phone: "error.phone",
  wa_number: "error.phone",
  wa_phone_id: "error.wa_id",
  wa_waba_id: "error.wa_id",
  wa_token: "error.wa_token",
  wa_rejected: "error.wa_rejected",
  wa_try_again: "error.connect",
  wa_taken: "error.wa_taken",
  wa_pin: "error.wa_pin",
  wa_signup_failed: "error.wa_signup_failed",
  catalogue_text: "error.catalogue_text",
  no_such_lead: "error.no_such_lead",
  nothing_to_send: "error.nothing_to_send",
  no_such_quote: "error.no_such_lead",
  amount: "error.amount",
  quote_empty: "error.quote_empty",
  not_a_pdf: "error.not_a_pdf",
  pdf_too_big: "error.pdf_too_big",
  buyer_not_found: "error.buyer_not_found",
  lead_closed: "error.lead_closed",
  min_order_value: "error.min_order_value",
  no_such_invoice: "error.no_such_invoice",
  invoice_exists: "error.invoice_exists",
  invoice_paid: "error.invoice_paid",
  invoice_number: "error.invoice_number",
  due_date: "error.due_date",
  payment_link: "error.payment_link",
  valid_until: "error.valid_until",
  quote_answered: "error.quote_answered",
  quote_replaced: "error.quote_replaced",
  invoice_exists_already: "error.invoice_exists_already",
  calls_not_available: "error.calls_not_available",
  sure: "error.sure",
  busy: "error.busy",
  nothing_to_undo: "error.nothing_to_undo",
};

type Result = { response: Response; error?: undefined } | { error: MessageKey };

async function send(path: string, body: unknown = {}, timeout?: number): Promise<Result> {
  let response: Response;
  try {
    response = await api(path, body, timeout);
  } catch {
    return { error: "error.connect" };
  }
  if (response.ok) return { response };
  if (response.status >= 500) return { error: "error.connect" };
  const { detail, fields } = await response.json();
  if (detail === "not_signed_in") redirect("/login");
  return { error: ERRORS[fields?.[0] ?? detail] ?? "error.invalid" };
}

export async function toggleLang() {
  const next = (await getLang()) === "hi" ? "en" : "hi";
  (await cookies()).set("lang", next, { path: "/", maxAge: 60 * 60 * 24 * 365, sameSite: "lax" });
}

async function startSession(path: string, body: unknown): Promise<FormState> {
  const result = await send(path, body);
  if (result.error) return { error: result.error };
  await saveSession(result.response);
  redirect("/");
}

function pick(form: FormData, ...names: string[]) {
  return Object.fromEntries(names.map((name) => [name, String(form.get(name) ?? "")]));
}

export async function signup(_: FormState, form: FormData) {
  return startSession(
    "/auth/signup",
    pick(form, "email", "password", "company_name", "phone"),
  );
}

export async function login(_: FormState, form: FormData) {
  return startSession("/auth/login", pick(form, "email", "password"));
}

export async function openMagicLink(_: FormState, form: FormData) {
  return startSession("/auth/magic-link/verify", pick(form, "token"));
}

export async function requestMagicLink(_: FormState, form: FormData): Promise<FormState> {
  const { error } = await send("/auth/magic-link", pick(form, "email"));
  return error ? { error } : { done: true };
}

export async function logout() {
  await clearSession();
  redirect("/login");
}

function after(step: Step): string {
  const next = STEPS[STEPS.indexOf(step) + 1];
  return next ? `/onboarding/${next}` : "/dashboard";
}

async function finish(step: Step, path: string, body?: unknown): Promise<FormState> {
  const seller = await requireSeller();
  const { error } = await send(path, body);
  if (error) return { error };
  redirect(seller.onboarding_step === "done" ? "/dashboard" : after(step));
}

export async function nextStep(_: FormState, form: FormData) {
  const step = STEPS.find((s) => s === form.get("step"));
  if (!step) return { error: "error.invalid" } satisfies FormState;
  return finish(step, `/onboarding/${step}/next`);
}

export async function saveWhatsApp(_: FormState, form: FormData) {
  const { error } = await send("/onboarding/wa", pick(form, "wa_number"));
  if (error) return { error };
  redirect("/onboarding/wa"); // stay here to say that LeadLocker does the rest
}

export async function connectWhatsApp(_: FormState, form: FormData): Promise<FormState> {
  const details = pick(form, "wa_phone_id", "wa_waba_id", "wa_token");
  const trimmed = Object.fromEntries(Object.entries(details).map(([k, v]) => [k, v.trim()]));
  const { error } = await send("/onboarding/wa/connect", trimmed);
  if (error) return { error };
  redirect("/onboarding/wa"); // stay here to show the approval status
}

/** Called by the button once Meta's window is finished. */
export async function signUpWhatsApp(details: {
  code: string;
  phone_id: string;
  waba_ids: string[];
}): Promise<FormState> {
  // Several calls to Meta, each repeated if Meta is busy
  const { error } = await send("/onboarding/wa/signup", details, 60_000);
  // The code works only once, so "check what you filled in" would not help
  if (error) return { error: error === "error.invalid" ? "error.wa_signup_failed" : error };
  revalidatePath("/", "layout");
  redirect("/onboarding/wa"); // stay here to show the approval status
}

export async function saveCatalogue(_: FormState, form: FormData) {
  const minimum = String(form.get("min_order_value") ?? "").replace(/[₹,\s]/g, "");
  return finish("catalogue", "/onboarding/catalogue", {
    catalogue_text: String(form.get("catalogue_text") ?? ""),
    delivery_states: form.getAll("delivery_states"),
    min_order_value: minimum || null,
    category: form.get("category") || null,
  });
}

export async function isIndiamartConnected(): Promise<boolean> {
  const response = await api("/onboarding/im/status");
  return response.ok && (await response.json()).connected;
}

export async function deleteAccount(_: FormState, form: FormData): Promise<FormState> {
  const { error } = await send("/account/delete", { sure: form.get("sure") === "yes" });
  if (error) return { error };
  revalidatePath("/", "layout");
  redirect("/account"); // says when it will be deleted
}

export async function keepAccount(): Promise<FormState> {
  const { error } = await send("/account/keep");
  if (error) return { error };
  revalidatePath("/", "layout");
  redirect("/");
}

export async function deleteBuyer(_: FormState, form: FormData): Promise<FormState> {
  const { error } = await changeLead(form, "delete-buyer", { sure: form.get("sure") === "yes" });
  if (error) return { error };
  redirect("/leads");
}

const LEAD_ACTIONS: Record<string, { path: string; body?: unknown; says: MessageKey }> = {
  pause: { path: "pause", body: { paused: true }, says: "toast.paused" },
  resume: { path: "pause", body: { paused: false }, says: "toast.resumed" },
  won: { path: "won", says: "toast.won" },
  reopen: { path: "reopen", says: "toast.reopened" },
  done: { path: "contacted", body: { via: "other" }, says: "toast.done" },
  undo_done: { path: "not-done", says: "toast.undone" },
};

async function changeLead(form: FormData, path: string, body?: unknown, timeout?: number) {
  const id = String(form.get("id"));
  if (!UUID.test(id)) return { error: "error.no_such_lead" } satisfies FormState;
  const result = await send(`/leads/${id}/${path}`, body, timeout);
  revalidatePath("/", "layout");
  return result;
}

export async function updateLead(_: FormState, form: FormData): Promise<FormState> {
  const name = String(form.get("do"));
  const id = String(form.get("id"));
  const action = LEAD_ACTIONS[name];
  if (!action) return { error: "error.invalid" };
  const { error } = await changeLead(form, action.path, action.body);
  if (error) return { error };
  return {
    toast: {
      text: action.says,
      ...(name === "won" && { undo: { kind: "lead", id } }),
      ...(name === "done" && { undo: { kind: "done", id } }),
    },
  };
}

export async function loseLead(_: FormState, form: FormData): Promise<FormState> {
  const reason = LOST_REASONS.find((r) => r === form.get("reason"));
  if (!reason) return { error: "error.lost_reason" };
  const { error } = await changeLead(form, "lost", { reason });
  if (error) return { error };
  return { toast: { text: "toast.lost", undo: { kind: "lead", id: String(form.get("id")) } } };
}

export async function sendNow(_: FormState, form: FormData): Promise<FormState> {
  // WhatsApp itself can take up to 10 seconds
  const result = await changeLead(form, "send", {}, 20_000);
  if (result.error !== undefined || !("response" in result)) return { error: result.error };
  return tellOutcome(result.response);
}

async function tellOutcome(response: Response): Promise<FormState> {
  const { outcome } = await response.json();
  if (outcome === "sent") return { notice: "send.sent" };
  const known = OUTCOMES.find((o) => o === outcome);
  return { error: known ? `reason.${known}` : "reason.failed" };
}

export async function contacted(id: string, via: "call" | "whatsapp") {
  if (!UUID.test(id)) return;
  await send(`/leads/${id}/contacted`, { via });
  revalidatePath("/", "layout");
}

export async function addQuote(_: FormState, form: FormData): Promise<FormState> {
  // Reading the PDF can take up to 10 seconds
  const result = await send("/quotes/upload", form, 25_000);
  if (result.error !== undefined) return { error: result.error };
  const { lead_id } = await result.response.json();
  revalidatePath("/", "layout");
  redirect(`/leads/${lead_id}#quotes`);
}

function readAmount(form: FormData): number | null {
  const amount = Number(String(form.get("amount")).replace(/[₹,\s]/g, "") || NaN);
  return Number.isInteger(amount) ? amount : null;
}

const QUOTE_ACTIONS = ["won", "invoice", "delete"] as const;

export async function changeQuote(_: FormState, form: FormData): Promise<FormState> {
  const id = String(form.get("id"));
  const action = QUOTE_ACTIONS.find((a) => a === form.get("do"));
  if (!UUID.test(id) || !action) return { error: "error.no_such_lead" };
  const result = await send(`/quotes/${id}/${action}`);
  revalidatePath("/", "layout");
  if (result.error !== undefined) return { error: result.error };
  if (action === "delete") redirect("/quotes");
  return { toast: { text: action === "won" ? "toast.won" : "toast.reminders" } };
}

export async function setQuoteAmount(_: FormState, form: FormData): Promise<FormState> {
  const id = String(form.get("id"));
  if (!UUID.test(id)) return { error: "error.no_such_lead" };
  const amount = readAmount(form);
  if (amount === null) return { error: "error.amount" };
  const { error } = await send(`/quotes/${id}/amount`, {
    amount,
    valid_until: form.get("valid_until") || null,
  });
  revalidatePath("/", "layout");
  return error ? { error } : { notice: "quote.saved" };
}

export async function addInvoice(_: FormState, form: FormData): Promise<FormState> {
  const { lead_id, payment_link, ...details } = pick(
    form,
    "lead_id",
    "invoice_number",
    "due_date",
    "payment_link",
  );
  if (!UUID.test(lead_id)) return { error: "error.no_such_lead" };
  const amount = readAmount(form);
  if (amount === null) return { error: "error.amount" };
  const { error } = await send(`/leads/${lead_id}/invoices`, {
    ...details,
    amount,
    payment_link: payment_link.trim() || null,
  });
  revalidatePath("/", "layout");
  if (!error) return { toast: { text: "toast.reminders" } };
  // Its own text: the shared one speaks about a quote
  return { error: error === "error.lead_closed" ? "error.lead_closed.invoice" : error };
}

const INVOICE_SAYS: Record<InvoiceAction, MessageKey> = {
  paid: "toast.paid",
  unpaid: "toast.unpaid",
  dispute: "toast.dispute",
  restart: "toast.reminders",
  delete: "toast.deleted",
};

export async function changeInvoice(_: FormState, form: FormData): Promise<FormState> {
  const id = String(form.get("id"));
  const action = INVOICE_ACTIONS.find((a) => a === form.get("do"));
  if (!UUID.test(id) || !action) return { error: "error.no_such_invoice" };
  const { error } = await send(`/invoices/${id}/${action}`);
  revalidatePath("/", "layout");
  // The page of a deleted invoice is gone
  if (!error && action === "delete" && form.get("alone")) redirect("/payments");
  if (error) return { error };
  return {
    toast: {
      text: INVOICE_SAYS[action],
      ...(action === "paid" && { undo: { kind: "invoice", id } }),
    },
  };
}

export async function switchCalls(_: FormState, form: FormData): Promise<FormState> {
  const { error } = await send("/calls/switch", { on: form.get("on") === "yes" });
  revalidatePath("/", "layout");
  return { error };
}

export async function sendReminder(_: FormState, form: FormData): Promise<FormState> {
  const id = String(form.get("id"));
  if (!UUID.test(id)) return { error: "error.no_such_invoice" };
  const result = await send(`/invoices/${id}/send`, {}, 20_000);
  revalidatePath("/", "layout");
  return result.error !== undefined ? { error: result.error } : tellOutcome(result.response);
}
