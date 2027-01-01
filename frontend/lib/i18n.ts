import "server-only";

import { cookies } from "next/headers";

import en from "@/i18n/en.json";
import hi from "@/i18n/hi.json";

export type Lang = "en" | "hi";
export type MessageKey = keyof typeof en;
export type Messages = Record<MessageKey, string>;

// Typing both as the same record makes the build fail if Hindi lacks a key
const messages: Record<Lang, Messages> = { en, hi };

export async function getLang(): Promise<Lang> {
  return (await cookies()).get("lang")?.value === "hi" ? "hi" : "en";
}

export async function getMessages(): Promise<Messages> {
  return messages[await getLang()];
}

/** For `generateMetadata`: the name of the page in the browser tab. */
export const titled = (key: MessageKey) => async () => ({
  title: (await getMessages())[key],
});

export async function getTranslator() {
  const current = await getMessages();
  return (key: MessageKey) => current[key];
}
