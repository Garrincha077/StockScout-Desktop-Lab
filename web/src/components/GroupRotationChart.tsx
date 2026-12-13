"use client";

import { useEffect, useRef } from "react";
import {
  createChart,
  LineSeries,
  CrosshairMode,
  type IChartApi,
  type UTCTimestamp,
} from "lightweight-charts";

export type RotationLine = {
  group: string;
  color: string;
  points: { date: string; value: number | null }[];
};

const toTime = (s: string): UTCTimestamp =>
  Math.floor(Date.parse(`${s}T00:00:00Z`) / 1000) as UTCTimestamp;

/** Multi-line chart of group median-RS over scans — the visual signature of
 *  sector/industry money rotation. One {@link LineSeries} per visible group. */
export function GroupRotationChart({ lines }: { lines: RotationLine[] }) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;
    const chart = createChart(containerRef.current, {
      autoSize: true,
      layout: {
        background: { color: "transparent" },
        textColor: "#9a9aa8",
        fontFamily: "ui-monospace, SF Mono, Menlo, monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "#1c1c24" },
        horzLines: { color: "#1c1c24" },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: {
        borderColor: "#2a2a35",
        scaleMargins: { top: 0.1, bottom: 0.1 },
      },
      timeScale: { borderColor: "#2a2a35", rightOffset: 4 },
    });
    chartRef.current = chart;

    for (const line of lines) {
      const series = chart.addSeries(LineSeries, {
        color: line.color,
        lineWidth: 2,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      const data = line.points
        .filter((p) => p.value != null && isFinite(p.value as number))
        .map((p) => ({ time: toTime(p.date), value: p.value as number }))
        .sort((a, b) => (a.time as number) - (b.time as number));
      series.setData(data);
    }

    chart.timeScale().fitContent();
    return () => {
      chart.remove();
      chartRef.current = null;
    };
  }, [lines]);

  return <div ref={containerRef} className="w-full h-full" />;
}
