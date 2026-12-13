"use client";

import clsx from "clsx";
import { ArrowLeft, Download, Square } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { isActive } from "@/features/evaluation/lib/eval";
import { pts, runErrorKey, saveReport, signed, VERDICT_TONE, verdictKey, type ReportFormat } from "@/features/evaluation/lib/rag";
import { useLocale, useT } from "@/shared/i18n/client";
import type { MessageKey } from "@/shared/i18n/translate";
import { api } from "@/shared/lib/api";
import { errorMessage } from "@/shared/lib/errors";
import { formatDateTime } from "@/shared/lib/format";
import type { RagResult, RagRunDetail, SearchMode } from "@/shared/lib/types";
import { Button, ErrorState, Segmented, Select, useToast } from "@/shared/ui/interactive";
import { Badge, Panel, ProgressBar, Skeleton, Table, TBody, Td, Th, THead, Tr } from "@/shared/ui/primitives";

import { StatusBadge } from "./parts";
import { Figure, LiftBar, QualityBar, scaleOf } from "./rag-parts";

const POLL_MS = 2500;

export function useRagRunName(): (run: Pick<RagRunDetail, "label">) => string {
  const t = useT();
  return (run) => run.label ?? t("abl.run.default");
}

const modeName = (mode: SearchMode, t: (key: MessageKey) => string) => t(`rag.mode.${mode}` as MessageKey);

