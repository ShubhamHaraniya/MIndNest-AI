"use client";

import { CalendarPlus, ChevronLeft, ChevronRight } from "lucide-react";
import { useMemo, useState } from "react";

import clsx from "clsx";
import type { ReactNode } from "react";

import { HelpLink } from "@/shared/components/interactive";
import { PILL_YELLOW } from "@/shared/fx/soft";
import { Rich } from "@/shared/fx/vc";
import { ErrorState } from "@/shared/ui/interactive";
import { Skeleton } from "@/shared/ui/primitives";
import { useLocale, useT } from "@/shared/i18n/client";
import { addDays, formatDay, monthGrid, parseDay } from "@/features/planner/lib/planner";
import type { CalendarEvent, Subject } from "@/shared/lib/types";

import { dayLabel, monthStart, shiftMonth, weekDays } from "@/features/planner/lib/planner";
import { Conflicts } from "./conflicts";
import { EventDialog } from "./event-dialog";
import { AGENDA_DAYS, KINDS, KIND_DOT, MODES, groupByDay, type CalendarMode } from "../lib/model";
import { useCalendarContext, useCalendarRange } from "../hooks/use-calendar";
import { Agenda, DayList, DayView, MonthGrid, WeekGrid } from "./views";

/** The calendar: Month, Week, Day and Agenda over the same events (exams, deadlines, study tasks,
 *  revision, and the events the student adds), with a way to add one. `version` changes when the
 *  Google panel sent something, so the sync marks here stay current. */
