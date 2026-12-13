"use client";

import { ArrowRight, Menu, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";

/** The landing page's top bar. A full-width bar that gains a hairline once you scroll, a single track of
 *  links that follows the section you are reading, and a menu sheet on phones. */
export function LandingNav({
  brand,
  compactBrand,
  links,
  signInHref,
  signInLabel,
  startHref,
  startLabel,
  menuLabel,
  closeLabel,
  language,
}: {
  brand: ReactNode;
  compactBrand: ReactNode;
  links: { id: string; label: string }[];
  signInHref: string | null;
  signInLabel: string;
  startHref: string;
  startLabel: string;
  menuLabel: string;
  closeLabel: string;
  language: ReactNode;
}) {
  const [active, setActive] = useState<string>("");
  const [scrolled, setScrolled] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    // the active link is the last section whose top has passed 40% of the screen; none while the hero is showing
    const pick = () => {
      let current = "";
      for (const l of links) {
        const el = document.getElementById(l.id);
        if (el && el.getBoundingClientRect().top <= window.innerHeight * 0.4) current = l.id;
      }
      setActive(current);
    };
    pick();
    window.addEventListener("scroll", pick, { passive: true });
    window.addEventListener("resize", pick);
    return () => {
      window.removeEventListener("scroll", pick);
      window.removeEventListener("resize", pick);
    };
  }, [links]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <header className={`sticky top-0 z-50 border-b transition-colors duration-200 ${scrolled || open ? "border-[var(--vc-line)] bg-white/90 backdrop-blur" : "border-transparent bg-[#fbfcfe]/70 backdrop-blur-sm"}`}>
      <div className="mx-auto flex h-16 max-w-[1400px] items-center gap-3 px-5 sm:px-8 lg:px-12">
        <span className="sm:hidden">{compactBrand}</span>
        <span className="hidden sm:block">{brand}</span>

        <nav aria-label="Main" className="mx-auto hidden items-center gap-1 rounded-full bg-[var(--vc-soft)] p-1 md:flex">
          {links.map((l) => {
            const on = active === l.id;
            return (
              <a
                key={l.id}
                href={`#${l.id}`}
                aria-current={on ? "true" : undefined}
                className={`inline-flex h-9 items-center rounded-full px-5 text-[13.5px] font-bold transition-all duration-200 ${on ? "bg-[var(--vc-primary)] text-white shadow-[0_8px_18px_-8px_rgba(31,47,107,.8)]" : "text-[var(--vc-ink)] hover:bg-white"}`}
              >
                {l.label}
              </a>
            );
          })}
        </nav>

        <div className="ml-auto flex items-center gap-2 md:ml-0">
          <span className="hidden sm:block">{language}</span>
          {signInHref ? (
            <Link href={signInHref} className="hidden h-10 items-center rounded-full px-4 text-[14px] font-bold transition-colors hover:text-[var(--vc-primary)] sm:inline-flex">
              {signInLabel}
            </Link>
          ) : null}
          <Link href={startHref} className="group inline-flex h-10 items-center gap-2 rounded-full bg-[var(--vc-primary)] pl-1.5 pr-1.5 text-[13.5px] font-bold text-white transition-colors hover:bg-[var(--vc-primary-d)] sm:pl-5">
            <span className="hidden sm:inline">{startLabel}</span>
            <span className="grid h-7 w-7 place-items-center rounded-full bg-white text-[var(--vc-primary)]">
              <ArrowRight className="h-3.5 w-3.5 rtl:rotate-180" strokeWidth={2.6} aria-hidden />
            </span>
            <span className="sr-only sm:hidden">{startLabel}</span>
          </Link>
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            aria-controls="landing-menu"
            aria-label={open ? closeLabel : menuLabel}
            className="grid h-10 w-10 place-items-center rounded-full border-[1.5px] border-[var(--vc-line)] md:hidden"
          >
            {open ? <X className="h-[18px] w-[18px]" aria-hidden /> : <Menu className="h-[18px] w-[18px]" aria-hidden />}
          </button>
        </div>
      </div>

      {open ? (
        <div id="landing-menu" className="border-t border-[var(--vc-line)] bg-white px-5 pb-6 pt-3 md:hidden">
          <ul className="grid">
            {links.map((l) => (
              <li key={l.id}>
                <a href={`#${l.id}`} onClick={() => setOpen(false)} className="flex h-14 items-center justify-between border-b border-[var(--vc-line)] text-[17px] font-bold">
                  {l.label}
                  <ArrowRight className="h-4 w-4 text-[var(--vc-lav3)] rtl:rotate-180" aria-hidden />
                </a>
              </li>
            ))}
          </ul>
          <div className="mt-5 flex items-center gap-3">
            {language}
            {signInHref ? (
              <Link href={signInHref} className="ml-auto inline-flex h-11 items-center rounded-full border-[1.5px] border-[var(--vc-lav3)] px-6 text-[14.5px] font-bold">
                {signInLabel}
              </Link>
            ) : null}
          </div>
        </div>
      ) : null}
    </header>
  );
}
