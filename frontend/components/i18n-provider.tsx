"use client";

import { createContext, useContext, type ReactNode } from "react";

import type { MessageKey, Messages } from "@/lib/i18n";

const Context = createContext<Messages | null>(null);

export function I18nProvider({ messages, children }: { messages: Messages; children: ReactNode }) {
  return <Context value={messages}>{children}</Context>;
}

export function useT() {
  const messages = useContext(Context);
  if (!messages) throw new Error("useT needs I18nProvider");
  return (key: MessageKey) => messages[key];
}
