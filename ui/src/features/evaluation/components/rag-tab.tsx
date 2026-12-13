"use client";

import { FlaskConical, Play, Square, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { IconButton } from "@/features/subjects/components/bits";
import { isActive } from "@/features/evaluation/lib/eval";
import { pts, runErrorKey } from "@/features/evaluation/lib/rag";
import { useLocale, useT } from "@/shared/i18n/client";
import type { MessageKey } from "@/shared/i18n/translate";
import { api } from "@/shared/lib/api";
import { errorMessage } from "@/shared/lib/errors";
import { relativeTime } from "@/shared/lib/format";
import type { RagQuestionType, RagRun, RagSuite } from "@/shared/lib/types";
import { Dialog } from "@/shared/components/interactive";
import { Button, ConfirmDialog, EmptyState, ErrorState, FormRow, Input, Select, useToast } from "@/shared/ui/interactive";
import { Badge, Panel, ProgressBar, Skeleton } from "@/shared/ui/primitives";

import { RagRunView, useRagRunName } from "./rag-run-view";
import { StatusBadge } from "./parts";

const POLL_MS = 3000;

/** The Retrieval tab of the Evaluation Lab: run the four ways of searching over the same
 *  questions and read which finds the answer most often. The basic run needs no AI key. */
export function RagTab() {
  const t = useT();
  const locale = useLocale();
  const toast = useToast();
  const name = useRagRunName();
  const [runs, setRuns] = useState<RagRun[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [removing, setRemoving] = useState<RagRun | null>(null);
  const [stopping, setStopping] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setRuns(await api<RagRun[]>("/eval/rag/runs"));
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

  async function stop(run: RagRun) {
    setStopping(run.id);
    try {
      await api(`/eval/rag/runs/${run.id}/cancel`, { method: "POST" });
      toast.success(t("abl.stopped"));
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
      await api(`/eval/rag/runs/${removing.id}`, { method: "DELETE" });
      toast.success(t("abl.deleted"));
      await load();
    } catch (caught) {
      toast.error(errorMessage(caught, t));
    }
  }

  if (openId) return <RagRunView runId={openId} onBack={() => setOpenId(null)} onChanged={() => void load()} />;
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
        <p className="max-w-3xl text-[13px] text-muted">{t("abl.intro")}</p>
        <Button onClick={() => setStarting(true)} disabled={anyActive}>
          <Play className="h-4 w-4" aria-hidden />
          {t("abl.new")}
        </Button>
      </div>

      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}

      {runs.length === 0 ? (
        <EmptyState icon={FlaskConical} title={t("abl.empty.title")} description={t("abl.empty.body")}>
          <Button onClick={() => setStarting(true)}>{t("abl.new")}</Button>
        </EmptyState>
      ) : (
        <ul className="space-y-3">
          {runs.map((run) => {
            const s = run.summary && run.summary.qualities ? run.summary : null;
            const running = isActive(run.status);
            return (
              <li key={run.id} className="rounded-card bg-surface p-4 shadow-card sm:p-5">
                <div className="flex flex-wrap items-start gap-3">
                  <div className="min-w-0 flex-1">
                    <button type="button" onClick={() => setOpenId(run.id)} className="block max-w-full truncate text-start font-display text-[15px] text-brand hover:underline">
                      {name(run)}
                    </button>
                    <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
                      <StatusBadge status={run.status} />
                      <span>{relativeTime(run.created_at, locale)}</span>
                      <span>· {t("abl.m.questions", { count: run.config.questions })}</span>
                    </p>
                  </div>
                  <div className="flex items-center gap-1">
                    {running ? (
                      <Button variant="danger" size="sm" loading={stopping === run.id} onClick={() => void stop(run)}>
                        <Square className="h-3.5 w-3.5" aria-hidden />
                        {t("abl.stop")}
                      </Button>
                    ) : (
                      <IconButton label={`${t("common.delete")}: ${name(run)}`} danger onClick={() => setRemoving(run)}>
                        <Trash2 className="h-3.5 w-3.5" aria-hidden />
                      </IconButton>
                    )}
                    <Button variant="secondary" size="sm" onClick={() => setOpenId(run.id)}>
                      {t("abl.open")}
                    </Button>
                  </div>
                </div>

                {running ? (
                  <div className="mt-3 max-w-md">
                    <ProgressBar
                      value={["searching", "indexing"].includes(run.phase ?? "") ? (run.total > 0 ? run.done / run.total : 0) : 0}
                      label={t(`abl.phase.${run.phase && run.phase !== "done" ? run.phase : "checking"}` as MessageKey, { done: run.done, total: run.total })}
                    />
                    <p className="tabular mt-1 text-xs text-muted">
                      {t(`abl.phase.${run.phase && run.phase !== "done" ? run.phase : "checking"}` as MessageKey, { done: run.done, total: run.total })}
                    </p>
                  </div>
                ) : s ? (
                  <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4">
                    {(["dense", "hybrid", "hybrid_rerank"] as const).map((mode) => (
                      <Figure key={mode} label={t(`rag.mode.${mode}` as MessageKey)} value={pts(s.qualities[mode])} />
                    ))}
                  </dl>
                ) : run.status === "failed" ? (
                  <p className="mt-3 text-xs text-danger">{t(runErrorKey(run.error))}</p>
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
          toast.success(t("abl.started"));
          void load();
          setOpenId(run.id);
        }}
      />
      <ConfirmDialog
        open={removing !== null}
        title={t("abl.delete.title")}
        description={t("abl.delete.body")}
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

/** Choose which questions to include, how many passages a search keeps and how strict Self RAG is. */
function NewRunDialog({ open, onClose, onStarted }: { open: boolean; onClose: () => void; onStarted: (run: RagRun) => void }) {
  const t = useT();
  const [suite, setSuite] = useState<RagSuite | null>(null);
  const [types, setTypes] = useState<RagQuestionType[]>([]);
  const [depths, setDepths] = useState("5, 10, 30");
  const [candidates, setCandidates] = useState("30");
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setTypes([]);
    setLabel("");
    setMessage(null);
    setBusy(false);
    api<RagSuite>("/eval/rag/suite")
      .then((loaded) => {
        setSuite(loaded);
        setDepths(loaded.defaults.depths.join(", "));
        setCandidates(String(loaded.defaults.candidates));
      })
      .catch((caught) => setMessage(errorMessage(caught, t)));
    // Only when the dialog opens: a re-render must not reset what was chosen.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const chosen = suite ? suite.questions.filter((q) => types.length === 0 || types.includes(q.type)) : [];
  const answerable = chosen.filter((q) => q.answerable).length;

  function pick(type: RagQuestionType) {
    setTypes((list) => (list.includes(type) ? list.filter((x) => x !== type) : [...list, type]));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !suite) return;
    setMessage(null);
    if (answerable === 0) return setMessage(t("abl.new.noQuestions"));
    const ks = [...new Set(depths.split(/[\s,;]+/).filter(Boolean).map((v) => Math.round(Number(v))))].sort((a, b) => a - b);
    if (ks.length === 0 || ks.length > 4 || ks.some((k) => !Number.isFinite(k) || k < 1 || k > 50)) return setMessage(t("abl.new.depthsBad"));
    const kept = ks[ks.length - 1];
    const pool = Math.min(100, Math.max(5, Math.round(Number(candidates)) || suite.defaults.candidates));
    if (pool < kept) return setMessage(t("abl.new.poolSmall"));
    setBusy(true);
    try {
      const started = await api<RagRun>("/eval/rag/runs", {
        method: "POST",
        body: {
          label: label.trim() || null,
          types,
          depths: ks,
          candidates: pool,
          seed: suite.defaults.seed,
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
    <Dialog open={open} onClose={onClose} title={t("abl.new")} wide>
      <form onSubmit={(event) => void submit(event)} className="space-y-4">
        <p className="text-[13px] text-muted">{t("abl.new.intro")}</p>

        <FormRow label={t("eval.run.label")} htmlFor="rag-label" hint={t("evx.run.labelHint")}>
          <Input id="rag-label" value={label} maxLength={80} onChange={(event) => setLabel(event.target.value)} />
        </FormRow>

        {suite ? (
          <>
            <fieldset>
              <legend className="mb-1 text-[13px] font-medium">{t("abl.new.types")}</legend>
              <p className="mb-1.5 text-xs text-muted">{t("abl.new.typesHint")}</p>
              <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                {suite.types.map((type) => (
                  <label key={type} className="flex items-center gap-2 text-[13px]">
                    <input type="checkbox" checked={types.includes(type)} onChange={() => pick(type)} className="h-4 w-4 accent-primary" />
                    {t(`abl.type.${type}` as MessageKey)}
                    <span className="tabular text-xs text-faint">{suite.questions.filter((q) => q.type === type).length}</span>
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="grid gap-4 sm:grid-cols-2">
              <FormRow label={t("abl.new.depths")} htmlFor="rag-depths" hint={t("abl.new.depthsHint")}>
                <Input id="rag-depths" inputMode="numeric" placeholder="5, 10, 30" value={depths} onChange={(event) => setDepths(event.target.value)} />
              </FormRow>
              <FormRow label={t("abl.new.candidates")} htmlFor="rag-candidates" hint={t("abl.new.candidatesHint")}>
                <Input id="rag-candidates" type="number" inputMode="numeric" min={5} max={100} value={candidates} onChange={(event) => setCandidates(event.target.value)} />
              </FormRow>
            </div>
            <Panel id="rag-docs" title={t("abl.new.docs", { count: suite.documents.length })} description={t("abl.new.docsHint")} bodyClassName="max-h-40 overflow-auto px-5 py-3">
              <ul className="flex flex-wrap gap-1.5">
                {suite.documents.map((d) => (
                  <li key={d.name}>
                    <Badge>{d.name}</Badge>
                  </li>
                ))}
              </ul>
            </Panel>
          </>
        ) : message ? null : (
          <Skeleton className="h-24 w-full" />
        )}

        <p className="rounded-2xl clay-inset px-3 py-2 text-xs text-muted">{t("abl.new.plan", { count: chosen.length, answerable })}</p>

        {message ? (
          <p role="alert" className="text-sm text-danger">
            {message}
          </p>
        ) : null}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" disabled={busy} onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" loading={busy} disabled={!suite || answerable === 0}>
            {t("abl.new.start")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
