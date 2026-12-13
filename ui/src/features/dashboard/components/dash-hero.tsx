import { CalendarCheck, FileUp, Flame, Layers, ListChecks, MessageSquare, Trophy } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import Link from "next/link";

import { nextStep } from "@/features/dashboard/components/home-hero";
import { Avatar, type AvatarProps } from "@/shared/fx/avatars";
import { Scallop, Spiral } from "@/shared/fx/deco";
import { BookCover, GhostBook, ShelfCell, ShelfPlank } from "@/shared/fx/book";
import { PillLink, Rich } from "@/shared/fx/vc";
import { Panel, PanelLink } from "@/shared/ui/primitives";
import { Reveal } from "@/shared/motion/motion";
import type { MessageKey, TFunction } from "@/shared/i18n/translate";
import { formatDay, parseDay, percent } from "@/shared/lib/format";
import type { DashboardData } from "@/shared/lib/types";

const ME: AvatarProps = { skin: "tan", hair: "#2a2140", style: "short", shirt: "#ffb800", extra: "cap", extraColor: "#1f2f6b" };
const SHADOW = "shadow-[0_18px_34px_-26px_rgba(31,47,107,.55)]";

/** The top of the page: the drawn student, the greeting and the day's plan in a line, and four round buttons for the main things to do. */
export function Greeting({ data, name, t, locale }: { data: DashboardData; name: string; t: TFunction; locale: string }) {
  const { total, minutes_total: minutes } = data.today_tasks;
  const day = new Date(`${data.today}T00:00:00`).toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" });
  const sub = total > 0 ? t("dash2.subPlan", { count: total, minutes }) : t("dash2.subEmpty");
  const doors: { href: string; icon: LucideIcon; label: MessageKey; main?: boolean }[] = [
    { href: "/chat", icon: MessageSquare, label: "dashboard.qaChat", main: true },
    { href: "/quizzes", icon: ListChecks, label: "dashboard.qaQuiz" },
    { href: "/subjects", icon: FileUp, label: "dashboard.qaUpload" },
    { href: "/planner", icon: CalendarCheck, label: "dashboard.qaPlan" },
  ];
  return (
    <Reveal as="header" className="flex flex-wrap items-center justify-between gap-x-10 gap-y-6">
      <div className="flex min-w-0 items-center gap-5">
        <div aria-hidden className="relative hidden h-[88px] w-[88px] shrink-0 overflow-hidden rounded-full bg-[var(--vc-sun2)] sm:block">
          <Avatar {...ME} bg="transparent" className="absolute inset-x-0 -bottom-2 mx-auto h-[86px] w-[86px]" />
        </div>
        <div className="min-w-0">
          <p className="text-[13px] font-bold text-[var(--vc-text)]">{day}</p>
          <h1 className="font-display mt-1 text-[32px] leading-[1.1] sm:text-[42px] [text-wrap:balance]">
            <Rich text={t("dash2.hello", { name })} underline />
          </h1>
          <p className="mt-2 max-w-[56ch] text-[15px] leading-relaxed text-[var(--vc-text)]">{sub}</p>
        </div>
      </div>
      <nav aria-label={t("dash3.today")} className="grid w-full grid-cols-2 gap-2.5 sm:flex sm:w-auto sm:flex-wrap">
        {doors.map((door) => {
          const Icon = door.icon;
          return (
            <Link
              key={door.href}
              href={door.href}
              className={`group inline-flex items-center gap-2.5 rounded-full border-2 border-[var(--vc-primary)] py-1.5 pl-1.5 pr-4 text-[14px] font-bold transition-colors ${
                door.main ? "bg-[var(--vc-sun2)] text-[var(--vc-ink)]" : "bg-white text-[var(--vc-primary)] hover:bg-[var(--vc-lav)]"
              }`}
            >
              <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-[var(--vc-primary)] text-white">
                <Icon className="h-4 w-4" strokeWidth={2.2} aria-hidden />
              </span>
              <span className="leading-tight">{t(door.label)}</span>
            </Link>
          );
        })}
      </nav>
    </Reveal>
  );
}

