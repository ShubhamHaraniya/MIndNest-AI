import type { ReactNode } from "react";

/* Small drawn shapes used across the landing and sign-in pages: scalloped badges, ring and dot patterns, squiggles, a spiral.
   All decorative, so every one is hidden from screen readers. */

function scallopPath(lobes = 12, radius = 43, depth = 3.4) {
  const pts: string[] = [];
  for (let i = 0; i <= 240; i++) {
    const t = (i / 240) * Math.PI * 2;
    const r = radius + depth * Math.cos(lobes * t);
    pts.push(`${(50 + r * Math.cos(t)).toFixed(2)} ${(50 + r * Math.sin(t)).toFixed(2)}`);
  }
  return `M${pts.join("L")}Z`;
}
const SCALLOP = scallopPath();

function spiralPath(turns = 3.2, grow = 2.6) {
  const pts: string[] = [];
  const steps = Math.round(turns * 40);
  for (let i = 0; i <= steps; i++) {
    const t = (i / steps) * turns * Math.PI * 2;
    pts.push(`${(50 + grow * t * Math.cos(t) * 0.9).toFixed(2)} ${(50 + grow * t * Math.sin(t) * 0.9).toFixed(2)}`);
  }
  return `M${pts.join("L")}`;
}
const SPIRAL = spiralPath();
const SPIRAL_TIGHT = spiralPath(4.6, 1.85);

/** A scalloped (flower-edged) badge with something inside it, like the kit's icon badges. */
export function Scallop({ children, className = "", fill = "#fff" }: { children?: ReactNode; className?: string; fill?: string }) {
  return (
    <span aria-hidden className={`inline-grid place-items-center ${/\b(absolute|fixed)\b/.test(className) ? "" : "relative"} ${className}`}>
      <svg viewBox="0 0 100 100" className="absolute inset-0 h-full w-full" focusable="false">
        <path d={SCALLOP} fill={fill} />
      </svg>
      <span className="relative">{children}</span>
    </span>
  );
}

/** Concentric half-rings that run off the right edge of whatever they sit in. */
export function Rings({ className = "", color = "currentColor" }: { className?: string; color?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 120 120" className={className} focusable="false" fill="none" stroke={color} strokeWidth="5">
      {[10, 20, 30, 40, 50, 60].map((r) => (
        <circle key={r} cx="120" cy="60" r={r} />
      ))}
    </svg>
  );
}

export function Dots({ className = "", color = "currentColor" }: { className?: string; color?: string }) {
  const cells: ReactNode[] = [];
  for (let y = 0; y < 6; y++) for (let x = 0; x < 6; x++) cells.push(<circle key={`${x}-${y}`} cx={8 + x * 14} cy={8 + y * 14} r="2.8" />);
  return (
    <svg aria-hidden viewBox="0 0 80 80" className={className} focusable="false" fill={color}>
      {cells}
    </svg>
  );
}

/** A thick wavy stroke, like the kit's purple scribbles. */
export function Squiggle({ className = "", color = "currentColor", width = 18 }: { className?: string; color?: string; width?: number }) {
  return (
    <svg aria-hidden viewBox="0 0 120 40" className={className} focusable="false" fill="none" stroke={color} strokeWidth={width} strokeLinecap="round" strokeLinejoin="round">
      <path d="M14 20q10-16 20 0t20 0 20 0 20 0 12 0" />
    </svg>
  );
}

export function Spiral({ className = "", color = "currentColor", width = 3.2, tight = false }: { className?: string; color?: string; width?: number; tight?: boolean }) {
  return (
    <svg aria-hidden viewBox="0 0 100 100" className={className} focusable="false" fill="none" stroke={color} strokeWidth={width} strokeLinecap="round">
      <path d={tight ? SPIRAL_TIGHT : SPIRAL} />
    </svg>
  );
}

export function Sparkle({ className = "", color = "#ffb800", size = 24 }: { className?: string; color?: string; size?: number }) {
  return (
    <svg aria-hidden viewBox="0 0 24 24" width={size} height={size} className={className} focusable="false">
      <path d="M12 1c.9 5.7 5.3 10.1 11 11-5.7.9-10.1 5.3-11 11C11.1 17.3 6.7 12.9 1 12c5.7-.9 10.1-5.3 11-11Z" fill={color} />
    </svg>
  );
}

