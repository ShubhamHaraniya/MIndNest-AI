"use client";

import clsx from "clsx";
import { Activity, AlertCircle, AlertTriangle, Check, ChevronDown, Loader2, Search, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type { Turn } from "@/features/chat/lib/chat";
import { useT } from "@/shared/i18n/client";
import type { MessageKey } from "@/shared/i18n/translate";
import { api } from "@/shared/lib/api";
import { errorMessage } from "@/shared/lib/errors";
import type { AttemptEvent, CriticInfo, RetrievalAttempt, RetrievalInfo, RunMetrics, TraceSpan, User } from "@/shared/lib/types";

/** Panels under an answer's steps: how the search of the student's notes went (open while it runs and
 *  when it came up short), what the critic decided, and how the answer was produced (timings,
 *  tokens and, with detailed traces on, every stage as a timeline). */
export function RunInsights({ turn }: { turn: Turn }) {
  const showTrace = turn.trace !== null && (turn.trace.metrics !== null || turn.trace.spans.length > 0);
  const searching = turn.retrievals.length === 0 && turn.attempts.length > 0;
  if (turn.retrievals.length === 0 && !searching && !turn.critic && !showTrace) return null;
  return (
    <div className="mb-3 space-y-2">
      {turn.retrievals.map((info, index) => (
        <SearchPanel key={index} info={info} live={turn.streaming} tries={[]} />
      ))}
      {searching ? <SearchPanel info={null} live={turn.streaming} tries={turn.attempts} /> : null}
      {turn.critic ? <CriticNote critic={turn.critic} /> : null}
      {showTrace ? <TracePanel turn={turn} /> : null}
    </div>
  );
}

const pct = (value: number) => `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%`;

function fmtMs(ms: number): string {
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

// ------------------------------------------------------------------------------ the search

const STEP_KEYS: Record<RetrievalAttempt["step"], MessageKey> = {
  search: "rag.step.search",
  rewrite: "rag.step.rewrite",
  hyde: "rag.step.hyde",
};

const HEADLINE_KEYS: Record<RetrievalInfo["status"], MessageKey> = {
  ok: "rag.panel.ok",
  generated: "rag.panel.generated",
  empty: "rag.panel.empty",
  failed: "rag.panel.failed",
};

/** The search of the student's notes as a short ladder: which type ran, each try (search, the question
 *  rewritten, HyDE) with how relevant the best passage was, and any older file versions set aside.
 *  While the answer is still being written it shows the tries as they happen. */
function SearchPanel({ info, live, tries }: { info: RetrievalInfo | null; live: boolean; tries: AttemptEvent[] }) {
  const t = useT();
  const attempts: RetrievalAttempt[] = info ? info.attempts : tries;
  const status = info?.status ?? "ok";
  const attention = status !== "ok";
  const [manual, setManual] = useState<boolean | null>(null);
  const open = manual ?? (live || attention);
  if (!info && attempts.length === 0) return null;
  const threshold = info?.threshold ?? 0;
  const best = info ? info.relevance : Math.max(0, ...attempts.map((a) => a.relevance));

  return (
    <div className={clsx("clay-inset rounded-2xl border text-xs", attention ? "border-warning/50" : "border-border")}>
      <button
        type="button"
        onClick={() => setManual(!open)}
        aria-expanded={open}
        className="flex w-full items-center gap-2 px-3 py-2 text-start text-muted hover:text-ink"
      >
        {live && !info ? (
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-primary" aria-hidden />
        ) : attention ? (
          <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-warning" aria-hidden />
        ) : (
          <Search className="h-3.5 w-3.5 shrink-0 text-primary" aria-hidden />
        )}
        <span className="min-w-0 flex-1 truncate">
          <span className="font-medium text-ink">{t(HEADLINE_KEYS[status])}</span>
          {info ? ` · ${t(`rag.mode.${info.mode}` as MessageKey)}` : ""}
          {attempts.length > 1 ? ` · ${t("rag.tries", { n: attempts.length })}` : ""}
          {best > 0 ? ` · ${t("rag.best", { score: Math.round(best * 100) })}` : ""}
        </span>
        <ChevronDown className={clsx("h-3.5 w-3.5 shrink-0 transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open ? (
        <div className="space-y-3 border-t border-border px-3.5 py-3">
          {attempts.length > 0 ? (
            <ol className="space-y-1.5">
              {attempts.map((attempt, index) => (
                <li key={index} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                  <span className="tabular-nums text-faint">{index + 1}.</span>
                  <span className="font-medium text-ink">{t(STEP_KEYS[attempt.step] ?? "rag.step.search")}</span>
                  {attempt.error ? (
                    <span className="text-danger">{t("rag.step.failed")}</span>
                  ) : (
                    <>
                      <span className="text-muted">{t("rag.found", { n: attempt.found })}</span>
                      <span className="tabular-nums text-muted">{pct(attempt.relevance)}</span>
                      {threshold > 0 ? (
                        <span className={attempt.passed ? "text-primary" : "text-warning"}>
                          {attempt.passed ? t("rag.enough") : t("rag.notEnough", { score: Math.round(threshold * 100) })}
                        </span>
                      ) : null}
                    </>
                  )}
                  {attempt.ms ? <span className="text-faint">{fmtMs(attempt.ms)}</span> : null}
                  {attempt.step !== "search" && attempt.query ? (
                    <span className="basis-full ps-5 text-muted">“{attempt.query.slice(0, 160)}”</span>
                  ) : null}
                </li>
              ))}
            </ol>
          ) : null}
          {info?.versions.map((version, index) => (
            <p key={index} className="text-muted">
              {t("rag.version", { kept: version.kept, dropped: version.dropped.join(", ") })}
            </p>
          ))}
          {info?.degraded ? <p className="text-warning">{t("rag.degraded")}</p> : null}
        </div>
      ) : null}
    </div>
  );
}

/** What the critic decided after reading the answer against the sources. */
function CriticNote({ critic }: { critic: CriticInfo }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  if (critic.status === "skipped") return null;
  const n = critic.unsupported.length;
  const text =
    critic.status === "passed"
      ? t("critic.passed")
      : critic.status === "fixed"
        ? t("critic.fixed", { n })
        : t("critic.flagged", { n });
  return (
    <div className={clsx("clay-inset rounded-2xl border text-xs", critic.status === "passed" ? "border-border" : "border-warning/50")}>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        disabled={n === 0}
        aria-expanded={open}
        className="flex w-full items-center gap-2 px-3 py-2 text-start text-muted enabled:hover:text-ink"
      >
        {critic.status === "passed" ? (
          <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-primary" aria-hidden />
        ) : (
          <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-warning" aria-hidden />
        )}
        <span className="min-w-0 flex-1 truncate font-medium text-ink">{text}</span>
        {n > 0 ? <ChevronDown className={clsx("h-3.5 w-3.5 shrink-0 transition-transform", open && "rotate-180")} aria-hidden /> : null}
      </button>
      {open && n > 0 ? (
        <ul className="space-y-1.5 border-t border-border px-3.5 py-3">
          {critic.unsupported.map((item, index) => (
            <li key={index} className="text-muted">
              <span className="text-ink">“{item.claim}”</span>
              {item.reason ? ` · ${item.reason}` : ""}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** Shown above an answer the notes could not support: it was written from the model's own knowledge. */
export function GeneratedBanner() {
  const t = useT();
  return (
    <div role="note" className="mb-3 flex items-start gap-2.5 rounded-2xl border border-warning/60 bg-[var(--vc-sun2)]/25 px-3.5 py-2.5 text-[13px] text-ink">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
      <p>
        <span className="font-bold">{t("rag.generated.title")}</span> {t("rag.generated.body")}
      </p>
    </div>
  );
}

// ------------------------------------------------------------------------------ the trace

const KIND_KEYS: Record<string, MessageKey> = {
  run: "trace.kind.run",
  memory: "trace.kind.memory",
  router: "trace.kind.router",
  agent: "trace.kind.agent",
  retrieval: "trace.kind.retrieval",
  rerank: "trace.kind.rerank",
  context: "trace.kind.context",
  llm: "trace.kind.llm",
  tool: "trace.kind.tool",
  guardrail: "trace.kind.guardrail",
};

const KIND_COLOR: Record<string, string> = {
  llm: "bg-primary",
  tool: "bg-warning",
  retrieval: "bg-primary/60",
  rerank: "bg-primary/60",
  context: "bg-primary/40",
  guardrail: "bg-muted",
};

type StoredTrace = { spans: TraceSpan[]; metrics: RunMetrics };

function TracePanel({ turn }: { turn: Turn }) {
  const t = useT();
  const trace = turn.trace!;
  const [open, setOpen] = useState(false);
  const [stored, setStored] = useState<StoredTrace | "missing" | null>(null);
  const [enabled, setEnabled] = useState(trace.traced);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const spans = trace.spans.length > 0 ? trace.spans : stored && stored !== "missing" ? stored.spans : [];
  const metrics = trace.metrics ?? (stored && stored !== "missing" ? stored.metrics : null);
  const needsLoad = open && !turn.streaming && trace.traced && trace.spans.length === 0 && trace.runId !== null && stored === null;

  useEffect(() => {
    if (!needsLoad) return;
    let cancelled = false;
    api<StoredTrace>(`/agent-runs/${trace.runId}/trace`)
      .then((data) => {
        if (!cancelled) setStored(data.spans.length > 0 ? data : "missing");
      })
      .catch(() => {
        if (!cancelled) setStored("missing");
      });
    return () => {
      cancelled = true;
    };
  }, [needsLoad, trace.runId]);

  const total = useMemo(() => {
    const ends = spans.map((span) => span.start_ms + span.ms);
    return Math.max(metrics?.total_ms ?? 0, ...ends, 1);
  }, [metrics, spans]);
  const tokens = (metrics?.prompt_tokens ?? 0) + (metrics?.completion_tokens ?? 0);
  const failed = (metrics?.errors ?? spans.filter((s) => s.status === "error").length) > 0;
  const live = turn.streaming;

  async function toggleSetting() {
    const next = !enabled;
    setSaving(true);
    setError(null);
    try {
      const saved = await api<User>("/me", { method: "PATCH", body: { detailed_traces: next } });
      setEnabled(saved.detailed_traces);
    } catch (caught) {
      setError(errorMessage(caught, t));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="clay-inset rounded-2xl text-xs">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="flex w-full items-center gap-2 px-3 py-2 text-start text-muted hover:text-ink"
      >
        {live ? (
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden />
        ) : failed ? (
          <AlertCircle className="h-3.5 w-3.5 shrink-0 text-danger" aria-hidden />
        ) : (
          <Activity className="h-3.5 w-3.5 shrink-0" aria-hidden />
        )}
        <span className="min-w-0 flex-1 truncate">
          <span className="font-medium text-ink">{t("trace.title")}</span>
          {live
            ? ` · ${t("trace.live", { n: spans.length })}`
            : ` · ${fmtMs(metrics?.total_ms ?? total)}${tokens > 0 ? ` · ${t("trace.tokens", { n: tokens.toLocaleString() })}` : ""}`}
          {failed && !live ? ` · ${t("trace.errors", { n: metrics?.errors ?? 1 })}` : ""}
        </span>
        <ChevronDown className={clsx("h-3.5 w-3.5 shrink-0 transition-transform", open && "rotate-180")} aria-hidden />
      </button>

      {open ? (
        <div className="space-y-3 border-t border-border px-3.5 py-3">
          {metrics ? <StageBreakdown metrics={metrics} /> : null}

          {spans.length > 0 ? (
            <Waterfall spans={spans} total={total} />
          ) : needsLoad || (trace.traced && stored === null && trace.runId !== null && !live) ? (
            <p className="flex items-center gap-2 text-muted">
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
              {t("trace.loading")}
            </p>
          ) : trace.traced ? (
            <p className="text-muted">{live ? t("trace.live", { n: 0 }) : t("trace.unavailable")}</p>
          ) : (
            <p className="text-muted">{t("trace.off")}</p>
          )}

          {metrics && metrics.dropped_spans > 0 ? (
            <p className="text-faint">{t("trace.dropped", { n: metrics.dropped_spans })}</p>
          ) : null}

          <div className="flex flex-wrap items-center gap-3 border-t border-border pt-2.5">
            <button
              type="button"
              onClick={() => void toggleSetting()}
              disabled={saving}
              className="rounded-full border border-border px-3 py-1 font-medium text-ink hover:border-primary/50 disabled:opacity-60"
            >
              {enabled ? t("trace.disable") : t("trace.enable")}
            </button>
            {enabled !== trace.traced ? (
              <span className="text-muted">{enabled ? t("trace.nowOn") : t("trace.nowOff")}</span>
            ) : null}
            {error ? <span className="text-danger">{error}</span> : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** Where the time went, by stage (the stages overlap, so the shares need not add to 100%). */
function StageBreakdown({ metrics }: { metrics: RunMetrics }) {
  const t = useT();
  const rows = Object.entries(metrics.by_kind ?? {})
    .filter(([kind]) => kind !== "run")
    .sort((a, b) => b[1].ms - a[1].ms);
  if (rows.length === 0) return null;
  const total = Math.max(metrics.total_ms, 1);
  return (
    <div>
      <p className="mb-1.5 font-medium text-ink">{t("trace.breakdown")}</p>
      <ul className="space-y-1.5">
        {rows.map(([kind, row]) => (
          <li key={kind} className="flex items-center gap-2">
            <span className="w-24 shrink-0 truncate text-muted">{t(KIND_KEYS[kind] ?? "trace.kind.run")}</span>
            <div className="h-1.5 min-w-0 flex-1 rounded-full bg-border">
              <div
                className={clsx("h-full rounded-full", KIND_COLOR[kind] ?? "bg-faint")}
                style={{ width: pct(row.ms / total) }}
              />
            </div>
            <span className="w-24 shrink-0 text-end tabular-nums text-muted">
              {row.n} × · {fmtMs(row.ms)}
              {row.errors > 0 ? <span className="text-danger"> · {row.errors}!</span> : null}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function attrText(value: unknown): string {
  const text = typeof value === "string" ? value : JSON.stringify(value);
  return text.length > 300 ? `${text.slice(0, 300)}…` : text;
}

/** Every step as a bar on one shared time axis, indented under the step that started it. */
function Waterfall({ spans, total }: { spans: TraceSpan[]; total: number }) {
  const t = useT();
  const [selected, setSelected] = useState<string | null>(null);
  const ordered = useMemo(() => [...spans].sort((a, b) => a.seq - b.seq), [spans]);
  const depth = useMemo(() => {
    const byId = new Map(ordered.map((span) => [span.id, span]));
    const out = new Map<string, number>();
    for (const span of ordered) {
      let level = 0;
      let parent = span.parent ? byId.get(span.parent) : undefined;
      while (parent && level < 8) {
        level += 1;
        parent = parent.parent ? byId.get(parent.parent) : undefined;
      }
      out.set(span.id, level);
    }
    return out;
  }, [ordered]);

  return (
    <ol className="space-y-0.5" aria-label={t("trace.title")}>
      {ordered.map((span) => {
        const left = Math.min(99, (span.start_ms / total) * 100);
        const width = Math.max(0.8, Math.min(100 - left, (span.ms / total) * 100));
        const isOpen = selected === span.id;
        const attrs = Object.entries(span.attrs ?? {});
        const details = attrs.length > 0 || span.error !== null || span.prompt_tokens + span.completion_tokens > 0;
        return (
          <li key={span.id}>
            <button
              type="button"
              onClick={() => setSelected(isOpen ? null : span.id)}
              aria-expanded={isOpen}
              disabled={!details}
              className="grid w-full grid-cols-[minmax(0,11rem)_1fr_3.5rem] items-center gap-2 rounded-lg px-1 py-1 text-start hover:bg-surface-2/60 disabled:cursor-default"
            >
              <span className="flex min-w-0 items-center gap-1.5" style={{ paddingInlineStart: `${(depth.get(span.id) ?? 0) * 10}px` }}>
                {span.status === "running" ? (
                  <Loader2 className="h-3 w-3 shrink-0 animate-spin text-primary" aria-hidden />
                ) : span.status === "error" ? (
                  <AlertCircle className="h-3 w-3 shrink-0 text-danger" aria-hidden />
                ) : (
                  <Check className={clsx("h-3 w-3 shrink-0", span.status === "skipped" ? "text-faint" : "text-primary")} aria-hidden />
                )}
                <span className="truncate text-ink" title={span.name}>
                  {span.name}
                </span>
              </span>
              <span className="relative h-2 rounded-full bg-border/60" aria-hidden>
                <span
                  className={clsx(
                    "absolute top-0 h-2 rounded-full",
                    span.status === "error" ? "bg-danger" : (KIND_COLOR[span.kind] ?? "bg-faint"),
                    span.status === "running" && "animate-pulse",
                  )}
                  style={{ insetInlineStart: `${left}%`, width: `${width}%` }}
                />
              </span>
              <span className="text-end tabular-nums text-muted">{fmtMs(span.ms)}</span>
            </button>
            {isOpen ? (
              <div className="mb-1 ms-5 space-y-0.5 rounded-xl bg-surface-2/60 px-2.5 py-2 text-muted">
                <p>
                  <span className="text-faint">{t(KIND_KEYS[span.kind] ?? "trace.kind.run")}</span>
                  {span.prompt_tokens + span.completion_tokens > 0
                    ? ` · ${t("trace.tokensSplit", { p: span.prompt_tokens, c: span.completion_tokens })}`
                    : ""}
                </p>
                {span.error ? <p className="text-danger">{span.error}</p> : null}
                {attrs.map(([key, value]) => (
                  <p key={key} className="break-words">
                    <span className="font-medium text-ink">{key}</span>: {attrText(value)}
                  </p>
                ))}
              </div>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}
