import clsx from "clsx";
import Link from "next/link";
import type { ReactNode } from "react";

import { Scallop } from "@/shared/fx/deco";

type Tone = { cover: string; spine: string; ink: string; sub: string; badge: string; ribbon: string; bar: string; track: string };

/** Six cover colours from the app palette. A course always gets the same one. */
const TONES: Tone[] = [
  { cover: "#1f2f6b", spine: "#16224f", ink: "#ffffff", sub: "rgba(255,255,255,.72)", badge: "#ffd25a", ribbon: "#ffb800", bar: "#ffb800", track: "rgba(255,255,255,.22)" },
  { cover: "#ffd25a", spine: "#e3a600", ink: "#101731", sub: "rgba(16,23,49,.68)", badge: "#ffffff", ribbon: "#1f2f6b", bar: "#1f2f6b", track: "rgba(16,23,49,.16)" },
  { cover: "#bcc8ee", spine: "#8497d6", ink: "#101731", sub: "rgba(16,23,49,.68)", badge: "#ffffff", ribbon: "#ffb800", bar: "#1f2f6b", track: "rgba(16,23,49,.16)" },
  { cover: "#bfe3ff", spine: "#7fb6e6", ink: "#101731", sub: "rgba(16,23,49,.68)", badge: "#ffffff", ribbon: "#1f2f6b", bar: "#1f2f6b", track: "rgba(16,23,49,.16)" },
  { cover: "#ffc2d6", spine: "#e48cae", ink: "#101731", sub: "rgba(16,23,49,.68)", badge: "#ffffff", ribbon: "#1f2f6b", bar: "#1f2f6b", track: "rgba(16,23,49,.16)" },
  { cover: "#bdebd7", spine: "#78c4a3", ink: "#101731", sub: "rgba(16,23,49,.68)", badge: "#ffffff", ribbon: "#1f2f6b", bar: "#1f2f6b", track: "rgba(16,23,49,.16)" },
];

export function bookTone(id: string): Tone {
  let sum = 0;
  for (const char of id) sum = (sum + char.charCodeAt(0)) % TONES.length;
  return TONES[sum];
}

const PAGES = "repeating-linear-gradient(90deg, transparent 0 2px, rgba(16,23,49,.13) 2px 3px)";

/** One course drawn as a hardback: spine with stitching, a bookmark ribbon, pages showing at the edge, the title and code on the
 *  cover and, along the bottom, how much of it is readable. It is just a picture; wrap it in a link. */
