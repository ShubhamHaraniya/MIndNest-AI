"use client";

import { CalendarPlus, PartyPopper } from "lucide-react";
import { ProgressBar } from "@/shared/ui/primitives";
import { useLocale, useT } from "@/shared/i18n/client";

import { PILL_OUTLINE, PlanCard } from "./bits";
import { LoadMeter } from "./day-bits";
import { dayLabel, isOpen, loadOf, stateOf } from "../lib/planner";
import { TaskList, type TaskActions } from "./task-row";
import type { Planner } from "../hooks/use-planner";

/** The chosen day's list with progress, what is overdue, and what comes next; `side` (the exams) sits beside them. */
export function TodayView({
  planner,
  actions,
  onAdd,
  today,
  day,
}: {
  planner: Planner;
  actions: TaskActions;
  onAdd: (day: string) => void;
  today: string;
  /** The day shown; today unless the student picked another. */
  day: string;
}) {
  const t = useT();
  const locale = useLocale();
  const overdue = planner.tasks.filter((task) => stateOf(task) === "overdue");
  const dayTasks = planner.tasks.filter((task) => task.planned_for === day);
  const active = dayTasks.filter((task) => stateOf(task) !== "cancelled");
  const finished = active.filter((task) => stateOf(task) === "completed").length;
  const cancelled = dayTasks.length - active.length;
  const allDone = active.length > 0 && finished === active.length;

  return (
    <div className="min-w-0 space-y-6">
      {overdue.length > 0 && day === today ? (
        <PlanCard id="overdue" tone="alert" title={t("pl.overdue.title", { count: overdue.length })} sub={t("pl.overdue.hint")}>
          <TaskList tasks={overdue} actions={actions} today={today} showDay label={t("pl.overdue.label")} />
        </PlanCard>
      ) : null}

      <PlanCard
        id="today"
        title={day === today ? t("planner.today") : dayLabel(day, locale, "weekday")}
        sub={dayLabel(day, locale)}
        action={
          <button type="button" className={PILL_OUTLINE} onClick={() => onAdd(day)}>
            <CalendarPlus className="h-4 w-4" aria-hidden />
            {t("pl.addTask")}
          </button>
        }
      >
        {active.length > 0 ? (
          <div className="mb-4 space-y-2 rounded-[22px] bg-white px-4 py-3.5">
            <div className="flex items-baseline justify-between gap-3 text-[13px] font-bold text-[var(--vc-text)]">
              <span>{t("planner.progress", { done: finished, total: active.length, minutes: loadOf(active) })}</span>
              {cancelled > 0 ? <span className="font-normal">{t("pl.cancelledCount", { count: cancelled })}</span> : null}
            </div>
            <ProgressBar value={finished / active.length} tone={allDone ? "success" : "brand"} label={t("planner.today")} />
            <LoadMeter minutes={loadOf(active)} limit={planner.dailyMinutes} dayOff={false} compact />
          </div>
        ) : null}
        {dayTasks.length === 0 ? (
          <div className="grid place-items-center gap-3 rounded-[24px] bg-white px-6 py-10 text-center">
            <span className="grid h-14 w-14 place-items-center rounded-full bg-[var(--vc-sun2)] text-[var(--vc-ink)]">
              <PartyPopper className="h-6 w-6" aria-hidden />
            </span>
            <div>
              <p className="font-display text-[18px]">{t("pl.today.emptyTitle")}</p>
              <p className="mx-auto mt-1 max-w-[40ch] text-[13px] text-[var(--vc-text)]">{t("planner.todayEmpty")}</p>
            </div>
          </div>
        ) : (
          <TaskList tasks={dayTasks} actions={actions} today={today} label={dayLabel(day, locale)} />
        )}
      </PlanCard>
    </div>
  );
}

/** The next few open tasks after the chosen day: a card of the right-hand rail. */
export function UpNext({ planner, actions, today, day }: { planner: Planner; actions: TaskActions; today: string; day: string }) {
  const t = useT();
  const next = planner.tasks.filter((task) => task.planned_for > day && isOpen(task)).slice(0, 5);
  return (
    <PlanCard id="next" tone="lav" title={t("planner.upcoming")}>
      {next.length === 0 ? (
        <p className="rounded-[22px] bg-white px-4 py-6 text-center text-[13px] text-[var(--vc-text)]">{t("pl.next.empty")}</p>
      ) : (
        <TaskList tasks={next} actions={actions} today={today} showDay compact label={t("planner.upcoming")} />
      )}
    </PlanCard>
  );
}
