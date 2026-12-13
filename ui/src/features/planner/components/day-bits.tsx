"use client";

import clsx from "clsx";
import { AlertTriangle, Check } from "lucide-react";

import { ProgressBar } from "@/shared/ui/primitives";
import { useT } from "@/shared/i18n/client";
import { taskTitle } from "@/features/planner/lib/planner";
import type { StudyTask } from "@/shared/lib/types";

import { taskAccent } from "./bits";
import { stateOf } from "../lib/planner";

/** How full a day is against the student's daily limit. Over the limit it turns red and says so. */
export function LoadMeter({
  minutes,
  limit,
  dayOff,
  compact,
}: {
  minutes: number;
  limit: number;
  dayOff?: boolean;
  compact?: boolean;
}) {
  const t = useT();
  if (minutes <= 0) return null;
  const over = dayOff || minutes > limit;
  const near = !over && minutes >= limit * 0.85;
  return (
    <div className={clsx("min-w-0", compact ? "space-y-0.5" : "space-y-1")}>
      <ProgressBar
        value={dayOff ? 1 : minutes / limit}
        tone={over ? "danger" : near ? "warning" : "brand"}
        label={t("pl.load.label", { minutes, limit })}
      />
      <p className={clsx("tabular flex items-center gap-1 text-[11px]", over ? "text-danger" : "text-muted")}>
        {over ? <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden /> : null}
        <span className="truncate">
          {dayOff ? t("pl.load.dayOff", { minutes }) : t("pl.load.of", { minutes, limit })}
        </span>
      </p>
    </div>
  );
}

/** A task as a small line inside a day cell: tick box, title (opens the editor), minutes. */
export function MiniTask({
  task,
  onToggle,
  onOpen,
}: {
  task: StudyTask;
  onToggle: (task: StudyTask) => void;
  onOpen: (task: StudyTask) => void;
}) {
  const t = useT();
  const state = stateOf(task);
  const done = state === "completed";
  const cancelled = state === "cancelled";
  const accent = taskAccent(task);
  return (
    <li
      className={clsx(
        "flex items-start gap-1.5 rounded-xl border-l-[5px] px-2 py-1.5 text-xs shadow-[0_6px_14px_-10px_rgba(31,47,107,.5)]",
        state === "overdue" ? "bg-[#fff1ee]" : "bg-white",
      )}
      style={{ borderLeftColor: accent.bg }}
    >
      <button
        type="button"
        role="checkbox"
        aria-checked={done}
        aria-label={done ? t("planner.markTodo") : t("planner.markDone")}
        disabled={cancelled}
        onClick={() => onToggle(task)}
        className={clsx(
          "mt-px flex h-4 w-4 shrink-0 items-center justify-center rounded-full border-2 border-[var(--vc-primary)] disabled:opacity-40",
          done ? "bg-[var(--vc-primary)] text-white" : "bg-white",
        )}
      >
        {done ? <Check className="h-2.5 w-2.5" aria-hidden /> : null}
      </button>
      <button
        type="button"
        onClick={() => onOpen(task)}
        className={clsx("min-w-0 flex-1 text-left leading-4 hover:text-brand", (done || cancelled) && "text-muted line-through")}
      >
        <span className="line-clamp-2">{taskTitle(task, t)}</span>
        <span className="tabular text-faint">{t("planner.minutes", { n: task.minutes })}</span>
      </button>
    </li>
  );
}
