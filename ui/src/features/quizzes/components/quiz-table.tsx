"use client";

import { Archive, ArchiveRestore, Loader2, Play, RotateCcw, Trash2 } from "lucide-react";
import Link from "next/link";

import { bookTone } from "@/shared/fx/book";
import { QuizDisplayBadge } from "@/features/quizzes/components/parts";
import { useLocale, useT } from "@/shared/i18n/client";
import { relativeTime } from "@/shared/lib/format";
import { failureText, formatPercent, isWriting } from "@/features/quizzes/lib/quiz";
import type { Quiz } from "@/shared/lib/types";

/** The student's quizzes as cards: what it is, where it stands, how they did, and the one
 *  next action (resume, start, or write it again). */
export function QuizTable({
  quizzes,
  busyId,
  onStart,
  onRetry,
  onDelete,
  onArchive,
  onRestore,
}: {
  quizzes: Quiz[];
  busyId: string | null;
  onStart: (quiz: Quiz) => void;
  onRetry: (quiz: Quiz) => void;
  onDelete: (quiz: Quiz) => void;
  onArchive: (quiz: Quiz) => void;
  onRestore: (quiz: Quiz) => void;
}) {
  const t = useT();
  const locale = useLocale();

  return (
    <ul className="grid gap-3 2xl:grid-cols-2" aria-label={t("quiz.list.title")}>
      {quizzes.map((quiz) => {
        const last = quiz.last_attempt;
        const writing = isWriting(quiz.status);
        const busy = busyId === quiz.id;
        const course = quiz.source === "revision" && !quiz.subject_name ? t("quiz.list.revisionTag") : (quiz.subject_name ?? "–");
        const tone = bookTone(quiz.subject_id ?? quiz.id);
        const tags = [
          quiz.source === "revision" ? t("quiz.list.revisionTag") : null,
          quiz.config.basis === "general" ? t("chat.card.quiz.general") : null,
          quiz.config.focus ? String(quiz.config.focus) : null,
          quiz.time_limit_minutes ? t("qz.min", { n: quiz.time_limit_minutes }) : null,
        ].filter(Boolean);
        const best = quiz.best_percent;
        const stats = [
          writing || quiz.status === "failed" ? null : t("quiz.list.questions", { count: quiz.question_count }),
          quiz.attempts > 0 ? t("quiz.list.attempts", { count: quiz.attempts }) : null,
          last ? relativeTime(last.finished_at ?? quiz.created_at, locale) : relativeTime(quiz.created_at, locale),
        ].filter(Boolean);
        return (
          <li key={quiz.id} className="flex items-center gap-3.5 rounded-[26px] bg-white p-3.5 ring-1 ring-[var(--vc-lav)] transition-shadow hover:shadow-[0_16px_28px_-20px_rgba(31,47,107,.6)] sm:gap-4 sm:p-4">
            <span
              aria-hidden
              className="grid h-14 w-14 shrink-0 place-items-center rounded-[18px] text-center sm:h-16 sm:w-16"
              style={{ background: tone.cover, color: tone.ink }}
            >
              {best !== null && best !== undefined ? (
                <span className="tabular font-display text-[17px] leading-none">{formatPercent(best)}</span>
              ) : (
                <span className="font-display text-[22px] leading-none">{(quiz.title.trim().charAt(0) || "?").toUpperCase()}</span>
              )}
            </span>
            <div className="min-w-0 flex-1">
              <Link href={`/quizzes/${quiz.id}`} className="block min-w-0 hover:text-brand">
                <span className="font-display block truncate text-[17px] leading-snug" title={quiz.title}>
                  {quiz.title}
                </span>
              </Link>
              <p className="mt-0.5 truncate text-[13px] text-[var(--vc-text)]">
                {course}
                {tags.length > 0 ? ` · ${tags.join(" · ")}` : ""}
              </p>
              <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-1">
                <QuizDisplayBadge status={quiz.display_status} />
                <span className="tabular text-xs text-[var(--vc-text)]">{stats.join(" · ")}</span>
                {last && last.percent !== null ? (
                  <Link href={`/quizzes/attempt/${last.id}`} className="tabular text-xs font-bold text-[var(--vc-primary)] hover:underline">
                    {t("quiz.list.lastScore", { percent: formatPercent(last.percent) })}
                  </Link>
                ) : null}
              </div>
              {quiz.status === "failed" ? <p className="mt-1 text-xs text-danger">{failureText(quiz.error, t)}</p> : null}
            </div>
            <div className="flex shrink-0 flex-col items-end gap-1.5 sm:flex-row sm:items-center">
              {quiz.display_status === "archived" ? (
                <button type="button" className={SMALL_PILL} disabled={busy} onClick={() => onRestore(quiz)}>
                  <ArchiveRestore className="h-3.5 w-3.5" aria-hidden />
                  {t("qzx.restore")}
                </button>
              ) : quiz.status === "ready" ? (
                <button
                  type="button"
                  className={quiz.open_attempt_id ? SMALL_PILL_SOLID : SMALL_PILL}
                  disabled={busy}
                  onClick={() => onStart(quiz)}
                >
                  <Play className="h-3.5 w-3.5" aria-hidden />
                  {quiz.open_attempt_id ? t("qz.action.resume") : quiz.attempts > 0 ? t("qz.action.retake") : t("qz.action.start")}
                </button>
              ) : quiz.status === "failed" ? (
                <button type="button" className={SMALL_PILL} disabled={busy} onClick={() => onRetry(quiz)}>
                  <RotateCcw className="h-3.5 w-3.5" aria-hidden />
                  {t("common.retry")}
                </button>
              ) : (
                <span className="inline-flex items-center gap-1 px-2 text-xs text-muted">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
                  {t("quiz.detail.writing")}
                </span>
              )}
              <span className="inline-flex items-center">
                {quiz.status === "ready" && quiz.display_status !== "archived" ? (
                  <button
                    type="button"
                    className={ICON_BTN}
                    aria-label={`${t("qzx.archive")}: ${quiz.title}`}
                    title={t("qzx.archive")}
                    onClick={() => onArchive(quiz)}
                  >
                    <Archive className="h-4 w-4" aria-hidden />
                  </button>
                ) : null}
                <button
                  type="button"
                  className={ICON_BTN}
                  aria-label={`${t("common.delete")}: ${quiz.title}`}
                  title={t("common.delete")}
                  onClick={() => onDelete(quiz)}
                >
                  <Trash2 className="h-4 w-4" aria-hidden />
                </button>
              </span>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

const SMALL_PILL =
  "inline-flex items-center gap-1.5 rounded-full border-2 border-[var(--vc-primary)] bg-white px-3.5 py-1.5 text-[13px] font-bold text-[var(--vc-primary)] hover:bg-[var(--vc-lav)] disabled:opacity-50";
const SMALL_PILL_SOLID =
  "inline-flex items-center gap-1.5 rounded-full border-2 border-[var(--vc-primary)] bg-[var(--vc-primary)] px-3.5 py-1.5 text-[13px] font-bold text-white hover:bg-[var(--vc-primary-d)] disabled:opacity-50";
const ICON_BTN = "grid h-8 w-8 place-items-center rounded-full text-[var(--vc-text)] hover:bg-[var(--vc-lav)] hover:text-[var(--vc-primary)]";
