"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  createChart,
  createSeriesMarkers,
  CandlestickSeries,
  HistogramSeries,
  LineSeries,
  CrosshairMode,
  PriceScaleMode,
  TrackingModeExitMode,
  type IChartApi,
  type ISeriesApi,
  type IPriceLine,
  type ISeriesMarkersPluginApi,
  type LineSeriesPartialOptions,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import type { OhlcvBar } from "@/lib/types";
import { toTime } from "@/lib/chartTime";
import { isStructuralLevelInChartRange } from "@/lib/tradePlan";
import type { ResolvedChartLabelMode } from "@/lib/chartLabels";

// Handles exposed to an optional drawing overlay (rendered inside the chart's
// relative container, so it lines up pixel-for-pixel).
export type ChartApi = {
  chart: IChartApi;
  candleSeries: ISeriesApi<"Candlestick">;
  container: HTMLDivElement;
};

type Props = {
  bars: OhlcvBar[];
  // Inline phone charts allow vertical page scrolling; focused/desktop charts
  // retain both touch directions for chart navigation.
  interactionMode?: "page" | "chart";
  compactVolume?: boolean;
  labelMode?: ResolvedChartLabelMode;
  triggerLevel?: number | null;
  tacticalStopLevel?: number | null;
  structuralInvalidationLevel?: number | null;
  weeklyMode?: boolean;
  weeklySupportLevel?: number | null;
  weeklyStructuralStopLevel?: number | null;
  // Logarithmic price scale — essential for readable multi-year (≥5Y) charts
  // where linear scaling crushes early history.
  logScale?: boolean;
  // Relative-strength line (ticker ÷ benchmark), drawn on a hidden overlay
  // scale so it tracks shape, not absolute level (Deepvue hallmark).
  rsLine?: { time: string; value: number }[];
  // Bars-since-EMA-cross from the ema_cross detector (raw_features). When
  // present, a green arrow marker is drawn at the cross bar.
  emaCrossBarsSince?: number | null;
  accumulationOverlay?: {
    phase?: string | null;
    baseHigh?: number | null;
    baseLow?: number | null;
    baseStartBarsAgo?: number | null;
    dryupAfterAccumulation?: boolean | null;
  } | null;
  // Optional drawing overlay (trendlines/horizontal lines). Receives the live
  // chart handles once the chart is mounted; rendered absolutely over the chart.
  renderOverlay?: (api: ChartApi) => ReactNode;
};

// EMA helper — same canonical formula as backend (stock_scout.indicators.moving_averages.ema)
function computeEMA(values: number[], period: number): (number | null)[] {
  const out: (number | null)[] = new Array(values.length).fill(null);
  if (values.length === 0) return out;
  const k = 2 / (period + 1);
  // Seed with SMA of first `period` values (matches pandas .ewm(adjust=False))
  if (values.length < period) return out;
  let sma = 0;
  for (let i = 0; i < period; i++) sma += values[i];
  sma /= period;
  out[period - 1] = sma;
  for (let i = period; i < values.length; i++) {
    const prev = out[i - 1] as number;
    out[i] = values[i] * k + prev * (1 - k);
  }
  return out;
}

