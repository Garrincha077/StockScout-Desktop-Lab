export function decodeRunId(runId: string) {
  let value = String(runId).trim();
  for (let i = 0; i < 3; i += 1) {
    try {
      const decoded = decodeURIComponent(value).trim();
      if (decoded === value) break;
      value = decoded;
    } catch {
      break;
    }
  }
  return value;
}

export function encodeRunId(runId: string) {
  return encodeURIComponent(decodeRunId(runId)).replace(/[!'()*]/g, (ch) =>
    `%${ch.charCodeAt(0).toString(16).toUpperCase()}`
  );
}

export function runHref(runId: string, suffix = "") {
  return `/runs/${encodeRunId(runId)}${suffix}`;
}

export function displayRunLabel(runId: string) {
  const decoded = decodeRunId(runId);
  const match = /^(\d{4})-(\d{2})-(\d{2})(?: \((\d+)\))?$/.exec(decoded);
  if (!match) return decoded;
  const [, year, month, day, version] = match;
  const label = `${Number(day)}.${Number(month)}.${year}.`;
  return version ? `${label} (${version})` : label;
}

export function runBaseDate(runId: string) {
  return decodeRunId(runId).slice(0, 10);
}

export function weightTotal(weights: Record<string, number>) {
  return Object.values(weights).reduce((acc, value) => acc + (Number.isFinite(value) ? value : 0), 0);
}

export function weightsMatch(a: Record<string, number>, b: Record<string, number>) {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const key of keys) {
    if (Math.abs((a[key] ?? 0) - (b[key] ?? 0)) > 0.0001) return false;
  }
  return true;
}

/** Keep a research tab and its filters when switching report sessions. */
export function changeRunHref(runId: string, pathname: string, query: string) {
  const suffix = /^\/runs\/[^/]+(\/[^/]+)?\/?$/.exec(pathname)?.[1] ?? "";
  const params = new URLSearchParams(query);
  params.delete("from"); // Ticker return URLs contain the previous run ID.
  const search = params.toString();
  return runHref(runId, suffix) + (search ? "?" + search : "");
}
