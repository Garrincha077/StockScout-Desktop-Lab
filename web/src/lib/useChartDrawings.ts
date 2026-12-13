"use client";

import { useCallback, useEffect, useMemo, useReducer, useRef } from "react";
import type { Logical } from "lightweight-charts";
import type { ChartApi } from "@/components/TickerChart";
import type { OhlcvBar } from "@/lib/types";
import type { TrendlinePoint } from "@/lib/alerts";
import { useDrawings, type ChartDrawing, type DrawingType } from "@/lib/drawings";

export type Pixel = { x: number; y: number };

const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

export const isHorizontal = (d: { points: TrendlinePoint[]; type?: string }) =>
  d.type === "horizontal" || (d.points.length >= 2 && d.points[0].price === d.points[1].price);

export const isVertical = (d: { points: TrendlinePoint[]; type?: string }) =>
  d.type === "vertical" || (d.points.length >= 2 && d.points[0].time === d.points[1].time);

export function useChartDrawings(api: ChartApi, ticker: string, bars: OhlcvBar[]) {
  const tickerUpper = ticker.toUpperCase();
  const { drawings, saveDrawing, patchDrawing, removeDrawing } = useDrawings(tickerUpper);

  const barTimes = useMemo(() => {
    const seen = new Set<string>();
    return bars
      .filter((b) => (seen.has(b.time) ? false : (seen.add(b.time), true)))
      .map((b) => b.time)
      .sort((a, b) => a.localeCompare(b));
  }, [bars]);

  const [, force] = useReducer((x: number) => x + 1, 0);
  const rafRef = useRef<number | null>(null);
  useEffect(() => {
    const ts = api.chart.timeScale();
    const schedule = () => {
      if (rafRef.current != null) return;
      rafRef.current = requestAnimationFrame(() => {
        rafRef.current = null;
        force();
      });
    };
    ts.subscribeVisibleLogicalRangeChange(schedule);
    const ro = new ResizeObserver(schedule);
    ro.observe(api.container);
    return () => {
      ts.unsubscribeVisibleLogicalRangeChange(schedule);
      ro.disconnect();
      if (rafRef.current != null) cancelAnimationFrame(rafRef.current);
    };
  }, [api]);

  const timeToLogical = useCallback(
    (iso: string): number => {
      const n = barTimes.length;
      if (n === 0) return 0;
      const exact = barTimes.indexOf(iso);
      if (exact >= 0) return exact;
      let lo = 0;
      let hi = n;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (barTimes[mid] < iso) lo = mid + 1;
        else hi = mid;
      }
      return clamp(lo, 0, n - 1);
    },
    [barTimes]
  );

  const project = useCallback(
    (p: TrendlinePoint): Pixel | null => {
      const y = api.candleSeries.priceToCoordinate(p.price);
      if (y == null) return null;
      const x = api.chart.timeScale().logicalToCoordinate(timeToLogical(p.time) as Logical);
      if (x == null) return null;
      return { x, y };
    },
    [api, timeToLogical]
  );

  const snapPoint = useCallback(
    (x: number, y: number): TrendlinePoint | null => {
      const price = api.candleSeries.coordinateToPrice(y);
      if (price == null) return null;
      const logical = api.chart.timeScale().coordinateToLogical(x);
      const n = barTimes.length;
      if (n === 0) return null;
      const idx = clamp(logical == null ? n - 1 : Math.round(logical), 0, n - 1);
      return { time: barTimes[idx], price: Number(price) };
    },
    [api, barTimes]
  );

  const priceFromY = useCallback(
    (y: number): number | null => {
      const p = api.candleSeries.coordinateToPrice(y);
      return p == null ? null : Number(p);
    },
    [api]
  );

  const timeFromX = useCallback(
    (x: number): string | null => {
      const logical = api.chart.timeScale().coordinateToLogical(x);
      if (barTimes.length === 0) return null;
      const idx = clamp(logical == null ? barTimes.length - 1 : Math.round(logical), 0, barTimes.length - 1);
      return barTimes[idx];
    },
    [api, barTimes]
  );

  const save = useCallback(
    (d: ChartDrawing) => saveDrawing({ ...d, ticker: tickerUpper }),
    [saveDrawing, tickerUpper]
  );

  const duplicate = useCallback(
    (d: ChartDrawing) => {
      const next: ChartDrawing = {
        ...d,
        id: undefined,
        ticker: tickerUpper,
        points: d.points.map((p) => ({ ...p, price: p.price * 1.01 })),
        text: d.text ? `${d.text} copy` : d.text,
      };
      return saveDrawing(next);
    },
    [saveDrawing, tickerUpper]
  );

  const createFromPoints = useCallback(
    (type: DrawingType, points: TrendlinePoint[], extra?: Partial<ChartDrawing>) =>
      saveDrawing({ ticker: tickerUpper, type, points, style: { color: "#7c8595", width: 2 }, extend: type === "ray" ? "right" : "none", ...extra }),
    [saveDrawing, tickerUpper]
  );

  return {
    drawings,
    barTimes,
    project,
    snapPoint,
    priceFromY,
    timeFromX,
    save,
    patchDrawing,
    removeDrawing,
    duplicate,
    createFromPoints,
  };
}