export function TickerChart({
  bars,
  interactionMode = "chart",
  compactVolume = false,
  labelMode = "full",
  triggerLevel,
  tacticalStopLevel,
  structuralInvalidationLevel,
  weeklyMode,
  weeklySupportLevel,
  weeklyStructuralStopLevel,
  logScale,
  rsLine,
  emaCrossBarsSince,
  accumulationOverlay,
  renderOverlay,
}: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  // Series/price-lines/markers added in the data effect; cleared + rebuilt each
  // run so the chart itself is never torn down (keeps the drawing overlay stable).
  const extraSeriesRef = useRef<ISeriesApi<"Line">[]>([]);
  const priceLinesRef = useRef<IPriceLine[]>([]);
  const markersRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const fitKeyRef = useRef<string | null>(null);
  const [api, setApi] = useState<ChartApi | null>(null);

  // Effect A — create the chart + base series exactly once.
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
        scaleMargins: { top: 0.08, bottom: 0.28 },
      },
      timeScale: {
        borderColor: "#2a2a35",
        rightOffset: 6,
      },
    });
    chartRef.current = chart;

    const candles: ISeriesApi<"Candlestick"> = chart.addSeries(CandlestickSeries, {
      upColor: "#18b06b",
      downColor: "#e15050",
      borderUpColor: "#18b06b",
      borderDownColor: "#e15050",
      wickUpColor: "#18b06b",
      wickDownColor: "#e15050",
    });
    candleSeriesRef.current = candles;

    const volume: ISeriesApi<"Histogram"> = chart.addSeries(HistogramSeries, {
      priceFormat: { type: "volume" },
      priceScaleId: "vol",
      color: "#3d3d4a",
    });
    chart.priceScale("vol").applyOptions({
      scaleMargins: { top: 0.78, bottom: 0 },
    });
    volumeSeriesRef.current = volume;

    setApi({ chart, candleSeries: candles, container: containerRef.current });

    return () => {
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
      extraSeriesRef.current = [];
      priceLinesRef.current = [];
      markersRef.current = null;
      setApi(null);
    };
  }, []);

  // Change gestures on the existing chart, preserving zoom, overlays and drawings
  // when the same chart enters or leaves the focused view.
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.applyOptions({
      handleScroll: {
        horzTouchDrag: true,
        vertTouchDrag: interactionMode === "chart",
      },
      handleScale: { pinch: true },
      trackingMode: {
        exitMode: interactionMode === "page"
          ? TrackingModeExitMode.OnTouchEnd
          : TrackingModeExitMode.OnNextTap,
      },
      rightPriceScale: {
        scaleMargins: { top: 0.08, bottom: compactVolume ? 0.21 : 0.28 },
      },
    });
    chart.priceScale("vol").applyOptions({
      scaleMargins: { top: compactVolume ? 0.84 : 0.78, bottom: 0 },
    });
  }, [compactVolume, interactionMode]);

  // Effect B — (re)load data + indicator overlays whenever inputs change. The
  // chart and base series persist; only derived series/lines/markers are rebuilt.
  useEffect(() => {
    const chart = chartRef.current;
    const candles = candleSeriesRef.current;
    const volume = volumeSeriesRef.current;
    if (!chart || !candles || !volume) return;

    // Clear previously-derived artifacts.
    for (const s of extraSeriesRef.current) chart.removeSeries(s);
    extraSeriesRef.current = [];
    for (const pl of priceLinesRef.current) candles.removePriceLine(pl);
    priceLinesRef.current = [];

    chart.priceScale("right").applyOptions({
      mode: logScale ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
    });

    // Guard: dedupe + sort ascending by date (defensive — parquet should
    // already be ordered but stale cache can have dupes after a rebuild).
    const seen = new Set<string>();
    const cleanBars = bars
      .filter((b) => {
        if (seen.has(b.time)) return false;
        seen.add(b.time);
        return true;
      })
      .slice()
      .sort((a, b) => a.time.localeCompare(b.time));

    candles.setData(
      cleanBars.map((b) => ({
        time: toTime(b.time),
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
      }))
    );
    volume.setData(
      cleanBars.map((b) => ({
        time: toTime(b.time),
        value: b.volume,
        color: b.close >= b.open ? "#18b06b40" : "#e1505040",
      }))
    );

    const addLine = (opts: LineSeriesPartialOptions) => {
      const s = chart.addSeries(LineSeries, opts);
      extraSeriesRef.current.push(s);
      return s;
    };

    // RS line (ticker ÷ benchmark) on a hidden left scale so its absolute
    // level never distorts the price axis — only its shape matters.
    if (rsLine && rsLine.length > 1) {
      const rs = addLine({
        color: "#2dd4bf", // teal — distinct from SMA/EMA overlays
        lineWidth: 2,
        lastValueVisible: false,
        priceLineVisible: false,
        priceScaleId: "rs",
      });
      chart.priceScale("rs").applyOptions({
        scaleMargins: { top: 0.05, bottom: 0.55 },
        visible: false,
      });
      rs.setData(
        rsLine
          .slice()
          .sort((a, b) => a.time.localeCompare(b.time))
          .map((p) => ({ time: toTime(p.time), value: p.value }))
      );
    }

    const markers: SeriesMarker<Time>[] = [];

    // SMA50 line
    if (cleanBars.length >= 50) {
      const sma = addLine({
        color: "#4f8cff",
        lineWidth: 1,
        lastValueVisible: false,
        priceLineVisible: false,
      });
      const data: { time: UTCTimestamp; value: number }[] = [];
      for (let i = 49; i < cleanBars.length; i++) {
        const slice = cleanBars.slice(i - 49, i + 1);
        const avg = slice.reduce((s, b) => s + b.close, 0) / 50;
        data.push({ time: toTime(cleanBars[i].time), value: avg });
      }
      sma.setData(data);
    }
    // SMA200 line
    if (cleanBars.length >= 200) {
      const sma200 = addLine({
        color: "#d89614",
        lineWidth: 1,
        lastValueVisible: false,
        priceLineVisible: false,
      });
      const data: { time: UTCTimestamp; value: number }[] = [];
      for (let i = 199; i < cleanBars.length; i++) {
        const slice = cleanBars.slice(i - 199, i + 1);
        const avg = slice.reduce((s, b) => s + b.close, 0) / 200;
        data.push({ time: toTime(cleanBars[i].time), value: avg });
      }
      sma200.setData(data);
    }

    // EMA10 + EMA20 overlay (used by the ema_cross detector)
    const closeValues = cleanBars.map((b) => b.close);
    if (cleanBars.length >= 10) {
      const ema10 = addLine({
        color: "#ff9d3a", // orange
        lineWidth: 1,
        lastValueVisible: false,
        priceLineVisible: false,
      });
      const ema10vals = computeEMA(closeValues, 10);
      ema10.setData(
        cleanBars
          .map((b, i) =>
            ema10vals[i] != null
              ? { time: toTime(b.time), value: ema10vals[i] as number }
              : null
          )
          .filter((p): p is { time: UTCTimestamp; value: number } => p !== null)
      );
    }
    if (cleanBars.length >= 20) {
      const ema20 = addLine({
        color: "#b07aff", // purple
        lineWidth: 1,
        lastValueVisible: false,
        priceLineVisible: false,
      });
      const ema20vals = computeEMA(closeValues, 20);
      ema20.setData(
        cleanBars
          .map((b, i) =>
            ema20vals[i] != null
              ? { time: toTime(b.time), value: ema20vals[i] as number }
              : null
          )
          .filter((p): p is { time: UTCTimestamp; value: number } => p !== null)
      );
    }

    // EMA cross marker — pinpoint where EMA10 crossed up through EMA20
    if (
      emaCrossBarsSince != null &&
      emaCrossBarsSince >= 0 &&
      emaCrossBarsSince < cleanBars.length
    ) {
      const crossBar = cleanBars[cleanBars.length - 1 - emaCrossBarsSince];
      if (crossBar) {
        markers.push({
          time: toTime(crossBar.time),
          position: "belowBar",
          color: "#18b06b",
          shape: "arrowUp",
          text: "EMA cross",
          size: 1,
        });
      }
    }

    // Accumulation markers: high-volume up-days inside the detected base.
    if (accumulationOverlay) {
      const baseStart = Math.max(
        0,
        cleanBars.length - 1 - (accumulationOverlay.baseStartBarsAgo ?? 120)
      );
      const events: SeriesMarker<Time>[] = [];
      for (let i = Math.max(50, baseStart); i < cleanBars.length; i++) {
        const b = cleanBars[i];
        const prev = cleanBars[i - 1];
        const avgVol =
          cleanBars.slice(i - 50, i).reduce((s, x) => s + x.volume, 0) / 50;
        const clv = (b.close - b.low) / Math.max(0.01, b.high - b.low);
        if (b.close > prev.close && b.volume >= avgVol * 1.25 && clv >= 0.5) {
          events.push({
            time: toTime(b.time),
            position: "belowBar",
            color: "#4f8cff",
            shape: "circle",
            text: "Accum",
            size: 1,
          });
        }
      }
      markers.push(...events.slice(-8));
      if (accumulationOverlay.dryupAfterAccumulation && cleanBars.length > 0) {
        markers.push({
          time: toTime(cleanBars[cleanBars.length - 1].time),
          position: "aboveBar",
          color: "#d89614",
          shape: "square",
          text: "Dry-up",
          size: 1,
        });
      }
    }

    if (markersRef.current) {
      markersRef.current.setMarkers(markers);
    } else {
      markersRef.current = createSeriesMarkers(candles, markers);
    }

    // Trade-plan lines. The tactical stop is the only red sizing line. A
    // structural invalidation remains useful context, but a remote one is not
    // allowed to participate in autoscaling and flatten the candle history.
    if (triggerLevel != null && isFinite(triggerLevel)) {
      priceLinesRef.current.push(
        candles.createPriceLine({
          price: triggerLevel,
          color: "#18b06b",
          lineWidth: 1,
          lineStyle: 2,
          axisLabelVisible: true,
          title: labelMode === "compact" ? "" : "ulazni trigger",
        })
      );
    }
    const tacticalMatchesStructure =
      tacticalStopLevel != null &&
      structuralInvalidationLevel != null &&
      Number.isFinite(tacticalStopLevel) &&
      Number.isFinite(structuralInvalidationLevel) &&
      Math.abs(tacticalStopLevel - structuralInvalidationLevel) <=
        Math.max(0.001, Math.abs(tacticalStopLevel) * 0.0001);
    if (tacticalStopLevel != null && isFinite(tacticalStopLevel)) {
      priceLinesRef.current.push(
        candles.createPriceLine({
          price: tacticalStopLevel,
          color: "#e15050",
          lineWidth: labelMode === "compact" ? 1 : 2,
          lineStyle: 0,
          axisLabelVisible: true,
          title: labelMode === "compact" ? "" : tacticalMatchesStructure ? "tactical / struktura" : "tactical stop",
        })
      );
    }
    if (
      structuralInvalidationLevel != null &&
      isFinite(structuralInvalidationLevel) &&
      !tacticalMatchesStructure &&
      isStructuralLevelInChartRange(structuralInvalidationLevel, cleanBars)
    ) {
      priceLinesRef.current.push(
        candles.createPriceLine({
          price: structuralInvalidationLevel,
          color: "#d89614",
          lineWidth: 1,
          lineStyle: 1,
          axisLabelVisible: true,
          title: labelMode === "compact" ? "" : "strukturna invalidacija",
        })
      );
    }
    if (
      weeklyMode &&
      weeklySupportLevel != null &&
      isFinite(weeklySupportLevel) &&
      isStructuralLevelInChartRange(weeklySupportLevel, cleanBars)
    ) {
      priceLinesRef.current.push(
        candles.createPriceLine({
          price: weeklySupportLevel,
          color: "#4f8cff",
          lineWidth: 1,
          lineStyle: 2,
          axisLabelVisible: true,
          title: labelMode === "compact" ? "" : "weekly support",
        })
      );
    }
    const weeklyStopMatchesStructure =
      weeklyStructuralStopLevel != null &&
      structuralInvalidationLevel != null &&
      Number.isFinite(weeklyStructuralStopLevel) &&
      Number.isFinite(structuralInvalidationLevel) &&
      Math.abs(weeklyStructuralStopLevel - structuralInvalidationLevel) <=
        Math.max(0.001, Math.abs(weeklyStructuralStopLevel) * 0.0001);
    if (
      weeklyMode &&
      weeklyStructuralStopLevel != null &&
      isFinite(weeklyStructuralStopLevel) &&
      !weeklyStopMatchesStructure &&
      isStructuralLevelInChartRange(weeklyStructuralStopLevel, cleanBars)
    ) {
      priceLinesRef.current.push(
        candles.createPriceLine({
          price: weeklyStructuralStopLevel,
          color: "#e15050",
          lineWidth: 1,
          lineStyle: 1,
          axisLabelVisible: true,
          title: labelMode === "compact" ? "" : "weekly structural stop",
        })
      );
    }
    if (
      accumulationOverlay?.baseHigh != null &&
      isFinite(accumulationOverlay.baseHigh) &&
      isStructuralLevelInChartRange(accumulationOverlay.baseHigh, cleanBars)
    ) {
      priceLinesRef.current.push(
        candles.createPriceLine({
          price: accumulationOverlay.baseHigh,
          color: "#4f8cff",
          lineWidth: 1,
          lineStyle: 1,
          axisLabelVisible: false,
          title: labelMode === "compact" ? "" : "base high",
        })
      );
    }
    if (
      accumulationOverlay?.baseLow != null &&
      isFinite(accumulationOverlay.baseLow) &&
      isStructuralLevelInChartRange(accumulationOverlay.baseLow, cleanBars)
    ) {
      priceLinesRef.current.push(
        candles.createPriceLine({
          price: accumulationOverlay.baseLow,
          color: "#d89614",
          lineWidth: 1,
          lineStyle: 1,
          axisLabelVisible: false,
          title: labelMode === "compact" ? "" : "base low",
        })
      );
    }

    const fitKey = cleanBars.length > 0 ? `${cleanBars[0].time}:${cleanBars[cleanBars.length - 1].time}:${cleanBars.length}` : "empty";
    if (fitKeyRef.current !== fitKey) {
      chart.timeScale().fitContent();
      fitKeyRef.current = fitKey;
    }
  }, [bars, labelMode, triggerLevel, tacticalStopLevel, structuralInvalidationLevel, weeklyMode, weeklySupportLevel, weeklyStructuralStopLevel, logScale, rsLine, emaCrossBarsSince, accumulationOverlay]);

  return (
    <div ref={containerRef} data-chart-label-mode={labelMode} data-chart-interaction-mode={interactionMode} className="relative min-h-0 min-w-0 w-full h-full">
      {api && renderOverlay?.(api)}
    </div>
  );
}
