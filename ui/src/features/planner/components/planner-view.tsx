"use client";

import { CalendarDays, CalendarPlus, CalendarRange, ListChecks, Route, Sparkles, Sun } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useMemo, useState } from "react";

import { HelpLink } from "@/shared/components/interactive";
import { Rich } from "@/shared/fx/vc";
import { ConfirmDialog } from "@/shared/ui/interactive";
import { ErrorState } from "@/shared/ui/interactive";
import { Skeleton } from "@/shared/ui/primitives";
import { useLocale, useT } from "@/shared/i18n/client";
import clsx from "clsx";
import { taskTitle } from "@/features/planner/lib/planner";
import type { StudyTask, Subject } from "@/shared/lib/types";

import { ExamsPanel } from "./exams-panel";
import { MODES, dayLabel, stateOf, type PlannerMode } from "../lib/planner";
import { MonthView } from "./month-view";
import { OverloadBanner } from "./overload-banner";
import { PlanDialog } from "./plan-dialog";
import { PlanFocus, TodayRing } from "./plan-hero";
import { DayRibbon } from "./day-ribbon";
import { PILL_OUTLINE, PILL_YELLOW } from "./bits";
import { PrefsPanel } from "./prefs-panel";
import { TaskDialog } from "./task-dialog";
import type { TaskActions } from "./task-row";
import { TasksView } from "./tasks-view";
import { TimelineView } from "./timeline-view";
import { TodayView, UpNext } from "./today-view";
import { usePlanner } from "../hooks/use-planner";
import { WeekView } from "./week-view";

/** The study planner: Today, Week, Month, Timeline and Tasks over the same list of tasks, with the
 *  plan maker, study time and exams beside them. */
const MODE_ICONS: Record<PlannerMode, LucideIcon> = { today: Sun, week: CalendarRange, month: CalendarDays, timeline: Route, tasks: ListChecks };

