"use client";

import { AlertTriangle, ArrowRight, Check, CheckCircle2, Clock, GraduationCap, ListChecks, PartyPopper, Plus, Target } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import Link from "next/link";

import { Spiral } from "@/shared/fx/deco";
import { useT } from "@/shared/i18n/client";
import { parseDay, taskHref, taskTitle } from "@/features/planner/lib/planner";

import { PILL_YELLOW } from "./bits";
import { loadOf, stateOf } from "../lib/planner";
import type { TaskActions } from "./task-row";
import type { Planner } from "../hooks/use-planner";

/** Today's figures, worked out once for both the focus card and the strip. */
function figures(planner: Planner, today: string) {
  const overdue = planner.tasks.filter((task) => stateOf(task) === "overdue");
  const todays = planner.tasks.filter((task) => task.planned_for === today && stateOf(task) !== "cancelled");
  const pending = todays.filter((task) => stateOf(task) === "pending");
  const finished = todays.length - pending.length;
  const exam = planner.exams.filter((item) => item.days_left >= 0).sort((a, b) => a.days_left - b.days_left)[0];
  return { overdue, todays, pending, finished, ratio: todays.length > 0 ? finished / todays.length : 0, exam };
}

type Fact = { icon: LucideIcon; label: string; value: string; warn?: boolean };

function factsOf(planner: Planner, today: string, t: ReturnType<typeof useT>): Fact[] {
  const { overdue, pending, exam } = figures(planner, today);
  return [
    { icon: Clock, label: t("plx.tile.left"), value: pending.length > 0 ? t("plx.tile.leftValue", { minutes: loadOf(pending) }) : "—" },
    { icon: AlertTriangle, label: t("plx.tile.overdue"), value: String(overdue.length), warn: overdue.length > 0 },
    {
      icon: GraduationCap,
      label: t("plx.tile.exam"),
      value: exam ? (exam.days_left === 0 ? t("plx.tile.examToday") : t("plx.tile.examValue", { days: exam.days_left })) : "—",
    },
  ];
}

/** The one task to do now, on a navy card. */
export function PlanFocus({ planner, actions, today, onAdd }: { planner: Planner; actions: TaskActions; today: string; onAdd: (day: string) => void }) {
  const t = useT();
  const { overdue, todays, pending } = figures(planner, today);
  const focus = overdue[0] ?? pending[0] ?? null;
  const lateDays = focus && stateOf(focus) === "overdue" ? Math.max(1, Math.round((parseDay(today).getTime() - parseDay(focus.planned_for).getTime()) / 86_400_000)) : 0;
  const href = focus ? taskHref(focus) : null;
  const FocusIcon = focus ? (lateDays > 0 ? AlertTriangle : Target) : todays.length > 0 ? CheckCircle2 : PartyPopper;
  return (
    <section aria-labelledby="plan-focus">
      <div className="relative flex min-h-[220px] flex-col overflow-hidden rounded-[32px] bg-[var(--vc-primary)] p-6 text-white sm:p-8">
        <Spiral tight width={2.6} className="vc-spin pointer-events-none absolute -bottom-16 -right-12 h-52 w-52 text-white/10" />
        <p id="plan-focus" className="relative inline-flex w-fit items-center gap-2 rounded-full bg-white/12 px-3.5 py-1.5 text-[12px] font-bold uppercase tracking-wider text-[var(--vc-sun2)] rtl:tracking-normal">
          <FocusIcon className="h-4 w-4" strokeWidth={2.2} aria-hidden />
          {t("plx.focus.label")}
        </p>
        {focus ? (
          <>
            <h2 className="font-display relative mt-4 text-[26px] leading-[1.18] sm:text-[32px] [text-wrap:balance]">{taskTitle(focus, t)}</h2>
            <p className="relative mt-2 max-w-[48ch] text-[15px] leading-relaxed text-white/75">
              {lateDays > 0
                ? t("plx.focus.lateBody", { count: lateDays, minutes: focus.minutes })
                : t("plx.focus.body", { minutes: focus.minutes, course: focus.subject_name ?? t("course.none") })}
            </p>
          </>
        ) : todays.length > 0 ? (
          <>
            <h2 className="font-display relative mt-4 text-[26px] leading-[1.18] sm:text-[32px]">{t("plx.focus.allDone")}</h2>
            <p className="relative mt-2 max-w-[48ch] text-[15px] leading-relaxed text-white/75">{t("plx.focus.allDoneBody")}</p>
          </>
        ) : (
          <>
            <h2 className="font-display relative mt-4 text-[26px] leading-[1.18] sm:text-[32px]">{t("pl.today.emptyTitle")}</h2>
            <p className="relative mt-2 max-w-[48ch] text-[15px] leading-relaxed text-white/75">{t("plx.focus.emptyBody")}</p>
          </>
        )}
        <div className="relative mt-auto flex flex-wrap items-center gap-3 pt-7">
          {focus ? (
            <>
              <button type="button" onClick={() => actions.onToggle(focus)} className={`${PILL_YELLOW} !border-[var(--vc-sun)] !py-2.5 pl-6`}>
                <Check className="h-[18px] w-[18px]" strokeWidth={2.6} aria-hidden />
                {t("plx.focus.done")}
              </button>
              {href ? (
                <Link
                  href={href}
                  className="inline-flex items-center gap-2 rounded-full border-2 border-white/50 px-5 py-2.5 text-[14px] font-bold text-white transition-colors hover:bg-white/10"
                >
                  {t("plx.focus.open")}
                  <ArrowRight className="h-4 w-4 rtl:rotate-180" aria-hidden />
                </Link>
              ) : null}
            </>
          ) : todays.length === 0 ? (
            <button type="button" onClick={() => onAdd(today)} className={`${PILL_YELLOW} !border-[var(--vc-sun)]`}>
              <Plus className="h-4 w-4" aria-hidden />
              {t("pl.addTask")}
            </button>
          ) : (
            <Link href="/quizzes" className="inline-flex items-center gap-2 rounded-full border-2 border-white/50 px-5 py-2.5 text-[14px] font-bold text-white hover:bg-white/10">
              {t("plx.focus.more")}
              <ArrowRight className="h-4 w-4 rtl:rotate-180" aria-hidden />
            </Link>
          )}
        </div>
      </div>
    </section>
  );
}

