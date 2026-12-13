"use client";

import clsx from "clsx";
import {
  Loader2,
  AlertTriangle,
  Search,
  X,
  Inbox,
  Lock,
  SearchX,
  type LucideIcon,
  AlertCircle,
  CheckCircle2,
  Info,
} from "lucide-react";
import Link from "next/link";
import {
  type AnchorHTMLAttributes,
  type ButtonHTMLAttributes,
  type ReactNode,
  useState,
  type ComponentPropsWithRef,
  type InputHTMLAttributes,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
  useEffect,
  useId,
  useRef,
  createElement,
  isValidElement,
  type ReactElement,
  type KeyboardEvent,
  createContext,
  useCallback,
  useContext,
  useMemo,
} from "react";
import { motion } from "motion/react";

import { Dialog } from "@/shared/components/interactive";
import { useT } from "@/shared/i18n/client";

export type ButtonVariant = "primary" | "secondary" | "soft" | "ghost" | "danger";
export type ButtonSize = "sm" | "md" | "lg" | "icon";

// Every button is a small clay object: it lifts toward the pointer, squishes when pushed (.clay-press) and
// keeps a clear keyboard focus ring. Ghost buttons stay flat until hovered.
const VARIANTS: Record<ButtonVariant, string> = {
  primary: "clay-primary clay-press",
  secondary: "clay-sm clay-press text-ink",
  soft: "clay-teal clay-press text-brand",
  ghost: "text-muted transition-colors hover:bg-surface-3/70 hover:text-ink hover:shadow-inset",
  danger: "clay-danger clay-press",
};

const SIZES: Record<ButtonSize, string> = {
  sm: "h-9 gap-1.5 rounded-full px-4 text-xs",
  md: "h-11 gap-2 rounded-control px-5 text-sm",
  lg: "h-12 gap-2 rounded-full px-7 text-[15px]",
  icon: "h-11 w-11 rounded-control",
};

export function buttonClass(variant: ButtonVariant = "primary", size: ButtonSize = "md", extra?: string): string {
  return clsx(
    "inline-flex shrink-0 select-none items-center justify-center whitespace-nowrap font-semibold",
    "disabled:pointer-events-none disabled:opacity-50 disabled:shadow-none",
    VARIANTS[variant],
    SIZES[size],
    extra,
  );
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
};

export function Button({
  variant = "primary",
  size = "md",
  loading = false,
  disabled,
  className,
  children,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={buttonClass(variant, size, className)}
      {...rest}
    >
      {loading ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : null}
      {children}
    </button>
  );
}

type ButtonLinkProps = AnchorHTMLAttributes<HTMLAnchorElement> & {
  href: string;
  variant?: ButtonVariant;
  size?: ButtonSize;
  children: ReactNode;
};

/** A link that looks like a button, so navigation stays a real <a> (middle-click, new tab). */
export function ButtonLink({ href, variant = "primary", size = "md", className, children, ...rest }: ButtonLinkProps) {
  return (
    <Link href={href} className={buttonClass(variant, size, className)} {...rest}>
      {children}
    </Link>
  );
}

// ---- confirm.tsx ----

/** "Are you sure?" for anything that deletes, sends or cannot be undone. The confirm button names
 *  the action ("Delete subject"), never just "OK". */
export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  tone = "danger",
  onConfirm,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  description?: string;
  confirmLabel: string;
  tone?: "danger" | "primary";
  onConfirm: () => void | Promise<void>;
  onClose: () => void;
  children?: ReactNode;
}) {
  const t = useT();
  const [busy, setBusy] = useState(false);

  async function confirm() {
    setBusy(true);
    try {
      await onConfirm();
      onClose();
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onClose={busy ? () => {} : onClose} title={title}>
      <div className="flex gap-3">
        {tone === "danger" ? (
          <span className="clay-coral flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl text-danger">
            <AlertTriangle className="h-5 w-5" aria-hidden />
          </span>
        ) : null}
        <div className="min-w-0 text-sm text-muted">
          {description ? <p>{description}</p> : null}
          {children}
        </div>
      </div>
      <div className="mt-6 flex justify-end gap-2">
        <Button variant="secondary" onClick={onClose} disabled={busy}>
          {t("common.cancel")}
        </Button>
        <Button variant={tone === "danger" ? "danger" : "primary"} loading={busy} onClick={() => void confirm()}>
          {confirmLabel}
        </Button>
      </div>
    </Dialog>
  );
}

// ---- controls.tsx ----

/** Class strings for the plain form controls, so every page's inputs look the same. */
export const inputClass =
  "clay-inset h-11 w-full rounded-control px-4 text-sm text-ink placeholder:text-faint transition-shadow focus:outline-none focus:shadow-[var(--shadow-clay-inset),0_0_0_3px_rgba(20,20,22,0.28)] disabled:opacity-60";
export const selectClass =
  "clay-inset h-11 rounded-control px-4 text-sm text-ink transition-shadow focus:outline-none focus:shadow-[var(--shadow-clay-inset),0_0_0_3px_rgba(20,20,22,0.28)] disabled:opacity-60";
export const textareaClass =
  "clay-inset w-full rounded-2xl px-4 py-3 text-sm leading-relaxed text-ink placeholder:text-faint transition-shadow focus:outline-none focus:shadow-[var(--shadow-clay-inset),0_0_0_3px_rgba(20,20,22,0.28)] disabled:opacity-60";

export function Input({ className, ...rest }: ComponentPropsWithRef<"input">) {
  return <input className={clsx(inputClass, className)} {...rest} />;
}

export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className={clsx(selectClass, className)} {...rest}>
      {children}
    </select>
  );
}

