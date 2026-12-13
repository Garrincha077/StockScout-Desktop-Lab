import "server-only";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { authorizedPrivateAccess, decryptFundamentals } from "./privateFundamentalEnvelope";
import { SnapshotError, snapshotRoot } from "./snapshot-server";
import type { FundamentalIndex } from "./fundamentalScores";

type Package = FundamentalIndex & { details: Record<string, unknown>; stopReason: string };
let cached: Promise<Package> | undefined;
export async function readPrivateFundamentals(request: Request, parts: string[]) {
  if (!authorizedPrivateAccess(request.headers.get("authorization"), process.env.FUNDAMENTALS_ACCESS_HASH)) throw new SnapshotError(401, "Enter your private access key in Snapshot info.");
  if (parts.length > 3 || parts[1] !== "fundamentals" || parts[2] && !/^[A-Z0-9][A-Z0-9.-]{0,19}$/.test(parts[2])) throw new SnapshotError(404, "Private endpoint unavailable");
  cached ??= (async () => {
    const root = snapshotRoot();
    const raw = await readFile(path.join(root, "private/fundamentals.enc.json"), "utf8");
    const data = decryptFundamentals(raw, process.env.FUNDAMENTALS_DATA_KEY ?? "") as Package;
    const manifest = JSON.parse(await readFile(path.join(root, "manifest.json"), "utf8"));
    if (data.schemaVersion !== "stockscout-fundamentals/v2" || data.sessionDate !== manifest.marketDataDate || !Array.isArray(data.rows)) throw new Error("Invalid private package");
    return data;
  })();
  let data: Package;
  try { data = await cached; } catch { cached = undefined; throw new SnapshotError(503, "Private fundamentals have not been published for this snapshot yet."); }
  if (parts[2]) {
    const row = data.rows.find(r => r.ticker === parts[2]);
    if (!row) throw new SnapshotError(404, "This ticker has not been refreshed yet.");
    return { ...row, statements: data.details[parts[2]], dataVersion: data.dataVersion };
  }
  const rows = data.rows.map(row => {
    const { ticker, source, status, observedAt, profile, growth, value, reasons } = row;
    const datasets = (row as FundamentalIndex["rows"][number] & { datasets?: { profile?: { observedAt?: string } } }).datasets;
    return { ticker, source, status, observedAt, profile: { ...profile, observedAt: datasets?.profile?.observedAt ?? null }, growth, value, reasons };
  });
  return { schemaVersion: data.schemaVersion, sessionDate: data.sessionDate, generatedAt: data.generatedAt, dataVersion: data.dataVersion, rows, coverage: data.coverage, stopReason: data.stopReason };
}
