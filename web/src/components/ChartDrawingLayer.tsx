"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import type { ChartApi } from "./TickerChart";
import type { OhlcvBar } from "@/lib/types";
import { type AlertOperator, type TrendlinePoint, useAlerts } from "@/lib/alerts";
import { type ChartDrawing, type DrawingType } from "@/lib/drawings";
import { useChartDrawings, isHorizontal, isVertical, type Pixel } from "@/lib/useChartDrawings";
import { ContextMenu, type ContextMenuItem } from "./ui/ContextMenu";

export type DrawTool = "cursor" | DrawingType;

const HIT_PX = 12;
const DRAFT_COLOR = "#7c8595";
const DEFAULT_FIB = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];

type Menu = { x: number; y: number; targetId: string | null; price: number | null };
type DragCtx = { id: string; kind: "a" | "b" | "body"; start: Pixel; base: ChartDrawing; moved: boolean };
type Draft = { type: DrawingType; start: TrendlinePoint; current: TrendlinePoint };

function distToSegment(px: number, py: number, a: Pixel, b: Pixel): number {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  if (dx === 0 && dy === 0) return Math.hypot(px - a.x, py - a.y);
  const t = Math.max(0, Math.min(1, ((px - a.x) * dx + (py - a.y) * dy) / (dx * dx + dy * dy)));
  return Math.hypot(px - (a.x + t * dx), py - (a.y + t * dy));
}

function distToLine(px: number, py: number, a: Pixel, b: Pixel): number {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  if (dx === 0 && dy === 0) return Math.hypot(px - a.x, py - a.y);
  const num = Math.abs(dy * px - dx * py + b.x * a.y - b.y * a.x);
  return num / Math.hypot(dx, dy);
}

function lineColor(d: ChartDrawing) {
  return d.style?.color || DRAFT_COLOR;
}

function dash(d: ChartDrawing) {
  return d.style?.dash === "dashed" ? "6 4" : d.style?.dash === "dotted" ? "2 4" : undefined;
}

function labelForType(type: string) {
  return type.replace(/_/g, " ");
}

function operatorLabel(op: AlertOperator) {
  return op.replace(/_/g, " ");
}

