import { cookies } from "next/headers";

import en from "@/i18n/en.json";
import hi from "@/i18n/hi.json";

export type Lang = "en" | "hi";
export type MessageKey = keyof typeof en;

// Typing both as the same record makes the build fail if Hindi lacks a key
const messages: Record<Lang, Record<MessageKey, string>> = { en, hi };

export async function getLang(): Promise<Lang> {
  return (await cookies()).get("lang")?.value === "hi" ? "hi" : "en";
}

export async function getTranslator() {
  const lang = await getLang();
  return (key: MessageKey) => messages[lang][key];
}