export function Textarea({ className, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={clsx(textareaClass, className)} {...rest} />;
}

/** A labelled control: label above, optional hint below, error in red. */
export function FormRow({
  label,
  htmlFor,
  hint,
  error,
  children,
  className,
}: {
  label: ReactNode;
  htmlFor?: string;
  hint?: ReactNode;
  error?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={className}>
      <label htmlFor={htmlFor} className="mb-2 block ps-1 text-[13px] font-semibold">
        {label}
      </label>
      {children}
      {error ? <p className="mt-1.5 ps-1 text-xs text-danger">{error}</p> : hint ? <p className="mt-1.5 ps-1 text-xs text-muted">{hint}</p> : null}
    </div>
  );
}

/** A search box with a clear button; `value` is controlled by the page. */
export function SearchField({
  value,
  onChange,
  placeholder,
  label,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  label?: string;
  className?: string;
}) {
  const t = useT();
  return (
    <label className={clsx("relative block", className)}>
      <span className="sr-only">{label ?? placeholder}</span>
      <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-faint" aria-hidden />
      <input
        type="search"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        className={clsx(inputClass, "pl-11 pr-10 [&::-webkit-search-cancel-button]:hidden")}
      />
      {value ? (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label={t("common.clear")}
          className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-full p-1.5 text-muted hover:bg-surface-3 hover:text-ink"
        >
          <X className="h-3.5 w-3.5" aria-hidden />
        </button>
      ) : null}
    </label>
  );
}

/** A compact either/or (or one-of-few) switch, used for filters and view modes. */
export function Segmented<T extends string>({
  value,
  onChange,
  options,
  label,
  className,
}: {
  value: T;
  onChange: (value: T) => void;
  options: { value: T; label: ReactNode; count?: number }[];
  label: string;
  className?: string;
}) {
  return (
    <div role="group" aria-label={label} className={clsx("clay-inset inline-flex gap-1 rounded-2xl p-1.5", className)}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={value === option.value}
          onClick={() => onChange(option.value)}
          className={clsx(
            "h-8 rounded-xl px-3.5 text-xs font-semibold transition-all duration-200",
            value === option.value ? "clay-sm text-brand" : "text-muted hover:text-ink",
          )}
        >
          {option.label}
          {option.count !== undefined ? <span className="tabular ml-1 text-faint">{option.count}</span> : null}
        </button>
      ))}
    </div>
  );
}

// ---- popover.tsx ----

/** A panel that opens under a trigger. Closes on Escape, on an outside click, and when focus
 *  leaves it. `children` may be a function to get a `close` callback (for menu items). */