export function PlannerView({ subjects }: { subjects: Subject[] }) {
  const t = useT();
  const locale = useLocale();
  const planner = usePlanner();
  const [mode, setMode] = useState<PlannerMode>("today");
  const [anchor, setAnchor] = useState<string | null>(null);
  const [dialog, setDialog] = useState<{ task: StudyTask | null; day: string } | null>(null);
  const [deleting, setDeleting] = useState<StudyTask | null>(null);
  const [planning, setPlanning] = useState(false);
  const today = planner.today;

  const actions: TaskActions = useMemo(
    () => ({
      onToggle: (task) => void planner.update(task, { status: stateOf(task) === "completed" ? "todo" : "done" }),
      onCancel: (task) => void planner.update(task, { status: "cancelled" }),
      onRestore: (task) => void planner.update(task, { status: "todo" }),
      onEdit: (task) => setDialog({ task, day: task.planned_for }),
      onDelete: (task) => setDeleting(task),
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [planner.update],
  );

  if (planner.error && !today) {
    return <ErrorState compact description={planner.error} onRetry={() => void planner.reload()} />;
  }
  if (planner.loading || !today) {
    return (
      <div className="space-y-3" aria-hidden>
        <Skeleton className="h-9 w-80" />
        <Skeleton className="h-48 w-full" />
        <Skeleton className="h-32 w-full" />
      </div>
    );
  }

  const day = anchor ?? today;
  const hasPlan = planner.tasks.some((task) => task.source === "plan" && task.status === "todo");

  const exams = <ExamsPanel exams={planner.exams} subjects={subjects} onChanged={() => void planner.reload()} />;
  const openAdd = (target: string) => setDialog({ task: null, day: target });

  return (
    <div className="space-y-7">
      <header className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
        <div className="min-w-0">
          <p className="text-[13px] font-bold text-[var(--vc-text)]">{dayLabel(today, locale)}</p>
          <h1 className="font-display mt-1 text-[34px] leading-[1.1] sm:text-[42px] [text-wrap:balance]">
            <Rich text={t("plx2.title")} underline />
          </h1>
          <p className="mt-2 max-w-[56ch] text-[15px] leading-relaxed text-[var(--vc-text)]">{t("navdesc.planner")}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <HelpLink section="planner" />
          <button type="button" className={PILL_OUTLINE} onClick={() => openAdd(day)}>
            <CalendarPlus className="h-4 w-4" aria-hidden />
            {t("pl.addTask")}
          </button>
          <button type="button" className={PILL_YELLOW} onClick={() => setPlanning(true)}>
            <Sparkles className="h-4 w-4" aria-hidden />
            {hasPlan ? t("planner.make.again") : t("planner.make.button")}
          </button>
        </div>
      </header>

      <div role="group" aria-label={t("pl.mode.label")} className="-mx-1 flex max-w-full gap-1 overflow-x-auto rounded-full bg-[var(--vc-lav)] p-1.5 sm:inline-flex">
        {MODES.map((value) => {
          const Icon = MODE_ICONS[value];
          const active = mode === value;
          return (
            <button
              key={value}
              type="button"
              aria-pressed={active}
              onClick={() => setMode(value)}
              className={clsx(
                "inline-flex h-10 shrink-0 items-center gap-2 rounded-full px-2.5 text-[13px] font-bold transition-colors sm:px-5 sm:text-[14px]",
                active ? "bg-[var(--vc-primary)] text-white" : "text-[var(--vc-primary)] hover:bg-white/60",
              )}
            >
              <Icon className="hidden h-4 w-4 sm:block" aria-hidden />
              {t(`pl.mode.${value}` as const)}
            </button>
          );
        })}
      </div>

      <OverloadBanner
        planner={planner}
        onShowDay={(target) => {
          setAnchor(target);
          setMode("week");
        }}
      />

      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_23rem]">
        <div className="min-w-0 space-y-6">
          {mode === "today" ? <DayRibbon planner={planner} day={day} today={today} onPick={(value) => setAnchor(value === today ? null : value)} /> : null}
          {mode === "today" ? <PlanFocus planner={planner} actions={actions} today={today} onAdd={openAdd} /> : null}
          {mode === "today" ? <TodayView planner={planner} actions={actions} today={today} day={day} onAdd={openAdd} /> : null}
          {mode === "week" ? (
            <WeekView planner={planner} anchor={day} onAnchor={setAnchor} today={today} onToggle={actions.onToggle} onOpen={actions.onEdit} onAdd={openAdd} />
          ) : null}
          {mode === "month" ? <MonthView planner={planner} anchor={day} onAnchor={setAnchor} actions={actions} today={today} onAdd={openAdd} /> : null}
          {mode === "timeline" ? <TimelineView planner={planner} actions={actions} today={today} /> : null}
          {mode === "tasks" ? <TasksView planner={planner} actions={actions} today={today} onAdd={openAdd} /> : null}
        </div>

        <aside aria-label={t("plr.rail")} className="min-w-0 space-y-6">
          <TodayRing planner={planner} today={today} />
          {mode === "today" ? <UpNext planner={planner} actions={actions} today={today} day={day} /> : null}
          {exams}
          {planner.prefs ? <PrefsPanel prefs={planner.prefs} onSave={planner.savePreferences} /> : null}
        </aside>
      </div>

      <TaskDialog
        open={dialog !== null}
        task={dialog?.task ?? null}
        defaultDay={dialog?.day ?? today}
        subjects={subjects}
        onClose={() => setDialog(null)}
        onAdd={planner.add}
        onUpdate={planner.update}
      />

      <PlanDialog open={planning} hasPlan={hasPlan} onClose={() => setPlanning(false)} onGenerate={planner.generate} />

      <ConfirmDialog
        open={deleting !== null}
        title={t("pl.delete.title", { name: deleting ? taskTitle(deleting, t) : "" })}
        description={deleting?.source === "plan" ? t("pl.delete.planBody") : t("pl.delete.body")}
        confirmLabel={t("common.delete")}
        onConfirm={async () => {
          if (deleting) await planner.remove(deleting);
        }}
        onClose={() => setDeleting(null)}
      />
    </div>
  );
}
