"use client";

import { ChevronRight, Home } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import clsx from "clsx";
import { motion } from "motion/react";
import type { ReactNode } from "react";

import { useT } from "@/shared/i18n/client";
import type { MessageKey } from "@/shared/i18n/translate";
import { NAV_ITEMS, hubOf } from "@/shared/lib/nav";
import { Orbits } from "@/shared/fx/orbits";
import { PageTransition } from "@/shared/motion/motion";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const WORDS: Record<string, MessageKey> = {
  attempt: "crumb.attempt",
  datasets: "crumb.datasets",
  runs: "crumb.runs",
};

/** Home > Section > Details, worked out from the address. A segment that is an id shows as
 *  "Details" (the page itself carries the real name as its heading). */
export function Breadcrumbs() {
  const pathname = usePathname();
  const t = useT();
  const parts = pathname.split("/").filter(Boolean);
  if (parts.length === 0) return null;

  const crumbs = parts.map((part, index) => {
    const href = "/" + parts.slice(0, index + 1).join("/");
    const item = NAV_ITEMS.find((candidate) => candidate.href === href);
    const key = item?.label ?? WORDS[part];
    const label = key ? t(key) : UUID.test(part) ? t("crumb.details") : decodeURIComponent(part);
    return { href, label };
  });

  return (
    <nav aria-label={t("crumb.label")} className="min-w-0">
      <ol className="flex min-w-0 items-center gap-1.5 text-[13px]">
        <li className="hidden shrink-0 sm:block">
          <Link href="/dashboard" aria-label={t("nav.dashboard")} className="text-faint transition-colors hover:text-ink">
            <Home className="h-3.5 w-3.5" aria-hidden />
          </Link>
        </li>
        {crumbs.map((crumb, index) => {
          const last = index === crumbs.length - 1;
          return (
            <li key={crumb.href} className={`flex min-w-0 items-center gap-1.5 ${last ? "" : "hidden sm:flex"}`}>
              <ChevronRight className="hidden h-3.5 w-3.5 shrink-0 text-faint sm:block" aria-hidden />
              {last ? (
                <span aria-current="page" className="truncate font-medium text-ink">{crumb.label}</span>
              ) : (
                <Link href={crumb.href} className="truncate text-muted transition-colors hover:text-ink">{crumb.label}</Link>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

// ---- hub-tabs.tsx ----

/** The pages of the current hub as one strip, for screens too narrow for the side rail. The lit pill slides to the
 *  page you open. Shown on the hub's own pages, not on detail pages. */
export function HubTabs() {
  const pathname = usePathname();
  const t = useT();
  const found = hubOf(pathname);
  if (!found || found.items.length < 2) return null;
  if (!found.items.some((item) => item.href === pathname) || pathname === "/chat") return null;

  return (
    <nav aria-label={t(found.hub.label)} className="clay-inset mb-5 flex gap-1 overflow-x-auto rounded-full p-1.5 sm:inline-flex lg:hidden">
      {found.items.map((item) => {
        const active = item.href === pathname;
        const Icon = item.icon;
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            className={clsx(
              "relative inline-flex h-10 shrink-0 items-center gap-2 rounded-full px-4 text-[13px] font-semibold transition-colors",
              active ? "text-on-primary" : "text-muted hover:text-ink",
            )}
          >
            {active ? (
              <motion.span
                layoutId="hub-lit"
                aria-hidden
                className="clay-primary absolute inset-0 rounded-full"
                transition={{ type: "spring", stiffness: 400, damping: 34 }}
              />
            ) : null}
            <Icon className="relative h-4 w-4" strokeWidth={1.75} aria-hidden />
            <span className="relative">{t(item.label)}</span>
          </Link>
        );
      })}
    </nav>
  );
}

// ---- hub-rail.tsx ----

/** The dark rail on the left of a hub's pages: the hub's name, its pages as a list (the open one lit in lime),
 *  and a little solar system behind them. It stays on detail pages too, so the hub is always one click away. */
export function HubRail() {
  const pathname = usePathname();
  const t = useT();
  const found = hubOf(pathname);
  if (!found || found.items.length < 2 || pathname === "/chat" || pathname.startsWith("/chat/")) return null;
  const HubIcon = found.hub.icon;

  return (
    <aside aria-label={t(found.hub.label)} className="panel-dark relative hidden w-60 shrink-0 flex-col justify-between overflow-hidden rounded-[28px] p-5 lg:flex xl:w-64">
      <Orbits tone="lime" parallax={false} className="opacity-90 [--cx:62%] [--cy:46%]" />
      <div className="relative z-10">
        <span className="mb-4 inline-flex h-9 items-center gap-2 rounded-full bg-[var(--lime)] px-3.5 text-[12px] font-bold text-[#101731]">
          <HubIcon className="h-4 w-4" aria-hidden />
          {t(found.hub.label)}
        </span>
        <ul className="space-y-1.5">
          {found.items.map((item) => {
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            const Icon = item.icon;
            return (
              <li key={item.href}>
                <Link
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={clsx(
                    "flex h-11 items-center gap-3 rounded-full px-3.5 text-[14px] font-semibold transition-colors",
                    active ? "bg-[var(--lime)] text-[#101731]" : "text-white/75 hover:bg-white/10 hover:text-white",
                  )}
                >
                  <Icon className="h-[17px] w-[17px] shrink-0" strokeWidth={1.9} aria-hidden />
                  <span className="min-w-0 truncate">{t(item.label)}</span>
                </Link>
              </li>
            );
          })}
        </ul>
      </div>
      <p className="relative z-10 mt-6 text-[12px] leading-relaxed text-white/55">{t(found.items.find((item) => pathname === item.href || pathname.startsWith(`${item.href}/`))?.description ?? found.items[0].description)}</p>
    </aside>
  );
}

// ---- page-frame.tsx ----

/** The area under the top bar. Every page is one full screen: a rounded sheet that fills the window, with the
 *  hub rail beside it on a wide screen. Only the sheet scrolls. The chat workspace has its own panes, so it
 *  gets the area unpadded. */
export function PageFrame({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const full = pathname === "/chat" || pathname.startsWith("/chat/");
  if (full) {
    return (
      <main id="main" className="min-h-0 flex-1 px-3 pb-24 pt-3 lg:pb-3">
        <PageTransition className="relative h-full overflow-hidden rounded-[28px] bg-surface shadow-card">{children}</PageTransition>
      </main>
    );
  }
  return (
    <main id="main" className="flex min-h-0 flex-1 gap-3 px-3 pb-24 pt-3 lg:pb-3">
      <HubRail />
      <div className="relative min-w-0 flex-1 overflow-y-auto rounded-[28px] bg-surface shadow-card">
        <div className="mx-auto w-full max-w-[1500px] px-4 py-6 sm:px-8 sm:py-8">
          <HubTabs />
          <PageTransition>{children}</PageTransition>
        </div>
      </div>
    </main>
  );
}
