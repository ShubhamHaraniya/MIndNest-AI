import { ArrowRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Scribble } from "@/shared/fx/deco";


function Star({ cx, cy, r, className }: { cx: number; cy: number; r: number; className?: string }) {
  const k = r * 0.28;
  return (
    <path
      className={className}
      d={`M${cx} ${cy - r}Q${cx + k} ${cy - k} ${cx + r} ${cy}Q${cx + k} ${cy + k} ${cx} ${cy + r}Q${cx - k} ${cy + k} ${cx - r} ${cy}Q${cx - k} ${cy - k} ${cx} ${cy - r}Z`}
      fill="#ffb800"
    />
  );
}

/** The logo mark: an open book whose two pages form an "M", with a star between the peaks. On load the tile pops with a ripple, the pages fly in and clap open, a comet star lands in the V with a burst, then it idles. On navy backgrounds (light) the tile turns white. */
export function BrandMark({ className = "", light = false }: { className?: string; light?: boolean }) {
  const left = light ? "#1f2f6b" : "#ffffff";
  const right = light ? "#8497d6" : "#bcc8ee";
  const dotB = light ? "#8497d6" : "#bcc8ee";
  return (
    <svg aria-hidden viewBox="0 0 120 120" className={className} focusable="false" style={{ overflow: "visible" }}>
      <circle className="vc-ring" cx="60" cy="60" r="56" fill="none" stroke="#ffb800" strokeWidth="3" />
      <rect className="vc-tile" width="120" height="120" rx="34" fill={light ? "#ffffff" : "#1f2f6b"} />
      <g className="vc-bk">
        <g className="vc-lp">
          <path d="M24 44L57 64V94L24 74Z" fill={left} stroke={left} strokeWidth="8" strokeLinejoin="round" />
        </g>
        <g className="vc-rp">
          <path d="M96 44L63 64V94L96 74Z" fill={right} stroke={right} strokeWidth="8" strokeLinejoin="round" />
        </g>
      </g>
      {[0, 45, 90, 135, 180, 225, 270, 315].map((a, i) => (
        <g key={a} transform={`rotate(${a} 60 34)`}>
          <path className="vc-ray" style={{ animationDelay: `${1.38 + i * 0.015}s` }} d={i % 2 ? "M60 15V20" : "M60 11V19"} stroke="#ffb800" strokeWidth="3.4" strokeLinecap="round" fill="none" />
        </g>
      ))}
      {[22, 82, 142, 202, 262, 322].map((a, i) => (
        <g key={a} transform={`rotate(${a} 60 34)`}>
          <circle className="vc-spk" style={{ animationDelay: `${1.4 + i * 0.02}s` }} cx="60" cy="17" r="2.3" fill={i % 2 ? "#ffb800" : dotB} />
        </g>
      ))}
      <g className="vc-ghost vc-ghost2">
        <Star cx={60} cy={34} r={12} />
      </g>
      <g className="vc-ghost vc-ghost1">
        <Star cx={60} cy={34} r={12} />
      </g>
      <g className="vc-drop">
        <Star cx={60} cy={34} r={12} className="vc-st" />
      </g>
    </svg>
  );
}

/** The logo for the landing and sign-in pages: the book-M mark and the "MindNest AI" name. */
export function VcBrand({ className = "", compact = false, light = false, href = "/" }: { className?: string; compact?: boolean; light?: boolean; href?: string }) {
  return (
    <Link href={href} aria-label="MindNest AI" className={`vc-brand flex items-center gap-2.5 ${className}`}>
      <BrandMark className="h-11 w-11 shrink-0" light={light} />
      {compact ? null : (
        <span className={`text-[22px] font-bold leading-none tracking-tight ${light ? "text-white" : "text-[var(--vc-ink)]"}`}>
          <span aria-hidden>
            {"MindNest".split("").map((ch, i) => (
              <span key={i} className="vc-ltr" style={{ animationDelay: `${0.45 + i * 0.05}s` }}>
                {ch}
              </span>
            ))}
          </span>{" "}
          <span aria-hidden className={`vc-ltr ${light ? "text-white/70" : "text-[var(--vc-primary)]"}`} style={{ animationDelay: "0.95s" }}>
            AI
          </span>
        </span>
      )}
    </Link>
  );
}

/** Turns "Learn {a}faster{/a} and {b}further{/b}" into a headline with script-font accent words (a = purple, b = yellow). */
export function Rich({ text, underline = false, tone = "light" }: { text: string; underline?: boolean; tone?: "light" | "dark" | "inherit" }) {
  const parts: ReactNode[] = [];
  const re = /\{(a|b)\}(.*?)\{\/\1\}/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    const isA = m[1] === "a";
    const color = tone === "inherit" ? "" : isA ? (tone === "dark" ? "text-[var(--vc-sun)]" : "text-[var(--vc-primary)]") : tone === "dark" ? "text-white" : "text-[var(--vc-sun)]";
    parts.push(
      <span key={i++} className={`vc-script relative inline-block ${color}`}>
        {m[2]}
        {underline ? <Scribble variant={isA ? 0 : 1} color={isA ? (tone === "dark" ? "#ffb800" : "#1f2f6b") : "#1f2f6b"} className="absolute -bottom-2 left-0 h-3 w-full" /> : null}
      </span>,
    );
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return <>{parts}</>;
}

type Variant = "purple" | "yellow" | "outline" | "white";

const BTN: Record<Variant, { box: string; dot: string }> = {
  purple: { box: "bg-[var(--vc-primary)] text-white hover:bg-[var(--vc-primary-d)]", dot: "bg-white text-[var(--vc-primary)]" },
  yellow: { box: "bg-[var(--vc-sun)] text-[var(--vc-ink)] hover:bg-[#f5ac00]", dot: "bg-white text-[var(--vc-ink)]" },
  outline: { box: "border-[1.5px] border-[var(--vc-lav3)] bg-white text-[var(--vc-ink)] hover:border-[var(--vc-primary)]", dot: "bg-[var(--vc-primary)] text-white" },
  white: { box: "bg-white text-[var(--vc-ink)] hover:bg-[#f4efff]", dot: "bg-[var(--vc-primary)] text-white" },
};

/** The kit's pill button: label on the left, a round arrow on the right. */
export function PillLink({ href, children, variant = "purple", className = "" }: { href: string; children: ReactNode; variant?: Variant; className?: string }) {
  const v = BTN[variant];
  return (
    <Link href={href} className={`group inline-flex h-[54px] items-center gap-4 whitespace-nowrap rounded-full pl-7 pr-2 text-[15.5px] font-bold transition-all duration-200 active:scale-[0.98] ${v.box} ${className}`}>
      {children}
      <span className={`grid h-10 w-10 place-items-center rounded-full transition-transform duration-200 group-hover:translate-x-0.5 ${v.dot}`}>
        <ArrowRight className="h-[18px] w-[18px] rtl:rotate-180" strokeWidth={2.4} aria-hidden />
      </span>
    </Link>
  );
}
