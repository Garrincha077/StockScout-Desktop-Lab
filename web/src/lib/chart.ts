/**
 * Pure chart-series helpers: weekly resampling and the RS (relative-strength)
 * line. Kept UI-agnostic so they can be unit-tested independently of
 * lightweight-charts.
 */

import type { OhlcvBar } from "@/lib/types";

/** ISO week key (YYYY-Www) for grouping daily bars into weekly candles. */
function isoWeekKey(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`);
  // ISO week: Thursday-anchored.
  const day = (d.getUTCDay() + 6) % 7; // Mon=0..Sun=6
  d.setUTCDate(d.getUTCDate() - day + 3);
  const firstThursday = new Date(Date.UTC(d.getUTCFullYear(), 0, 4));
  const ftDay = (firstThursday.getUTCDay() + 6) % 7;
  firstThursday.setUTCDate(firstThursday.getUTCDate() - ftDay + 3);
  const week = 1 + Math.round((d.getTime() - firstThursday.getTime()) / (7 * 86400000));
  return `${d.getUTCFullYear()}-W${String(week).padStart(2, "0")}`;
}

/** Resample daily OHLCV into weekly candles (open=first, high=max, low=min,
 *  close=last, volume=sum). The week's last trading day is used as the time. */
export function toWeekly(bars: OhlcvBar[]): OhlcvBar[] {
  if (bars.length === 0) return [];
  const sorted = [...bars].sort((a, b) => a.time.localeCompare(b.time));
  const out: OhlcvBar[] = [];
  let key = "";
  let cur: OhlcvBar | null = null;
  for (const b of sorted) {
    const k = isoWeekKey(b.time);
    if (k !== key) {
      if (cur) out.push(cur);
      key = k;
      cur = { time: b.time, open: b.open, high: b.high, low: b.low, close: b.close, volume: b.volume };
    } else if (cur) {
      cur.high = Math.max(cur.high, b.high);
      cur.low = Math.min(cur.low, b.low);
      cur.close = b.close;
      cur.volume += b.volume;
      cur.time = b.time; // last trading day of the week
    }
  }
  if (cur) out.push(cur);
  return out;
}

/** Relative-strength line: ticker close ÷ benchmark close, aligned by date.
 *  Returns points only for dates present in both series. */
export function computeRsLine(
  bars: OhlcvBar[],
  benchmark: OhlcvBar[]
): { time: string; value: number }[] {
  if (bars.length === 0 || benchmark.length === 0) return [];
  const benchClose = new Map<string, number>();
  for (const b of benchmark) if (b.close > 0) benchClose.set(b.time, b.close);
  const out: { time: string; value: number }[] = [];
  for (const b of bars) {
    const bc = benchClose.get(b.time);
    if (bc && bc > 0) out.push({ time: b.time, value: b.close / bc });
  }
  return out;
}