export function Popover({
  trigger,
  children,
  align = "end",
  side = "bottom",
  label,
  panelClassName,
  onOpenChange,
}: {
  trigger: (props: { open: boolean; toggle: () => void; id: string }) => ReactNode;
  children: ReactNode | ((close: () => void) => ReactNode);
  align?: "start" | "end";
  side?: "bottom" | "top";
  label: string;
  panelClassName?: string;
  onOpenChange?: (open: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const id = useId();

  function set(next: boolean) {
    setOpen(next);
    onOpenChange?.(next);
  }

  useEffect(() => {
    if (!open) return;
    function onPointer(event: PointerEvent) {
      if (root.current && !root.current.contains(event.target as Node)) set(false);
    }
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape") {
        set(false);
        root.current?.querySelector<HTMLElement>("[data-popover-trigger]")?.focus();
      }
    }
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  return (
    <div ref={root} className="relative" onBlur={(event) => {
      if (open && !event.currentTarget.contains(event.relatedTarget as Node | null)) set(false);
    }}>
      {trigger({ open, toggle: () => set(!open), id })}
      {open ? (
        <div
          id={id}
          role="dialog"
          aria-label={label}
          className={clsx(
            "clay-pop popover-panel absolute z-50 animate-pop-in rounded-3xl",
            side === "bottom" ? "top-full mt-2 origin-top" : "bottom-full mb-2 origin-bottom",
            align === "end" ? "right-0" : "left-0",
            panelClassName,
          )}
        >
          {typeof children === "function" ? children(() => set(false)) : children}
        </div>
      ) : null}
    </div>
  );
}

// ---- states.tsx ----

/** A Lucide component (from a client component) or an already-made element (from a server component:
 *  a component function cannot cross from server to client, an element can). */
type StateIcon = LucideIcon | ReactElement;

function StateShell({
  icon,
  tone,
  title,
  description,
  children,
  compact,
  role,
}: {
  icon: StateIcon;
  tone: string;
  title: string;
  description?: string;
  children?: ReactNode;
  compact?: boolean;
  role?: "alert" | "status";
}) {
  return (
    <section
      role={role}
      className={clsx(
        "clay-inset flex flex-col items-center rounded-card text-center",
        compact ? "px-6 py-9" : "px-6 py-14",
      )}
    >
      <span className={clsx("flex h-14 w-14 items-center justify-center rounded-3xl", tone)}>
        {isValidElement(icon)
          ? icon
          : createElement(icon as LucideIcon, { className: "h-6 w-6", "aria-hidden": true })}
      </span>
      <h2 className="font-display mt-4 text-lg">{title}</h2>
      {description ? <p className="mt-1.5 max-w-md text-sm text-muted">{description}</p> : null}
      {children ? <div className="mt-4 flex flex-wrap justify-center gap-2">{children}</div> : null}
    </section>
  );
}

/** Nothing here yet: says what this place is for and offers the first step. */
export function EmptyState({
  title,
  description,
  icon = Inbox,
  children,
  compact,
}: {
  title: string;
  description?: string;
  icon?: StateIcon;
  children?: ReactNode;
  compact?: boolean;
}) {
  return (
    <StateShell icon={icon} tone="clay-teal text-brand" title={title} description={description} compact={compact}>
      {children}
    </StateShell>
  );
}

export function NoResults({ title, description, children }: { title: string; description?: string; children?: ReactNode }) {
  return (
    <StateShell icon={SearchX} tone="clay-sky text-info" title={title} description={description} compact>
      {children}
    </StateShell>
  );
}

/** Something went wrong. Always offers a way forward (retry, or a link). */
export function ErrorState({
  title,
  description,
  onRetry,
  compact,
  children,
}: {
  title?: string;
  description?: string;
  onRetry?: () => void;
  compact?: boolean;
  children?: ReactNode;
}) {
  const t = useT();
  return (
    <StateShell
      role="alert"
      icon={AlertTriangle}
      tone="clay-coral text-danger"
      title={title ?? t("state.errorTitle")}
      description={description ?? t("state.errorBody")}
      compact={compact}
    >
      {onRetry ? <Button onClick={onRetry}>{t("common.retry")}</Button> : null}
      {children}
    </StateShell>
  );
}

/** 403: signed in, but this belongs to someone else or needs a role the student does not have. */
export function PermissionDenied({ description }: { description?: string }) {
  const t = useT();
  return (
    <StateShell
      role="alert"
      icon={Lock}
      tone="clay-amber text-warning"
      title={t("state.forbiddenTitle")}
      description={description ?? t("state.forbiddenBody")}
    >
      <ButtonLink href="/dashboard">{t("state.backToDashboard")}</ButtonLink>
    </StateShell>
  );
}

// ---- tabs.tsx ----

export type TabItem<T extends string> = { id: T; label: ReactNode; count?: number };

/** Tabs with arrow-key, Home and End navigation. The caller owns the selected value and renders
 *  the panel, using `panelProps(id)` on it so the two stay linked for assistive technology. */
export function Tabs<T extends string>({
  items,
  value,
  onChange,
  label,
  className,
}: {
  items: TabItem<T>[];
  value: T;
  onChange: (id: T) => void;
  label: string;
  className?: string;
}) {
  const base = useId();
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});

  function move(event: KeyboardEvent, index: number) {
    const last = items.length - 1;
    const next =
      event.key === "ArrowRight" ? (index === last ? 0 : index + 1)
      : event.key === "ArrowLeft" ? (index === 0 ? last : index - 1)
      : event.key === "Home" ? 0
      : event.key === "End" ? last
      : -1;
    if (next < 0) return;
    event.preventDefault();
    const item = items[next];
    onChange(item.id);
    refs.current[item.id]?.focus();
  }

  return (
    <div role="tablist" aria-label={label} className={clsx("flex gap-1 overflow-x-auto rounded-full bg-[var(--vc-lav)] p-1.5", className)}>
      {items.map((item, index) => {
        const selected = item.id === value;
        return (
          <button
            key={item.id}
            ref={(node) => {
              refs.current[item.id] = node;
            }}
            role="tab"
            id={`${base}-tab-${item.id}`}
            aria-selected={selected}
            aria-controls={`${base}-panel-${item.id}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            onKeyDown={(event) => move(event, index)}
            className={clsx(
              "relative inline-flex shrink-0 items-center gap-2 whitespace-nowrap rounded-full px-4 py-2 text-[14px] font-bold transition-colors",
              selected ? "text-white" : "text-[var(--vc-primary)] hover:bg-white/60",
            )}
          >
            {selected ? (
              <motion.span
                layoutId={`${base}-lit`}
                aria-hidden
                className="absolute inset-0 rounded-full bg-[var(--vc-primary)]"
                transition={{ type: "spring", stiffness: 420, damping: 30 }}
              />
            ) : null}
            <span className="relative">{item.label}</span>
            {item.count !== undefined ? (
              <span className={clsx("tabular relative rounded-full px-2 py-px text-xs", selected ? "bg-white/20 text-white" : "bg-white text-[var(--vc-text)]")}>{item.count}</span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}

export function tabPanelProps(base: string, id: string) {
  return { role: "tabpanel" as const, id: `${base}-panel-${id}`, "aria-labelledby": `${base}-tab-${id}`, tabIndex: 0 };
}

// ---- toast.tsx ----

type ToastTone = "success" | "error" | "info";
type ToastItem = { id: number; tone: ToastTone; message: string };

type ToastApi = {
  success: (message: string) => void;
  error: (message: string) => void;
  info: (message: string) => void;
};

const ToastContext = createContext<ToastApi | null>(null);

const ICONS = { success: CheckCircle2, error: AlertCircle, info: Info };
const TONES = {
  success: "text-success",
  error: "text-danger",
  info: "text-info",
};
const LIFETIME_MS = 5000;

/** Short confirmations ("Saved", "Quiz created") in the corner. Announced politely to screen
 *  readers, and they dismiss themselves. Errors that need a decision belong in the page instead. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const next = useRef(1);
  const t = useT();

  const dismiss = useCallback((id: number) => setItems((all) => all.filter((item) => item.id !== id)), []);
  const push = useCallback(
    (tone: ToastTone, message: string) => {
      const id = next.current++;
      setItems((all) => [...all.slice(-3), { id, tone, message }]);
      window.setTimeout(() => dismiss(id), LIFETIME_MS);
    },
    [dismiss],
  );

  const api = useMemo<ToastApi>(
    () => ({
      success: (message) => push("success", message),
      error: (message) => push("error", message),
      info: (message) => push("info", message),
    }),
    [push],
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-0 bottom-0 z-[60] flex flex-col items-center gap-2 p-4 sm:items-end sm:p-6"
      >
        {items.map((item) => {
          const Icon = ICONS[item.tone];
          return (
            <div
              key={item.id}
              role={item.tone === "error" ? "alert" : "status"}
              className="clay-pop pointer-events-auto flex w-full max-w-sm animate-toast-in items-start gap-3 rounded-3xl p-4"
            >
              <Icon className={clsx("mt-0.5 h-5 w-5 shrink-0", TONES[item.tone])} aria-hidden />
              <p className="min-w-0 flex-1 text-sm">{item.message}</p>
              <button
                type="button"
                onClick={() => dismiss(item.id)}
                aria-label={t("common.close")}
                className="rounded-full p-1 text-muted hover:bg-surface-3 hover:text-ink"
              >
                <X className="h-4 w-4" aria-hidden />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const value = useContext(ToastContext);
  if (!value) throw new Error("useToast must be used inside <ToastProvider>.");
  return value;
}

// ---- tooltip.tsx ----

/** A small label on hover and keyboard focus. The text is also wired to the child with
 *  aria-describedby, so screen readers read it. Keep it to a few words. */
export function Tooltip({
  label,
  children,
  side = "bottom",
  className,
}: {
  label: string;
  children: ReactNode;
  side?: "top" | "bottom";
  className?: string;
}) {
  const id = useId();
  return (
    <span className={clsx("group/tip relative inline-flex", className)} aria-describedby={id}>
      {children}
      <span
        id={id}
        role="tooltip"
        className={clsx(
          "pointer-events-none absolute left-1/2 z-50 -translate-x-1/2 whitespace-nowrap rounded-xl bg-ink px-3 py-1.5 text-xs font-medium text-bg opacity-0 shadow-sm transition-opacity duration-150",
          "group-hover/tip:opacity-100 group-focus-within/tip:opacity-100",
          side === "bottom" ? "top-full mt-2" : "bottom-full mb-2",
        )}
      >
        {label}
      </span>
    </span>
  );
}
