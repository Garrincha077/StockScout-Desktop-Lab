/**
 * CSV export for the screener. Emits raw (unformatted) values so the file is
 * usable in Excel/Sheets — numbers stay numbers. Header labels come from the
 * field registry when available, otherwise the raw key.
 */

import type { CandidateRow } from "@/lib/types";
import { FIELD_BY_KEY } from "@/lib/screener/fields";

function csvCell(v: unknown): string {
  if (v == null) return "";
  if (typeof v === "boolean") return v ? "true" : "false";
  if (Array.isArray(v)) return `"${v.join("; ").replace(/"/g, '""')}"`;
  const s = String(v);
  // Quote if it contains a comma, quote, or newline.
  if (/[",\n]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
  return s;
}

/** Build CSV text for `rows`, one column per key in `keys` (in order). */
export function toCsv(rows: CandidateRow[], keys: string[]): string {
  const header = keys.map((k) => csvCell(FIELD_BY_KEY[k]?.label ?? k)).join(",");
  const lines = rows.map((r) =>
    keys.map((k) => csvCell((r as Record<string, unknown>)[k])).join(",")
  );
  return [header, ...lines].join("\r\n");
}

/** Trigger a client-side download of `text` as `filename`. */
export function downloadText(filename: string, text: string, mime = "text/csv;charset=utf-8") {
  const blob = new Blob([text], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  // Revoke on the next tick so the download has a chance to start.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}
