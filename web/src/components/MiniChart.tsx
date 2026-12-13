"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { toWeekly } from "@/lib/chart";
import type { OhlcvBar } from "@/lib/types";
import { chartRequest } from "@/lib/chartRequestQueue";

/**
 * Compact candlestick + moving-average + volume mini chart for the watchlist
 * gallery. Pure SVG (no per-card lightweight-charts instance — dozens of those
 * are too heavy) and lazy-loaded near the viewport, reusing the same
 * IntersectionObserver pattern as TickerSparkline so the gallery doesn't fire an
 * OHLCV request for every card at once.
 */
export function MiniChart({
  date,
  ticker,
  days,
  weekly = true,
  width = 260,
  height = 104,
}: {
  date: string;
  ticker: string;
  days: number;
  weekly?: boolean;
  width?: number;
  height?: number;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [visible, setVisible] = useState(
    () => typeof window !== "undefined" && typeof window.IntersectionObserver === "undefined"
  );

  useEffect(() => {
    if (visible) return;
    const el = ref.current;
    if (!el) return;
    if (typeof window === "undefined" || typeof window.IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: "240px 0px" }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [visible]);

  const q = useQuery({
    queryKey: ["ohlcv", date, ticker, days],
    queryFn: () => chartRequest(() => api.ohlcv(date, ticker, days)),
    enabled: visible,
    staleTime: 5 * 60 * 1000,
  });

  if (!visible || q.isLoading) {
    return <div ref={ref} className="rounded bg-[var(--surface-2)] animate-pulse" style={{ width: "100%", height }} />;
  }

  const raw = (q.data ?? []) as OhlcvBar[];
  const bars = weekly ? toWeekly(raw) : raw;
  if (bars.length < 2) {
    return (
      <div ref={ref} className="grid place-items-center text-[11px] text-[var(--fg-faint)]" style={{ width: "100%", height }}>
        {q.error ? "Chart unavailable · open ticker to retry" : "Insufficient chart history"}
      </div>
    );
  }

  // ---- geometry ----------------------------------------------------------
  const volH = Math.round(height * 0.18);
  const priceH = height - volH - 2;
  const n = bars.length;
  const step = width / n;
  const bodyW = Math.max(1, step * 0.62);

  let hi = -Infinity;
  let lo = Infinity;
  for (const b of bars) {
    if (b.high > hi) hi = b.high;
    if (b.low < lo) lo = b.low;
  }
  const range = hi - lo || 1;
  const yPrice = (v: number) => 1 + (1 - (v - lo) / range) * priceH;

  let volMax = 0;
  for (const b of bars) if (b.volume > volMax) volMax = b.volume;
  const volMaxSafe = volMax || 1;

  // Moving average (30 for weekly ≈ 30W, 50 for daily) drawn as a polyline.
  const maPeriod = weekly ? 30 : 50;
  const maPoints: string[] = [];
  if (n >= maPeriod) {
    let sum = 0;
    for (let i = 0; i < n; i++) {
      sum += bars[i].close;
      if (i >= maPeriod) sum -= bars[i - maPeriod].close;
      if (i >= maPeriod - 1) {
        const avg = sum / maPeriod;
        const x = i * step + step / 2;
        maPoints.push(`${x.toFixed(1)},${yPrice(avg).toFixed(1)}`);
      }
    }
  }

  const last = bars[n - 1];
  const up = last.close >= bars[0].close;

  return (
    <div ref={ref} style={{ width: "100%" }}>
      <svg width="100%" height={height} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" className="block">
        {/* volume */}
        {bars.map((b, i) => {
          const vh = (b.volume / volMaxSafe) * volH;
          const x = i * step + (step - bodyW) / 2;
          const barUp = b.close >= b.open;
          return (
            <rect
              key={`v${i}`}
              x={x.toFixed(1)}
              y={(height - vh).toFixed(1)}
              width={bodyW.toFixed(1)}
              height={Math.max(0.5, vh).toFixed(1)}
              fill={barUp ? "var(--green)" : "var(--red)"}
              opacity={0.22}
            />
          );
        })}
        {/* candles */}
        {bars.map((b, i) => {
          const xc = i * step + step / 2;
          const x = i * step + (step - bodyW) / 2;
          const barUp = b.close >= b.open;
          const color = barUp ? "var(--green)" : "var(--red)";
          const yO = yPrice(b.open);
          const yClose = yPrice(b.close);
          const top = Math.min(yO, yClose);
          const bodyH = Math.max(0.75, Math.abs(yClose - yO));
          return (
            <g key={`c${i}`}>
              <line x1={xc.toFixed(1)} x2={xc.toFixed(1)} y1={yPrice(b.high).toFixed(1)} y2={yPrice(b.low).toFixed(1)} stroke={color} strokeWidth={0.75} />
              <rect x={x.toFixed(1)} y={top.toFixed(1)} width={bodyW.toFixed(1)} height={bodyH.toFixed(1)} fill={color} />
            </g>
          );
        })}
        {/* moving average */}
        {maPoints.length > 1 && (
          <polyline points={maPoints.join(" ")} fill="none" stroke="#4f8cff" strokeWidth={1} strokeLinejoin="round" />
        )}
        {/* last-price guide */}
        <line
          x1={0}
          x2={width}
          y1={yPrice(last.close).toFixed(1)}
          y2={yPrice(last.close).toFixed(1)}
          stroke={up ? "var(--green)" : "var(--red)"}
          strokeWidth={0.5}
          strokeDasharray="2 2"
          opacity={0.5}
        />
      </svg>
      <p className="mt-1 text-[10px] text-[var(--fg-faint)]">{bars[0].time} – {last.time}{raw.length < days * 0.9 ? " · shorter available history" : ""}{last.time < date.slice(0, 10) ? " · older price observation" : ""}</p>
    </div>
  );
}
