import type { MessageKey } from "@/shared/i18n/translate";
import type { RagEffect, RagVerdict } from "@/shared/lib/types";
import type { Tone } from "@/shared/ui/primitives";

/** A score as points out of 100: 0.575 -> "57.5". */
export function pts(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : (value * 100).toFixed(1);
}

/** A change in points with its sign: 0.075 -> "+7.5", -0.02 -> "−2.0". */
export function signed(value: number | null | undefined): string {
  if (value === null || value === undefined) return "–";
  const points = value * 100;
  if (Math.abs(points) < 0.05) return "±0.0";
  return `${points > 0 ? "+" : "−"}${Math.abs(points).toFixed(1)}`;
}

/** "+7.5 [+2.5, +12.5]" */
export function interval(effect: Pick<RagEffect, "mean" | "low" | "high">): string {
  return `${signed(effect.mean)} [${signed(effect.low)}, ${signed(effect.high)}]`;
}

export const VERDICT_TONE: Record<RagVerdict, Tone> = { helps: "success", hurts: "danger", neutral: "neutral" };

export function verdictKey(verdict: RagVerdict): MessageKey {
  return `abl.verdict.${verdict}` as MessageKey;
}

export type ReportFormat = "md" | "json";

/** Saves the run's report. The file name comes from the server's response. */
export async function saveReport(runId: string, format: ReportFormat): Promise<void> {
  const response = await fetch(`/api/v1/eval/rag/runs/${runId}/report?format=${format}`, { credentials: "same-origin" });
  if (!response.ok) throw new Error(String(response.status));
  const header = response.headers.get("content-disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(header)?.[1] ?? `rag-lab-${runId.slice(0, 8)}.${format}`;
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/** What went wrong in a failed run, as a translated sentence. */
export function runErrorKey(code: string | null): MessageKey {
  switch (code) {
    case "models_unreachable":
    case "index_failed":
    case "embedding_dimension_mismatch":
    case "interrupted":
    case "suite_missing":
    case "no_provider_key":
    case "key_unreadable":
      return `abl.err.${code}` as MessageKey;
    default:
      return "abl.err.failed";
  }
}
