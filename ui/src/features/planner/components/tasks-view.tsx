"use client";

import clsx from "clsx";
import { ListChecks, Search } from "lucide-react";
import { useMemo, useState } from "react";

import { useT } from "@/shared/i18n/client";
import type { MessageKey } from "@/shared/i18n/translate";
import { taskTitle } from "@/features/planner/lib/planner";
import type { StudyTask } from "@/shared/lib/types";

import { PILL_YELLOW, PlanCard } from "./bits";
import { addDays, stateOf } from "../lib/planner";
import { TaskList, type TaskActions } from "./task-row";
import type { Planner } from "../hooks/use-planner";

type Bucket = "overdue" | "today" | "week" | "later" | "done";
const BUCKETS: Bucket[] = ["overdue", "today", "week", "later", "done"];

function bucketOf(task: StudyTask, today: string): Bucket | null {
  const state = stateOf(task);
  if (state === "cancelled") return null;
  if (state === "completed") return "done";
  if (state === "overdue") return "overdue";
  if (task.planned_for <= today) return "today";
  if (task.planned_for <= addDays(today, 7)) return "week";
  return "later";
}

/** Every task as a board: what is late, what is for today, this week, later, and what is done. Course chips and a search narrow it down. */
export function TasksView({ planner, actions, onAdd, today }: { planner: Planner; actions: TaskActions; onAdd: (day: string) => void; today: string }) {
  const t = useT();
  const [subject, setSubject] = useState("");
  const [query, setQuery] = useState("");

  const subjects = useMemo(() => {
    const seen = new Map<string, string>();
    for (const task of planner.tasks) if (task.subject_id && task.subject_name) seen.set(task.subject_id, task.subject_name);
    return [...seen.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  }, [planner.tasks]);

  const buckets = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase();
    const out: Record<Bucket, StudyTask[]> = { overdue: [], today: [], week: [], later: [], done: [] };
    for (const task of planner.tasks) {
      if (subject && task.subject_id !== subject) continue;
      if (needle && !taskTitle(task, t).toLocaleLowerCase().includes(needle)) continue;
      const bucket = bucketOf(task, today);
      if (bucket) out[bucket].push(task);
    }
    out.done.reverse();
    return out;
  }, [planner.tasks, subject, query, today, t]);

  if (planner.tasks.length === 0) {
    return (
      <div className="grid place-items-center gap-4 rounded-[32px] bg-[var(--vc-soft)] px-6 py-14 text-center">
        <span className="grid h-14 w-14 place-items-center rounded-full bg-[var(--vc-sun2)] text-[var(--vc-ink)]">
          <ListChecks className="h-6 w-6" aria-hidden />
        </span>
        <div>
          <p className="font-display text-[20px]">{t("pl.tasks.emptyTitle")}</p>
          <p className="mx-auto mt-1 max-w-[42ch] text-[14px] text-[var(--vc-text)]">{t("pl.tasks.emptyBody")}</p>
        </div>
        <button type="button" className={PILL_YELLOW} onClick={() => onAdd(today)}>
          {t("pl.addTask")}
        </button>
      </div>
    );
  }

  const shown = BUCKETS.filter((bucket) => buckets[bucket].length > 0);
  const chip = (active: boolean) =>
    clsx(
      "shrink-0 rounded-full px-3.5 py-1.5 text-[13px] font-bold transition-colors",
      active ? "bg-[var(--vc-primary)] text-white" : "bg-[var(--vc-lav)] text-[var(--vc-primary)] hover:bg-[var(--vc-lav2)]",
    );

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <label className="relative block w-full sm:w-64">
          <Search className="pointer-events-none absolute start-4 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--vc-lav3)]" aria-hidden />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t("pl.tasks.search")}
            aria-label={t("pl.tasks.search")}
            className="h-10 w-full rounded-full border-2 border-[var(--vc-lav)] bg-white ps-10 pe-4 text-[14px] outline-none focus:border-[var(--vc-primary)]"
          />
        </label>
        {subjects.length > 0 ? (
          <div className="-mx-1 flex max-w-full gap-1.5 overflow-x-auto px-1 py-0.5" role="group" aria-label={t("assign.create.subject")}>
            <button type="button" aria-pressed={subject === ""} className={chip(subject === "")} onClick={() => setSubject("")}>
              {t("pl.tasks.allSubjects")}
            </button>
            {subjects.map(([id, name]) => (
              <button key={id} type="button" aria-pressed={subject === id} className={chip(subject === id)} onClick={() => setSubject(subject === id ? "" : id)}>
                {name}
              </button>
            ))}
          </div>
        ) : null}
      </div>

      {shown.length === 0 ? (
        <p className="rounded-[28px] bg-[var(--vc-soft)] px-6 py-10 text-center text-[14px] text-[var(--vc-text)]">{t("pl.tasks.noneBody")}</p>
      ) : (
        <div className="grid items-start gap-5 lg:grid-cols-2">
          {shown.map((bucket) => (
            <PlanCard
              key={bucket}
              id={`bucket-${bucket}`}
              tone={bucket === "overdue" ? "alert" : bucket === "today" ? "lav" : "soft"}
              title={t(`plb.${bucket}` as MessageKey)}
              sub={t("pl.tasks.count", { count: buckets[bucket].length })}
              className={clsx(bucket === "done" && "lg:col-span-2")}
            >
              <TaskList tasks={buckets[bucket]} actions={actions} today={today} showDay={bucket !== "today"} compact label={t(`plb.${bucket}` as MessageKey)} />
            </PlanCard>
          ))}
        </div>
      )}
    </div>
  );
}
