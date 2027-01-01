import "@fontsource-variable/inter";
import "@fontsource-variable/noto-sans-devanagari";
import "./globals.css";

import type { Metadata } from "next";
import type { ReactNode } from "react";

import { I18nProvider } from "@/components/i18n-provider";
import { Toaster } from "@/components/toaster";
import { getLang, getMessages, getTranslator } from "@/lib/i18n";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslator();
  return {
    title: { default: t("app.name"), template: `%s · ${t("app.name")}` },
    description: t("app.description"),
  };
}

export default async function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang={await getLang()}>
      <body>
        <I18nProvider messages={await getMessages()}>
          {children}
          <Toaster />
        </I18nProvider>
      </body>
    </html>
  );
}
