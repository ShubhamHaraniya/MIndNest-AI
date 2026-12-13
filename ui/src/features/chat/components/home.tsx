"use client";

import clsx from "clsx";
import { BookOpen, CalendarDays, FileStack, Lightbulb, ListChecks } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Dots, Scallop, Sparkle } from "@/shared/fx/deco";
import { Avatar } from "@/shared/fx/avatars";
import { bookTone } from "@/shared/fx/book";
import { PILL_OUTLINE } from "@/shared/fx/soft";
import { Rich } from "@/shared/fx/vc";
import { useT } from "@/shared/i18n/client";
import type { ScopeValue } from "@/features/chat/lib/chat";
import type { Subject } from "@/shared/lib/types";

const ICONS = [BookOpen, Lightbulb, ListChecks, CalendarDays];
const BADGES = ["#ffd25a", "#bcc8ee", "#c9ead7", "#ffc9b8"];

/** The empty chat: a tutor greeting, the message box in the middle of the page, the course the
 *  answer will come from (one tap to switch) and four things to start with. */
export function ChatHome({
  subjects,
  scope,
  scopeSubject,
  docCount,
  starters,
  onStarter,
  onScope,
  noKey,
  children,
}: {
  subjects: Subject[];
  scope: ScopeValue;
  scopeSubject: Subject | null;
  docCount: number;
  starters: string[];
  onStarter: (text: string) => void;
  onScope: (scope: ScopeValue) => void;
  noKey: boolean;
  children: ReactNode;
}) {
  const t = useT();
  const courses = subjects.filter((s) => s.archived_at === null).slice(0, 8);
  const allActive = scope.kind === "all";

  return (
    <div className="relative mx-auto flex min-h-full w-full max-w-3xl flex-col px-4 py-8 sm:px-6">
    <div className="my-auto flex flex-col items-center text-center">
      <Sparkle className="pointer-events-none absolute left-[6%] top-[12%] hidden sm:block" size={26} />
      <Sparkle className="pointer-events-none absolute right-[8%] top-[22%] hidden sm:block" color="#8497d6" size={18} />
      <Dots className="pointer-events-none absolute right-[4%] top-[8%] hidden h-16 w-16 text-[var(--vc-lav2)] sm:block" />

      <div className="relative">
        <Scallop fill="#ffd25a" className="h-[92px] w-[92px] sm:h-[104px] sm:w-[104px]">
          <Avatar className="h-[66px] w-[66px] sm:h-[76px] sm:w-[76px]" style="bob" shirt="#1f2f6b" extra="glasses" bg="transparent" />
        </Scallop>
      </div>

      <h2 className="font-display mt-5 text-balance text-[34px] leading-[1.1] sm:text-[48px]">
        <Rich text={scopeSubject ? t("cw2.heroCourse", { course: scopeSubject.name }) : t("cw2.hero")} underline />
      </h2>
      <p className="mt-3 max-w-[52ch] text-[15px] leading-relaxed text-[var(--vc-text)]">
        {docCount === 0
          ? t("cw.empty.noDocs")
          : scopeSubject
            ? t("cw.empty.context", { count: docCount })
            : t("cw.empty.contextAll")}
      </p>

      <div className="mt-6 w-full text-left">{children}</div>

      <div className="mt-5 flex w-full flex-wrap items-center justify-center gap-2" role="group" aria-label={t("cw2.answerFrom")}>
        <span className="text-[12px] font-bold uppercase tracking-wide text-[var(--vc-text)] rtl:tracking-normal">{t("cw2.answerFrom")}</span>
        <button
          type="button"
          aria-pressed={allActive}
          onClick={() => onScope({ kind: "all", subjectId: "", materialIds: [] })}
          className={chip(allActive)}
        >
          {t("cw.scopeAll")}
        </button>
        {courses.map((course) => {
          const on = scope.kind === "subject" && scope.subjectId === course.id;
          return (
            <button
              key={course.id}
              type="button"
              aria-pressed={on}
              onClick={() => onScope({ kind: "subject", subjectId: course.id, materialIds: [] })}
              className={chip(on)}
            >
              <span aria-hidden className="h-2.5 w-2.5 rounded-full" style={{ background: bookTone(course.id).cover }} />
              <span className="max-w-[10rem] truncate">{course.name}</span>
            </button>
          );
        })}
      </div>

      {docCount === 0 ? (
        <div className="mt-5">
          <Link href={scopeSubject ? `/subjects/${scopeSubject.id}` : "/subjects"} className={PILL_OUTLINE}>
            <FileStack className="h-4 w-4" aria-hidden />
            {t("cw.empty.upload")}
          </Link>
        </div>
      ) : null}

      {!noKey ? (
        <div className="mt-8 w-full">
          <p className="mb-3 text-[12px] font-bold uppercase tracking-wide text-[var(--vc-text)] rtl:tracking-normal">{t("cw2.tryAsking")}</p>
          <ul className="grid gap-3 text-left sm:grid-cols-2">
            {starters.map((starter, i) => {
              const Icon = ICONS[i % ICONS.length];
              return (
                <li key={starter} className="flex">
                  <button
                    type="button"
                    onClick={() => onStarter(starter)}
                    className="flex w-full items-center gap-3.5 rounded-[24px] bg-white p-3.5 text-left ring-1 ring-[var(--vc-lav)] transition hover:-translate-y-0.5 hover:shadow-[0_16px_26px_-18px_rgba(31,47,107,.6)]"
                  >
                    <span className="grid h-11 w-11 shrink-0 place-items-center rounded-full text-[var(--vc-ink)]" style={{ background: BADGES[i % BADGES.length] }}>
                      <Icon className="h-5 w-5" aria-hidden />
                    </span>
                    <span className="min-w-0 text-[14px] font-bold leading-snug">{starter}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
    </div>
    </div>
  );
}

function chip(on: boolean) {
  return clsx(
    "inline-flex items-center gap-1.5 rounded-full border-2 px-3.5 py-1.5 text-[13px] font-bold transition-colors",
    on
      ? "border-[var(--vc-primary)] bg-[var(--vc-primary)] text-white"
      : "border-[var(--vc-lav2)] bg-white text-[var(--vc-primary)] hover:border-[var(--vc-primary)]",
  );
}