export function ChartDrawingLayer({
  api,
  ticker,
  bars,
  tool,
  onSetTool,
  editable = true,
}: {
  api: ChartApi;
  ticker: string;
  bars: OhlcvBar[];
  tool: DrawTool;
  onSetTool: (t: DrawTool) => void;
  editable?: boolean;
}) {
  const {
    drawings,
    project,
    snapPoint,
    priceFromY,
    patchDrawing,
    removeDrawing,
    duplicate,
    createFromPoints,
  } = useChartDrawings(api, ticker, bars);
  const { saveDrawing: saveDrawingAlert, savePrice } = useAlerts();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [menu, setMenu] = useState<Menu | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [dragPreview, setDragPreview] = useState<ChartDrawing | null>(null);
  const [conditionMessage, setConditionMessage] = useState("");
  const dragRef = useRef<DragCtx | null>(null);
  const draftRef = useRef<Draft | null>(null);
  const draftMovedRef = useRef(false);
  const dragPreviewRef = useRef<ChartDrawing | null>(null);
  const pendingDragPreviewRef = useRef<ChartDrawing | null>(null);
  const dragRafRef = useRef<number | null>(null);
  const tickerUpper = ticker.toUpperCase();

  const paneW = api.chart.timeScale().width();
  const paneH = Math.max(0, api.container.clientHeight - api.chart.timeScale().height());

  const local = useCallback(
    (clientX: number, clientY: number): Pixel => {
      const r = api.container.getBoundingClientRect();
      return { x: clientX - r.left, y: clientY - r.top };
    },
    [api]
  );

  const linePoints = useCallback(
    (d: ChartDrawing): [Pixel, Pixel] | null => {
      if (d.points.length < 2) return null;
      const a = project(d.points[0]);
      const b = project(d.points[1]);
      if (!a || !b) return null;
      if (isHorizontal(d)) return [{ x: 0, y: a.y }, { x: paneW, y: a.y }];
      if (isVertical(d)) return [{ x: a.x, y: 0 }, { x: a.x, y: paneH }];
      if (d.type === "ray" && Math.abs(b.x - a.x) > 1e-6) {
        const slope = (b.y - a.y) / (b.x - a.x);
        const x2 = b.x >= a.x ? paneW : 0;
        return [a, { x: x2, y: a.y + slope * (x2 - a.x) }];
      }
      if ((d.extend === "both" || d.type === "trendline") && Math.abs(b.x - a.x) > 1e-6) {
        const slope = (b.y - a.y) / (b.x - a.x);
        return [{ x: 0, y: a.y + slope * (0 - a.x) }, { x: paneW, y: a.y + slope * (paneW - a.x) }];
      }
      return [a, b];
    },
    [paneH, paneW, project]
  );

  const anchorPixels = useCallback(
    (d: ChartDrawing): [Pixel, Pixel] | null => {
      if (d.points.length < 2) return null;
      const a = project(d.points[0]);
      const b = project(d.points[1]);
      return a && b ? [a, b] : null;
    },
    [project]
  );

  const hitTest = useCallback(
    (p: Pixel): string | null => {
      let bestId: string | null = null;
      let best = HIT_PX + 2;
      for (const d of drawings) {
        if (!d.id || d.hidden) continue;
        const anchors = anchorPixels(d);
        if (!anchors) continue;
        const [a, b] = anchors;
        let dist = Infinity;
        if (["rectangle", "fib"].includes(d.type)) {
          const x0 = Math.min(a.x, b.x);
          const x1 = Math.max(a.x, b.x);
          const y0 = Math.min(a.y, b.y);
          const y1 = Math.max(a.y, b.y);
          const inside = p.x >= x0 && p.x <= x1 && p.y >= y0 && p.y <= y1;
          dist = inside ? 0 : Math.min(
            Math.hypot(p.x - x0, p.y - y0),
            Math.hypot(p.x - x1, p.y - y1)
          );
        } else {
          const line = linePoints(d);
          if (!line) continue;
          dist = d.extend === "both" || d.type === "trendline" || d.type === "horizontal" || d.type === "vertical"
            ? distToLine(p.x, p.y, line[0], line[1])
            : distToSegment(p.x, p.y, line[0], line[1]);
        }
        if (dist < best) {
          best = dist;
          bestId = d.id;
        }
      }
      return bestId;
    },
    [anchorPixels, drawings, linePoints]
  );

  const commitDraft = useCallback(
    (d: Draft) => {
      const points = [d.start, d.current];
      if (d.type === "horizontal") {
        points[1] = { ...points[1], price: points[0].price };
      }
      if (d.type === "vertical") {
        points[1] = { ...points[1], time: points[0].time };
      }
      if (d.type === "text") {
        const text = window.prompt("Text label:", tickerUpper) || tickerUpper;
        createFromPoints("text", [d.start, d.start], { text, style: { color: "#d89614", width: 1 } });
      } else if (d.type === "channel") {
        createFromPoints("channel", [points[0], points[1], { time: points[1].time, price: points[1].price * 0.97 }]);
      } else if (d.type === "fib") {
        createFromPoints("fib", points, { fibLevels: DEFAULT_FIB, style: { color: "#2dd4bf", width: 1 } });
      } else {
        createFromPoints(d.type, points);
      }
      draftRef.current = null;
      draftMovedRef.current = false;
      setDraft(null);
      onSetTool("cursor");
    },
    [createFromPoints, onSetTool, tickerUpper]
  );

  const onCaptureDown = (e: RPointerEvent<SVGRectElement>) => {
    if (!editable || tool === "cursor") return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    const p = local(e.clientX, e.clientY);
    const pt = snapPoint(p.x, p.y);
    if (!pt) return;
    if (tool === "horizontal" || tool === "vertical" || tool === "text") {
      commitDraft({ type: tool, start: pt, current: pt });
      return;
    }
    if (draftRef.current?.type === tool) {
      commitDraft({ ...draftRef.current, current: pt });
      return;
    }
    const nextDraft = { type: tool, start: pt, current: pt };
    draftRef.current = nextDraft;
    draftMovedRef.current = false;
    setDraft(nextDraft);
  };

  const onCaptureMove = (e: RPointerEvent<SVGRectElement>) => {
    const currentDraft = draftRef.current;
    if (!editable || !currentDraft) return;
    const p = local(e.clientX, e.clientY);
    const pt = snapPoint(p.x, p.y);
    const startPx = project(currentDraft.start);
    if (!pt || !startPx) return;
    if (Math.hypot(p.x - startPx.x, p.y - startPx.y) > 3) {
      draftMovedRef.current = true;
    }
    const nextDraft = { ...currentDraft, current: pt };
    draftRef.current = nextDraft;
    setDraft(nextDraft);
  };

  const onCaptureUp = (e: RPointerEvent<SVGRectElement>) => {
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    if (editable && draftRef.current && draftMovedRef.current) {
      commitDraft(draftRef.current);
    }
  };

  const onElDown = useCallback(
    (e: RPointerEvent<SVGElement>) => {
      if (!editable || tool !== "cursor" || e.button !== 0) return;
      const id = e.currentTarget.getAttribute("data-id");
      const kind = (e.currentTarget.getAttribute("data-kind") as "a" | "b" | "body") || "body";
      const d = drawings.find((x) => x.id === id);
      if (!d?.id || d.locked) return;
      e.preventDefault();
      setSelectedId(d.id);
      dragRef.current = { id: d.id, kind, start: local(e.clientX, e.clientY), base: d, moved: false };
    },
    [drawings, editable, local, tool]
  );

  useEffect(() => {
    if (!editable) return;
    const schedulePreview = (preview: ChartDrawing) => {
      dragPreviewRef.current = preview;
      pendingDragPreviewRef.current = preview;
      if (dragRafRef.current != null) return;
      dragRafRef.current = requestAnimationFrame(() => {
        dragRafRef.current = null;
        setDragPreview(pendingDragPreviewRef.current);
      });
    };
    const move = (e: PointerEvent) => {
      const ctx = dragRef.current;
      if (!ctx) return;
      const p = local(e.clientX, e.clientY);
      if (Math.hypot(p.x - ctx.start.x, p.y - ctx.start.y) > 3) ctx.moved = true;
      const startSnap = snapPoint(ctx.start.x, ctx.start.y);
      const nowSnap = snapPoint(p.x, p.y);
      if (!startSnap || !nowSnap) return;
      const next = ctx.base.points.map((point, i) => {
        if (ctx.kind === "a" && i !== 0) return point;
        if (ctx.kind === "b" && i !== 1) return point;
        if (ctx.kind === "a" || ctx.kind === "b") return nowSnap;
        return {
          time: nowSnap.time,
          price: point.price + (nowSnap.price - startSnap.price),
        };
      });
      if (ctx.kind === "body") {
        const timeDelta = bars.findIndex((b) => b.time === nowSnap.time) - bars.findIndex((b) => b.time === startSnap.time);
        const times = bars.map((b) => b.time);
        ctx.base.points.forEach((point, i) => {
          const idx = Math.max(0, Math.min(times.length - 1, times.indexOf(point.time) + timeDelta));
          next[i] = { time: times[idx] ?? point.time, price: point.price + (nowSnap.price - startSnap.price) };
        });
      }
      const preview = { ...ctx.base, points: next };
      schedulePreview(preview);
    };
    const up = () => {
      const ctx = dragRef.current;
      if (ctx?.moved && dragPreviewRef.current) {
        patchDrawing(ctx.id, { points: dragPreviewRef.current.points });
      }
      dragRef.current = null;
      dragPreviewRef.current = null;
      pendingDragPreviewRef.current = null;
      if (dragRafRef.current != null) {
        cancelAnimationFrame(dragRafRef.current);
        dragRafRef.current = null;
      }
      setDragPreview(null);
    };
    window.addEventListener("pointermove", move, true);
    window.addEventListener("pointerup", up, true);
    return () => {
      window.removeEventListener("pointermove", move, true);
      window.removeEventListener("pointerup", up, true);
      if (dragRafRef.current != null) cancelAnimationFrame(dragRafRef.current);
    };
  }, [bars, editable, local, patchDrawing, snapPoint]);

  useEffect(() => {
    if (!editable) return;
    const el = api.container;
    const onCtx = (e: MouseEvent) => {
      e.preventDefault();
      if (tool !== "cursor") {
        draftRef.current = null;
        draftMovedRef.current = false;
        setDraft(null);
        onSetTool("cursor");
        return;
      }
      const p = local(e.clientX, e.clientY);
      const targetId = hitTest(p);
      if (targetId) setSelectedId(targetId);
      setMenu({ x: e.clientX, y: e.clientY, targetId, price: priceFromY(p.y) });
    };
    el.addEventListener("contextmenu", onCtx, true);
    return () => el.removeEventListener("contextmenu", onCtx, true);
  }, [api, editable, hitTest, local, onSetTool, priceFromY, tool]);

  useEffect(() => {
    if (!editable) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      draftRef.current = null;
      draftMovedRef.current = false;
      setDraft(null);
      setSelectedId(null);
      if (tool !== "cursor") onSetTool("cursor");
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [editable, onSetTool, tool]);

  // Leaving editing cancels uncommitted work; saved drawings remain visible and
  // their SVG hit areas stop intercepting ordinary page and chart gestures.
  useEffect(() => {
    if (editable) return;
    draftRef.current = null;
    draftMovedRef.current = false;
    dragRef.current = null;
    dragPreviewRef.current = null;
    pendingDragPreviewRef.current = null;
    if (dragRafRef.current != null) {
      cancelAnimationFrame(dragRafRef.current);
      dragRafRef.current = null;
    }
    setDraft(null);
    setDragPreview(null);
    setSelectedId(null);
    setMenu(null);
  }, [editable]);

  useEffect(() => {
    if (tool === "cursor") {
      draftRef.current = null;
      draftMovedRef.current = false;
      setDraft(null);
    }
  }, [tool]);

  const alertForDrawing = useCallback(
    (d: ChartDrawing, operator: AlertOperator) => {
      if (!d.id) return;
      saveDrawingAlert({
        id: `drawing:${d.id}:${operator}`,
        ticker: tickerUpper,
        drawing_id: d.id,
        operator,
        enabled: true,
        name: `${tickerUpper} ${labelForType(d.type)} ${operatorLabel(operator)}`,
      }).then(() => setConditionMessage("Personal condition saved. Check it manually in Alerts."), () => setConditionMessage("Could not save condition in this browser."));
    },
    [saveDrawingAlert, tickerUpper]
  );

  const buildMenuItems = (): ContextMenuItem[] => {
    if (!menu) return [];
    if (menu.targetId) {
      const d = drawings.find((x) => x.id === menu.targetId);
      if (!d) return [];
      const canBox = d.type === "rectangle" || d.type === "channel";
      const supported = ["horizontal", "trendline", "ray", "rectangle"].includes(d.type);
      const items: ContextMenuItem[] = [
        { type: "label", label: labelForType(d.type) },
        { label: "Save local condition: touch", onClick: () => alertForDrawing(d, "touch"), disabled: !supported },
        { label: "Save local condition: cross above", onClick: () => alertForDrawing(d, "crossing_up"), disabled: canBox || !supported },
        { label: "Save local condition: cross below", onClick: () => alertForDrawing(d, "crossing_down"), disabled: canBox || !supported },
      ];
      if (canBox) {
        items.push({ label: "Save local condition: enter zone", onClick: () => alertForDrawing(d, "entering"), disabled: !supported });
        items.push({ label: "Save local condition: exit zone", onClick: () => alertForDrawing(d, "exiting"), disabled: !supported });
      }
      items.push({ type: "separator" });
      items.push({
        label: "Edit color",
        onClick: () => {
          const color = window.prompt("Line color:", d.style?.color || DRAFT_COLOR);
          if (color && d.id) patchDrawing(d.id, { style: { ...d.style, color } });
        },
      });
      items.push({ label: d.locked ? "Unlock" : "Lock", onClick: () => d.id && patchDrawing(d.id, { locked: !d.locked }) });
      items.push({ label: d.hidden ? "Show" : "Hide", onClick: () => d.id && patchDrawing(d.id, { hidden: !d.hidden }) });
      items.push({ label: "Duplicate", onClick: () => duplicate(d) });
      items.push({ label: "Delete", onClick: () => d.id && removeDrawing(d.id), danger: true });
      return items;
    }
    return [
      { label: "Add trend line", onClick: () => onSetTool("trendline") },
      { label: "Add rectangle", onClick: () => onSetTool("rectangle") },
      {
        label: "Save local price condition here",
        onClick: () =>
          menu.price != null &&
          savePrice({
            ticker: tickerUpper,
            price: menu.price,
            operator: "crossing_up",
            enabled: true,
            name: `${tickerUpper} crossing ${menu.price.toFixed(2)}`,
          }).then(() => setConditionMessage("Personal condition saved. Check it manually in Alerts."), () => setConditionMessage("Could not save condition in this browser.")),
        disabled: menu.price == null,
      },
      { type: "separator" },
      { label: "Reset view", onClick: () => api.chart.timeScale().fitContent() },
    ];
  };

  const visible = useMemo(
    () => drawings.filter((d) => !d.hidden).map((d) => (dragPreview && dragPreview.id === d.id ? dragPreview : d)),
    [drawings, dragPreview]
  );
  const draftDrawing: ChartDrawing | null = draft
    ? { ticker: tickerUpper, type: draft.type, points: [draft.start, draft.current], style: { color: "var(--accent-strong)", width: 2 }, fibLevels: draft.type === "fib" ? DEFAULT_FIB : null }
    : null;

  const renderDrawing = (d: ChartDrawing, draftKey?: string) => {
    const selected = editable && !!d.id && d.id === selectedId;
    const anchors = anchorPixels(d);
    if (!anchors) return null;
    const [a, b] = anchors;
    const color = lineColor(d);
    const width = selected ? (d.style?.width ?? 2) + 1 : d.style?.width ?? 2;
    if (d.type === "rectangle") {
      const x = Math.min(a.x, b.x);
      const y = Math.min(a.y, b.y);
      const w = Math.abs(a.x - b.x);
      const h = Math.abs(a.y - b.y);
      return (
        <g key={draftKey || d.id}>
          <rect x={x} y={y} width={w} height={h} fill="transparent" stroke={color} strokeWidth={width} strokeDasharray={dash(d)} />
          {d.id && <rect data-id={d.id} data-kind="body" x={x} y={y} width={w} height={h} fill="transparent" stroke="transparent" style={{ pointerEvents: editable && tool === "cursor" ? "all" : "none", cursor: d.locked ? "default" : "move", touchAction: editable && tool === "cursor" && !d.locked ? "none" : "auto" }} onPointerDown={onElDown} />}
        </g>
      );
    }
    if (d.type === "fib") {
      const x0 = Math.min(a.x, b.x);
      const x1 = Math.max(a.x, b.x);
      const p0 = d.points[0].price;
      const p1 = d.points[1].price;
      return (
        <g key={draftKey || d.id}>
          {(d.fibLevels || DEFAULT_FIB).map((lv) => {
            const price = p0 + (p1 - p0) * lv;
            const y = project({ time: d.points[0].time, price })?.y;
            if (y == null) return null;
            return (
              <g key={lv}>
                <line x1={x0} y1={y} x2={x1} y2={y} stroke={color} strokeWidth={width} strokeDasharray={dash(d)} />
                <text x={x1 + 4} y={y + 4} fill={color} fontSize={10}>{Math.round(lv * 1000) / 10}%</text>
              </g>
            );
          })}
        </g>
      );
    }
    if (d.type === "text") {
      return (
        <g key={draftKey || d.id}>
          <text data-id={d.id} data-kind="body" x={a.x} y={a.y} fill={color} fontSize={12} style={{ pointerEvents: editable && tool === "cursor" ? "all" : "none", cursor: "move", touchAction: editable && tool === "cursor" && !d.locked ? "none" : "auto" }} onPointerDown={onElDown}>
            {d.text || tickerUpper}
          </text>
        </g>
      );
    }
    const line = linePoints(d);
    if (!line) return null;
    return (
      <g key={draftKey || d.id}>
        <line x1={line[0].x} y1={line[0].y} x2={line[1].x} y2={line[1].y} stroke={color} strokeWidth={width} strokeDasharray={dash(d)} />
        {d.type === "measure" && <text x={(a.x + b.x) / 2 + 4} y={(a.y + b.y) / 2 - 4} fill={color} fontSize={10}>{(((d.points[1].price / d.points[0].price) - 1) * 100).toFixed(1)}%</text>}
        {d.type === "channel" && d.points[2] && (() => {
          const c = project(d.points[2]);
          if (!c) return null;
          const dy = c.y - b.y;
          return <line x1={line[0].x} y1={line[0].y + dy} x2={line[1].x} y2={line[1].y + dy} stroke={color} strokeWidth={width} strokeDasharray={dash(d)} />;
        })()}
        {d.id && (
          <line data-id={d.id} data-kind="body" x1={line[0].x} y1={line[0].y} x2={line[1].x} y2={line[1].y} stroke="transparent" strokeWidth={HIT_PX * 2} style={{ pointerEvents: editable && tool === "cursor" ? "stroke" : "none", cursor: d.locked ? "default" : "move", touchAction: editable && tool === "cursor" && !d.locked ? "none" : "auto" }} onPointerDown={onElDown} />
        )}
        {selected && !d.locked && ([a, b] as Pixel[]).map((pt, i) => (
          <circle key={i} data-id={d.id} data-kind={i === 0 ? "a" : "b"} cx={pt.x} cy={pt.y} r={9} fill="var(--surface-1)" stroke="var(--accent-strong)" strokeWidth={2} style={{ pointerEvents: tool === "cursor" ? "all" : "none", cursor: "grab", touchAction: "none" }} onPointerDown={onElDown} />
        ))}
      </g>
    );
  };

  return (
    <>
      <svg data-chart-drawings-editable={editable} className="absolute inset-0" style={{ pointerEvents: "none", overflow: "hidden", zIndex: 5, touchAction: editable ? "none" : "auto" }} width="100%" height="100%">
        {visible.map((d) => renderDrawing(d))}
        {editable && draftDrawing && renderDrawing(draftDrawing, "__draft__")}
        <rect
          x={0}
          y={0}
          width={paneW}
          height={paneH}
          fill="transparent"
          style={{ pointerEvents: editable && tool !== "cursor" ? "all" : "none", cursor: "crosshair", touchAction: editable && tool !== "cursor" ? "none" : "auto" }}
          onPointerDown={onCaptureDown}
          onPointerMove={onCaptureMove}
          onPointerUp={onCaptureUp}
          onPointerCancel={(e) => {
            draftRef.current = null;
            draftMovedRef.current = false;
            setDraft(null);
            if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
          }}
        />
      </svg>
      {editable && selectedId && tool === "cursor" && (
        <button type="button" className="absolute bottom-12 left-2 z-10 rounded border border-[var(--border)] bg-[var(--surface-1)] px-3 py-2 text-xs" onClick={() => {
          const bounds = api.container.getBoundingClientRect();
          setMenu({ x: bounds.left + 12, y: bounds.top + 48, targetId: selectedId, price: null });
        }}>Drawing actions</button>
      )}
      {conditionMessage ? <p role="status" className="absolute bottom-2 left-2 right-2 z-10 rounded bg-[var(--surface-1)] px-2 py-1 text-[11px] text-[var(--fg-muted)]">{conditionMessage}<button type="button" aria-label="Dismiss condition status" className="ml-2 min-h-8 px-2" onClick={() => setConditionMessage("")}>×</button></p> : null}
      {editable && menu && <ContextMenu x={menu.x} y={menu.y} items={buildMenuItems()} onClose={() => setMenu(null)} />}
    </>
  );
}
