"use client";

import clsx from "clsx";
import { Search } from "lucide-react";
import { useState } from "react";

import { Alert } from "@/shared/components/ui";
import { useT } from "@/shared/i18n/client";
import type { MessageKey } from "@/shared/i18n/translate";
import { api } from "@/shared/lib/api";
import { errorMessage } from "@/shared/lib/errors";
import { RAG_MODES } from "@/shared/lib/rag";
import type { SearchMode, User } from "@/shared/lib/types";

/** The way the student's notes are searched by default. The chat box can pick another type for one question. */
export function SearchDefaultPanel({ initial }: { initial: SearchMode | null }) {
  const t = useT();
  const [mode, setMode] = useState<SearchMode>(initial ?? "self_rag");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function change(next: SearchMode) {
    const previous = mode;
    setMode(next);
    setSaving(true);
    setError(null);
    try {
      const saved = await api<User>("/me", { method: "PATCH", body: { rag_mode: next } });
      setMode(saved.rag_mode ?? "self_rag");
    } catch (caught) {
      setMode(previous);
      setError(errorMessage(caught, t));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section aria-labelledby="search-default-title" className="mb-5 rounded-card border border-border bg-surface p-5">
      <h2 id="search-default-title" className="flex items-center gap-2 text-lg font-semibold">
        <Search className="h-5 w-5 text-primary" aria-hidden />
        {t("rag.settings.title")}
      </h2>
      <p className="mt-1 max-w-2xl text-sm text-muted">{t("rag.settings.intro")}</p>
      <div role="radiogroup" aria-label={t("rag.settings.title")} className="mt-4 grid gap-2 sm:grid-cols-2">
        {RAG_MODES.map((option) => (
          <button
            key={option}
            type="button"
            role="radio"
            aria-checked={mode === option}
            disabled={saving}
            onClick={() => void change(option)}
            className={clsx(
              "rounded-2xl border px-4 py-3 text-start transition-colors disabled:opacity-60",
              mode === option ? "border-primary bg-primary-soft" : "border-border hover:border-primary/40",
            )}
          >
            <span className="block text-sm font-semibold">
              {t(`rag.mode.${option}` as MessageKey)}
              {option === "self_rag" ? <span className="ms-2 text-xs font-medium text-primary">{t("rag.recommended")}</span> : null}
            </span>
            <span className="mt-0.5 block text-xs text-muted">{t(`rag.hint.${option}` as MessageKey)}</span>
          </button>
        ))}
      </div>
      {error ? (
        <div className="mt-3">
          <Alert>{error}</Alert>
        </div>
      ) : null}
    </section>
  );
}