/** Today's progress as a ring with three facts: the first card of the right-hand rail. */
export function TodayRing({ planner, today }: { planner: Planner; today: string }) {
  const t = useT();
  const { todays, finished, ratio } = figures(planner, today);
  const R = 52;
  const C = 2 * Math.PI * R;
  const facts = factsOf(planner, today, t);
  return (
      <div className="flex flex-col gap-5 rounded-[32px] bg-[var(--vc-lav)] p-6">
        <div className="flex items-center gap-4">
          <div className="relative h-[116px] w-[116px] shrink-0">
            <svg viewBox="0 0 120 120" className="h-full w-full -rotate-90" role="img" aria-label={`${t("plx.tile.today")}: ${Math.round(ratio * 100)}%`}>
              <circle cx="60" cy="60" r={R} fill="none" stroke="#fff" strokeWidth="13" />
              <circle cx="60" cy="60" r={R} fill="none" stroke="#1f2f6b" strokeWidth="13" strokeLinecap="round" strokeDasharray={C} strokeDashoffset={C * (1 - ratio)} />
            </svg>
            <span className="absolute inset-0 grid place-items-center text-center leading-tight">
              <b className="tabular font-display text-[26px]">{todays.length > 0 ? `${finished}/${todays.length}` : "—"}</b>
            </span>
          </div>
          <div className="text-center sm:text-center lg:text-left">
            <p className="font-display text-[18px] leading-tight">{t("plx.tile.today")}</p>
            <p className="mt-1 text-[13px] text-[var(--vc-text)]">{todays.length > 0 ? t("home.today.progress", { done: finished, total: todays.length }) : t("pl.today.emptyTitle")}</p>
          </div>
        </div>
        <dl className="grid w-full grid-cols-1 gap-2 sm:flex-1 sm:grid-cols-3 lg:grid-cols-1">
          {facts.map((fact) => {
            const Icon = fact.icon;
            return (
              <div key={fact.label} className="flex items-center gap-2.5 rounded-2xl bg-white/70 px-3 py-2.5">
                <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-full ${fact.warn ? "bg-danger text-white" : "bg-[var(--vc-primary)] text-white"}`}>
                  <Icon className="h-4 w-4" strokeWidth={2.1} aria-hidden />
                </span>
                <span className="min-w-0 leading-tight">
                  <dd className="tabular text-[15px] font-bold">{fact.value}</dd>
                  <dt className="truncate text-[11px] font-bold text-[var(--vc-text)]">{fact.label}</dt>
                </span>
              </div>
            );
          })}
        </dl>
      </div>
  );
}
