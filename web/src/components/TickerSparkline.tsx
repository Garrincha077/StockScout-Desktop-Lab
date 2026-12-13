"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

/**
 * Compact inline price sparkline. It lazy-loads when near the viewport so the
 * screener does not issue an OHLCV request for every table row at once.
 */
export function TickerSparkline({
  date,
  ticker,
  width = 80,
  height = 22,
}: {
  date: string;
  ticker: string;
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
      { rootMargin: "160px 0px" }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [visible]);

  const q = useQuery({
    queryKey: ["ohlcv", date, ticker, 60],
    queryFn: () => api.ohlcv(date, ticker, 60),
    enabled: visible,
    staleTime: 5 * 60 * 1000,
  });

  if (!visible || q.isLoading) {
    return <div ref={ref} className="rounded bg-[var(--bg-elev)] animate-pulse" style={{ width, height }} />;
  }

  const bars = q.data ?? [];
  if (bars.length < 2) {
    return (
      <div ref={ref} className="text-[10px] text-[var(--fg-faint)]" style={{ width, height }}>
        --
      </div>
    );
  }

  const closes = bars.map((b) => b.close);
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const range = max - min || 1;
  const stepX = (width - 4) / (closes.length - 1);
  const points = closes
    .map((c, i) => {
      const x = 2 + i * stepX;
      const y = height - 2 - ((c - min) / range) * (height - 4);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  const up = closes[closes.length - 1] >= closes[0];
  const color = up ? "var(--green)" : "var(--red)";

  return (
    <div ref={ref} style={{ width, height }}>
      <svg width={width} height={height} className="block">
        <polyline
          points={points}
          fill="none"
          stroke={color}
          strokeWidth={1.5}
          strokeLinejoin="round"
          strokeLinecap="round"
        />
      </svg>
    </div>
  );
}
