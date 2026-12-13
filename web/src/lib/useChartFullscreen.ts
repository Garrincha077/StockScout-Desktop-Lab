"use client";

import { useEffect, useEffectEvent, type RefObject } from "react";

/** Fullscreen keeps the existing chart mounted and restores the page on exit. */
export function useChartFullscreen(open: boolean, ready: boolean, panelRef: RefObject<HTMLDivElement | null>, onClose: () => void) {
  const close = useEffectEvent(onClose);
  useEffect(() => {
    const panel = panelRef.current;
    if (!open || !ready || !panel) return;
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const scroll = { top: window.scrollY, left: window.scrollX };
    const bodyOverflow = document.body.style.overflow;
    const htmlOverflow = document.documentElement.style.overflow;
    const hidden: { element: HTMLElement; inert: boolean }[] = [];
    // Keep the containing app tree active while making its other branches inert.
    let branch: HTMLElement = panel;
    while (branch.parentElement) {
      for (const sibling of Array.from(branch.parentElement.children)) {
        if (sibling !== branch && sibling instanceof HTMLElement && !["SCRIPT", "STYLE"].includes(sibling.tagName)) {
          hidden.push({ element: sibling, inert: sibling.inert }); sibling.inert = true;
        }
      }
      branch = branch.parentElement;
      if (branch === document.body) break;
    }
    document.body.style.overflow = "hidden";
    document.documentElement.style.overflow = "hidden";
    const focusable = () => Array.from(panel.querySelectorAll<HTMLElement>("button:not([disabled]),a[href],select,input,summary,[tabindex='0']")).filter(e => e.getClientRects().length > 0);
    (panel.querySelector<HTMLElement>("[data-exit-chart-fullscreen]") ?? focusable()[0] ?? panel).focus({ preventScroll: true });
    const onKey = (event: KeyboardEvent) => {
      // A tools/levels dialog opened above the chart owns focus and Escape.
      if (Array.from(document.querySelectorAll<HTMLElement>('[role="dialog"][aria-modal="true"]')).some(e => e !== panel && e.getClientRects().length > 0)) return;
      if (event.key === "Escape") { event.preventDefault(); close(); }
      if (event.key !== "Tab") return;
      const elements = focusable(); const first = elements[0] ?? panel; const last = elements.at(-1) ?? panel;
      if (event.shiftKey && (document.activeElement === first || !panel.contains(document.activeElement))) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && (document.activeElement === last || !panel.contains(document.activeElement))) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      for (const item of hidden) item.element.inert = item.inert;
      document.body.style.overflow = bodyOverflow;
      document.documentElement.style.overflow = htmlOverflow;
      if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true });
      window.scrollTo({ ...scroll, behavior: "instant" });
    };
  }, [open, ready, panelRef]);
}
