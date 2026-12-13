"use client";

import { Archive, ArchiveRestore, ChevronLeft, Crosshair, FileUp, ListChecks, MessageSquare, Pencil } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/shared/ui/primitives";
import { Button } from "@/shared/ui/interactive";
import { BookCover, bookTone } from "@/shared/fx/book";
import { PILL_OUTLINE, PILL_YELLOW } from "@/shared/fx/soft";
import { Textarea } from "@/shared/ui/interactive";
import { useLocale, useT } from "@/shared/i18n/client";
import { percent, relativeTime } from "@/shared/lib/format";
import type { Subject } from "@/shared/lib/types";

import { dueText } from "./bits";
import type { CourseFigures, ProgressSummary } from "../lib/model";

/** The course's name and details, its inline-editable description, the actions that start work
 *  (ask, quiz, upload) and a strip of facts about what is in it. */
export function CourseHeader({
  course,
  figures,
  summary,
  isCurrent,
  onAsk,
  onUpload,
  onEdit,
  onMakeCurrent,
  onToggleArchive,
  onSaveDescription,
}: {
  course: Subject;
  figures: CourseFigures | null;
  summary: ProgressSummary | null;
  isCurrent: boolean;
  onAsk: () => void;
  onUpload: () => void;
  onEdit: () => void;
  onMakeCurrent: () => void;
  onToggleArchive: () => void;
  onSaveDescription: (description: string | null) => Promise<void>;
}) {
  const t = useT();
  const locale = useLocale();
  const archived = course.archived_at !== null;

  const exam = figures?.next_exam_title && figures.next_exam_days !== null
    ? t("wb.course.examIn", { title: figures.next_exam_title, when: dueText(t, figures.next_exam_days) })
    : t("wb.course.noExam");
  const facts: { label: string; value: string; warn?: boolean }[] = figures
    ? [
        {
          label: t("wb.course.documents"),
          value: `${figures.documents}${figures.documents > 0 ? ` (${t("wb.course.ready", { ready: figures.documents_ready })})` : ""}`,
        },
        { label: t("wb.course.papers"), value: String(figures.past_papers) },
        { label: t("wb.course.notes"), value: String(figures.notes) },
        {
          label: t("wb.course.quizzes"),
          value: figures.quiz_attempts > 0 ? `${figures.quiz_attempts} · ${percent(figures.quiz_average)}` : "0",
        },
        {
          label: t("sj.col.accuracy"),
          value: summary && summary.answers > 0 ? `${percent(summary.accuracy)} · ${t("sj.progress.answers", { count: summary.answers })}` : "—",
          warn: summary !== null && summary.weak_documents > 0,
        },
        {
          label: t("wb.course.exam"),
          value: exam,
          warn: figures.next_exam_days !== null && figures.next_exam_days <= 7,
        },
      ]
    : [];

  const tone = bookTone(course.id);
  const ratio = figures && figures.documents > 0 ? figures.documents_ready / figures.documents : 0;

  return (
    <header className="space-y-4">
      <div
        className="relative grid items-center gap-6 overflow-hidden rounded-[36px] p-6 sm:p-8 md:grid-cols-[auto_minmax(0,1fr)] md:gap-10"
        style={{ background: `color-mix(in srgb, ${tone.cover} 26%, #ffffff)` }}
      >
        <div className="relative mx-auto w-[168px] shrink-0 pb-4 md:mx-0 md:w-[200px]">
          <BookCover
            id={course.id}
            title={course.name}
            code={[course.course_code, course.semester].filter(Boolean).join(" · ") || null}
            ratio={figures ? ratio : null}
            progressLabel={figures ? `${figures.documents_ready}/${figures.documents}` : undefined}
            archived={archived}
            className="max-w-none"
          />
          <span aria-hidden className="absolute inset-x-3 bottom-1 h-3 rounded-full bg-black/15 blur-md" />
        </div>
        <div className="min-w-0">
          <Link href="/subjects" className="inline-flex items-center gap-1 rounded-full bg-white/80 py-1 pl-2 pr-3.5 text-[12px] font-bold text-[var(--vc-primary)] hover:bg-white">
            <ChevronLeft className="h-3.5 w-3.5 rtl:rotate-180" aria-hidden />
            {t("subjects.back")}
          </Link>
          <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="font-display text-[34px] leading-[1.1] sm:text-[44px] [text-wrap:balance]">{course.name}</h1>
            {isCurrent ? <Badge tone="brand">{t("sj.list.current")}</Badge> : null}
            {archived ? <Badge>{t("subjects.archivedBadge")}</Badge> : null}
          </div>
          <p className="mt-1.5 text-[13px] font-bold text-[var(--vc-text)]">
            {[course.course_code, course.semester].filter(Boolean).join(" · ")}
            {course.course_code || course.semester ? " · " : ""}
            {figures?.last_activity_at
              ? t("wb.course.lastActive", { when: relativeTime(figures.last_activity_at, locale) })
              : t("wb.course.noActivity")}
          </p>
          <div className="mt-3">
            <Description value={course.description} onSave={onSaveDescription} />
          </div>
          <div className="mt-5 flex flex-wrap gap-2.5">
            <button type="button" className={PILL_YELLOW} onClick={onAsk}>
              <MessageSquare className="h-4 w-4" aria-hidden />
              {t("wb.course.ask")}
            </button>
            <Link href={`/quizzes?subject=${course.id}`} className={PILL_OUTLINE}>
              <ListChecks className="h-4 w-4" aria-hidden />
              {t("wb.course.quiz")}
            </Link>
            <button type="button" className={PILL_OUTLINE} onClick={onUpload}>
              <FileUp className="h-4 w-4" aria-hidden />
              {t("sj.upload.button")}
            </button>
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-1">
            <Button size="sm" variant="ghost" onClick={onEdit}>
              <Pencil className="h-3.5 w-3.5" aria-hidden />
              {t("sj.header.edit")}
            </Button>
            {!archived && !isCurrent ? (
              <Button size="sm" variant="ghost" onClick={onMakeCurrent}>
                <Crosshair className="h-3.5 w-3.5" aria-hidden />
                {t("sj.list.makeCurrent")}
              </Button>
            ) : null}
            <Button size="sm" variant="ghost" onClick={onToggleArchive}>
              {archived ? <ArchiveRestore className="h-3.5 w-3.5" aria-hidden /> : <Archive className="h-3.5 w-3.5" aria-hidden />}
              {archived ? t("subjects.unarchive") : t("subjects.archive")}
            </Button>
          </div>
        </div>
      </div>

      {facts.length > 0 ? (
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {facts.map((fact) => (
            <div key={fact.label} className="min-w-0 rounded-[24px] bg-[var(--vc-soft)] px-4 py-3.5">
              <dt className="text-[11px] font-bold uppercase tracking-wide text-[var(--vc-text)] rtl:tracking-normal">{fact.label}</dt>
              <dd className={`tabular font-display mt-1 line-clamp-2 text-[16px] leading-snug ${fact.warn ? "text-warning" : ""}`} title={fact.value}>
                {fact.value}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <div className="h-[4.25rem] rounded-[24px] bg-[var(--vc-soft)]" aria-hidden />
      )}
    </header>
  );
}

/** Click to edit: the description is plain text until the student chooses to change it. */
function Description({ value, onSave }: { value: string | null; onSave: (description: string | null) => Promise<void> }) {
  const t = useT();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value ?? "");
  const [busy, setBusy] = useState(false);

  async function save() {
    setBusy(true);
    try {
      await onSave(draft.trim() || null);
      setEditing(false);
    } catch {
      // The page shows the error as a toast; keep the draft so nothing is lost.
    } finally {
      setBusy(false);
    }
  }

  if (editing) {
    return (
      <div className="w-full max-w-2xl space-y-2">
        <label htmlFor="course-desc" className="sr-only">
          {t("subjects.fieldDescription")}
        </label>
        <Textarea
          id="course-desc"
          rows={3}
          maxLength={2000}
          value={draft}
          autoFocus
          onChange={(event) => setDraft(event.target.value)}
          placeholder={t("sj.header.descriptionPlaceholder")}
        />
        <div className="flex gap-2">
          <Button size="sm" onClick={() => void save()} loading={busy}>
            {t("common.save")}
          </Button>
          <Button
            size="sm"
            variant="secondary"
            disabled={busy}
            onClick={() => {
              setDraft(value ?? "");
              setEditing(false);
            }}
          >
            {t("common.cancel")}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-w-0 max-w-2xl flex-1 items-start gap-2">
      {value ? (
        <p className="min-w-0 whitespace-pre-line text-sm text-muted">{value}</p>
      ) : (
        <p className="text-sm text-faint">{t("sj.header.noDescription")}</p>
      )}
      <button
        type="button"
        onClick={() => {
          setDraft(value ?? "");
          setEditing(true);
        }}
        aria-label={t("sj.header.editDescription")}
        title={t("sj.header.editDescription")}
        className="mt-0.5 shrink-0 rounded-xl p-0.5 text-faint hover:bg-surface-3 hover:text-ink"
      >
        <Pencil className="h-3.5 w-3.5" aria-hidden />
      </button>
    </div>
  );
}
