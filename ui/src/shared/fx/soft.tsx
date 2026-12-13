import clsx from "clsx";
import type { ReactNode } from "react";

/** A soft rounded card with a heading; the building block of the Plan and Study pages. */
export function SoftCard({
  id,
  title,
  sub,
  action,
  tone = "soft",
  className,
  children,
}: {
  id?: string;
  title: ReactNode;
  sub?: ReactNode;
  action?: ReactNode;
  tone?: "soft" | "lav" | "alert" | "white";
  className?: string;
  children: ReactNode;
}) {
  return (
    <section
      aria-labelledby={id ? `${id}-title` : undefined}
      className={clsx(
        "rounded-[32px] p-5 sm:p-6",
        tone === "soft" && "bg-[var(--vc-soft)]",
        tone === "lav" && "bg-[var(--vc-lav)]",
        tone === "alert" && "bg-[#fff1ee]",
        tone === "white" && "bg-white ring-1 ring-[var(--vc-lav)]",
        className,
      )}
    >
      <header className="mb-4 flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <h2 id={id ? `${id}-title` : undefined} className="font-display text-[20px] leading-tight">
            {title}
          </h2>
          {sub ? <p className="mt-1 text-[13px] text-[var(--vc-text)]">{sub}</p> : null}
        </div>
        {action ? <div className="shrink-0">{action}</div> : null}
      </header>
      {children}
    </section>
  );
}

/** Round-cornered buttons in the same outlined style as the landing page. */
export const PILL_OUTLINE =
  "inline-flex items-center gap-2 rounded-full border-2 border-[var(--vc-primary)] bg-white px-5 py-2 text-[14px] font-bold text-[var(--vc-primary)] transition-colors hover:bg-[var(--vc-lav)] disabled:opacity-50";
export const PILL_YELLOW =
  "inline-flex items-center gap-2 rounded-full border-2 border-[var(--vc-primary)] bg-[var(--vc-sun2)] px-5 py-2 text-[14px] font-bold text-[var(--vc-ink)] transition-colors hover:bg-[var(--vc-sun)] disabled:opacity-50";
