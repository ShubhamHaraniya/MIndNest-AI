"use client";

import { bookTone } from "@/shared/fx/book";
import type { StudyTask } from "@/shared/lib/types";

/** The colour a task wears: the cover colour of its subject's book, or a quiet blue when it has no subject. */
export function taskAccent(task: Pick<StudyTask, "subject_id">): { bg: string; ink: string } {
  if (!task.subject_id) return { bg: "#8497d6", ink: "#101731" };
  const tone = bookTone(task.subject_id);
  return { bg: tone.cover, ink: tone.ink };
}

export { SoftCard as PlanCard, PILL_OUTLINE, PILL_YELLOW } from "@/shared/fx/soft";
