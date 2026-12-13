/** Compare a section's own source date with the selected market session. */
export function sourceDateStatus(source: string | null | undefined, selectedRun: string) {
  const calendarDate = (value: string | null | undefined) => {
    const date = value?.match(/^\d{4}-\d{2}-\d{2}/)?.[0];
    if (!date || !Number.isFinite(Date.parse(`${date}T00:00:00Z`)) || new Date(`${date}T00:00:00Z`).toISOString().slice(0, 10) !== date) return null;
    return date;
  };
  const session = calendarDate(selectedRun);
  const date = calendarDate(source);
  if (!date || !session) return { state: "unknown" as const, date, session, days: null };
  const days = Math.round((Date.parse(`${session}T00:00:00Z`) - Date.parse(`${date}T00:00:00Z`)) / 86_400_000);
  return { state: days > 0 ? "older" as const : days < 0 ? "newer" as const : "current" as const, date, session, days };
}

/** A ticker is counted once per phase even when several detectors share it. */
export function uniquePhases(...phases: Array<string | null | undefined>): string[] {
  return [...new Set(phases.filter((phase): phase is string => !!phase))];
}

export function hasAnyPhase(phases: Array<string | null | undefined>, wanted: readonly string[]) {
  return phases.some((phase) => phase != null && wanted.includes(phase));
}
