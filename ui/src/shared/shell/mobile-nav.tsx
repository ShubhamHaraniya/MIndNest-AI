"use client";

import clsx from "clsx";
import { Home, ListChecks, MessageSquare, Menu, BookOpen, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";

import { Brand } from "@/shared/components/common";
import { CourseSwitcher } from "@/shared/shell/course-switcher";
import { SidebarNav, isActive } from "@/shared/shell/sidebar-nav";
import { useT } from "@/shared/i18n/client";
import type { MessageKey } from "@/shared/i18n/translate";
import type { Subject } from "@/shared/lib/types";

/** The sidebar is hidden below the lg breakpoint; phones get the same grouped links in a drawer. */
export function MobileDrawer({
  open,
  onClose,
  isAdmin,
  subjects,
  currentCourse,
}: {
  open: boolean;
  onClose: () => void;
  isAdmin: boolean;
  subjects: Subject[];
  currentCourse: string | null;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const pathname = usePathname();
  const t = useT();

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) el.showModal();
    if (!open && el.open) el.close();
  }, [open]);

  // Following a link closes the drawer.
  useEffect(() => {
    onClose();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathname]);

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(event) => {
        if (event.target === ref.current) onClose();
      }}
      aria-label={t("nav.main")}
      className="clay-dialog m-0 mr-auto h-dvh max-h-none w-[18rem] max-w-[85vw] overflow-y-auto rounded-r-[32px] p-0 text-ink"
    >
      {open ? (
        <div className="flex min-h-full flex-col">
          <div className="flex items-center justify-between px-5 py-4">
            <Brand href="/dashboard" />
            <button type="button" onClick={onClose} aria-label={t("common.close")} className="clay-sm clay-press rounded-full p-2 text-muted hover:text-ink">
              <X className="h-5 w-5" aria-hidden />
            </button>
          </div>
          <div className="px-3 pb-3">
            <CourseSwitcher subjects={subjects} currentId={currentCourse} />
          </div>
          <div className="flex-1 px-3 pb-8">
            <SidebarNav isAdmin={isAdmin} onNavigate={onClose} />
          </div>
        </div>
      ) : null}
    </dialog>
  );
}

const TABS: { href: string; match: string[]; label: MessageKey; icon: typeof Home }[] = [
  { href: "/dashboard", match: ["/dashboard"], label: "nav.hub.home", icon: Home },
  { href: "/subjects", match: ["/subjects", "/quizzes"], label: "nav.hub.study", icon: BookOpen },
  { href: "/chat", match: ["/chat"], label: "nav.chat", icon: MessageSquare },
  { href: "/planner", match: ["/planner", "/calendar", "/assignments"], label: "nav.hub.plan", icon: ListChecks },
];

/** A thumb-reach tab bar on small screens: Home, Study, Chat and Plan, plus "More" for the rest. */
export function BottomBar({ onMore }: { onMore: () => void }) {
  const pathname = usePathname();
  const t = useT();
  const item = "group flex min-w-0 flex-1 flex-col items-center gap-0.5 px-1 py-2 text-[11px] font-semibold transition-colors";
  const chip = "flex h-8 w-12 items-center justify-center rounded-2xl transition-all duration-200";
  return (
    <nav aria-label={t("nav.bottom")} className="clay fixed inset-x-3 bottom-3 z-30 flex rounded-[28px] px-1 pb-[env(safe-area-inset-bottom)] lg:hidden">
      {TABS.map(({ href, match, label, icon: Icon }) => {
        const active = match.some((prefix) => isActive(pathname, prefix));
        return (
          <Link key={href} href={href} aria-current={active ? "page" : undefined} className={clsx(item, active ? "text-brand" : "text-muted")}>
            <span className={clsx(chip, active && "clay-primary")}>
              <Icon className="h-[18px] w-[18px]" aria-hidden />
            </span>
            <span className="max-w-full truncate">{t(label)}</span>
          </Link>
        );
      })}
      <button type="button" onClick={onMore} className={clsx(item, "text-muted")}>
        <span className={chip}>
          <Menu className="h-[18px] w-[18px]" aria-hidden />
        </span>
        <span className="max-w-full truncate">{t("nav.more")}</span>
      </button>
    </nav>
  );
}
