"use client";

import clsx from "clsx";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useMemo } from "react";

import { useLocale, useT } from "@/shared/i18n/client";
import { addDays, parseDay } from "@/features/planner/lib/planner";

import { dayLabel, groupByDay, loadOf, overloadMap, stateOf, weekDays } from "../lib/planner";
import type { Planner } from "../hooks/use-planner";

/** The week as seven big dates: pick one to see its tasks. Each shows how full the day is, with a yellow dot for an exam and a red one when the day is too full. */
export function DayRibbon({ planner, day, today, onPick }: { planner: Planner; day: string; today: string; onPick: (day: string) => void }) {
  const t = useT();
  const locale = useLocale();
  const days = weekDays(day);
  const first = days[0];
  const last = days[6];
  const { show } = planner;
  useEffect(() => {
    show(first, last);
  }, [show, first, last]);
  const byDay = useMemo(() => groupByDay(planner.tasks), [planner.tasks]);
  const over = useMemo(() => overloadMap(planner.overload), [planner.overload]);
  const examDays = useMemo(() => new Set(planner.exams.map((exam) => exam.exam_on)), [planner.exams]);
  const month = parseDay(day).toLocaleDateString(locale, { month: "long", year: "numeric" });

  return (
    <section aria-label={month} className="rounded-[32px] bg-[var(--vc-lav)] px-2 pb-4 pt-3.5 sm:px-5">
      <div className="mb-2 flex items-center justify-between gap-3 px-2">
        <b className="font-display text-[17px]">{month}</b>
        {!days.includes(today) || day !== today ? (
          <button
            type="button"
            onClick={() => onPick(today)}
            className="rounded-full bg-white px-3.5 py-1 text-[12px] font-bold text-[var(--vc-primary)] hover:bg-[var(--vc-soft)]"
          >
            {t("planner.today")}
          </button>
        ) : null}
      </div>
      <div className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-1 sm:gap-3">
        <button
          type="button"
          aria-label={t("pl.nav.prevWeek")}
          onClick={() => onPick(addDays(day, -7))}
          className="grid h-8 w-8 place-items-center rounded-full bg-white text-[var(--vc-primary)] hover:bg-[var(--vc-soft)] sm:h-10 sm:w-10"
        >
          <ChevronLeft className="h-5 w-5 rtl:rotate-180" aria-hidden />
        </button>
        <ol className="grid grid-cols-7 gap-1 sm:gap-2.5">
          {days.map((value) => {
            const tasks = byDay.get(value) ?? [];
            const live = tasks.filter((task) => stateOf(task) !== "cancelled");
            const minutes = loadOf(tasks);
            const full = minutes > planner.dailyMinutes;
            const selected = value === day;
            const isToday = value === today;
            const off = planner.daysOff.includes((parseDay(value).getDay() + 6) % 7);
            const flagged = over.get(value);
            return (
              <li key={value}>
                <button
                  type="button"
                  aria-pressed={selected}
                  aria-label={`${dayLabel(value, locale)}${live.length ? ` · ${t("pl.month.tasks", { count: live.length })}` : ""}${flagged ? ` · ${t("pl.over.flag")}` : ""}`}
                  onClick={() => onPick(value)}
                  className={clsx(
                    "flex w-full flex-col items-center gap-1.5 rounded-[22px] px-0.5 py-2.5 transition-colors sm:py-3",
                    selected ? "bg-white shadow-[0_14px_26px_-18px_rgba(31,47,107,.7)]" : "hover:bg-white/50",
                    off && !selected && "opacity-60",
                  )}
                >
                  <span className="text-[11px] font-bold uppercase text-[var(--vc-text)] sm:text-[12px]">{dayLabel(value, locale, "weekday")}</span>
                  <span
                    className={clsx(
                      "tabular font-display relative grid h-8 w-8 place-items-center rounded-full text-[14px] sm:h-12 sm:w-12 sm:text-[18px]",
                      selected ? "bg-[var(--vc-primary)] text-white" : isToday ? "bg-[var(--vc-sun2)] text-[var(--vc-ink)]" : "bg-white text-[var(--vc-ink)]",
                    )}
                  >
                    {parseDay(value).getDate()}
                    {examDays.has(value) ? <i aria-hidden className="absolute -right-0.5 -top-0.5 h-3 w-3 rounded-full border-2 border-white bg-[var(--vc-sun)]" /> : null}
                    {flagged ? <i aria-hidden className="absolute -left-0.5 -top-0.5 h-3 w-3 rounded-full border-2 border-white bg-danger" /> : null}
                  </span>
                  <span aria-hidden className="h-1.5 w-6 overflow-hidden rounded-full bg-[var(--vc-lav3)]/35 sm:w-10">
                    <span
                      className={clsx("block h-full rounded-full", full ? "bg-danger" : "bg-[var(--vc-primary)]")}
                      style={{ width: `${Math.min(100, (minutes / Math.max(1, planner.dailyMinutes)) * 100)}%` }}
                    />
                  </span>
                  <span className="tabular text-[11px] font-bold text-[var(--vc-text)]">{minutes > 0 ? minutes : "·"}</span>
                </button>
              </li>
            );
          })}
        </ol>
        <button
          type="button"
          aria-label={t("pl.nav.nextWeek")}
          onClick={() => onPick(addDays(day, 7))}
          className="grid h-8 w-8 place-items-center rounded-full bg-white text-[var(--vc-primary)] hover:bg-[var(--vc-soft)] sm:h-10 sm:w-10"
        >
          <ChevronRight className="h-5 w-5 rtl:rotate-180" aria-hidden />
        </button>
      </div>
    </section>
  );
}
