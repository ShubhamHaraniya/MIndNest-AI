"use client";

import { Badge, type Tone } from "@/shared/ui/primitives";
import { useT } from "@/shared/i18n/client";
import type { EvalStatus } from "@/shared/lib/types";

const STATUS_TONE: Record<EvalStatus, Tone> = {
  queued: "neutral",
  running: "info",
  completed: "success",
  failed: "danger",
  cancelled: "neutral",
};

export function StatusBadge({ status }: { status: EvalStatus }) {
  const t = useT();
  return <Badge tone={STATUS_TONE[status]}>{t(`eval.status.${status}`)}</Badge>;
}