/** One run of the RAG lab: progress while it works, then the four types side by side. */
export function RagRunView({ runId, onBack, onChanged }: { runId: string; onBack: () => void; onChanged: () => void }) {
  const t = useT();
  const locale = useLocale();
  const toast = useToast();
  const name = useRagRunName();
  const [run, setRun] = useState<RagRunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  const [saving, setSaving] = useState<ReportFormat | null>(null);

  const load = useCallback(async () => {
    try {
      setRun(await api<RagRunDetail>(`/eval/rag/runs/${runId}`));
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

  async function stop() {
    setStopping(true);
    try {
      await api(`/eval/rag/runs/${runId}/cancel`, { method: "POST" });
      toast.success(t("abl.stopped"));
      await load();
      onChanged();
    } catch (caught) {
      toast.error(errorMessage(caught, t));
    } finally {
      setStopping(false);
    }
  }

  async function download(format: ReportFormat) {
    setSaving(format);
    try {
      await saveReport(runId, format);
    } catch {
      toast.error(t("errors.generic"));
    } finally {
      setSaving(null);
    }
  }

  const back = (
    <Button variant="secondary" size="sm" onClick={onBack}>
      <ArrowLeft className="h-3.5 w-3.5 rtl:rotate-180" aria-hidden />
      {t("abl.back")}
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
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const result = run.result && Array.isArray(run.result.modes) ? run.result : null;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {back}
        <div className="flex flex-wrap items-center gap-2">
          {active ? (
            <Button variant="danger" size="sm" loading={stopping} onClick={() => void stop()}>
              <Square className="h-3.5 w-3.5" aria-hidden />
              {t("abl.stop")}
            </Button>
          ) : null}
          {result ? (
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

      <header>
        <h2 className="font-display text-xl">{name(run)}</h2>
        <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
          <StatusBadge status={run.status} />
          <span>{formatDateTime(run.created_at, locale)}</span>
          <span>· {t("abl.m.questions", { count: run.config.questions })}</span>
          <span>
            ·{" "}
            {run.config.depths
              ? t("abl.run.settingsK", { ks: run.config.depths.join(", "), pool: run.config.candidates })
              : t("abl.run.settings", { k: run.config.top_k ?? 0, pool: run.config.candidates })}
          </span>
        </p>
      </header>

      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}

      {active ? <Progress run={run} /> : null}
      {run.status === "failed" ? (
        <p role="alert" className="rounded-2xl clay-inset px-4 py-3 text-sm text-danger">
          {t(runErrorKey(run.error))}
        </p>
      ) : null}
      {run.status === "cancelled" ? <p className="text-sm text-muted">{t("abl.cancelled")}</p> : null}

      {result ? <Results result={result} /> : null}
    </div>
  );
}

function Progress({ run }: { run: RagRunDetail }) {
  const t = useT();
  const phase = run.phase && run.phase !== "done" ? run.phase : "checking";
  const counted = phase === "indexing" || phase === "searching";
  const label = counted ? t(`abl.phase.${phase}` as MessageKey, { done: run.done, total: run.total }) : t(`abl.phase.${phase}` as MessageKey);
  return (
    <Panel id="rag-progress" title={t("abl.progress.title")} description={t("abl.progress.hint")} bodyClassName="px-5 py-4">
      <ProgressBar value={counted && run.total > 0 ? run.done / run.total : 0} label={label} />
      <p className="tabular mt-1.5 text-xs text-muted" aria-live="polite">
        {label}
      </p>
    </Panel>
  );
}

// ------------------------------------------------------------------------------ results

function Results({ result }: { result: RagResult }) {
  const t = useT();
  const best = result.modes.find((row) => row.id === result.best.id);
  return (
    <div className="space-y-4">
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Figure label={t("abl.h.best")} value={modeName(result.best.id, t)} hint={`${pts(result.best.quality)} · ${best ? `${Math.round(best.ms)} ms` : ""}`} />
        {result.modes
          .filter((row) => row.id !== result.best.id)
          .slice(0, 3)
          .map((row) => (
            <Figure key={row.id} label={modeName(row.id, t)} value={pts(row.quality)}>
              <QualityBar value={row.quality} />
            </Figure>
          ))}
      </dl>
      <Comparison result={result} />
      <Steps result={result} />
      {result.self_rag ? <SelfRag result={result} /> : null}
      <ByType result={result} />
      <Examples result={result} />
    </div>
  );
}

const AT_METRICS = ["recall", "mrr", "ndcg", "precision", "hit"] as const;
type AtMetric = (typeof AT_METRICS)[number];

/** The four types side by side at one K (Recall@K, MRR@K, nDCG@K ...), then how one metric grows with K. */
function Comparison({ result }: { result: RagResult }) {
  const t = useT();
  const depths = result.depths && result.depths.length > 0 ? result.depths : null;
  const [k, setK] = useState<number | null>(depths ? depths[0] : null);
  const [metric, setMetric] = useState<AtMetric>("recall");
  const at = (row: RagResult["modes"][number], depth: number | null) => (depth !== null ? row.at?.[String(depth)] : undefined) ?? row;
  const suffix = k !== null ? `@${k}` : "";
  return (
    <>
      <Panel
        id="rag-types"
        title={t("abl.types.title")}
        description={t("abl.types.hint")}
        action={
          depths && depths.length > 1 ? (
            <Segmented<string>
              label={t("abl.depth.pick")}
              value={String(k)}
              onChange={(value) => setK(Number(value))}
              options={depths.map((depth) => ({ value: String(depth), label: `K = ${depth}` }))}
            />
          ) : undefined
        }
        bodyClassName="overflow-x-auto"
      >
        <Table>
          <THead>
            <Tr>
              <Th>{t("abl.col.type")}</Th>
              <Th align="right">{t("abl.col.quality")}</Th>
              <Th align="right">{t("abl.col.recall")}{suffix}</Th>
              <Th align="right">{t("abl.col.hit")}{suffix}</Th>
              <Th align="right">{t("abl.col.mrr")}{suffix}</Th>
              <Th align="right">{t("abl.col.ndcg")}{suffix}</Th>
              <Th align="right">{t("abl.col.precision")}{suffix}</Th>
              <Th align="right">{t("abl.col.speed")}</Th>
            </Tr>
          </THead>
          <TBody>
            {result.modes.map((row) => {
              const a = at(row, k);
              return (
                <Tr key={row.id} className={clsx(row.id === result.best.id && "font-semibold")}>
                  <Td>{modeName(row.id, t)}</Td>
                  <Td align="right">{pts(a.quality)}</Td>
                  <Td align="right">{pts(a.recall)}</Td>
                  <Td align="right">{pts(a.hit)}</Td>
                  <Td align="right">{pts(a.mrr)}</Td>
                  <Td align="right">{pts(a.ndcg)}</Td>
                  <Td align="right">{pts(a.precision)}</Td>
                  <Td align="right">{Math.round(row.ms)}</Td>
                </Tr>
              );
            })}
          </TBody>
        </Table>
        <p className="px-5 pb-4 pt-2 text-xs text-muted">{t("abl.types.note")}</p>
      </Panel>

      {depths && depths.length > 1 ? (
        <Panel
          id="rag-depths"
          title={t("abl.depth.title")}
          description={t("abl.depth.hint")}
          action={
            <Segmented<AtMetric>
              label={t("abl.depth.metric")}
              value={metric}
              onChange={setMetric}
              options={AT_METRICS.map((value) => ({ value, label: t(`abl.col.${value}` as MessageKey) }))}
            />
          }
          bodyClassName="overflow-x-auto"
        >
          <Table>
            <THead>
              <Tr>
                <Th>{t("abl.col.type")}</Th>
                {depths.map((depth) => (
                  <Th key={depth} align="right">
                    {t(`abl.col.${metric}` as MessageKey)}@{depth}
                  </Th>
                ))}
              </Tr>
            </THead>
            <TBody>
              {result.modes.map((row) => (
                <Tr key={row.id}>
                  <Td>{modeName(row.id, t)}</Td>
                  {depths.map((depth) => (
                    <Td key={depth} align="right">
                      {pts(at(row, depth)[metric])}
                    </Td>
                  ))}
                </Tr>
              ))}
            </TBody>
          </Table>
        </Panel>
      ) : null}
    </>
  );
}

/** What each added step is worth, against the type before it. */
function Steps({ result }: { result: RagResult }) {
  const t = useT();
  const rows = result.modes.filter((row) => row.vs_previous);
  const scale = scaleOf(rows.map((row) => row.vs_previous!));
  return (
    <Panel id="rag-steps" title={t("abl.steps.title")} description={t("abl.steps.hint")} bodyClassName="px-5 py-4">
      <ul className="space-y-3">
        {rows.map((row) => {
          const effect = row.vs_previous!;
          return (
            <li key={row.id} className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <span className="min-w-0 flex-1 text-[13px]">
                {t("abl.steps.line", { name: modeName(row.id, t), previous: modeName(effect.previous, t) })}
              </span>
              <LiftBar effect={effect} scale={scale} />
              <span className="tabular w-44 shrink-0 text-xs text-muted">
                {signed(effect.mean)} [{signed(effect.low)}, {signed(effect.high)}]
              </span>
              <Badge tone={VERDICT_TONE[effect.verdict]}>{t(verdictKey(effect.verdict))}</Badge>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

function SelfRag({ result }: { result: RagResult }) {
  const t = useT();
  const s = result.self_rag;
  if (!s) return null;
  const total = result.questions.total;
  const cells: { key: "search" | "rewrite" | "hyde" | "generated"; label: MessageKey }[] = [
    { key: "search", label: "abl.self.search" },
    { key: "rewrite", label: "abl.self.rewrite" },
    { key: "hyde", label: "abl.self.hyde" },
    { key: "generated", label: "abl.self.generated" },
  ];
  return (
    <Panel id="rag-self" title={t("abl.self.title")} description={t("abl.self.hint", { threshold: s.threshold })} bodyClassName="space-y-3 px-5 py-4">
      <div className="flex h-3 overflow-hidden rounded-full bg-border" role="img" aria-label={t("abl.self.title")}>
        {cells.map((cell) => (
          <div
            key={cell.key}
            className={clsx(cell.key === "generated" ? "bg-warning" : cell.key === "search" ? "bg-primary" : "bg-primary/55")}
            style={{ width: `${total > 0 ? (s.steps[cell.key] / total) * 100 : 0}%` }}
          />
        ))}
      </div>
      <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {cells.map((cell) => (
          <li key={cell.key} className="rounded-2xl clay-inset px-3 py-2">
            <p className="tabular text-lg font-semibold">{s.steps[cell.key]}</p>
            <p className="text-xs text-muted">{t(cell.label)}</p>
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted">
        {t("abl.self.note", {
          right: s.generated_on_unanswerable,
          n: result.questions.unanswerable,
          wrong: s.generated_on_answerable,
          m: result.questions.answerable,
        })}
        {s.ai ? "" : ` ${t("abl.self.rules")}`}
      </p>
    </Panel>
  );
}

function ByType({ result }: { result: RagResult }) {
  const t = useT();
  const kinds = [...new Set(result.modes.flatMap((row) => Object.keys(row.by_type)))].sort();
  if (kinds.length === 0) return null;
  return (
    <Panel id="rag-bytype" title={t("abl.bytype.title")} description={t("abl.bytype.hint")} bodyClassName="overflow-x-auto">
      <Table>
        <THead>
          <Tr>
            <Th>{t("abl.col.kind")}</Th>
            {result.modes.map((row) => (
              <Th key={row.id} align="right">
                {modeName(row.id, t)}
              </Th>
            ))}
          </Tr>
        </THead>
        <TBody>
          {kinds.map((kind) => {
            const values = result.modes.map((row) => row.by_type[kind as keyof typeof row.by_type] ?? null);
            const top = Math.max(...values.map((v) => v ?? -1));
            return (
              <Tr key={kind}>
                <Td>{t(`abl.type.${kind}` as MessageKey)}</Td>
                {values.map((value, index) => (
                  <Td key={index} align="right" className={clsx(value !== null && value === top && "font-semibold text-success")}>
                    {pts(value)}
                  </Td>
                ))}
              </Tr>
            );
          })}
        </TBody>
      </Table>
    </Panel>
  );
}

/** What each type returned for one question, so a number can be checked by eye. */
function Examples({ result }: { result: RagResult }) {
  const t = useT();
  const ids = Object.keys(result.examples);
  const [id, setId] = useState(ids[0] ?? "");
  const question = result.question_list.find((q) => q.id === id);
  const shown = result.examples[id];
  if (!shown || !question) return null;
  return (
    <Panel id="rag-examples" title={t("abl.examples.title")} description={t("abl.examples.hint")} bodyClassName="space-y-3 px-5 py-4">
      <Select aria-label={t("abl.examples.pick")} value={id} onChange={(event) => setId(event.target.value)} className="w-full">
        {result.question_list.map((q) => (
          <option key={q.id} value={q.id}>
            {q.question.slice(0, 90)}
          </option>
        ))}
      </Select>
      <div className="grid gap-3 lg:grid-cols-2">
        {result.modes.map((row) => {
          const example = shown[row.id];
          return (
            <div key={row.id} className="rounded-2xl clay-inset px-3 py-2.5 text-xs">
              <p className="mb-1 font-semibold text-ink">
                {modeName(row.id, t)}
                {example.stopped ? <span className="font-normal text-muted"> · {t(`abl.self.${example.stopped}` as MessageKey)}</span> : null}
              </p>
              {example.passages.length === 0 ? (
                <p className="text-muted">{t("abl.examples.none")}</p>
              ) : (
                <ol className="space-y-1">
                  {example.passages.slice(0, 3).map((p, index) => (
                    <li key={index} className="text-muted">
                      <span className="font-medium text-ink">{p.file}</span> · {p.text}
                    </li>
                  ))}
                </ol>
              )}
            </div>
          );
        })}
      </div>
    </Panel>
  );
}
