import "@fontsource-variable/bricolage-grotesque/wdth.css";
import "@fontsource-variable/inter";
import "@fontsource-variable/noto-sans-devanagari";
import "@fontsource-variable/noto-sans-gujarati";
import "@fontsource-variable/jetbrains-mono";

import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { ToastProvider } from "@/shared/ui/interactive";
import { MotionProvider } from "@/shared/motion/motion";
import { I18nProvider } from "@/shared/i18n/client";
import { getLocale } from "@/shared/i18n/server";
import { getMessages } from "@/shared/i18n/translate";

import "./globals.css";

export const metadata: Metadata = {
  title: "MindNest AI",
  description: "AI-powered learning for every student.",
};

export const viewport: Viewport = {
  themeColor: "#ededf0",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const locale = await getLocale();
  return (
    <html lang={locale}>
      <body>
        <div className="canvas" aria-hidden />
        <I18nProvider locale={locale} messages={getMessages(locale)}>
          <MotionProvider>
            <ToastProvider>{children}</ToastProvider>
          </MotionProvider>
        </I18nProvider>
      </body>
    </html>
  );
}
