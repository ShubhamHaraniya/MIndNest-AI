"use client";

import clsx from "clsx";
import { AlertCircle, CheckCircle2, Eye, EyeOff, Info } from "lucide-react";
import { forwardRef, useId, useState, type InputHTMLAttributes, type ReactNode } from "react";

import { useT } from "@/shared/i18n/client";

// Button now lives in the design kit; it is re-exported here so existing imports keep working.
export { Button } from "@/shared/ui/interactive";

type FieldProps = InputHTMLAttributes<HTMLInputElement> & {
  label: string;
  hint?: string;
  error?: string | null;
  optionalLabel?: string;
};

export const Field = forwardRef<HTMLInputElement, FieldProps>(function Field(
  { label, hint, error, optionalLabel, className, id, type, ...rest },
  ref,
) {
  const generated = useId();
  const inputId = id ?? generated;
  const hintId = `${inputId}-hint`;
  const errorId = `${inputId}-error`;
  const [revealed, setRevealed] = useState(false);
  const t = useT();
  const isPassword = type === "password";

  return (
    <div className={className}>
      <label htmlFor={inputId} className="mb-2 block ps-1 text-[13px] font-semibold">
        {label}
        {optionalLabel ? <span className="ml-1 font-normal text-muted">({optionalLabel})</span> : null}
      </label>
      <div className="relative">
        <input
          ref={ref}
          id={inputId}
          type={isPassword && revealed ? "text" : type}
          aria-invalid={error ? true : undefined}
          aria-describedby={clsx(hint && hintId, error && errorId) || undefined}
          className={clsx(
            "clay-inset h-11 w-full rounded-control px-4 text-sm text-ink placeholder:text-faint transition-shadow",
            "focus:outline-none focus:shadow-[var(--shadow-clay-inset),0_0_0_3px_rgba(15,118,110,0.4)]",
            error && "!border-danger/60 shadow-[var(--shadow-clay-inset),0_0_0_3px_rgba(189,58,47,0.25)]",
            isPassword && "pr-12",
          )}
          {...rest}
        />
        {isPassword ? (
          <button
            type="button"
            onClick={() => setRevealed((value) => !value)}
            aria-label={revealed ? t("auth.hidePassword") : t("auth.showPassword")}
            className="absolute inset-y-0 right-0 flex w-12 items-center justify-center rounded-r-control text-muted hover:text-ink"
          >
            {revealed ? <EyeOff className="h-4 w-4" aria-hidden /> : <Eye className="h-4 w-4" aria-hidden />}
          </button>
        ) : null}
      </div>
      {hint && !error ? (
        <p id={hintId} className="mt-1.5 ps-1 text-xs text-muted">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} className="mt-1.5 ps-1 text-xs text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
});

export function Alert({
  tone = "error",
  children,
}: {
  tone?: "error" | "success" | "info";
  children: ReactNode;
}) {
  const styles = {
    error: "clay-coral text-danger",
    success: "clay-sage text-success",
    info: "clay-teal text-ink",
  }[tone];
  const Icon = tone === "error" ? AlertCircle : tone === "success" ? CheckCircle2 : Info;
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={clsx("flex items-start gap-3 rounded-2xl px-4 py-3 text-[13px] font-medium", styles)}
    >
      <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <div className="min-w-0">{children}</div>
    </div>
  );
}
