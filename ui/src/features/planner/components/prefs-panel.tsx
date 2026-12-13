"use client";

import { useEffect, useState } from "react";

import { Button } from "@/shared/ui/interactive";
import clsx from "clsx";

import { PlanCard } from "./bits";
import { useLocale, useT } from "@/shared/i18n/client";
import { WEEKDAYS, weekdayName } from "@/features/planner/lib/planner";
import type { StudyPreferences } from "@/shared/lib/types";

/** How many minutes a day the student can study and which weekdays are free. Overload is
 *  measured against this. */
export function PrefsPanel({
  prefs,
  onSave,
  wide,
}: {
  prefs: StudyPreferences;
  onSave: (next: StudyPreferences) => Promise<boolean>;
  /** Spread across the page in one row instead of stacked. */
  wide?: boolean;
}) {
  const t = useT();
  const locale = useLocale();
  const [minutes, setMinutes] = useState(prefs.daily_minutes);
  const [off, setOff] = useState<number[]>(prefs.days_off);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    setMinutes(prefs.daily_minutes);
    setOff(prefs.days_off);
  }, [prefs.daily_minutes, prefs.days_off]);

  const changed = minutes !== prefs.daily_minutes || off.join(",") !== [...prefs.days_off].sort().join(",");

  function toggle(day: number) {
    setSaved(false);
    setOff((current) => (current.includes(day) ? current.filter((d) => d !== day) : [...current, day].sort()));
  }

  async function save() {
    setSaving(true);
    const ok = await onSave({ daily_minutes: minutes, days_off: off });
    setSaving(false);
    setSaved(ok);
  }

  return (
    <PlanCard id="prefs" title={t("planner.prefs.title")} sub={t("pl.prefs.hint")}>
      <div className={clsx("gap-6", wide ? "grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)_auto] lg:items-end" : "space-y-5")}>
        <div>
          <label htmlFor="prefs-minutes" className="mb-2 block text-[14px] font-bold">
            {t("planner.prefs.daily")}: <span className="tabular">{minutes}</span> {t("planner.prefs.min")}
          </label>
          <input
            id="prefs-minutes"
            type="range"
            min={20}
            max={360}
            step={10}
            value={minutes}
            onChange={(event) => {
              setSaved(false);
              setMinutes(Number(event.target.value));
            }}
            className="w-full accent-[var(--vc-primary)]"
          />
        </div>
        <fieldset>
          <legend className="mb-2 text-[14px] font-bold">{t("planner.prefs.off")}</legend>
          <div className="flex flex-wrap gap-2">
            {WEEKDAYS.map((day) => (
              <label key={day} className="cursor-pointer">
                <input
                  type="checkbox"
                  className="peer sr-only"
                  checked={off.includes(day)}
                  onChange={() => toggle(day)}
                  disabled={!off.includes(day) && off.length >= 6}
                />
                <span className="inline-flex rounded-full border-2 border-[var(--vc-lav3)] bg-white px-3.5 py-1 text-[13px] font-bold text-[var(--vc-primary)] peer-checked:border-[var(--vc-primary)] peer-checked:bg-[var(--vc-primary)] peer-checked:text-white peer-focus-visible:ring-2 peer-focus-visible:ring-[var(--vc-primary)] peer-focus-visible:ring-offset-2 peer-disabled:cursor-not-allowed peer-disabled:opacity-40">
                  {weekdayName(day, locale)}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="flex items-center gap-3">
          <Button size="sm" loading={saving} disabled={!changed} onClick={() => void save()}>
            {t("planner.prefs.save")}
          </Button>
          {saved && !changed ? <span className="text-xs text-success">{t("assign.detail.saved")}</span> : null}
        </div>
      </div>
    </PlanCard>
  );
}
