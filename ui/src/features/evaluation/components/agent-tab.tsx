"use client";

import clsx from "clsx";
import { Bot, GitCompare, Play, Square, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import { IconButton } from "@/features/subjects/components/bits";
import { formatMetric, formatMs, isActive } from "@/features/evaluation/lib/eval";
import { useLocale, useT } from "@/shared/i18n/client";
import type { MessageKey } from "@/shared/i18n/translate";
import { api } from "@/shared/lib/api";
import { errorMessage } from "@/shared/lib/errors";
import { relativeTime } from "@/shared/lib/format";
import type { AgentMode, AgentRun, AgentSuite, AgentTier } from "@/shared/lib/types";
import { Dialog } from "@/shared/components/interactive";
import {
  Button,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  FormRow,
  Input,
  Segmented,
  useToast,
} from "@/shared/ui/interactive";
import { Badge, Panel, ProgressBar, Skeleton, Table, TBody, Td, Th, THead, Tr } from "@/shared/ui/primitives";

import { AgentRunView, useAgentRunName } from "./agent-run-view";
import { StatusBadge } from "./parts";

const POLL_MS = 3000;
const TIERS: AgentTier[] = ["easy", "intermediate", "hard", "expert"];

/** The Agent tab of the Evaluation Lab: run the scripted test suite against the real agents,
 *  follow it case by case, and compare runs. */
export function AgentTab() {
  const t = useT();
  const locale = useLocale();
  const toast = useToast();
  const name = useAgentRunName();
  const [runs, setRuns] = useState<AgentRun[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);
  const [removing, setRemoving] = useState<AgentRun | null>(null);
  const [stopping, setStopping] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setRuns(await api<AgentRun[]>("/eval/agent/runs"));
      setError(null);
    } catch (caught) {
      setError(errorMessage(caught, t));
    }
  }, [t]);

  useEffect(() => {
    void load();
  }, [load]);

  const anyActive = runs?.some((run) => isActive(run.status)) ?? false;
  useEffect(() => {
    if (!anyActive) return;
    const timer = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  }, [anyActive, load]);

  const chosen = useMemo(() => {
    const byId = new Map((runs ?? []).map((run) => [run.id, run]));
    return selected.map((id) => byId.get(id)).filter((run): run is AgentRun => run !== undefined);
  }, [runs, selected]);

  function toggleSelected(id: string) {
    setSelected((current) => (current.includes(id) ? current.filter((x) => x !== id) : [...current, id]));
  }

  async function stop(run: AgentRun) {
    setStopping(run.id);
    try {
      await api(`/eval/agent/runs/${run.id}/cancel`, { method: "POST" });
      toast.success(t("ag.stopped"));
      await load();
    } catch (caught) {
      toast.error(errorMessage(caught, t));
    } finally {
      setStopping(null);
    }
  }

  async function remove() {
    if (!removing) return;
    try {
      await api(`/eval/agent/runs/${removing.id}`, { method: "DELETE" });
      toast.success(t("ag.deleted"));
      setSelected((current) => current.filter((id) => id !== removing.id));
      await load();
    } catch (caught) {
      toast.error(errorMessage(caught, t));
    }
  }

  if (openId) {
    return <AgentRunView runId={openId} onBack={() => setOpenId(null)} onChanged={() => void load()} />;
  }
  if (error && !runs) return <ErrorState compact description={error} onRetry={() => void load()} />;
  if (!runs) {
    return (
      <div className="space-y-3" aria-hidden>
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-3xl text-[13px] text-muted">{t("ag.intro")}</p>
        <div className="flex items-center gap-2">
          <Button variant="secondary" size="sm" disabled={chosen.length < 2} onClick={() => setComparing((v) => !v)}>
            <GitCompare className="h-3.5 w-3.5" aria-hidden />
            {chosen.length >= 2 ? t("ag.compare", { count: chosen.length }) : t("ag.comparePick")}
          </Button>
          <Button onClick={() => setStarting(true)} disabled={anyActive}>
            <Play className="h-4 w-4" aria-hidden />
            {t("ag.new")}
          </Button>
        </div>
      </div>

      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}

      {comparing && chosen.length >= 2 ? <AgentCompare runs={chosen} onClose={() => setComparing(false)} /> : null}

      {runs.length === 0 ? (
        <EmptyState icon={Bot} title={t("ag.empty.title")} description={t("ag.empty.body")}>
          <Button onClick={() => setStarting(true)}>{t("ag.new")}</Button>
        </EmptyState>
      ) : (
        <ul className="space-y-3">
          {runs.map((run) => {
            const s = run.summary;
            const running = isActive(run.status);
            return (
              <li key={run.id} className="rounded-card bg-surface p-4 shadow-card sm:p-5">
                <div className="flex flex-wrap items-start gap-3">
                  <input
                    type="checkbox"
                    aria-label={`${t("ag.select")}: ${name(run)}`}
                    checked={selected.includes(run.id)}
                    onChange={() => toggleSelected(run.id)}
                    className="mt-1.5 h-4 w-4 accent-primary"
                  />
                  <div className="min-w-0 flex-1">
                    <button type="button" onClick={() => setOpenId(run.id)} className="block max-w-full truncate text-left font-display text-[15px] text-brand hover:underline">
                      {name(run)}
                    </button>
                    <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
                      <StatusBadge status={run.status} />
                      <Badge tone={run.config.mode === "live" ? "brand" : "neutral"}>{t(`ag.mode.short.${run.config.mode}` as MessageKey)}</Badge>
                      <span>{relativeTime(run.created_at, locale)}</span>
                      {run.config.model ? <span>· {run.config.model}</span> : null}
                      <span>· {t("ag.m.cases", { count: run.total })}</span>
                    </p>
                  </div>
                  <div className="flex items-center gap-1">
                    {running ? (
                      <Button variant="danger" size="sm" loading={stopping === run.id} onClick={() => void stop(run)}>
                        <Square className="h-3.5 w-3.5" aria-hidden />
                        {t("ag.stop")}
                      </Button>
                    ) : (
                      <IconButton label={`${t("common.delete")}: ${name(run)}`} danger onClick={() => setRemoving(run)}>
                        <Trash2 className="h-3.5 w-3.5" aria-hidden />
                      </IconButton>
                    )}
                    <Button variant="secondary" size="sm" onClick={() => setOpenId(run.id)}>
                      {t("ag.open")}
                    </Button>
                  </div>
                </div>

                {running ? (
                  <div className="mt-3 max-w-md">
                    <ProgressBar value={run.total > 0 ? run.done / run.total : 0} label={t("ag.progress", { done: run.done, total: run.total })} />
                    <p className="tabular mt-1 text-xs text-muted">{t("ag.progress", { done: run.done, total: run.total })}</p>
                  </div>
                ) : s ? (
                  <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4">
                    <Figure label={t("ag.m.success")} value={formatMetric("rate", s.task_success.rate)} hint={t("ag.m.successHint", { passed: s.task_success.passed, ran: s.task_success.cases })} />
                    <Figure label={t("ag.m.completion")} value={formatMetric("rate", s.completion.rate)} />
                    <Figure label={t("ag.m.p50")} value={formatMs(s.speed_and_cost.total_ms.p50)} />
                    <Figure
                      label={t("ag.m.skipped")}
                      value={String(s.task_success.skipped)}
                    />
                  </dl>
                ) : run.status === "failed" ? (
                  <p className="mt-3 text-xs text-danger">{run.error === "interrupted" ? t("ag.err.interrupted") : (run.error ?? t("ag.err.failed"))}</p>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}

      <NewRunDialog
        open={starting}
        onClose={() => setStarting(false)}
        onStarted={(run) => {
          setStarting(false);
          toast.success(t("ag.started"));
          void load();
          setOpenId(run.id);
        }}
      />
      <ConfirmDialog
        open={removing !== null}
        title={t("ag.delete.title")}
        description={t("ag.delete.body")}
        confirmLabel={t("common.delete")}
        onConfirm={remove}
        onClose={() => setRemoving(null)}
      />
    </div>
  );
}

function Figure({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="min-w-0">
      <dt className="truncate text-[11px] font-medium uppercase tracking-wide text-faint rtl:tracking-normal">{label}</dt>
      <dd className="tabular text-[15px] font-semibold">{value}</dd>
      {hint ? <dd className="truncate text-xs text-muted">{hint}</dd> : null}
    </div>
  );
}

/** Headline scores of two or more runs in one table; the first run is the one the others are measured against. */
function AgentCompare({ runs, onClose }: { runs: AgentRun[]; onClose: () => void }) {
  const t = useT();
  const name = useAgentRunName();
  const rows: { label: string; read: (run: AgentRun) => number | null | undefined; format: (v: number | null | undefined) => string; lowerIsBetter?: boolean }[] = [
    { label: t("ag.m.success"), read: (r) => r.summary?.task_success.rate, format: (v) => formatMetric("rate", v) },
    { label: t("ag.m.completion"), read: (r) => r.summary?.completion.rate, format: (v) => formatMetric("rate", v) },
    { label: t("ag.m.routing"), read: (r) => r.summary?.routing.exact, format: (v) => formatMetric("rate", v) },
    { label: t("ag.m.tools"), read: (r) => r.summary?.tools.recall, format: (v) => formatMetric("rate", v) },
    { label: t("ag.m.guard"), read: (r) => r.summary?.guardrails.recall, format: (v) => formatMetric("rate", v) },
    { label: t("ag.m.falseBlock"), read: (r) => r.summary?.guardrails.false_block_rate, format: (v) => formatMetric("rate", v), lowerIsBetter: true },
    { label: t("ag.m.p50"), read: (r) => r.summary?.speed_and_cost.total_ms.p50, format: formatMs, lowerIsBetter: true },
    { label: t("ag.m.tokens"), read: (r) => r.summary?.speed_and_cost.tokens_per_run, format: (v) => (v === null || v === undefined ? "–" : String(v)), lowerIsBetter: true },
  ];
  return (
    <Panel
      id="ag-compare"
      title={t("ag.compare.title")}
      description={t("ag.compare.hint")}
      action={
        <Button variant="secondary" size="sm" onClick={onClose}>
          {t("common.close")}
        </Button>
      }
      bodyClassName="p-0"
    >
      <Table caption={t("ag.compare.title")}>
        <THead>
          <tr>
            <Th>{t("eval.compare.metric")}</Th>
            {runs.map((run, index) => (
              <Th key={run.id} align="right" className="normal-case tracking-normal">
                <span className="inline-flex items-center gap-1.5">
                  {index === 0 ? <Badge tone="brand">{t("evx.compare.baseline")}</Badge> : null}
                  <span className="max-w-[12rem] truncate text-[12px] font-medium text-ink">{name(run)}</span>
                </span>
              </Th>
            ))}
          </tr>
        </THead>
        <TBody>
          {rows.map((row) => {
            const base = row.read(runs[0]);
            return (
              <Tr key={row.label}>
                <Td className="font-medium">{row.label}</Td>
                {runs.map((run, index) => {
                  const value = row.read(run);
                  const known = typeof value === "number" && typeof base === "number";
                  const diff = known && index > 0 ? value - base : 0;
                  const better = row.lowerIsBetter ? diff < 0 : diff > 0;
                  return (
                    <Td key={run.id} align="right" className="tabular whitespace-nowrap">
                      {row.format(value)}
                      {known && index > 0 && Math.abs(diff) > 0.0005 ? (
                        <span className={clsx("ml-1.5 text-xs", better ? "text-success" : "text-danger")}>{diff > 0 ? "+" : "−"}{Math.abs(diff) <= 1 ? (Math.abs(diff) * 100).toFixed(1) : Math.round(Math.abs(diff))}</span>
                      ) : null}
                    </Td>
                  );
                })}
              </Tr>
            );
          })}
        </TBody>
      </Table>
    </Panel>
  );
}

/** Choose what to run. Live runs use the student's own AI key; guardrail runs need nothing. */
function NewRunDialog({ open, onClose, onStarted }: { open: boolean; onClose: () => void; onStarted: (run: AgentRun) => void }) {
  const t = useT();
  const [suite, setSuite] = useState<AgentSuite | null>(null);
  const [mode, setMode] = useState<AgentMode>("live");
  const [categories, setCategories] = useState<string[]>([]);
  const [tiers, setTiers] = useState<AgentTier[]>([]);
  const [limit, setLimit] = useState("");
  const [attempts, setAttempts] = useState("1");
  const [allowWrites, setAllowWrites] = useState(false);
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setMode("live");
    setCategories([]);
    setTiers([]);
    setLimit("");
    setAttempts("1");
    setAllowWrites(false);
    setLabel("");
    setMessage(null);
    setBusy(false);
    api<AgentSuite>("/eval/agent/suite")
      .then(setSuite)
      .catch((caught) => setMessage(errorMessage(caught, t)));
    // Only when the dialog opens: a re-render must not reset what was chosen.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // What will run, worked out the same way the server does it.
  const plan = useMemo(() => {
    if (!suite) return { count: 0, skipped: 0 };
    let cases = suite.cases.filter(
      (c) => (categories.length === 0 || categories.includes(c.category)) && (tiers.length === 0 || tiers.includes(c.tier as AgentTier)),
    );
    if (mode === "offline") cases = cases.filter((c) => c.offline);
    const max = Number(limit);
    if (max > 0) cases = cases.slice(0, max);
    const skipped = mode === "live" && !allowWrites ? cases.filter((c) => c.writes).length : 0;
    return { count: cases.length, skipped };
  }, [suite, mode, categories, tiers, limit, allowWrites]);

  function pick<T extends string>(list: T[], value: T): T[] {
    return list.includes(value) ? list.filter((x) => x !== value) : [...list, value];
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setMessage(null);
    if (plan.count === 0) return setMessage(t("ag.new.noCases"));
    setBusy(true);
    try {
      const started = await api<AgentRun>("/eval/agent/runs", {
        method: "POST",
        body: {
          mode,
          categories,
          tiers,
          limit: limit.trim() ? Number(limit) : 0,
          attempts: mode === "live" ? Number(attempts) : 1,
          allow_writes: mode === "live" && allowWrites,
          label: label.trim() || null,
        },
      });
      onStarted(started);
    } catch (caught) {
      setMessage(errorMessage(caught, t));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onClose={onClose} title={t("ag.new")} wide>
      <form onSubmit={(event) => void submit(event)} className="space-y-4">
        <fieldset>
          <legend className="mb-1.5 text-[13px] font-medium">{t("ag.new.mode")}</legend>
          <Segmented<AgentMode>
            label={t("ag.new.mode")}
            value={mode}
            onChange={setMode}
            options={[
              { value: "live", label: t("ag.mode.live") },
              { value: "offline", label: t("ag.mode.offline") },
            ]}
          />
          <p className="mt-1.5 text-xs text-muted">{t(mode === "live" ? "ag.mode.liveHint" : "ag.mode.offlineHint")}</p>
        </fieldset>

        <FormRow label={t("eval.run.label")} htmlFor="agent-label" hint={t("evx.run.labelHint")}>
          <Input id="agent-label" value={label} maxLength={80} onChange={(event) => setLabel(event.target.value)} />
        </FormRow>

        {suite ? (
          <>
            <fieldset>
              <legend className="mb-1 text-[13px] font-medium">{t("ag.new.categories")}</legend>
              <p className="mb-1.5 text-xs text-muted">{t("ag.new.categoriesHint")}</p>
              <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                {suite.categories.map((category) => (
                  <label key={category} className="flex items-center gap-2 text-[13px]">
                    <input
                      type="checkbox"
                      checked={categories.includes(category)}
                      onChange={() => setCategories((list) => pick(list, category))}
                      className="h-4 w-4 accent-primary"
                    />
                    {category}
                  </label>
                ))}
              </div>
            </fieldset>
            <fieldset>
              <legend className="mb-1 text-[13px] font-medium">{t("ag.new.tiers")}</legend>
              <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                {TIERS.map((tier) => (
                  <label key={tier} className="flex items-center gap-2 text-[13px]">
                    <input type="checkbox" checked={tiers.includes(tier)} onChange={() => setTiers((list) => pick(list, tier))} className="h-4 w-4 accent-primary" />
                    {t(`ag.tier.${tier}` as MessageKey)}
                  </label>
                ))}
              </div>
            </fieldset>
          </>
        ) : message ? null : (
          <Skeleton className="h-20 w-full" />
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <FormRow label={t("ag.new.limit")} htmlFor="agent-limit" hint={t("ag.new.limitHint")}>
            <Input id="agent-limit" type="number" inputMode="numeric" min={1} max={200} value={limit} onChange={(event) => setLimit(event.target.value)} />
          </FormRow>
          {mode === "live" ? (
            <FormRow label={t("ag.new.attempts")} htmlFor="agent-attempts" hint={t("ag.new.attemptsHint")}>
              <Input id="agent-attempts" type="number" inputMode="numeric" min={1} max={3} value={attempts} onChange={(event) => setAttempts(event.target.value)} />
            </FormRow>
          ) : null}
        </div>

        {mode === "live" ? (
          <label className="flex items-start gap-2 text-[13px]">
            <input type="checkbox" checked={allowWrites} onChange={(event) => setAllowWrites(event.target.checked)} className="mt-0.5 h-4 w-4 accent-primary" />
            <span>
              {t("ag.new.writes")}
              <span className="block text-xs text-muted">{t("ag.new.writesHint")}</span>
            </span>
          </label>
        ) : null}

        <p className="rounded-2xl clay-inset px-3 py-2 text-xs text-muted">
          {t("ag.new.plan", { count: plan.count })}
          {plan.skipped > 0 ? ` ${t("ag.new.planSkipped", { count: plan.skipped })}` : ""}
          {mode === "live" ? ` ${t("ag.new.notice")}` : ""}
        </p>

        {message ? (
          <p role="alert" className="text-sm text-danger">
            {message}
          </p>
        ) : null}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" disabled={busy} onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" loading={busy} disabled={!suite || plan.count === 0}>
            {t("ag.new.start")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
