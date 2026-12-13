"use client";

import clsx from "clsx";
import type { ReactNode } from "react";

import { interval, pts } from "@/features/evaluation/lib/rag";
import type { RagEffect } from "@/shared/lib/types";

export function Figure({ label, value, hint, children }: { label: string; value: string; hint?: string; children?: ReactNode }) {
  return (
    <div className="min-w-0 rounded-card bg-surface p-4 shadow-card">
      <dt className="truncate text-[11px] font-medium uppercase tracking-wide text-faint rtl:tracking-normal">{label}</dt>
      <dd className="tabular mt-1 text-2xl font-semibold">{value}</dd>
      {hint ? <dd className="mt-0.5 text-xs text-muted">{hint}</dd> : null}
      {children ? <dd className="mt-1.5">{children}</dd> : null}
    </div>
  );
}

/** A number line centred on zero: the dot is the average change and the bar is its 95% interval. */
export function LiftBar({ effect, scale }: { effect: Pick<RagEffect, "mean" | "low" | "high" | "verdict">; scale: number }) {
  const place = (value: number) => 50 + (Math.max(-scale, Math.min(scale, value)) / scale) * 50;
  const left = place(effect.low);
  const right = place(effect.high);
  const tone = effect.verdict === "helps" ? "bg-success" : effect.verdict === "hurts" ? "bg-danger" : "bg-faint";
  return (
    <div dir="ltr" role="img" aria-label={interval(effect)} className="relative h-4 w-40 min-w-[8rem] sm:w-56">
      <div className="absolute inset-x-0 top-1/2 h-px bg-border" />
      <div className="absolute inset-y-0 left-1/2 w-px bg-ink/30" />
      <div className={clsx("absolute top-1/2 h-1.5 -translate-y-1/2 rounded-full opacity-45", tone)} style={{ left: `${left}%`, width: `${Math.max(1, right - left)}%` }} />
      <div className={clsx("absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full", tone)} style={{ left: `${place(effect.mean)}%` }} />
    </div>
  );
}

export function scaleOf(effects: Pick<RagEffect, "low" | "high">[]): number {
  return Math.max(0.05, ...effects.flatMap((e) => [Math.abs(e.low), Math.abs(e.high)]));
}

export function QualityBar({ value }: { value: number }) {
  return (
    <div className="flex items-center gap-2">
      <div className="clay-inset h-2 w-20 shrink-0 overflow-hidden rounded-full" aria-hidden>
        <div className="h-full rounded-full bg-primary" style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} />
      </div>
      <span className="tabular text-xs font-medium">{pts(value)}</span>
    </div>
  );
}
