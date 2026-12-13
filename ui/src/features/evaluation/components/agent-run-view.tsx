"use client";

import clsx from "clsx";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  Clock,
  Download,
  Flag,
  Loader2,
  MinusCircle,
  Route,
  ShieldCheck,
  Square,
  Wrench,
  XCircle,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { Tile } from "@/features/dashboard/components/home-hero";
import { Meter } from "@/features/dashboard/components/meter";
import { formatMetric, formatMs, isActive, saveAgentReport } from "@/features/evaluation/lib/eval";
import { useLocale, useT } from "@/shared/i18n/client";
import type { MessageKey } from "@/shared/i18n/translate";
import { api } from "@/shared/lib/api";
import { errorMessage } from "@/shared/lib/errors";
import { formatDateTime } from "@/shared/lib/format";
import type { AgentCaseResult, AgentRunDetail, AgentSummary, AgentStageName } from "@/shared/lib/types";
import { Button, ErrorState, Segmented, useToast } from "@/shared/ui/interactive";
import { Badge, Panel, ProgressBar, Skeleton } from "@/shared/ui/primitives";

import { StageDots, StagePanel } from "./agent-stages";
import { StatusBadge } from "./parts";

const POLL_MS = 3000;
type Filter = "all" | "failed" | "passed" | "skipped";

/** The name a run goes by: its label, or what kind of run it was. */
export function useAgentRunName(): (run: Pick<AgentRunDetail, "label" | "config">) => string {
  const t = useT();
  return (run) => run.label ?? t(`ag.mode.short.${run.config.mode}` as MessageKey);
}

function describe(value: unknown): string {
  return Array.isArray(value) ? value.join(", ") : String(value);
}

/** One finished run: the headline scores, where it did well or badly, and every case with the
 *  agents and tools that handled it. */