/** Four figures in one calm strip: streak, today's tasks, cards due, quiz average. */
export function StatsStrip({ data, t }: { data: DashboardData; t: TFunction }) {
  const { total, done } = data.today_tasks;
  const items: { icon: LucideIcon; value: string; label: string }[] = [
    { icon: Flame, value: String(data.streak_days), label: t("home.kpi.streak") },
    { icon: ListChecks, value: total > 0 ? `${done}/${total}` : "—", label: t("home.kpi.today") },
    { icon: Layers, value: String(data.stats.revision_due), label: t("home.kpi.cards") },
    { icon: Trophy, value: percent(data.stats.quiz_average), label: t("home.kpi.quiz") },
  ];
  return (
    <ul className="grid grid-cols-2 gap-x-4 gap-y-5 rounded-[32px] bg-[var(--vc-lav)] px-6 py-5 sm:grid-cols-4 sm:px-8">
      {items.map((item, index) => {
        const Icon = item.icon;
        return (
          <li key={item.label} className={`flex items-center gap-3.5 ${index > 0 ? "sm:border-l sm:border-[var(--vc-lav3)]/50 sm:pl-6" : ""}`}>
            <span className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-white text-[var(--vc-primary)]">
              <Icon className="h-5 w-5" strokeWidth={2.1} aria-hidden />
            </span>
            <span className="leading-tight">
              <b className="tabular font-display block text-[24px]">{item.value}</b>
              <span className="block text-[12px] font-bold text-[var(--vc-text)]">{item.label}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/** The one thing to do next, as a navy card with today's progress ring. */
export function NextStepCard({ data, t }: { data: DashboardData; t: TFunction }) {
  const step = nextStep(data, t);
  const Icon = step.icon;
  const { total, done, minutes_total, minutes_done } = data.today_tasks;
  const ratio = total > 0 ? done / total : 0;
  const R = 40;
  const C = 2 * Math.PI * R;
  return (
    <section aria-labelledby="next-step" className="relative flex h-full min-h-[300px] flex-col overflow-hidden rounded-[32px] bg-[var(--vc-primary)] p-6 text-white">
      <Spiral tight width={2.6} className="vc-spin pointer-events-none absolute -bottom-14 -right-12 h-44 w-44 text-white/10" />
      <div className="relative flex items-start justify-between gap-3">
        <p id="next-step" className="inline-flex items-center gap-2 rounded-full bg-white/12 px-3.5 py-1.5 text-[12px] font-bold uppercase tracking-wider text-[var(--vc-sun2)] rtl:tracking-normal">
          <Icon className="h-4 w-4" strokeWidth={2.2} aria-hidden />
          {t("home.next.label")}
        </p>
        <div className="relative h-[64px] w-[64px] shrink-0">
          <svg viewBox="0 0 100 100" className="h-full w-full -rotate-90" role="img" aria-label={`${t("home.kpi.today")}: ${Math.round(ratio * 100)}%`}>
            <circle cx="50" cy="50" r={R} fill="none" stroke="rgba(255,255,255,.18)" strokeWidth="10" />
            <circle cx="50" cy="50" r={R} fill="none" stroke="#ffb800" strokeWidth="10" strokeLinecap="round" strokeDasharray={C} strokeDashoffset={C * (1 - ratio)} />
          </svg>
          <b className="tabular absolute inset-0 grid place-items-center text-[14px]">{Math.round(ratio * 100)}%</b>
        </div>
      </div>
      <h2 className="font-display relative mt-4 text-[24px] leading-[1.2] [text-wrap:balance]">{step.title}</h2>
      <p className="relative mt-2 text-[14px] leading-relaxed text-white/75">{step.body}</p>
      <div className="relative mt-auto flex flex-wrap items-center gap-x-5 gap-y-3 pt-6">
        <PillLink href={step.href} variant="yellow">
          {step.cta}
        </PillLink>
        {total > 0 ? (
          <span className="tabular text-[13px] font-bold text-white/70">
            {t("home.today.progress", { done, total })} · {minutes_done}/{minutes_total} {t("dashboard.minShort")}
          </span>
        ) : null}
      </div>
    </section>
  );
}

/** A heading for a block of the page, with an optional link on the right. */
export function SectionHead({ id, title, href, link }: { id: string; title: string; href?: string; link?: string }) {
  return (
    <div className="mb-4 flex items-center justify-between gap-3 px-1">
      <h2 id={id} className="font-display text-[22px]">
        {title}
      </h2>
      {href && link ? (
        <Link href={href} className="text-[13px] font-bold text-[var(--vc-primary)] underline-offset-2 hover:underline">
          {link}
        </Link>
      ) : null}
    </div>
  );
}

/** The student's subjects as books on a shelf (up to four), and a ghost book to add another. */
export function BookShelf({ data, t }: { data: DashboardData; t: TFunction }) {
  const courses = data.subjects.slice(0, 4);
  return (
    <section aria-labelledby="shelf-title">
      <SectionHead id="shelf-title" title={t("dashboard.subjectsTitle")} href="/subjects" link={t("dashboard.viewAll")} />
      <ul className="grid grid-cols-2 overflow-hidden rounded-[32px] bg-[#eef1fb] md:grid-cols-4">
        {courses.map((course) => {
          const ratio = course.materials > 0 ? course.materials_ready / course.materials : 0;
          return (
            <ShelfCell
              key={course.id}
              href={`/subjects/${course.id}`}
              label={course.name}
              book={
                <BookCover
                  id={course.id}
                  title={course.name}
                  code={[course.course_code, course.semester].filter(Boolean).join(" · ") || null}
                  ratio={ratio}
                  progressLabel={t("sj.shelf.files", { ready: course.materials_ready, total: course.materials })}
                />
              }
              caption={
                course.quiz_attempts > 0 ? (
                  <span className="tabular text-xs text-muted">{t("sj.shelf.quiz", { value: percent(course.quiz_average) })}</span>
                ) : null
              }
            />
          );
        })}
        {courses.length < 4 ? (
          <li className="flex min-w-0 flex-col">
            <div className="px-3 pb-0 pt-7 sm:px-6">
              <Link href="/subjects?new=1" aria-label={t("subjects.new")} className="book-link block rounded-xl outline-offset-[6px]">
                <GhostBook label={t("subjects.new")} />
              </Link>
            </div>
            <ShelfPlank />
            <div className="pb-6" />
          </li>
        ) : null}
      </ul>
    </section>
  );
}

/** The next seven days as a strip: each day a ring of planned against finished minutes; today is navy; a yellow dot marks an exam or deadline. */
export function WeekCard({ data, locale, t }: { data: DashboardData; locale: string; t: TFunction }) {
  const R = 19;
  const C = 2 * Math.PI * R;
  return (
    <Panel id="weekcard" title={t("dash3.week")} className="h-full" action={<PanelLink href="/planner">{t("wb.today.openPlanner")}</PanelLink>}>
      <ol className="grid grid-cols-7 gap-1.5 px-4 py-6" aria-label={t("wb.week.title")}>
        {data.week.slice(0, 7).map((day) => {
          const isToday = day.date === data.today;
          const ratio = day.minutes_planned > 0 ? Math.min(1, day.minutes_done / day.minutes_planned) : 0;
          return (
            <li key={day.date} className="flex flex-col items-center gap-2">
              <span className="text-[11px] font-bold uppercase text-[var(--vc-text)]">{formatDay(day.date, locale, { weekday: "narrow" })}</span>
              <span className={`relative grid h-[44px] w-[44px] place-items-center rounded-full ${isToday ? "bg-[var(--vc-primary)] text-white" : "bg-[var(--vc-soft)] text-[var(--vc-ink)]"}`}>
                <svg viewBox="0 0 46 46" className="absolute inset-0 -rotate-90" aria-hidden>
                  <circle cx="23" cy="23" r={R} fill="none" stroke={isToday ? "rgba(255,255,255,.2)" : "#dfe5f7"} strokeWidth="3.5" />
                  {day.minutes_planned > 0 ? <circle cx="23" cy="23" r={R} fill="none" stroke="#ffb800" strokeWidth="3.5" strokeLinecap="round" strokeDasharray={C} strokeDashoffset={C * (1 - ratio)} /> : null}
                </svg>
                <b className="tabular relative text-[14px]">{parseDay(day.date).getDate()}</b>
                {day.markers.length > 0 ? <i aria-hidden className="absolute -right-0.5 -top-0.5 h-3 w-3 rounded-full border-2 border-white bg-[var(--vc-sun)]" /> : null}
              </span>
              <span className="tabular text-[11px] font-semibold text-[var(--vc-text)]">{day.minutes_planned > 0 ? day.minutes_planned : "·"}</span>
            </li>
          );
        })}
      </ol>
    </Panel>
  );
}