export function CalendarView({
  subjects,
  version,
  onSyncChanged,
  aside,
}: {
  subjects: Subject[];
  version: number;
  onSyncChanged: () => void;
  /** Extra cards for the right-hand column (the Google Calendar panel). */
  aside?: ReactNode;
}) {
  const t = useT();
  const locale = useLocale();
  const [mode, setMode] = useState<CalendarMode>("month");
  const [anchor, setAnchor] = useState(() => formatDay(new Date()));
  const [selected, setSelected] = useState(() => formatDay(new Date()));
  const [dialog, setDialog] = useState<{ event: CalendarEvent | null; day: string } | null>(null);
  const [localVersion, setLocalVersion] = useState(0);

  const range = useMemo(() => {
    switch (mode) {
      case "month": {
        const grid = monthGrid(parseDay(monthStart(anchor)).getFullYear(), parseDay(monthStart(anchor)).getMonth());
        return { first: grid[0], last: grid[grid.length - 1] };
      }
      case "week": {
        const days = weekDays(anchor);
        return { first: days[0], last: days[6] };
      }
      case "day":
        return { first: anchor, last: anchor };
      default:
        return { first: anchor, last: addDays(anchor, AGENDA_DAYS - 1) };
    }
  }, [mode, anchor]);

  const { data, error, loading, reload } = useCalendarRange(range.first, range.last, version + localVersion);
  const { prefs, googleConnected } = useCalendarContext(version + localVersion);
  const today = data?.today ?? formatDay(new Date());
  const events = data?.events ?? [];
  const byDay = useMemo(() => groupByDay(events), [events]);

  function step(direction: -1 | 1) {
    if (mode === "month") setAnchor(shiftMonth(anchor, direction));
    else if (mode === "week") setAnchor(addDays(anchor, 7 * direction));
    else if (mode === "day") setAnchor(addDays(anchor, direction));
    else setAnchor(addDays(anchor, AGENDA_DAYS * direction));
  }

  function goToday() {
    setAnchor(today);
    setSelected(today);
  }

  function changed() {
    setLocalVersion((n) => n + 1);
    onSyncChanged();
  }

  const title =
    mode === "month"
      ? parseDay(monthStart(anchor)).toLocaleDateString(locale, { month: "long", year: "numeric" })
      : mode === "day"
        ? dayLabel(anchor, locale)
        : `${dayLabel(range.first, locale, "short")} – ${dayLabel(range.last, locale, "short")}`;

  const visibleDays = useMemo(() => {
    const days: string[] = [];
    for (let day = range.first; day <= range.last; day = addDays(day, 1)) {
      if (mode !== "month" || parseDay(day).getMonth() === parseDay(monthStart(anchor)).getMonth()) days.push(day);
    }
    return days;
  }, [range, mode, anchor]);

  const prevLabel = t(mode === "month" ? "pl.nav.prevMonth" : mode === "week" ? "pl.nav.prevWeek" : mode === "day" ? "calx.nav.prevDay" : "calx.nav.prevPage");
  const nextLabel = t(mode === "month" ? "pl.nav.nextMonth" : mode === "week" ? "pl.nav.nextWeek" : mode === "day" ? "calx.nav.nextDay" : "calx.nav.nextPage");

  const shared = {
    events,
    today,
    onEdit: (event: CalendarEvent) => setDialog({ event, day: event.day }),
    onAdd: (day: string) => setDialog({ event: null, day }),
  };

  const railDay = mode === "day" ? anchor : selected;
  const round = "grid h-10 w-10 place-items-center rounded-full border-2 border-[var(--vc-primary)] bg-white text-[var(--vc-primary)] transition-colors hover:bg-[var(--vc-lav)]";

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
        <div className="min-w-0">
          <h1 className="font-display text-[34px] leading-[1.1] sm:text-[42px] [text-wrap:balance]">
            <Rich text={t("calx2.title")} underline />
          </h1>
          <p className="mt-2 max-w-[56ch] text-[15px] leading-relaxed text-[var(--vc-text)]">{t("navdesc.calendar")}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <HelpLink section="calendar" />
          <button type="button" className={PILL_YELLOW} onClick={() => setDialog({ event: null, day: mode === "month" ? selected : anchor })}>
            <CalendarPlus className="h-4 w-4" aria-hidden />
            {t("calx.add")}
          </button>
        </div>
      </header>

      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-[28px] bg-[var(--vc-lav)] px-4 py-3 sm:px-5">
            <div className="flex flex-wrap items-center gap-2.5">
              <button type="button" aria-label={prevLabel} onClick={() => step(-1)} className={round}>
                <ChevronLeft className="h-4 w-4 rtl:rotate-180" aria-hidden />
              </button>
              <button type="button" aria-label={nextLabel} onClick={() => step(1)} className={round}>
                <ChevronRight className="h-4 w-4 rtl:rotate-180" aria-hidden />
              </button>
              <h2 className="font-display min-w-40 px-1 text-[20px] capitalize" aria-live="polite">
                {title}
              </h2>
              <button type="button" onClick={goToday} className="rounded-full bg-white px-4 py-1.5 text-[13px] font-bold text-[var(--vc-primary)] hover:bg-[var(--vc-soft)]">
                {t("calendar.today")}
              </button>
            </div>
            <div role="group" aria-label={t("calx.mode.label")} className="flex gap-1 rounded-full bg-white/70 p-1">
              {MODES.map((value) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={mode === value}
                  onClick={() => setMode(value)}
                  className={clsx(
                    "h-8 rounded-full px-3.5 text-[13px] font-bold transition-colors",
                    mode === value ? "bg-[var(--vc-primary)] text-white" : "text-[var(--vc-primary)] hover:bg-white",
                  )}
                >
                  {t(`calx.mode.${value}` as const)}
                </button>
              ))}
            </div>
          </div>

          {error && !data ? (
            <ErrorState compact description={error} onRetry={() => void reload()} />
          ) : !data ? (
            <div className="space-y-3" aria-hidden>
              <Skeleton className="h-8 w-64" />
              <Skeleton className="h-72 w-full" />
            </div>
          ) : (
            <div className={loading ? "opacity-70 transition-opacity" : "transition-opacity"} aria-busy={loading}>
              {error ? (
                <p role="alert" className="mb-3 text-sm text-danger">
                  {error}
                </p>
              ) : null}
              {prefs && mode !== "agenda" ? (
                <div className="mb-4">
                  <Conflicts
                    days={visibleDays}
                    byDay={byDay}
                    prefs={prefs}
                    onPick={(day) => {
                      setSelected(day);
                      if (mode === "week") setAnchor(day);
                      else if (mode === "day") setAnchor(day);
                    }}
                  />
                </div>
              ) : null}
              {mode === "month" ? <MonthGrid {...shared} anchor={anchor} selected={selected} onSelect={setSelected} /> : null}
              {mode === "week" ? <WeekGrid {...shared} anchor={anchor} /> : null}
              {mode === "day" ? <DayView {...shared} day={anchor} /> : null}
              {mode === "agenda" ? <Agenda {...shared} anchor={anchor} days={AGENDA_DAYS} /> : null}
            </div>
          )}
        </div>

        <aside aria-label={t("calx2.rail")} className="min-w-0 space-y-5">
          {mode !== "day" && mode !== "agenda" ? (
            <DayList day={railDay} events={byDay.get(railDay) ?? []} onEdit={shared.onEdit} onAdd={shared.onAdd} />
          ) : null}
          <section aria-label={t("calendar.legend")} className="rounded-[28px] bg-[var(--vc-soft)] px-5 py-4">
            <h2 className="font-display text-[17px]">{t("calx2.legend")}</h2>
            <ul className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-[13px] text-[var(--vc-text)]">
              {KINDS.map((kind) => (
                <li key={kind} className="inline-flex items-center gap-2">
                  <span className={`h-2.5 w-2.5 rounded-full ${KIND_DOT[kind]}`} aria-hidden />
                  {t(`calendar.kind.${kind}` as const)}
                </li>
              ))}
            </ul>
          </section>
          {aside}
        </aside>
      </div>

      <EventDialog
        open={dialog !== null}
        event={dialog?.event ?? null}
        defaultDay={dialog?.day ?? today}
        subjects={subjects}
        googleConnected={googleConnected}
        onClose={() => setDialog(null)}
        onChanged={changed}
      />
    </div>
  );
}
