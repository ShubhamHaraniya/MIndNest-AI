import clsx from "clsx";
import {
  type HTMLAttributes,
  Fragment,
  type ReactNode,
  type TdHTMLAttributes,
  type ThHTMLAttributes,
} from "react";
import { ChevronRight } from "lucide-react";
import Link from "next/link";

import { initials } from "@/shared/lib/utils";

const SIZES = { sm: "h-7 w-7 text-[11px]", md: "h-9 w-9 text-xs", lg: "h-12 w-12 text-base" };

export function Avatar({ name, size = "md", className }: { name: string; size?: keyof typeof SIZES; className?: string }) {
  return (
    <span
      aria-hidden
      className={clsx(
        "clay-primary flex shrink-0 items-center justify-center rounded-full font-semibold",
        SIZES[size],
        className,
      )}
    >
      {initials(name)}
    </span>
  );
}

// ---- badge.tsx ----

export type Tone = "neutral" | "brand" | "success" | "warning" | "danger" | "info";

const TONES: Record<Tone, string> = {
  neutral: "bg-surface-3 text-muted",
  brand: "bg-primary-soft text-brand",
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-danger",
  info: "bg-info-soft text-info",
};

/** A compact status tag: a small pill pressed into the surface, no outline. */
export function Badge({ tone = "neutral", className, ...rest }: HTMLAttributes<HTMLSpanElement> & { tone?: Tone }) {
  return (
    <span
      className={clsx(
        "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold leading-[18px] shadow-inset",
        TONES[tone],
        className,
      )}
      {...rest}
    />
  );
}

// ---- breadcrumbs.tsx ----

export type Crumb = { label: string; href?: string };

/** Where you are: parent pages as links, the current page last. Long names are cut, not wrapped. */
export function Breadcrumbs({ items, label }: { items: Crumb[]; label: string }) {
  return (
    <nav aria-label={label} className="mb-2">
      <ol className="flex flex-wrap items-center gap-x-1 gap-y-0.5 text-[13px] text-muted">
        {items.map((item, index) => {
          const last = index === items.length - 1;
          return (
            <Fragment key={`${index}-${item.label}`}>
              <li className="min-w-0">
                {item.href && !last ? (
                  <Link href={item.href} className="hover:text-ink hover:underline">
                    {item.label}
                  </Link>
                ) : (
                  <span aria-current={last ? "page" : undefined} className="block max-w-[28ch] truncate text-ink sm:max-w-[48ch]" title={item.label}>
                    {item.label}
                  </span>
                )}
              </li>
              {last ? null : (
                <li aria-hidden className="text-faint">
                  <ChevronRight className="h-3.5 w-3.5 rtl:rotate-180" />
                </li>
              )}
            </Fragment>
          );
        })}
      </ol>
    </nav>
  );
}

// ---- card.tsx ----

/** A raised clay panel. Interactive cards lift toward the pointer. */
export function Card({
  className,
  interactive = false,
  ...rest
}: HTMLAttributes<HTMLDivElement> & { interactive?: boolean }) {
  return (
    <div
      className={clsx("clay rounded-card", interactive && "card-hover", className)}
      {...rest}
    />
  );
}

export function CardHeader({
  title,
  description,
  action,
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div className={clsx("flex items-start justify-between gap-3", className)}>
      <div className="min-w-0">
        <h2 className="font-display text-lg leading-tight">{title}</h2>
        {description ? <p className="mt-1 text-xs text-muted">{description}</p> : null}
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}

// ---- panel.tsx ----

/** A titled working area: a clay panel with a header row (title and an optional link or control)
 *  and a body that is normally a list or table running edge to edge. */
export function Panel({
  title,
  description,
  action,
  footer,
  children,
  className,
  bodyClassName,
  id,
}: {
  title: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
  id?: string;
}) {
  const headingId = id ? `${id}-title` : undefined;
  return (
    <section aria-labelledby={headingId} className={clsx("overflow-hidden rounded-[28px] bg-white ring-1 ring-[var(--vc-lav)] shadow-[0_18px_34px_-28px_rgba(31,47,107,.45)]", className)}>
      <header className="flex min-h-14 items-center justify-between gap-3 border-b border-[var(--vc-lav)]/70 px-5 py-3.5">
        <div className="min-w-0">
          <h2 id={headingId} className="font-display truncate text-[17px] leading-5">
            {title}
          </h2>
          {description ? <p className="truncate text-xs text-muted">{description}</p> : null}
        </div>
        {action ? <div className="shrink-0 text-xs">{action}</div> : null}
      </header>
      <div className={bodyClassName}>{children}</div>
      {footer ? <footer className="border-t border-border px-5 py-2.5 text-xs text-muted">{footer}</footer> : null}
    </section>
  );
}

/** The small "View all" style link used in panel headers. */
export function PanelLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="font-medium text-brand underline-offset-2 hover:underline">
      {children}
    </Link>
  );
}