/** A little target: rings with a dot, drawn loosely. */
export function Target({ className = "", color = "#1f2f6b" }: { className?: string; color?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 60 60" className={className} focusable="false" fill="none" stroke={color} strokeWidth="3" strokeLinecap="round">
      <circle cx="30" cy="30" r="25" />
      <circle cx="30" cy="30" r="15" />
      <circle cx="30" cy="30" r="5" fill={color} stroke="none" />
    </svg>
  );
}

/** A hand-drawn underline that sits under a word. */
export function Scribble({ className = "", color = "#ffb800", variant = 0 }: { className?: string; color?: string; variant?: 0 | 1 }) {
  return (
    <svg aria-hidden viewBox="0 0 200 16" preserveAspectRatio="none" className={className} focusable="false" fill="none" stroke={color} strokeWidth="4.5" strokeLinecap="round">
      {variant === 0 ? <path d="M4 11C34 3 70 14 104 7s62-2 92 3" /> : <path d="M4 9C40 14 56 2 96 8s70 5 100-3" />}
    </svg>
  );
}

/** A zigzag line, like a drawn lightning path. */
export function Zigzag({ className = "", color = "currentColor", width = 6 }: { className?: string; color?: string; width?: number }) {
  return (
    <svg aria-hidden viewBox="0 0 120 40" className={className} focusable="false" fill="none" stroke={color} strokeWidth={width} strokeLinecap="round" strokeLinejoin="round">
      <path d="M8 30 28 10 48 30 68 10 88 30 108 10" />
    </svg>
  );
}

/** A line that loops the loop, like a pencil doodle. */
export function Loops({ className = "", color = "currentColor", width = 4 }: { className?: string; color?: string; width?: number }) {
  return (
    <svg aria-hidden viewBox="0 0 200 60" className={className} focusable="false" fill="none" stroke={color} strokeWidth={width} strokeLinecap="round" strokeLinejoin="round">
      <path d="M6 40C20 40 28 14 44 16s8 30-6 24-2-26 22-22 26 30 44 26 6-30-8-24 6 26 28 22 36-30 52-22" />
    </svg>
  );
}

/** A starburst: short rays around an empty centre. */
export function Burst({ className = "", color = "#ffb800", width = 5 }: { className?: string; color?: string; width?: number }) {
  const rays = Array.from({ length: 10 }, (_, i) => {
    const a = (i / 10) * Math.PI * 2;
    const r1 = 18;
    const r2 = i % 2 ? 30 : 38;
    return `M${(50 + r1 * Math.cos(a)).toFixed(1)} ${(50 + r1 * Math.sin(a)).toFixed(1)}L${(50 + r2 * Math.cos(a)).toFixed(1)} ${(50 + r2 * Math.sin(a)).toFixed(1)}`;
  }).join("");
  return (
    <svg aria-hidden viewBox="0 0 100 100" className={className} focusable="false" fill="none" stroke={color} strokeWidth={width} strokeLinecap="round">
      <path d={rays} />
    </svg>
  );
}

/** A chunky plus sign. */
export function Plus({ className = "", color = "#1f2f6b", width = 7 }: { className?: string; color?: string; width?: number }) {
  return (
    <svg aria-hidden viewBox="0 0 40 40" className={className} focusable="false" fill="none" stroke={color} strokeWidth={width} strokeLinecap="round">
      <path d="M20 6v28M6 20h28" />
    </svg>
  );
}

/** A curved hand-drawn arrow. */
export function CurlArrow({ className = "", color = "currentColor", width = 4 }: { className?: string; color?: string; width?: number }) {
  return (
    <svg aria-hidden viewBox="0 0 120 90" className={className} focusable="false" fill="none" stroke={color} strokeWidth={width} strokeLinecap="round" strokeLinejoin="round">
      <path d="M8 12C40 4 86 14 96 52" />
      <path d="M80 44l16 10 12-16" />
    </svg>
  );
}

/** A solid circle with a drawn ring just off-centre. */
export function Bubble({ className = "", color = "#ffd25a", ring = "#1f2f6b" }: { className?: string; color?: string; ring?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 60 60" className={className} focusable="false">
      <circle cx="28" cy="28" r="22" fill={color} />
      <circle cx="33" cy="33" r="22" fill="none" stroke={ring} strokeWidth="3" />
    </svg>
  );
}