export function BookCover({
  id,
  title,
  code,
  ratio,
  progressLabel,
  sticker,
  archived,
  className,
}: {
  id: string;
  title: string;
  code?: string | null;
  /** 0..1, or null for no bar. */
  ratio?: number | null;
  progressLabel?: string;
  /** A small tag stuck on the corner, e.g. "Current". */
  sticker?: string;
  archived?: boolean;
  className?: string;
}) {
  const tone = bookTone(id);
  const initial = title.trim().charAt(0).toUpperCase() || "?";
  return (
    <div className={clsx("book relative mx-auto aspect-[3/4] w-full max-w-[196px]", archived && "opacity-70 saturate-50", className)}>
      {/* the page block, seen along the right and bottom edges */}
      <span aria-hidden className="absolute inset-0 translate-x-[3.2cqw] translate-y-[2.4cqw] rounded-[6px_12px_12px_6px] bg-[#fbf8ef]" style={{ backgroundImage: PAGES }} />
      <span
        className="absolute inset-0 overflow-hidden rounded-[6px_12px_12px_6px] shadow-[0_16px_24px_-16px_rgba(16,23,49,.7)]"
        style={{ background: tone.cover, color: tone.ink }}
      >
        <i aria-hidden className="absolute inset-y-0 left-0 w-[12%]" style={{ background: tone.spine }} />
        <i aria-hidden className="absolute inset-y-0 left-[12%] w-[3px] bg-black/10" />
        <i aria-hidden className="absolute inset-y-[5%] left-[6%] border-l-2 border-dashed border-white/40" />
        <i aria-hidden className="absolute inset-0 bg-gradient-to-br from-white/20 via-transparent to-black/10" />
        <span className="absolute inset-y-0 left-[12%] right-0 flex flex-col px-[7%] pb-[8%] pt-[9%]">
          <Scallop className="h-[17cqw] w-[17cqw] shrink-0" fill={tone.badge}>
            <b className="font-display text-[7.5cqw] text-[#1f2f6b]">{initial}</b>
          </Scallop>
          <b className="font-display mt-[7%] line-clamp-3 break-words text-[max(11px,7.9cqw)] leading-[1.16] [overflow-wrap:anywhere]">{title}</b>
          <i aria-hidden className="mt-[5%] h-[3px] w-[18%] rounded-full" style={{ background: tone.bar }} />
          {code ? (
            <span className="mt-[4%] truncate text-[max(10px,5.8cqw)] font-bold uppercase tracking-wider" style={{ color: tone.sub }}>
              {code}
            </span>
          ) : null}
          {ratio !== null && ratio !== undefined ? (
            <span className="mt-auto block">
              <span className="block h-[5px] overflow-hidden rounded-full" style={{ background: tone.track }}>
                <span className="block h-full rounded-full" style={{ width: `${Math.round(ratio * 100)}%`, background: tone.bar }} />
              </span>
              {progressLabel ? (
                <span className="tabular mt-[3.5%] block text-[max(10px,5.6cqw)] font-bold" style={{ color: tone.sub }}>
                  {progressLabel}
                </span>
              ) : null}
            </span>
          ) : null}
        </span>
      </span>
      <i
        aria-hidden
        className="absolute -top-[3px] right-[16%] h-[22%] w-[9%]"
        style={{ background: tone.ribbon, clipPath: "polygon(0 0,100% 0,100% 100%,50% 80%,0 100%)" }}
      />
      {sticker ? (
        <span className="absolute -bottom-2 -right-2 rotate-[7deg] rounded-full bg-[var(--vc-sun)] px-2.5 py-1 text-[11px] font-bold text-[var(--vc-ink)] shadow-[0_8px_14px_-8px_rgba(16,23,49,.6)]">
          {sticker}
        </span>
      ) : null}
    </div>
  );
}

/** An empty book outline that says "add one here". */
export function GhostBook({ label }: { label: string }) {
  return (
    <div className="book relative mx-auto grid aspect-[3/4] w-full max-w-[196px] place-items-center rounded-[6px_12px_12px_6px] border-2 border-dashed border-[var(--vc-lav3)] bg-white/60 text-[var(--vc-primary)]">
      <span className="flex flex-col items-center gap-[6%] px-3 text-center">
        <span className="grid h-[17cqw] w-[17cqw] place-items-center rounded-full bg-[var(--vc-primary)] text-white">
          <svg viewBox="0 0 24 24" className="h-[45%] w-[45%]" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" aria-hidden>
            <path d="M12 5v14M5 12h14" />
          </svg>
        </span>
        <b className="font-display text-[max(12px,8.5cqw)] leading-tight">{label}</b>
      </span>
    </div>
  );
}

/** The wooden-ish board a row of books stands on. Cells touch, so the boards join into one shelf. */
export function ShelfPlank() {
  return (
    <div
      aria-hidden
      className="h-[18px] w-full"
      style={{
        background: "linear-gradient(180deg,#f3f5fc 0 38%,#b9c6ee 38% 100%)",
        boxShadow: "0 12px 16px -12px rgba(31,47,107,.5), inset 0 -3px 0 rgba(31,47,107,.12)",
      }}
    />
  );
}

/** A book standing on the shelf with a caption underneath. `href` makes the book a link; otherwise pass `children` as the book. */
export function ShelfCell({
  href,
  label,
  book,
  caption,
}: {
  href: string;
  label: string;
  book: ReactNode;
  caption?: ReactNode;
}) {
  return (
    <li className="flex min-w-0 flex-col">
      <div className="px-3 pb-0 pt-7 sm:px-6">
        <Link href={href} aria-label={label} className="book-link block rounded-xl outline-offset-[6px]">
          {book}
        </Link>
      </div>
      <ShelfPlank />
      {caption ? <div className="px-3 pb-6 pt-3.5 text-center">{caption}</div> : <div className="pb-6" />}
    </li>
  );
}
