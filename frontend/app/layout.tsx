import "@fontsource-variable/inter";
import "@fontsource-variable/noto-sans-devanagari";
import "./globals.css";

import type { Metadata } from "next";
import type { ReactNode } from "react";

import { getLang, getTranslator } from "@/lib/i18n";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslator();
  return { title: t("app.name"), description: t("app.description") };
}

export default async function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang={await getLang()}>
      <body>{children}</body>
    </html>
  );
}
