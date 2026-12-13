"use client";

import clsx from "clsx";
import { X } from "lucide-react";

import { Meter } from "@/features/dashboard/components/meter";
import { formatMetric } from "@/features/evaluation/lib/eval";
import { useT } from "@/shared/i18n/client";
import type { MessageKey } from "@/shared/i18n/translate";
import { AGENT_STAGES, type AgentStageName, type AgentStageState, type AgentStages } from "@/shared/lib/types";
import { Button } from "@/shared/ui/interactive";
import { Badge, Panel } from "@/shared/ui/primitives";

/** The seven stages every run goes through, each with its pass rate, and the stage the student can pick to
 *  see only the cases that failed there. */
export function StagePanel({
  stages,
  picked,
  onPick,
}: {
  stages: AgentStages;
  picked: AgentStageName | null;
  onPick: (stage: AgentStageName | null) => void;
}) {
  const t = useT();
  const firstWrong = AGENT_STAGES.filter((stage) => (stages.first_failure[stage] ?? 0) > 0);
  return (
    <Panel id="ag-stages" title={t("ag.stage.title")} description={t("ag.stage.hint")} bodyClassName="space-y-4 px-5 py-4">
      <ol className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7">
        {stages.order.map((stage, index) => {
          const row = stages.stages[stage];
          const checked = row.checked > 0;
          const failing = checked && row.passed < row.checked;
          const top = Object.entries(row.reasons)[0];
          const name = t(`ag.stage.${stage}` as MessageKey);
          const selected = picked === stage;
          const rate = row.rate;
          return (
            <li key={stage}>
              <button
                type="button"
                disabled={!failing}
                aria-pressed={selected}
                title={failing ? t("ag.stage.pick") : undefined}
                onClick={() => onPick(selected ? null : stage)}
                className={clsx(
                  "clay-flat flex h-full w-full flex-col gap-1.5 rounded-2xl px-3 py-2.5 text-left transition",
                  failing && "hover:brightness-[1.03]",
                  selected && "ring-2 ring-primary",
                  !checked && "opacity-70",
                )}
              >
                <span className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-medium uppercase tracking-wide text-faint rtl:tracking-normal">
                    {index + 1}. {name}
                  </span>
                  {stages.weakest === stage ? <Badge tone="danger">{t("ag.stage.weakest")}</Badge> : null}
                </span>
                <span className="tabular text-xl font-semibold leading-6">{formatMetric("rate", rate)}</span>
                <Meter
                  value={rate ?? 0}
                  tone={rate !== null && rate < 0.5 ? "danger" : rate !== null && rate < 0.8 ? "warning" : "primary"}
                  label={name}
                />
                <span className="text-xs text-muted">{t(`ag.stage.d.${stage}` as MessageKey)}</span>
                <span className="tabular mt-auto pt-1 text-xs text-muted">
                  {checked ? t("ag.stage.runs", { passed: row.passed, checked: row.checked }) : t("ag.stage.unchecked")}
                </span>
                {top ? <span className="truncate text-xs text-danger">{t("ag.stage.top", { reason: top[0], count: top[1] })}</span> : null}
              </button>
            </li>
          );
        })}
      </ol>

      <div className="space-y-1.5">
        <h3 className="text-[11px] font-medium uppercase tracking-wide text-faint rtl:tracking-normal">{t("ag.stage.first")}</h3>
        {firstWrong.length > 0 ? (
          <ul className="flex flex-wrap gap-2">
            {firstWrong.map((stage) => (
              <li key={stage}>
                <Badge tone="danger">
                  {t(`ag.stage.${stage}` as MessageKey)} · {stages.first_failure[stage]}
                </Badge>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-[13px] text-muted">{t("ag.stage.allGood")}</p>
        )}
        <p className="text-xs text-muted">{t("ag.stage.firstHint")}</p>
      </div>

      {picked ? (
        <div className="clay-inset flex flex-wrap items-center justify-between gap-2 rounded-2xl px-3.5 py-2">
          <span className="text-[13px]">{t("ag.stage.picked", { stage: t(`ag.stage.${picked}` as MessageKey) })}</span>
          <Button variant="secondary" size="sm" onClick={() => onPick(null)}>
            <X className="h-3.5 w-3.5" aria-hidden />
            {t("ag.stage.clear")}
          </Button>
        </div>
      ) : null}
    </Panel>
  );
}

const DOT: Record<AgentStageState, string> = {
  pass: "bg-success",
  fail: "bg-danger",
  na: "bg-surface-3",
  skipped: "bg-surface-3",
};

/** One run as seven small marks, one per stage, in the order a run goes through them. */
export function StageDots({ stages }: { stages: Record<AgentStageName, AgentStageState> }) {
  const t = useT();
  return (
    <span className="flex shrink-0 items-center gap-1" role="list">
      {AGENT_STAGES.map((stage) => {
        const label = `${t(`ag.stage.${stage}` as MessageKey)}: ${t(`ag.state.${stages[stage]}` as MessageKey)}`;
        return (
          <span
            key={stage}
            role="listitem"
            title={label}
            aria-label={label}
            className={clsx("h-2.5 w-2.5 rounded-full", DOT[stages[stage]], stages[stage] === "fail" && "ring-2 ring-danger/30")}
          />
        );
      })}
    </span>
  );
}
