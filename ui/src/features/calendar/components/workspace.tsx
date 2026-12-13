"use client";

import { useState } from "react";

import { CalendarView } from "@/features/calendar/components/calendar-view";
import { GcalPanel } from "@/features/calendar/components/gcal-panel";
import type { Subject } from "@/shared/lib/types";

/** The Google Calendar panel and the calendar side by side. When one changes what is on Google,
 *  the other reloads, so the "on Google" marks and the sync list always agree. */
export function CalendarWorkspace({ subjects, initialNotice }: { subjects: Subject[]; initialNotice?: string }) {
  const [version, setVersion] = useState(0);
  const bump = () => setVersion((n) => n + 1);
  return (
    <CalendarView
      subjects={subjects}
      version={version}
      onSyncChanged={bump}
      aside={<GcalPanel initialNotice={initialNotice} version={version} onChanged={bump} />}
    />
  );
}
