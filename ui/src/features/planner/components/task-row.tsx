"use client";

import clsx from "clsx";
import { Ban, Check, Clock, Pencil, Pin, RotateCcw, Trash2 } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/shared/ui/primitives";
import { IconButton } from "@/features/subjects/components/bits";
import { useLocale, useT } from "@/shared/i18n/client";
import { parseDay, taskHref, taskTitle } from "@/features/planner/lib/planner";
import type { StudyTask } from "@/shared/lib/types";

import { taskAccent } from "./bits";
import { stateOf } from "../lib/planner";

export type TaskActions = {
  onToggle: (task: StudyTask) => void;
  onCancel: (task: StudyTask) => void;
  onRestore: (task: StudyTask) => void;
  onEdit: (task: StudyTask) => void;
  onDelete: (task: StudyTask) => void;
};

/** One task: tick it off, open what it is about, and change or drop it. */
export function TaskRow({
  task,
  actions,
  showDay,
  today,
  compact,
}: {
  task: StudyTask;
  actions: TaskActions;
  /** Name the day in the second line (for lists that are not grouped by day). */
  showDay?: boolean;
  today: string;
  /** Narrow columns: keep only the edit button. */
  compact?: boolean;
}) {
  const t = useT();
  const locale = useLocale();
  const state = stateOf(task);
  const done = state === "completed";
  const cancelled = state === "cancelled";
  const href = taskHref(task);
  const title = taskTitle(task, t);
  const late = state === "overdue" ? Math.round((parseDay(today).getTime() - parseDay(task.planned_for).getTime()) / 86_400_000) : 0;

  const accent = taskAccent(task);

  return (
    <li
      className={clsx(
        "relative flex items-start gap-3.5 overflow-hidden rounded-[22px] py-3.5 pl-5 pr-3 shadow-[0_12px_24px_-20px_rgba(31,47,107,.6)] ring-1 transition-shadow hover:shadow-[0_16px_28px_-18px_rgba(31,47,107,.6)]",
        state === "overdue" ? "bg-[#fff6f4] ring-danger/30" : "bg-white ring-[var(--vc-lav)]",
        (done || cancelled) && "opacity-75",
      )}
    >
      <i aria-hidden className="absolute inset-y-0 left-0 w-[7px]" style={{ background: accent.bg }} />
      <button
        type="button"
        role="checkbox"
        aria-checked={done}
        aria-label={done ? t("planner.markTodo") : t("planner.markDone")}
        disabled={cancelled}
        onClick={() => actions.onToggle(task)}
        className={clsx(
          "mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full border-[2.5px] border-[var(--vc-primary)] transition-colors disabled:opacity-40",
          done ? "bg-[var(--vc-primary)] text-white" : "bg-white hover:bg-[var(--vc-lav)]",
        )}
      >
        {done ? <Check className="h-4 w-4" strokeWidth={3} aria-hidden /> : null}
      </button>

      <div className="min-w-0 flex-1">
        <p className={clsx("text-[15px] font-bold leading-6", (done || cancelled) && "text-muted line-through")}>
          {href && !cancelled ? (
            <Link href={href} className="hover:text-[var(--vc-primary)] hover:underline">
              {title}
            </Link>
          ) : (
            title
          )}
        </p>
        <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs text-muted">
          {showDay ? (
            <span className="font-bold text-[var(--vc-text)]">
              {parseDay(task.planned_for).toLocaleDateString(locale, { weekday: "short", day: "numeric", month: "short" })}
            </span>
          ) : null}
          <span className="tabular inline-flex items-center gap-1 rounded-full bg-[var(--vc-soft)] px-2.5 py-0.5 font-bold text-[var(--vc-text)]">
            <Clock className="h-3 w-3" aria-hidden />
            {t("planner.minutes", { n: task.minutes })}
          </span>
          {task.subject_name ? (
            <span className="max-w-[14rem] truncate rounded-full px-2.5 py-0.5 font-bold" style={{ background: accent.bg, color: accent.ink }}>
              {task.subject_name}
            </span>
          ) : null}
          {state === "overdue" ? <Badge tone="danger">{t("pl.late", { count: late })}</Badge> : null}
          {cancelled ? <Badge>{t("pl.state.cancelled")}</Badge> : null}
          {task.source === "manual" ? <Badge tone="info">{t("pl.yours")}</Badge> : null}
          {task.pinned ? (
            <span className="inline-flex items-center gap-1 text-info" title={t("pl.pinned.hint")}>
              <Pin className="h-3 w-3" aria-hidden />
              {t("pl.pinned")}
            </span>
          ) : null}
        </p>
      </div>

      <span className="inline-flex shrink-0 items-center gap-0.5">
        <IconButton label={t("pl.edit")} onClick={() => actions.onEdit(task)}>
          <Pencil className="h-3.5 w-3.5" aria-hidden />
        </IconButton>
        {compact ? null : cancelled ? (
          <IconButton label={t("pl.restore")} onClick={() => actions.onRestore(task)}>
            <RotateCcw className="h-3.5 w-3.5" aria-hidden />
          </IconButton>
        ) : !done ? (
          <IconButton label={t("pl.cancel")} onClick={() => actions.onCancel(task)}>
            <Ban className="h-3.5 w-3.5" aria-hidden />
          </IconButton>
        ) : null}
        {compact ? null : (
          <IconButton label={t("common.delete")} danger onClick={() => actions.onDelete(task)}>
            <Trash2 className="h-3.5 w-3.5" aria-hidden />
          </IconButton>
        )}
      </span>
    </li>
  );
}

export function TaskList({
  tasks,
  actions,
  today,
  showDay,
  label,
  compact,
}: {
  tasks: StudyTask[];
  actions: TaskActions;
  today: string;
  showDay?: boolean;
  label: string;
  compact?: boolean;
}) {
  return (
    <ul aria-label={label} className="space-y-2.5">
      {tasks.map((task) => (
        <TaskRow key={task.id} task={task} actions={actions} today={today} showDay={showDay} compact={compact} />
      ))}
    </ul>
  );
}
