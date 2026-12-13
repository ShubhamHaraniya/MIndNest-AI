import type { TFunction } from "@/shared/i18n/translate";
import type { StudyTask, Overload, TaskState } from "@/shared/lib/types";
import type { Tone } from "@/shared/ui/primitives";

/** A "YYYY-MM-DD" string as a local Date (never shifted by the time zone). */
export function parseDay(value: string): Date {
  const [year, month, day] = value.split("-").map(Number);
  return new Date(year, month - 1, day);
}

export function formatDay(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function addDays(value: string, days: number): string {
  const date = parseDay(value);
  date.setDate(date.getDate() + days);
  return formatDay(date);
}

/** The six weeks (Monday first) that show a month, as day strings. */
export function monthGrid(year: number, month: number): string[] {
  const first = new Date(year, month, 1);
  const offset = (first.getDay() + 6) % 7; // Monday = 0
  const start = new Date(year, month, 1 - offset);
  return Array.from({ length: 42 }, (_, i) => {
    const d = new Date(start);
    d.setDate(start.getDate() + i);
    return formatDay(d);
  });
}

/** What to show for a task: the planner's own tasks are translated, the student's are as typed. */
export function taskTitle(
  task: { title: string; template: string | null; params: Record<string, string | number> | null },
  t: TFunction,
): string {
  if (!task.template) return task.title;
  // The key is built from the template name the server stored; an unknown one falls back to
  // the English title instead of showing a raw key.
  const key = `planner.t.${task.template}` as Parameters<TFunction>[0];
  const text = t(key, (task.params ?? {}) as Record<string, string | number>);
  return text === key ? task.title : text;
}

/** Where a planned task leads. */
export function taskHref(task: Pick<StudyTask, "kind" | "assignment_id">): string | null {
  if (task.kind === "assignment" && task.assignment_id) return `/assignments/${task.assignment_id}`;
  if (task.kind === "revise" || task.kind === "quiz") return "/quizzes";
  return null;
}

export function totalMinutes(tasks: StudyTask[]): number {
  return tasks.reduce((sum, task) => sum + task.minutes, 0);
}

export const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6] as const; // Monday first, as the API counts them

export function weekdayName(index: number, locale: string): string {
  // 2024-01-01 was a Monday.
  return new Date(2024, 0, 1 + index).toLocaleDateString(locale, { weekday: "short" });
}

// ---- model.ts ----

export type PlannerMode = "today" | "week" | "month" | "timeline" | "tasks";
export const MODES: PlannerMode[] = ["today", "week", "month", "timeline", "tasks"];

/** How many days back (for what is overdue) and ahead the planner loads at once. The API allows
 *  at most 120 days in one request. */
export const BACK_DAYS = 30;
export const SPAN_DAYS = 120;

export const STATE_TONE: Record<TaskState, Tone> = {
  pending: "neutral",
  completed: "success",
  overdue: "danger",
  cancelled: "neutral",
};

/** The state to show. Older servers did not send one, so fall back to the stored status. */
export function stateOf(task: StudyTask): TaskState {
  if (task.state) return task.state;
  return task.status === "done" ? "completed" : task.status === "todo" ? "pending" : "cancelled";
}

export function isOpen(task: StudyTask): boolean {
  const state = stateOf(task);
  return state === "pending" || state === "overdue";
}

/** Monday of the week that holds `value`. */
export function weekStart(value: string): string {
  const date = parseDay(value);
  return addDays(value, -((date.getDay() + 6) % 7));
}

export function weekDays(value: string): string[] {
  const first = weekStart(value);
  return Array.from({ length: 7 }, (_, i) => addDays(first, i));
}

export function monthStart(value: string): string {
  const date = parseDay(value);
  return formatDay(new Date(date.getFullYear(), date.getMonth(), 1));
}

export function shiftMonth(value: string, by: number): string {
  const date = parseDay(value);
  return formatDay(new Date(date.getFullYear(), date.getMonth() + by, 1));
}

export function groupByDay(tasks: StudyTask[]): Map<string, StudyTask[]> {
  const groups = new Map<string, StudyTask[]>();
  for (const task of tasks) {
    const list = groups.get(task.planned_for);
    if (list) list.push(task);
    else groups.set(task.planned_for, [task]);
  }
  return groups;
}

/** Minutes that count towards a day's load: to do or done, not cancelled. */
export function loadOf(tasks: StudyTask[]): number {
  return tasks.reduce((sum, task) => (stateOf(task) === "cancelled" ? sum : sum + task.minutes), 0);
}

export function overloadMap(overload: Overload[]): Map<string, Overload> {
  return new Map(overload.map((entry) => [entry.day, entry]));
}

export type TaskFilter = "open" | "overdue" | "completed" | "cancelled" | "all";
export const FILTERS: TaskFilter[] = ["open", "overdue", "completed", "cancelled", "all"];

export function matchesFilter(task: StudyTask, filter: TaskFilter): boolean {
  const state = stateOf(task);
  switch (filter) {
    case "open":
      return state === "pending" || state === "overdue";
    case "overdue":
      return state === "overdue";
    case "completed":
      return state === "completed";
    case "cancelled":
      return state === "cancelled";
    default:
      return true;
  }
}

export function countStates(tasks: StudyTask[]): Record<TaskState, number> {
  const counts: Record<TaskState, number> = { pending: 0, completed: 0, overdue: 0, cancelled: 0 };
  for (const task of tasks) counts[stateOf(task)] += 1;
  return counts;
}

export function dayLabel(value: string, locale: string, style: "long" | "short" | "weekday" = "long"): string {
  const date = parseDay(value);
  if (style === "weekday") return date.toLocaleDateString(locale, { weekday: "short" });
  if (style === "short") return date.toLocaleDateString(locale, { day: "numeric", month: "short" });
  return date.toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" });
}