/** Label/value pairs in a tight grid; for facts about one thing (a course, a file). */
export function Facts({ items, className }: { items: { label: string; value: ReactNode }[]; className?: string }) {
  return (
    <dl className={clsx("grid gap-x-6 gap-y-2", className)}>
      {items.map((item) => (
        <div key={item.label} className="min-w-0">
          <dt className="text-[11px] font-medium uppercase tracking-wide text-faint rtl:tracking-normal">{item.label}</dt>
          <dd className="tabular truncate text-[13px] text-ink">{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}

// ---- progress.tsx ----

/** A track pressed into the clay with a raised, rounded-xl fill. */
export function ProgressBar({
  value,
  label,
  tone = "brand",
  className,
}: {
  /** 0..1 */
  value: number;
  label: string;
  tone?: "brand" | "success" | "warning" | "danger";
  className?: string;
}) {
  const pct = Math.max(0, Math.min(1, value));
  const fill = {
    brand: "bg-gradient-to-b from-[#8497d6] to-[#1f2f6b]",
    success: "bg-gradient-to-b from-[#5be0bd] to-success",
    warning: "bg-gradient-to-b from-[#ffe04d] to-[#e0b800]",
    danger: "bg-gradient-to-b from-[#ff8d78] to-danger",
  }[tone];
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct * 100)}
      className={clsx("clay-inset h-2.5 w-full overflow-hidden rounded-full p-px", className)}
    >
      <div
        className={clsx("h-full rounded-full shadow-[inset_0_1px_1px_rgba(255,255,255,0.55)] transition-[width] duration-500", fill)}
        style={{ width: `${pct * 100}%` }}
      />
    </div>
  );
}

/** A small ring with a number in the middle. */
export function ProgressRing({
  value,
  size = 56,
  stroke = 5,
  label,
  children,
}: {
  value: number;
  size?: number;
  stroke?: number;
  label: string;
  children?: React.ReactNode;
}) {
  const pct = Math.max(0, Math.min(1, value));
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  return (
    <div
      role="img"
      aria-label={`${label}: ${Math.round(pct * 100)}%`}
      className="relative inline-flex items-center justify-center"
      style={{ width: size, height: size }}
    >
      <svg width={size} height={size} className="-rotate-90" aria-hidden>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="rgba(20, 20, 22, 0.1)" strokeWidth={stroke} />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke="var(--primary)"
          strokeWidth={stroke}
          strokeDasharray={c}
          strokeDashoffset={c * (1 - pct)}
          strokeLinecap="round"
          className="transition-[stroke-dashoffset] duration-700"
        />
      </svg>
      <div className="absolute inset-0 flex items-center justify-center text-center">{children}</div>
    </div>
  );
}

// ---- skeleton.tsx ----

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={clsx("skeleton", className)} />;
}

export function SkeletonText({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div aria-hidden className={clsx("space-y-2", className)}>
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className={clsx("h-3.5", i === lines - 1 ? "w-2/3" : "w-full")} />
      ))}
    </div>
  );
}

export function SkeletonCard({ className, lines = 3 }: { className?: string; lines?: number }) {
  return (
    <Card className={clsx("p-6", className)} aria-hidden>
      <Skeleton className="h-10 w-10 rounded-2xl" />
      <Skeleton className="mt-4 h-4 w-1/2" />
      <SkeletonText lines={lines} className="mt-3" />
    </Card>
  );
}

/** What a page shows while its data loads: a title bar, a row of tiles and two panels. */
export function PageSkeleton({ label }: { label: string }) {
  return (
    <div role="status" aria-live="polite" aria-label={label}>
      <span className="sr-only">{label}</span>
      <Skeleton className="h-8 w-64" />
      <Skeleton className="mt-3 h-4 w-96 max-w-full" />
      <div className="mt-8 grid grid-cols-2 gap-4 lg:grid-cols-4">
        {Array.from({ length: 4 }, (_, i) => (
          <SkeletonCard key={i} lines={1} />
        ))}
      </div>
      <div className="mt-6 grid gap-4 lg:grid-cols-3">
        <SkeletonCard className="lg:col-span-2" lines={5} />
        <SkeletonCard lines={5} />
      </div>
    </div>
  );
}

// ---- table.tsx ----

/** A data table: thin warm rules, small caps header, hover rows. Wrap it in a Panel; it scrolls
 *  sideways inside its own box on a narrow screen. */
export function Table({ children, className, caption }: { children: ReactNode; className?: string; caption?: string }) {
  return (
    <div className={clsx("overflow-x-auto", className)}>
      <table className="w-full text-[13.5px]">
        {caption ? <caption className="sr-only">{caption}</caption> : null}
        {children}
      </table>
    </div>
  );
}

export function THead({ children }: { children: ReactNode }) {
  return <thead className="border-b border-border">{children}</thead>;
}

export function TBody({ children }: { children: ReactNode }) {
  return <tbody className="divide-y divide-border">{children}</tbody>;
}

export function Tr({ className, ...rest }: HTMLAttributes<HTMLTableRowElement>) {
  return <tr className={clsx("transition-colors hover:bg-surface-3/40", className)} {...rest} />;
}

export function Th({ className, align = "left", ...rest }: ThHTMLAttributes<HTMLTableCellElement> & { align?: "left" | "right" | "center" }) {
  return (
    <th
      scope="col"
      className={clsx(
        "whitespace-nowrap px-3 py-2.5 text-[11px] font-semibold uppercase tracking-wide text-faint first:pl-4 last:pr-4 rtl:tracking-normal",
        align === "right" ? "text-right" : align === "center" ? "text-center" : "text-left",
        className,
      )}
      {...rest}
    />
  );
}

export function Td({ className, align = "left", ...rest }: TdHTMLAttributes<HTMLTableCellElement> & { align?: "left" | "right" | "center" }) {
  return (
    <td
      className={clsx(
        "px-3 py-3 align-middle first:pl-4 last:pr-4",
        align === "right" ? "text-right" : align === "center" ? "text-center" : "text-left",
        className,
      )}
      {...rest}
    />
  );
}
