import type { UTCTimestamp } from "lightweight-charts";

// Lightweight-charts v5 prefers numeric UTC seconds over ISO strings;
// strings can silently resolve to 0 with no JS-engine date support.
// Shared between TickerChart and the drawing overlay so both agree on the
// time<->seconds mapping (and it matches the backend's day-ordinal math).
export const toTime = (s: string): UTCTimestamp =>
  Math.floor(Date.parse(`${s}T00:00:00Z`) / 1000) as UTCTimestamp;

// Inverse: UTC seconds -> ISO date "YYYY-MM-DD".
export const toIso = (seconds: number): string =>
  new Date(seconds * 1000).toISOString().slice(0, 10);
