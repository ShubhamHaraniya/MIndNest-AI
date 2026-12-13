"use client";

import { GraduationCap, Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";

import { Dialog } from "@/shared/components/interactive";
import { Badge } from "@/shared/ui/primitives";
import { Button } from "@/shared/ui/interactive";
import { ConfirmDialog } from "@/shared/ui/interactive";
import { FormRow, Input, Select } from "@/shared/ui/interactive";
import { PILL_OUTLINE, PlanCard } from "./bits";
import { useToast } from "@/shared/ui/interactive";
import { IconButton } from "@/features/subjects/components/bits";
import { useLocale, useT } from "@/shared/i18n/client";
import { api } from "@/shared/lib/api";
import { errorMessage } from "@/shared/lib/errors";
import { parseDay } from "@/features/planner/lib/planner";
import type { Exam, Subject } from "@/shared/lib/types";

/** The exams the plan builds revision around: add, change the date, remove. */
export function ExamsPanel({
  exams,
  subjects,
  onChanged,
}: {
  exams: Exam[];
  subjects: Subject[];
  onChanged: () => void;
}) {
  const t = useT();
  const locale = useLocale();
  const toast = useToast();
  const [editing, setEditing] = useState<Exam | "new" | null>(null);
  const [removing, setRemoving] = useState<Exam | null>(null);

  async function remove() {
    if (!removing) return;
    try {
      await api(`/exams/${removing.id}`, { method: "DELETE" });
      onChanged();
    } catch (caught) {
      toast.error(errorMessage(caught, t));
    }
  }

  return (
    <PlanCard
      id="exams"
      title={t("planner.exams.title")}
      sub={t("planner.exams.intro")}
      action={
        <button type="button" className={PILL_OUTLINE} onClick={() => setEditing("new")}>
          <Plus className="h-4 w-4" aria-hidden />
          {t("planner.exams.add")}
        </button>
      }
    >
      {exams.length === 0 ? (
        <p className="flex items-center gap-2 rounded-[22px] bg-white px-4 py-5 text-[13px] text-[var(--vc-text)]">
          <GraduationCap className="h-4 w-4 shrink-0" aria-hidden />
          {t("pl.exams.empty")}
        </p>
      ) : (
        <ul className="space-y-2.5">
          {exams.map((exam) => {
            const soon = exam.days_left >= 0 && exam.days_left <= 3;
            return (
              <li key={exam.id} className="flex items-center gap-3.5 rounded-[22px] bg-white py-3 pl-3 pr-2 text-[13px] ring-1 ring-[var(--vc-lav)]">
                <span
                  className={`grid h-14 w-14 shrink-0 place-items-center rounded-full text-center leading-none ${
                    exam.days_left < 0 ? "bg-[var(--vc-soft)] text-muted" : soon ? "bg-[var(--vc-sun2)] text-[var(--vc-ink)]" : "bg-[var(--vc-lav)] text-[var(--vc-primary)]"
                  }`}
                >
                  <span>
                    <b className="tabular font-display block text-[20px]">{exam.days_left < 0 ? "—" : exam.days_left}</b>
                    <span className="block text-[9px] font-bold uppercase">{exam.days_left === 0 ? t("planner.exams.today") : "d"}</span>
                  </span>
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[15px] font-bold">{exam.title}</p>
                  <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-muted">
                    <span>{parseDay(exam.exam_on).toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric" })}</span>
                    {exam.subject_name ? <span>{exam.subject_name}</span> : null}
                    {exam.days_left < 0 ? <Badge>{t("planner.exams.past")}</Badge> : null}
                  </p>
                </div>
                <span className="inline-flex shrink-0 gap-0.5">
                  <IconButton label={t("pl.edit")} onClick={() => setEditing(exam)}>
                    <Pencil className="h-3.5 w-3.5" aria-hidden />
                  </IconButton>
                  <IconButton label={t("common.delete")} danger onClick={() => setRemoving(exam)}>
                    <Trash2 className="h-3.5 w-3.5" aria-hidden />
                  </IconButton>
                </span>
              </li>
            );
          })}
        </ul>
      )}

      <ExamDialog
        exam={editing === "new" ? null : editing}
        open={editing !== null}
        subjects={subjects}
        onClose={() => setEditing(null)}
        onSaved={onChanged}
      />

      <ConfirmDialog
        open={removing !== null}
        title={t("pl.exams.removeTitle", { name: removing?.title ?? "" })}
        description={t("pl.exams.removeBody")}
        confirmLabel={t("common.delete")}
        onConfirm={remove}
        onClose={() => setRemoving(null)}
      />
    </PlanCard>
  );
}

function ExamDialog({
  exam,
  open,
  subjects,
  onClose,
  onSaved,
}: {
  exam: Exam | null;
  open: boolean;
  subjects: Subject[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useT();
  const [title, setTitle] = useState("");
  const [date, setDate] = useState("");
  const [subjectId, setSubjectId] = useState("");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setTitle(exam?.title ?? "");
    setDate(exam?.exam_on ?? "");
    setSubjectId(exam?.subject_id ?? "");
    setFailure(null);
  }, [open, exam]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!title.trim() || !date || busy) return;
    setBusy(true);
    setFailure(null);
    try {
      const body = { title: title.trim(), exam_on: date, subject_id: subjectId || null };
      if (exam) await api(`/exams/${exam.id}`, { method: "PATCH", body });
      else await api("/exams", { method: "POST", body });
      onSaved();
      onClose();
    } catch (caught) {
      setFailure(errorMessage(caught, t));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onClose={onClose} title={exam ? t("pl.exams.editTitle") : t("planner.exams.add")}>
      <form onSubmit={(event) => void submit(event)} className="space-y-4">
        {failure ? (
          <p role="alert" className="text-sm text-danger">
            {failure}
          </p>
        ) : null}
        <FormRow label={t("planner.exams.name")} htmlFor="exam-title">
          <Input id="exam-title" autoFocus value={title} maxLength={120} onChange={(event) => setTitle(event.target.value)} />
        </FormRow>
        <div className="grid gap-4 sm:grid-cols-2">
          <FormRow label={t("planner.exams.date")} htmlFor="exam-date">
            <Input id="exam-date" type="date" value={date} onChange={(event) => setDate(event.target.value)} required />
          </FormRow>
          <FormRow label={t("assign.create.subject")} htmlFor="exam-subject">
            <Select id="exam-subject" value={subjectId} onChange={(event) => setSubjectId(event.target.value)}>
              <option value="">{t("planner.exams.noSubject")}</option>
              {subjects.map((subject) => (
                <option key={subject.id} value={subject.id}>
                  {subject.name}
                </option>
              ))}
            </Select>
          </FormRow>
        </div>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" loading={busy} disabled={!title.trim() || !date}>
            {exam ? t("common.save") : t("planner.exams.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
