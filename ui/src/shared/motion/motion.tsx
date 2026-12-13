"use client";

import {
  animate,
  useInView,
  useReducedMotion,
  motion,
  useScroll,
  useSpring,
  useTransform,
  MotionConfig,
  type HTMLMotionProps,
} from "motion/react";
import { useEffect, useRef, useState, type ReactNode, useId } from "react";
import { usePathname } from "next/navigation";

/** A number that counts up to its value the first time it is seen. Honors reduced motion. */
export function CountUp({
  value,
  format,
  duration = 1.1,
  className,
}: {
  value: number;
  format?: (n: number) => string;
  duration?: number;
  className?: string;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const seen = useInView(ref, { once: true });
  const reduce = useReducedMotion();
  const [shown, setShown] = useState(reduce ? value : 0);

  useEffect(() => {
    if (reduce) {
      setShown(value);
      return;
    }
    if (!seen) return;
    const controls = animate(0, value, { duration, ease: [0.22, 1, 0.36, 1], onUpdate: setShown });
    return () => controls.stop();
  }, [seen, value, duration, reduce]);

  const text = format ? format(shown) : String(Math.round(shown));
  return (
    <span ref={ref} className={className}>
      {text}
    </span>
  );
}

// ---- page-transition.tsx ----

/** A short fade and lift whenever the page changes. Keyed by path, so moving between tabs of one page
 *  (which only change the query) does not replay it. */
export function PageTransition({ children, className }: { children: ReactNode; className?: string }) {
  const pathname = usePathname();
  return (
    <motion.div
      key={pathname}
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.38, ease: [0.22, 1, 0.36, 1] }}
      className={className}
    >
      {children}
    </motion.div>
  );
}

// ---- parallax.tsx ----

/** Moves its children vertically a little less (or more) than the page scrolls, for depth.
 *  `speed` 0.1 drifts about 60px each way over a full pass; negative reverses. */
export function Parallax({ children, speed = 0.12, className }: { children: ReactNode; speed?: number; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start end", "end start"] });
  const raw = useTransform(scrollYProgress, [0, 1], [speed * 600, -speed * 600]);
  const y = useSpring(raw, { stiffness: 90, damping: 24, mass: 0.6 });
  return (
    <div ref={ref} className={className}>
      <motion.div style={{ y }}>{children}</motion.div>
    </div>
  );
}

// ---- provider.tsx ----

/** Every animation in the app goes through this: with "user", a visitor whose system asks for
 *  reduced motion gets instant state changes instead of movement (opacity still fades). */
export function MotionProvider({ children }: { children: ReactNode }) {
  return (
    <MotionConfig reducedMotion="user" transition={{ type: "spring", stiffness: 260, damping: 28, mass: 0.9 }}>
      {children}
    </MotionConfig>
  );
}

// ---- reveal.tsx ----

const EASE: [number, number, number, number] = [0.22, 1, 0.36, 1];

/** Fades and lifts its children into view the first time they scroll on screen. */
export function Reveal({
  children,
  delay = 0,
  y = 18,
  className,
  as = "div",
  ...rest
}: {
  children: ReactNode;
  delay?: number;
  y?: number;
  className?: string;
  as?: "div" | "section" | "li" | "article" | "header" | "ul" | "ol";
} & Omit<HTMLMotionProps<"div">, "children" | "className">) {
  const Tag = motion[as] as unknown as typeof motion.div;
  return (
    <Tag
      initial={{ opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "0px 0px -8% 0px" }}
      transition={{ duration: 0.6, ease: EASE, delay }}
      className={className}
      {...rest}
    >
      {children}
    </Tag>
  );
}

const container = {
  hidden: {},
  show: { transition: { staggerChildren: 0.07, delayChildren: 0.04 } },
};
const item = {
  hidden: { opacity: 0, y: 16, scale: 0.985 },
  show: { opacity: 1, y: 0, scale: 1, transition: { duration: 0.5, ease: EASE } },
};

/** A group whose `StaggerItem` children enter one after another. */
export function Stagger({
  children,
  className,
  as = "div",
  inView = true,
}: {
  children: ReactNode;
  className?: string;
  as?: "div" | "ul" | "ol" | "section";
  /** Wait until scrolled into view (default) or play on mount. */
  inView?: boolean;
}) {
  const Tag = motion[as] as unknown as typeof motion.div;
  return (
    <Tag
      variants={container}
      initial="hidden"
      {...(inView ? { whileInView: "show", viewport: { once: true, margin: "0px 0px -6% 0px" } } : { animate: "show" })}
      className={className}
    >
      {children}
    </Tag>
  );
}

export function StaggerItem({
  children,
  className,
  as = "div",
}: {
  children: ReactNode;
  className?: string;
  as?: "div" | "li" | "article" | "section";
}) {
  const Tag = motion[as] as unknown as typeof motion.div;
  return (
    <Tag variants={item} className={className}>
      {children}
    </Tag>
  );
}

// ---- ring.tsx ----

/** A progress ring that draws itself once and glows. `value` is 0..1; children sit in the middle. */
export function AnimatedRing({
  value,
  size = 64,
  stroke = 6,
  label,
  tone = "primary",
  children,
  className,
}: {
  value: number;
  size?: number;
  stroke?: number;
  label: string;
  tone?: "primary" | "success" | "warning" | "danger";
  children?: ReactNode;
  className?: string;
}) {
  const reduce = useReducedMotion();
  const id = useId();
  const pct = Math.max(0, Math.min(1, value));
  const r = (size - stroke) / 2;
  const from = { primary: "var(--primary)", success: "var(--success)", warning: "var(--warning)", danger: "var(--danger)" }[tone];
  const to = tone === "primary" ? "var(--accent)" : from;
  return (
    <div
      role="img"
      aria-label={`${label}: ${Math.round(pct * 100)}%`}
      className={`relative inline-flex shrink-0 items-center justify-center ${className ?? ""}`}
      style={{ width: size, height: size }}
    >
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90" aria-hidden>
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={from} />
            <stop offset="100%" stopColor={to} />
          </linearGradient>
        </defs>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--surface-3)" strokeWidth={stroke} />
        <motion.circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={`url(#${id})`}
          strokeWidth={stroke}
          strokeLinecap="round"
          style={{ filter: `drop-shadow(0 0 5px ${from})` }}
          initial={{ pathLength: reduce ? pct : 0 }}
          whileInView={{ pathLength: pct }}
          viewport={{ once: true }}
          transition={{ duration: 1.1, ease: [0.22, 1, 0.36, 1] }}
        />
      </svg>
      {children ? <div className="absolute inset-0 flex items-center justify-center text-center">{children}</div> : null}
    </div>
  );
}
