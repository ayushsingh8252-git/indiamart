// Keep in step with Category and State in backend/app/schemas.py
export const CATEGORIES = [
  "chemicals", "engineering", "textiles", "machinery", "electrical", "plastics",
  "packaging", "food", "construction", "pharma", "other",
] as const;
export type Category = (typeof CATEGORIES)[number];

export const STATES = [
  "Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar",
  "Chandigarh", "Chhattisgarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa",
  "Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka",
  "Kerala", "Ladakh", "Lakshadweep", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
  "Mizoram", "Nagaland", "Odisha", "Puducherry", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu",
  "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
] as const;

export const STEPS = ["im", "wa", "catalogue"] as const;
export type Step = (typeof STEPS)[number];

// Keep in step with LostIn in backend/app/routes/leads.py
export const LOST_REASONS = [
  "price", "no_answer", "bought_elsewhere", "not_serious", "other",
] as const;

// Why a message was not sent. Keep in step with backend/app/services/guards.py
export const OUTCOMES = [
  "buyer_replied", "lead_spam", "lead_closed", "lead_paused", "seller_paused",
  "not_an_indian_mobile", "buyer_opted_out", "whatsapp_not_connected", "template_not_approved",
  "too_soon", "hourly_limit", "budget_hit", "undeliverable",
  "quote_sent", "quote_chase_off", "waiting", "skipped", "failed",
  "invoice_paid", "disputed", "too_late", "not_due_yet", "payment_reminders_off", "rescheduled",
  "buyer_answered_call", "lead_cold", "voice_off", "on_dnd_list", "already_called",
  "call_too_late", "voice_budget_hit", "call_failed", "no_written_enquiry",
  "account_closing",
] as const;

// What a seller can do with an invoice; the names are also the paths in the API
export const INVOICE_ACTIONS = ["paid", "unpaid", "dispute", "restart", "delete"] as const;
// Keep in step with `show` in backend/app/routes/quotes.py and invoices.py
export const QUOTE_FILTERS = ["all", "waiting", "answered", "won", "lost"] as const;
export type QuoteFilter = (typeof QUOTE_FILTERS)[number];
export const INVOICE_FILTERS = ["all", "late", "unpaid", "paid", "disputed"] as const;
export type InvoiceFilter = (typeof INVOICE_FILTERS)[number];
// Keep in step with `show` in backend/app/routes/calls.py
export const CALL_FILTERS = ["all", "details", "missed", "refused"] as const;
export type CallFilter = (typeof CALL_FILTERS)[number];
export type InvoiceAction = (typeof INVOICE_ACTIONS)[number];
