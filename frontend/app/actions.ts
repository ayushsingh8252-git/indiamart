"use server";

import { cookies } from "next/headers";

import { getLang } from "@/lib/i18n";

export async function toggleLang() {
  const next = (await getLang()) === "hi" ? "en" : "hi";
  (await cookies()).set("lang", next, { path: "/", maxAge: 60 * 60 * 24 * 365, sameSite: "lax" });
}
