"use client";

import { CircleHelp, Languages, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTransition, useEffect, useId, useRef, type ReactNode } from "react";

import { useT, useLocale } from "@/shared/i18n/client";
import { api } from "@/shared/lib/api";
import { LOCALES, LOCALE_COOKIE, LOCALE_NAMES, isLocale } from "@/shared/i18n/translate";

/** A small "Help with this page" link that opens the matching part of the student guide. */
export function HelpLink({ section }: { section: string }) {
  const t = useT();
  return (
    <Link
      href={`/guide#${section}`}
      className="inline-flex h-10 items-center gap-1.5 rounded-2xl px-3 text-[13px] text-muted transition-colors hover:bg-surface-3/70 hover:text-ink hover:shadow-inset"
    >
      <CircleHelp className="h-4 w-4" aria-hidden />
      {t("gx.help.here")}
    </Link>
  );
}

// ---- locale-switcher.tsx ----

export function setLocaleCookie(locale: string) {
  document.cookie = `${LOCALE_COOKIE}=${locale}; path=/; max-age=31536000; samesite=lax`;
}

/** Changes the interface language. When `persist` is set the choice is also saved to the
 *  signed-in user's profile, so it follows them to other devices. */
export function LocaleSwitcher({ persist = false }: { persist?: boolean }) {
  const locale = useLocale();
  const t = useT();
  const router = useRouter();
  const [pending, startTransition] = useTransition();

  function change(value: string) {
    if (!isLocale(value)) return;
    setLocaleCookie(value);
    if (persist) void api("/me", { method: "PATCH", body: { ui_language: value } }).catch(() => {});
    startTransition(() => router.refresh());
  }

  return (
    <label className="inline-flex items-center gap-2 text-sm text-muted">
      <Languages className="h-4 w-4" aria-hidden />
      <span className="sr-only">{t("common.language")}</span>
      <select
        value={locale}
        disabled={pending}
        onChange={(event) => change(event.target.value)}
        className="clay-inset rounded-xl px-3 py-2 text-sm text-ink focus:outline-none"
      >
        {LOCALES.map((code) => (
          <option key={code} value={code}>
            {LOCALE_NAMES[code]}
          </option>
        ))}
      </select>
    </label>
  );
}

// ---- dialog.tsx ----

/** A modal built on the native <dialog> element, which gives focus trapping, Escape to close
 *  and an inert background without extra code. */
export function Dialog({
  open,
  onClose,
  title,
  children,
  wide = false,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const t = useT();
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(event) => {
        // A click on the backdrop lands on the <dialog> element itself.
        if (event.target === ref.current) onClose();
      }}
      aria-labelledby={titleId}
      className={`m-auto max-h-[90vh] w-[calc(100%-2rem)] ${wide ? "max-w-3xl" : "max-w-lg"} animate-pop-in clay-dialog overflow-y-auto rounded-[32px] p-0 text-ink`}
    >
      {open ? (
        <div className="p-7">
          <div className="mb-6 flex items-start justify-between gap-4">
            <h2 id={titleId} className="font-display text-xl">
              {title}
            </h2>
            <button
              type="button"
              onClick={onClose}
              aria-label={t("common.close")}
              className="clay-sm clay-press rounded-full p-2 text-muted hover:text-ink"
            >
              <X className="h-5 w-5" aria-hidden />
            </button>
          </div>
          {children}
        </div>
      ) : null}
    </dialog>
  );
}
