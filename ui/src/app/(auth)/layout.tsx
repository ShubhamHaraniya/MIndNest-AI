import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { AuthAside } from "@/features/auth/components/auth-aside";
import { LocaleSwitcher } from "@/shared/components/interactive";
import { VcBrand } from "@/shared/fx/vc";
import { getT } from "@/shared/i18n/server";

/* Sign in, sign up and the password pages. Laptop: one screen, no scrolling. The form sits on the left and a purple panel
   (AuthAside, with its own words for each page) on the right. Phone: a purple top bar and the form on a white sheet.
   Sizes for the form (field height, gaps, title) live in globals.css under .vc-auth so they can shrink on short screens. */
const FORM_STYLES = [
  "[&_label]:font-bold",
  "[&_input:not([type=checkbox])]:rounded-full [&_input:not([type=checkbox])]:border-[1.5px] [&_input:not([type=checkbox])]:border-[var(--vc-line)] [&_input:not([type=checkbox])]:bg-white [&_input:not([type=checkbox])]:px-6 [&_input:not([type=checkbox])]:text-[15px] [&_input:not([type=checkbox])]:font-medium [&_input:not([type=checkbox])]:shadow-none",
  "[&_input:not([type=checkbox]):focus]:border-[var(--vc-primary)] [&_input:not([type=checkbox]):focus]:shadow-[0_0_0_4px_rgba(31,47,107,0.14)]",
  "[&_button[type=submit]]:rounded-full [&_button[type=submit]]:border-0 [&_button[type=submit]]:bg-[var(--vc-primary)] [&_button[type=submit]]:text-[15.5px] [&_button[type=submit]]:font-bold [&_button[type=submit]]:text-white [&_button[type=submit]:hover]:bg-[var(--vc-primary-d)]",
  "[&_a]:font-bold [&_a]:text-[var(--vc-primary)] [&_a:hover]:underline",
].join(" ");

export default async function AuthLayout({ children }: { children: ReactNode }) {
  const { t } = await getT();

  return (
    <div className="vc grid min-h-dvh bg-[var(--vc-primary)] lg:h-dvh lg:min-h-0 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.04fr)] lg:gap-3 lg:overflow-hidden lg:bg-[#fbfcfe] lg:p-3">
      {/* form side */}
      <div className="flex min-h-dvh min-w-0 flex-col lg:min-h-0 lg:overflow-y-auto">
        <header className="flex shrink-0 items-center justify-between gap-3 px-5 py-4 sm:px-8 lg:px-10 lg:py-3">
          <VcBrand light className="lg:hidden" />
          <VcBrand className="hidden lg:flex" />
          <div className="flex items-center gap-1">
            <LocaleSwitcher />
            <Link href="/" className="inline-flex h-10 items-center gap-1.5 rounded-full px-3.5 text-sm font-bold text-white transition-colors hover:bg-white/15 lg:text-[var(--vc-ink)] lg:hover:bg-[var(--vc-soft)]">
              <ArrowLeft className="h-[18px] w-[18px] rtl:rotate-180" aria-hidden />
              <span className="hidden sm:inline">{t("auth.backHome")}</span>
            </Link>
          </div>
        </header>

        <div className="flex flex-1 flex-col rounded-t-[32px] bg-[#fbfcfe] px-5 pb-5 pt-2 sm:px-8 lg:rounded-none lg:px-10 lg:pb-2">
          <main id="main" className={`vc-auth mx-auto flex w-full max-w-[420px] flex-1 flex-col justify-center py-8 lg:py-3 ${FORM_STYLES}`}>
            {children}
          </main>
          <p className="shrink-0 text-center text-[12.5px] text-[var(--vc-text)] lg:[@media(max-height:700px)]:hidden">© 2026 {t("landing.footer")}</p>
        </div>
      </div>

      {/* picture side: laptop only */}
      <AuthAside />
    </div>
  );
}
