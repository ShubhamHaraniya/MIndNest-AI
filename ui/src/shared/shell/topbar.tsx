"use client";

import clsx from "clsx";
import { Menu, Search } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { Brand } from "@/shared/components/common";
import { CommandPalette } from "@/shared/shell/command-palette";
import { CourseSwitcher } from "@/shared/shell/course-switcher";
import { BottomBar, MobileDrawer } from "@/shared/shell/mobile-nav";
import { NotificationsMenu } from "@/shared/shell/notifications-menu";
import { ProfileMenu } from "@/shared/shell/profile-menu";
import { useT } from "@/shared/i18n/client";
import { HUBS, NAV_ITEMS, hubOf } from "@/shared/lib/nav";
import type { Subject, User } from "@/shared/lib/types";

/** The floating bar: brand and course on the left, the five hubs as a dark pill in the middle (the open hub
 *  shows its name, the others open on hover), search, notifications and the profile on the right. */
export function Topbar({ user, subjects, currentCourse }: { user: User; subjects: Subject[]; currentCourse: string | null }) {
  const t = useT();
  const pathname = usePathname();
  const activeHub = hubOf(pathname)?.hub.id ?? null;
  const [drawer, setDrawer] = useState(false);
  const [palette, setPalette] = useState(false);
  const [mac, setMac] = useState(false);

  useEffect(() => {
    setMac(/Mac|iPhone|iPad/.test(navigator.platform));
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPalette((open) => !open);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <>
      <header className="relative z-30 shrink-0 px-3 pt-3">
        <div className="grid h-14 grid-cols-[1fr_auto] items-center gap-3 lg:grid-cols-[1fr_auto_1fr]">
          <div className="flex min-w-0 items-center gap-2.5">
            <button
              type="button"
              onClick={() => setDrawer(true)}
              aria-label={t("nav.menu")}
              className="clay-sm clay-press flex h-11 w-11 items-center justify-center rounded-full text-ink lg:hidden"
            >
              <Menu className="h-[18px] w-[18px]" aria-hidden />
            </button>
            <Brand href="/dashboard" className="shrink-0" />
            <div className="ml-2 hidden w-56 min-w-0 xl:block">
              <CourseSwitcher subjects={subjects} currentId={currentCourse} />
            </div>
          </div>

          <nav aria-label={t("nav.main")} className="hud-pill hidden items-center gap-0.5 rounded-full border border-[var(--border)] bg-white p-1.5 shadow-clay-sm lg:flex">
            {HUBS.map((hub) => {
              const first = NAV_ITEMS.find((item) => item.group === hub.id);
              if (!first) return null;
              const active = activeHub === hub.id;
              const Icon = hub.icon;
              return (
                <Link
                  key={hub.id}
                  href={first.href}
                  title={t(hub.label)}
                  aria-current={active ? "page" : undefined}
                  className={clsx(
                    "flex h-10 items-center gap-2 rounded-full px-3.5 text-[13px] font-semibold transition-colors",
                    active ? "bg-[var(--primary)] pr-4 text-white" : "text-muted hover:bg-[var(--primary-soft)] hover:text-ink",
                  )}
                >
                  <Icon className="h-[17px] w-[17px] shrink-0" strokeWidth={1.9} aria-hidden />
                  <span className="hud-label">{t(hub.label)}</span>
                </Link>
              );
            })}
          </nav>

          <div className="flex items-center justify-end gap-1.5">
            <button
              type="button"
              onClick={() => setPalette(true)}
              aria-label={t("palette.open")}
              aria-keyshortcuts="Control+K Meta+K"
              className="clay-sm flex h-11 items-center gap-2 rounded-full px-3.5 text-[13px] text-muted transition-colors hover:text-ink md:w-60"
            >
              <Search className="h-4 w-4 shrink-0" aria-hidden />
              <span className="hidden min-w-0 flex-1 truncate text-left md:block">{t("palette.placeholder")}</span>
              <kbd className="hidden rounded-full bg-surface-3 px-2 py-px text-[10px] font-semibold md:block">{mac ? "⌘K" : "Ctrl K"}</kbd>
            </button>
            <NotificationsMenu />
            <ProfileMenu user={user} />
          </div>
        </div>
      </header>

      <MobileDrawer open={drawer} onClose={() => setDrawer(false)} isAdmin={user.is_admin} subjects={subjects} currentCourse={currentCourse} />
      <BottomBar onMore={() => setDrawer(true)} />
      <CommandPalette open={palette} onClose={() => setPalette(false)} isAdmin={user.is_admin} />
    </>
  );
}