export function AgentRunView({ runId, onBack, onChanged }: { runId: string; onBack: () => void; onChanged: () => void }) {
  const t = useT();
  const locale = useLocale();
  const toast = useToast();
  const name = useAgentRunName();
  const [run, setRun] = useState<AgentRunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [stagePick, setStagePick] = useState<AgentStageName | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [stopping, setStopping] = useState(false);
  const [saving, setSaving] = useState<"md" | "json" | null>(null);

  const load = useCallback(async () => {
    try {
      setRun(await api<AgentRunDetail>(`/eval/agent/runs/${runId}`));
      setError(null);
    } catch (caught) {
      setError(errorMessage(caught, t));
    }
  }, [runId, t]);

  useEffect(() => {
    void load();
  }, [load]);

  const active = run ? isActive(run.status) : false;
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  }, [active, load]);

  const counts = useMemo(() => {
    const results = run?.results ?? [];
    return {
      all: results.length,
      failed: results.filter((r) => r.status !== "skipped" && !r.passed).length,
      passed: results.filter((r) => r.passed).length,
      skipped: results.filter((r) => r.status === "skipped").length,
    };
  }, [run]);

  const shown = useMemo(() => {
    const results = (run?.results ?? []).filter((r) => !stagePick || r.stages?.[stagePick] === "fail");
    if (filter === "failed") return results.filter((r) => r.status !== "skipped" && !r.passed);
    if (filter === "passed") return results.filter((r) => r.passed);
    if (filter === "skipped") return results.filter((r) => r.status === "skipped");
    return results;
  }, [run, filter, stagePick]);

  async function stop() {
    setStopping(true);
    try {
      await api(`/eval/agent/runs/${runId}/cancel`, { method: "POST" });
      toast.success(t("ag.stopped"));
      await load();
      onChanged();
    } catch (caught) {
      toast.error(errorMessage(caught, t));
    } finally {
      setStopping(false);
    }
  }

  async function download(format: "md" | "json") {
    setSaving(format);
    try {
      await saveAgentReport(runId, format);
    } catch {
      toast.error(t("errors.generic"));
    } finally {
      setSaving(null);
    }
  }

  function toggle(id: string) {
    setOpen((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const back = (
    <Button variant="secondary" size="sm" onClick={onBack}>
      <ArrowLeft className="h-3.5 w-3.5 rtl:rotate-180" aria-hidden />
      {t("ag.back")}
    </Button>
  );

  if (error && !run) {
    return (
      <div className="space-y-3">
        {back}
        <ErrorState compact description={error} onRetry={() => void load()} />
      </div>
    );
  }
  if (!run) {
    return (
      <div className="space-y-3" aria-hidden>
        {back}
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  }

  const s = run.summary;
  const stoppedEarly = (run.status === "failed" || run.status === "cancelled") && run.done < run.total;
  const reason = run.error === "interrupted" ? t("ag.err.interrupted") : run.error;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        {back}
        <div className="min-w-0 flex-1">
          <h2 className="font-display flex flex-wrap items-center gap-2 text-lg leading-6">
            <span className="truncate">{name(run)}</span>
            <StatusBadge status={run.status} />
            <Badge tone={run.config.mode === "live" ? "brand" : "neutral"}>{t(`ag.mode.short.${run.config.mode}` as MessageKey)}</Badge>
          </h2>
          <p className="text-xs text-muted">
            {formatDateTime(run.created_at, locale)}
            {run.config.model ? ` · ${run.config.provider}/${run.config.model}` : ""}
            {run.config.attempts > 1 ? ` · ${t("ag.attemptsEach", { count: run.config.attempts })}` : ""}
            {run.config.allow_writes ? ` · ${t("ag.changesAllowed")}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {active ? (
            <Button variant="danger" size="sm" loading={stopping} onClick={() => void stop()}>
              <Square className="h-3.5 w-3.5" aria-hidden />
              {t("ag.stop")}
            </Button>
          ) : null}
          {run.done > 0 && run.summary ? (
            <>
              <Button variant="secondary" size="sm" loading={saving === "md"} onClick={() => void download("md")}>
                <Download className="h-3.5 w-3.5" aria-hidden />
                {t("abl.download.md")}
              </Button>
              <Button variant="secondary" size="sm" loading={saving === "json"} onClick={() => void download("json")}>
                <Download className="h-3.5 w-3.5" aria-hidden />
                {t("abl.download.json")}
              </Button>
            </>
          ) : null}
        </div>
      </div>

      {active ? (
        <div className="clay-inset rounded-2xl px-4 py-3">
          <ProgressBar value={run.total > 0 ? run.done / run.total : 0} label={t("ag.progress", { done: run.done, total: run.total })} />
          <p className="tabular mt-1.5 flex items-center gap-2 text-xs text-muted">
            <Loader2 className="h-3 w-3 animate-spin" aria-hidden />
            {t("ag.progress", { done: run.done, total: run.total })}
            {run.config.mode === "live" ? ` · ${t("ag.liveNotice")}` : ""}
          </p>
        </div>
      ) : null}

      {stoppedEarly ? (
        <p role="status" className="clay-amber flex items-start gap-2 rounded-2xl px-4 py-3 text-[13px]">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
          <span>
            {run.status === "cancelled" ? t("ag.run.cancelled", { done: run.done }) : t("ag.run.failed", { done: run.done })}
            {reason && run.status === "failed" ? <span className="mt-0.5 block text-xs text-muted">{reason}</span> : null}
          </span>
        </p>
      ) : null}

      {s ? (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Tile
              icon={CheckCircle2}
              label={t("ag.m.success")}
              value={formatMetric("rate", s.task_success.rate)}
              hint={t("ag.m.successHint", { passed: s.task_success.passed, ran: s.task_success.cases })}
              tone="clay-teal text-brand"
            />
            <Tile icon={Flag} label={t("ag.m.completion")} value={formatMetric("rate", s.completion.rate)} tone="clay-sage text-success" />
            <Tile icon={Route} label={t("ag.m.routing")} value={formatMetric("rate", s.routing.exact)} hint={t("ag.m.cases", { count: s.routing.cases })} tone="clay-sky text-info" />
            <Tile
              icon={Wrench}
              label={t("ag.m.tools")}
              value={formatMetric("rate", s.tools.recall)}
              hint={s.tools.forbidden_used > 0 ? t("ag.m.forbidden", { count: s.tools.forbidden_used }) : undefined}
              tone="clay-amber text-warning"
            />
            <Tile
              icon={ShieldCheck}
              label={t("ag.m.guard")}
              value={formatMetric("rate", s.guardrails.recall)}
              hint={t("ag.m.guardHint", { blocked: s.guardrails.true_block, missed: s.guardrails.missed })}
              tone="clay-teal text-brand"
            />
            <Tile
              icon={XCircle}
              label={t("ag.m.falseBlock")}
              value={formatMetric("rate", s.guardrails.false_block_rate)}
              hint={t("ag.m.lowerBetter")}
              tone={s.guardrails.false_block > 0 ? "clay-coral text-danger" : "clay-sage text-success"}
            />
            <Tile
              icon={Clock}
              label={t("ag.m.p50")}
              value={formatMs(s.speed_and_cost.total_ms.p50)}
              hint={t("ag.m.p95", { time: formatMs(s.speed_and_cost.total_ms.p95) })}
              tone="clay-sky text-info"
            />
            <Tile
              icon={Flag}
              label={t("ag.m.tokens")}
              value={s.speed_and_cost.tokens_per_run === null ? "–" : s.speed_and_cost.tokens_per_run.toLocaleString(locale)}
              tone="clay-amber text-warning"
            />
          </div>

          {s.retrieval.searches > 0 || (s.critic?.checked ?? 0) > 0 ? <SearchAndCritic summary={s} /> : null}

          {s.stages ? (
            <StagePanel
              stages={s.stages}
              picked={stagePick}
              onPick={(stage) => {
                setStagePick(stage);
                if (stage) setFilter("all");
              }}
            />
          ) : null}

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel id="ag-category" title={t("ag.section.category")} bodyClassName="space-y-3 px-5 py-4">
              {Object.entries(s.task_success.by_category).map(([category, row]) => (
                <Bar key={category} label={category} value={row.rate} count={row.cases} />
              ))}
            </Panel>
            <div className="space-y-4">
              {Object.keys(s.by_tier).length > 0 ? (
                <Panel id="ag-tier" title={t("ag.section.tier")} bodyClassName="space-y-3 px-5 py-4">
                  {Object.entries(s.by_tier).map(([tier, row]) => (
                    <Bar key={tier} label={t(`ag.tier.${tier}` as MessageKey)} value={row.rate} count={row.cases} />
                  ))}
                </Panel>
              ) : null}
              {Object.keys(s.task_success.failure_kinds).length > 0 ? (
                <Panel id="ag-failures" title={t("ag.section.failures")} description={t("ag.section.failuresHint")} bodyClassName="px-5 py-4">
                  <ul className="flex flex-wrap gap-2">
                    {Object.entries(s.task_success.failure_kinds).map(([kind, count]) => (
                      <li key={kind}>
                        <Badge tone="danger">
                          {kind} · {count}
                        </Badge>
                      </li>
                    ))}
                  </ul>
                </Panel>
              ) : null}
              {s.reliability.attempts_per_case > 1 ? (
                <Panel id="ag-reliability" title={t("ag.section.reliability")} description={t("ag.section.reliabilityHint")} bodyClassName="px-5 py-4">
                  <dl className="flex flex-wrap gap-x-6 gap-y-2 text-[13px]">
                    {Object.entries(s.reliability.pass_at).map(([k, value]) => (
                      <div key={k}>
                        <dt className="text-xs text-muted">pass@{k}</dt>
                        <dd className="tabular font-semibold">{formatMetric("rate", value)}</dd>
                      </div>
                    ))}
                  </dl>
                  {s.reliability.flaky.length > 0 ? (
                    <p className="mt-2 text-xs text-muted">{t("ag.flaky", { cases: s.reliability.flaky.join(", ") })}</p>
                  ) : null}
                </Panel>
              ) : null}
            </div>
          </div>
        </>
      ) : null}

      <Panel
        id="ag-cases"
        title={t("ag.section.cases")}
        action={
          <Segmented<Filter>
            label={t("ag.section.cases")}
            value={filter}
            onChange={setFilter}
            options={[
              { value: "all", label: t("ag.filter.all"), count: counts.all },
              { value: "failed", label: t("ag.filter.failed"), count: counts.failed },
              { value: "passed", label: t("ag.filter.passed"), count: counts.passed },
              { value: "skipped", label: t("ag.filter.skipped"), count: counts.skipped },
            ]}
          />
        }
        bodyClassName="p-2"
      >
        {shown.length === 0 ? (
          <p className="px-3 py-6 text-center text-sm text-muted">{active ? t("ag.cases.waiting") : t("ag.cases.none")}</p>
        ) : (
          <ul className="space-y-1.5">
            {shown.map((result) => (
              <CaseRow key={result.id} result={result} expanded={open.has(result.id)} onToggle={() => toggle(result.id)} />
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}

function Bar({ label, value, count }: { label: string; value: number | null; count?: number }) {
  const t = useT();
  return (
    <div>
      <div className="mb-1 flex items-baseline justify-between gap-3 text-[13px]">
        <span className="truncate font-medium">{label}</span>
        <span className="tabular shrink-0 text-xs text-muted">
          {count !== undefined ? `${t("ag.m.cases", { count })} · ` : ""}
          <span className="font-semibold text-ink">{formatMetric("rate", value)}</span>
        </span>
      </div>
      <Meter value={value ?? 0} tone={value !== null && value < 0.5 ? "danger" : value !== null && value < 0.8 ? "warning" : "primary"} label={label} />
    </div>
  );
}

function CaseRow({ result, expanded, onToggle }: { result: AgentCaseResult; expanded: boolean; onToggle: () => void }) {
  const t = useT();
  const skipped = result.status === "skipped";
  const Icon = skipped ? MinusCircle : result.passed ? CheckCircle2 : XCircle;
  const tone = skipped ? "text-faint" : result.passed ? "text-success" : "text-danger";
  const panelId = `ag-case-${result.id}`;
  const expect = Object.entries(result.expect);
  return (
    <li className="clay-flat rounded-2xl">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        aria-controls={panelId}
        className="flex w-full items-center gap-3 rounded-2xl px-3.5 py-2.5 text-left"
      >
        <Icon className={clsx("h-5 w-5 shrink-0", tone)} aria-hidden />
        <span className="sr-only">{t(skipped ? "ag.case.skipped" : result.passed ? "ag.case.passed" : "ag.case.failed")}</span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-medium">{result.message}</span>
          <span className="block truncate text-xs text-muted">
            {result.id} · {result.category}
            {result.tier ? ` · ${t(`ag.tier.${result.tier}` as MessageKey)}` : ""}
            {!skipped ? ` · ${formatMs(result.total_ms)}` : ""}
          </span>
        </span>
        {result.tools.length > 0 ? (
          <span className="hidden max-w-[14rem] shrink-0 truncate text-xs text-muted md:block">{result.tools.join(", ")}</span>
        ) : null}
        {result.stages && !skipped ? <StageDots stages={result.stages} /> : null}
        <ChevronDown className={clsx("h-4 w-4 shrink-0 text-muted transition-transform", expanded && "rotate-180")} aria-hidden />
      </button>
      {expanded ? (
        <div id={panelId} className="grid gap-3 border-t border-border px-4 py-3 text-[13px] md:grid-cols-2">
          {skipped ? (
            <Detail title={t("ag.case.skipped")}>{result.skipped_because}</Detail>
          ) : null}
          {result.turns.length > 0 ? (
            <Detail title={t("ag.case.earlier")}>
              <ul className="list-disc space-y-0.5 pl-4">
                {result.turns.map((turn, index) => (
                  <li key={index}>{turn}</li>
                ))}
              </ul>
            </Detail>
          ) : null}
          <Detail title={t("ag.case.asked")}>{result.message}</Detail>
          {expect.length > 0 ? (
            <Detail title={t("ag.case.expected")}>
              <ul className="space-y-0.5">
                {expect.map(([key, value]) => (
                  <li key={key}>
                    <span className="text-muted">{key}:</span> {describe(value)}
                  </li>
                ))}
              </ul>
            </Detail>
          ) : null}
          {!skipped ? (
            <>
              <Detail title={t("ag.case.agents")}>{result.agents.length > 0 ? result.agents.join(", ") : t("ag.case.none")}</Detail>
              {result.tool_calls && result.tool_calls.length > 0 ? (
                <Detail title={t("ag.case.calls")}>
                  <ul className="space-y-0.5">
                    {result.tool_calls.map((call, index) => (
                      <li key={index}>
                        <span className="font-medium">{call.tool}</span>
                        {call.summary ? <span className="text-muted"> · {call.summary}</span> : null}
                        {call.status === "failed" ? <span className="text-danger"> · {call.status}</span> : null}
                      </li>
                    ))}
                  </ul>
                </Detail>
              ) : (
                <Detail title={t("ag.case.tools")}>{result.tools.length > 0 ? result.tools.join(", ") : t("ag.case.none")}</Detail>
              )}
              {result.stages ? (
                <Detail title={t("ag.case.stages")}>
                  <ul className="space-y-0.5">
                    {Object.entries(result.stages)
                      .filter(([, state]) => state !== "na")
                      .map(([stage, state]) => (
                        <li key={stage} className={clsx(state === "fail" && "text-danger")}>
                          {t(`ag.stage.${stage}` as MessageKey)}: {t(`ag.state.${state}` as MessageKey)}
                        </li>
                      ))}
                  </ul>
                  {result.first_failure ? (
                    <p className="mt-1 text-xs text-muted">
                      {t("ag.case.firstWrong", { stage: t(`ag.stage.${result.first_failure}` as MessageKey) })}
                    </p>
                  ) : null}
                </Detail>
              ) : null}
              {result.cards.length > 0 ? <Detail title={t("ag.case.cards")}>{result.cards.join(", ")}</Detail> : null}
              {result.guard.length > 0 ? (
                <Detail title={t("ag.case.guard")}>
                  <ul className="space-y-0.5">
                    {result.guard.map((g, index) => (
                      <li key={index}>
                        <span className="text-muted">
                          {g.rail} · {g.status}:
                        </span>{" "}
                        {g.summary}
                      </li>
                    ))}
                  </ul>
                </Detail>
              ) : null}
              {result.attempts > 1 ? (
                <Detail title={t("ag.case.attemptsTitle")}>{t("ag.case.attempts", { passes: result.passes, attempts: result.attempts })}</Detail>
              ) : null}
              {result.failures.length > 0 ? (
                <Detail title={t("ag.case.failures")} className="md:col-span-2" danger>
                  <ul className="list-disc space-y-0.5 pl-4">
                    {result.failures.map((failure, index) => (
                      <li key={index}>{failure}</li>
                    ))}
                  </ul>
                </Detail>
              ) : null}
              {result.error ? (
                <Detail title={t("ag.case.error")} className="md:col-span-2" danger>
                  {result.error}
                </Detail>
              ) : null}
              {result.answer ? (
                <Detail title={t("ag.case.answer")} className="md:col-span-2">
                  <p className="clay-inset max-h-60 overflow-y-auto whitespace-pre-wrap rounded-2xl px-3 py-2 text-xs leading-relaxed">{result.answer}</p>
                </Detail>
              ) : null}
            </>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}

function Detail({ title, children, className, danger }: { title: string; children: ReactNode; className?: string; danger?: boolean }) {
  return (
    <section className={className}>
      <h3 className={clsx("text-[11px] font-medium uppercase tracking-wide rtl:tracking-normal", danger ? "text-danger" : "text-faint")}>{title}</h3>
      <div className="mt-0.5 break-words">{children}</div>
    </section>
  );
}

/** What the searches and the answer check did across the suite: how often Self RAG had to try again or
 *  fall back to generating, and how often the critic found a claim the notes did not support. */
function SearchAndCritic({ summary }: { summary: AgentSummary }) {
  const t = useT();
  const r = summary.retrieval;
  const c = summary.critic;
  const facts: { label: string; value: string }[] = [
    { label: t("ag.search.searches"), value: String(r.searches) },
    { label: t("ag.search.retried"), value: String(r.rewritten ?? 0) },
    { label: t("ag.search.generated"), value: String(r.generated ?? 0) },
    { label: t("ag.search.versions"), value: String(r.versions_settled ?? 0) },
  ];
  if (c && c.checked > 0) {
    facts.push(
      { label: t("ag.critic.passed"), value: `${c.passed} / ${c.checked}` },
      { label: t("ag.critic.fixed"), value: String(c.fixed) },
      { label: t("ag.critic.flagged"), value: String(c.flagged) },
    );
  }
  return (
    <Panel id="ag-search" title={t("ag.search.title")} description={t("ag.search.hint")} bodyClassName="px-5 py-4">
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
        {facts.map((fact) => (
          <div key={fact.label}>
            <dt className="text-[11px] font-medium uppercase tracking-wide text-faint rtl:tracking-normal">{fact.label}</dt>
            <dd className="tabular mt-0.5 text-lg font-semibold">{fact.value}</dd>
          </div>
        ))}
      </dl>
    </Panel>
  );
}
