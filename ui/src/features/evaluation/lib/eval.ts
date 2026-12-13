import type { EvalStatus } from "@/shared/lib/types";

export function isActive(status: EvalStatus): boolean {
  return status === "queued" || status === "running";
}

/** Scores are 0..1 and read best as a percentage. */
export function formatMetric(_key: string, value: number | undefined | null): string {
  if (value === undefined || value === null) return "–";
  return `${Math.round(value * 100)}%`;
}

export function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined) return "–";
  return value >= 1000 ? `${(value / 1000).toFixed(1)} s` : `${Math.round(value)} ms`;
}

/** Saves an agent run's report (Markdown for reading, JSON for tools). The file name comes from the server. */
export async function saveAgentReport(runId: string, format: "md" | "json"): Promise<void> {
  const response = await fetch(`/api/v1/eval/agent/runs/${runId}/report?format=${format}`, { credentials: "same-origin" });
  if (!response.ok) throw new Error(String(response.status));
  const header = response.headers.get("content-disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(header)?.[1] ?? `agent-eval-${runId.slice(0, 8)}.${format}`;
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
