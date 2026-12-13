import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { gzipSync } from "node:zlib";
import { aggregateBars, diffCandidates, focusCandidates, SnapshotError, SnapshotRepository } from "../src/lib/snapshot-server.ts";
import type { CandidateRow, OhlcvBar } from "../src/lib/types.ts";

const candidate = (ticker: string, actionability: string, score = 0, extra = {}) =>
  ({ ticker, actionability, score, focus_score: null, ...extra }) as CandidateRow;
const bar = (time: string, open: number, close: number, volume = 10): OhlcvBar =>
  ({ time, open, high: Math.max(open, close) + 1, low: Math.min(open, close) - 1, close, volume });

test("weekly and monthly bars match desktop last-session labels and OHLCV, then apply limits", () => {
  const bars = [bar("2026-01-29", 10, 12), bar("2026-01-30", 12, 13), bar("2026-02-02", 20, 21), bar("2026-02-03", 21, 23)];
  assert.deepEqual(aggregateBars(bars, "w", 0), [
    { time: "2026-01-30", open: 10, high: 14, low: 9, close: 13, volume: 20 },
    { time: "2026-02-03", open: 20, high: 24, low: 19, close: 23, volume: 20 },
  ]);
  assert.deepEqual(aggregateBars(bars, "m", 0).map((row) => row.time), ["2026-01-30", "2026-02-03"]);
  assert.equal(aggregateBars(bars, "w", 5).length, 1);
  assert.equal(aggregateBars(bars, "w", 5)[0].open, 20);
  assert.equal(aggregateBars(bars, "d", 2).length, 2);
});

test("focus eligibility preserves original predicates and stable score ties without changing rows", () => {
  const rows = [candidate("SKIP", "watch", 60), candidate("ENTRY", "actionable_now", 65),
    candidate("A", "watch", 80), candidate("B", "watch", 80),
    candidate("BASE", "forming", 20, { crash_base_score: 65 }),
    candidate("COIL", "watch", 40, { ema_stack_launch_score: 75, ema_stack_phase: "coil_watch" })];
  assert.deepEqual(focusCandidates(rows).map((row) => row.ticker), ["A", "B", "ENTRY", "BASE"]);
  assert.equal(rows[0].ticker, "SKIP");
  assert.equal(focusCandidates(rows, 1)[0], rows[2]);
});

test("diff status follows the unchanged desktop actionability comparison", () => {
  const result = diffCandidates([candidate("UP", "actionable_now"), candidate("NEW", "forming")],
    [candidate("UP", "watch"), candidate("OLD", "near_actionable")]);
  assert.deepEqual(result.map((row) => [row.ticker, row.status]), [["UP", "promoted"], ["NEW", "new"], ["OLD", "dropped"]]);
});

test("read adapter serves gzip snapshots and blocks traversal, unpublished runs and control routes", async () => {
  const root = await mkdtemp(path.join(process.cwd(), "tests/.snapshot-fixture-"));
  const put = async (relative: string, value: unknown, gzip = true) => {
    const target = path.join(root, `${relative}${gzip ? ".gz" : ""}`);
    await mkdir(path.dirname(target), { recursive: true });
    const bytes = Buffer.from(JSON.stringify(value));
    await writeFile(target, gzip ? gzipSync(bytes) : bytes);
  };
  try {
    await put("manifest.json", { schemaVersion: "stockscout-desktop-mobile/v1", generatedAt: "2026-10-08T10:00:00Z", sourceCommit: "a".repeat(40), releasePolicy: { minimumCandidateFreshPct: 95 }, workflowStatus: { modules: { core: { status: "complete" }, etfs: { status: "partial" } } }, latestRun: "2026-10-07 (2)", runs: [{ date: "2026-10-07 (2)", market_data_date: "2026-10-07" }] }, false);
    await put("data/runs/2026-10-07 (2)/candidates.json", [candidate("ABC", "actionable_now", 75)]);
    await put("data/runs/2026-10-07 (2)/details/ABC.json", { row: candidate("ABC", "actionable_now", 75), reasons: [], flags: [], setups: {}, ai: null });
    await put("data/runs/2026-10-07 (2)/ohlcv/ABC.json", [bar("2026-10-06", 10, 11), bar("2026-10-07", 11, 12), bar("2026-10-08", 12, 13)]);
    await put("data/common/etfs.json", { as_of: "2026-10-07", count: 2, rows: [{ ticker: "SPY", etf_kind: "plain" }, { ticker: "SQQQ", etf_kind: "inverse" }] });
    const repo = new SnapshotRepository(root);
    const stagePath = ["runs", "2026-10-07 (2)", "stage-breadth"];
    assert.deepEqual(await repo.read(stagePath), { available: false });
    const market = { date: "2026-10-07", runId: "2026-10-07 (2)", total: 3, counts: { 1: 1, 2: 2, 3: 0, 4: 0 } };
    const summary = { market, sectors: [], coverage: {} };
    const priorStage = { ...market, date: "2026-10-02" };
    await put("data/runs/2026-10-07 (2)/stage-breadth.json", summary);
    await put("data/common/stage-breadth-history.json", [priorStage, { ...market, total: 42 }, { ...market, date: "2026-10-09" }]);
    assert.deepEqual(await repo.read(stagePath), { ...summary, available: true, history: [priorStage, market] });

    const blend = new URLSearchParams("method=blend");
    assert.deepEqual(await repo.read(stagePath, blend), { available: false });
    await put("data/runs/2026-10-07 (2)/stage-breadth-blend.json", summary);
    assert.deepEqual(await repo.read(stagePath, blend), { ...summary, available: true, history: [market] });
    const revisedMarket = { ...market, replicaVersion: 2 };
    const revisedSummary = { ...summary, market: revisedMarket };
    await put("data/runs/2026-10-07 (2)/stage-breadth-ma1040.json", revisedSummary);
    const revisedPrior = { ...priorStage, date: "2026-10-06", replicaVersion: 2 };
    await put("data/common/stage-breadth-ma1040-history.json", [priorStage, revisedPrior]);
    assert.deepEqual(await repo.read(stagePath, new URLSearchParams("method=ma1040")),
      { ...revisedSummary, available: true, history: [revisedPrior, revisedMarket] });
    await assert.rejects(repo.read(stagePath, new URLSearchParams("method=unknown")));
    const comparisonPath = ["runs", "2026-10-07 (2)", "stage-comparison"];
    assert.deepEqual(await repo.read(comparisonPath), { available: false, rows: [] });
    const compared = [{ ticker: "ABC", stage: 2, stockScoutStage: 1 }];
    await put("data/runs/2026-10-07 (2)/stage-comparison.json", compared);
    assert.deepEqual(await repo.read(comparisonPath), { available: true, rows: compared });

    assert.equal((await repo.latest()).date, "2026-10-07 (2)");
    assert.equal((await repo.candidates("2026-10-07%20%282%29"))[0].ticker, "ABC");
    assert.equal((await repo.read(["runs", "2026-10-07 (2)", "candidate", "abc"]) as { row: CandidateRow }).row.ticker, "ABC");
    const chart = await repo.read(["runs", "2026-10-07 (2)", "ohlcv", "ABC"], new URLSearchParams("days=0&interval=w")) as OhlcvBar[];
    assert.deepEqual(chart.map((row) => row.time), ["2026-10-07"]);
    assert.equal(chart[0].volume, 20);
    const etfs = await repo.read(["etfs"]) as { rows: Array<{ ticker: string }> };
    assert.deepEqual(etfs.rows.map((row) => row.ticker), ["SPY"]);
    assert.deepEqual(await repo.read(["runs", "2026-10-07 (2)", "groups"]), { sectors: [], industries: [], available: false });
    const unavailableSwing = await repo.read(["runs", "2026-10-07 (2)", "swing"]);
    assert.deepEqual(unavailableSwing, {
      schemaVersion: "stockscout-swing/v1", sessionDate: "2026-10-07", generatedAt: null,
      available: false, status: "unavailable", universe: { count: 0 },
      coverage: { requested: 0, fresh: 0, stale: 0, missing: 0, insufficientHistory: 0 },
      benchmarks: {}, rows: [],
    });
    const oldHealth = await repo.read(["health"]) as { swingAvailable: boolean; swingCoverage: unknown; releasePolicy: { minimumCandidateFreshPct: number }; workflowStatus: { modules: { etfs: { status: string } } } };
    assert.equal(oldHealth.releasePolicy.minimumCandidateFreshPct, 95);
    assert.equal(oldHealth.workflowStatus.modules.etfs.status, "partial");
    assert.equal(oldHealth.swingAvailable, false);
    assert.equal(oldHealth.swingCoverage, null);
    const swing = {
      schemaVersion: "stockscout-swing/v1", sessionDate: "2026-10-07", generatedAt: "2026-10-08T01:30:00Z",
      universe: { count: 2 }, coverage: { requested: 2, fresh: 1, stale: 1, missing: 0, insufficientHistory: 1 },
      benchmarks: {}, rows: [{ ticker: "NEW", asOf: "2026-10-07", close: 25, quality: { status: "fresh" } }],
    };
    await put("data/runs/2026-10-07 (2)/swing.json", swing);
    assert.deepEqual(await repo.read(["runs", "2026-10-07 (2)", "swing"]), swing);
    const swingHealth = await repo.read(["health"]) as { swingAvailable: boolean; swingCoverage: unknown };
    assert.equal(swingHealth.swingAvailable, true);
    assert.deepEqual(swingHealth.swingCoverage, swing.coverage);
    for (const endpoint of [["settings", "env-keys"], ["scan", "start"], ["automation", "install"], ["runs", "2026-10-06", "candidates"], ["runs", "..%2f..", "candidates"], ["runs", "2026-10-07 (2)", "candidate", "../../.env"]]) {
      await assert.rejects(repo.read(endpoint), SnapshotError);
    }
    await assert.rejects(repo.read(["runs", "2026-10-07 (2)", "ohlcv", "ABC"], new URLSearchParams("interval=hourly")), /Unsupported chart interval/);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("history comparisons and source dates respect the selected session, including ETF detail and extended charts", async () => {
  const root = await mkdtemp(path.join(process.cwd(), "tests/.snapshot-fixture-"));
  const put = async (name: string, value: unknown) => {
    const target = path.join(root, name);
    await mkdir(path.dirname(target), { recursive: true });
    await writeFile(target, JSON.stringify(value));
  };
  try {
    await put("manifest.json", { schemaVersion: "stockscout-desktop-mobile/v1", generatedAt: "2026-10-09T22:00:00Z", sourceCommit: "a".repeat(40), latestRun: "2026-10-09", runs: [{ date: "2026-10-09" }, { date: "2026-10-08" }] });
    for (const day of ["2026-10-08", "2026-10-09"]) {
      await put(`data/runs/${day}/candidates.json`, [candidate("ABC", day.endsWith("09") ? "actionable_now" : "watch")]);
      await put(`data/runs/${day}/details/ABC.json`, { row: candidate("ABC", "watch") });
      await put(`data/runs/${day}/details/ETF.json`, { row: { ...candidate("ETF", "watch"), data_status: "OK" } });
    }
    await put("data/common/scan-history.json", { sessions: [{ date: "2026-10-08", run_id: "2026-10-08", rows: [candidate("ABC", "watch")] }], tracking: { ABC: { first_seen: "2026-10-08", last_seen: "2026-10-09" } } });
    await put("data/common/etfs.json", { rows: [{ ticker: "ETF", last_bar: "2026-07-23", data_status: "stale" }] });
    await put("data/common/yield-curve.json", { curve: [{ as_of: "2026-10-09", tenor: "2Y", yield_pct: 3.7 }], spread_2s10s: [{ time: "2026-10-08", value: -0.4 }, { time: "2026-10-09", value: 0.5 }], as_of: "2026-10-09", status: "fresh" });
    await put("data/runs/2026-10-09/weekly-extended/ABC.json", [bar("2016-10-10", 10, 11), bar("2026-10-09", 11, 12)]);
    const repo = new SnapshotRepository(root);
    assert.equal((await repo.diffContext("2026-10-09")).items[0].status, "promoted");
    assert.equal((await repo.diffContext("2026-10-08")).baseline_available, false);
    await assert.rejects(repo.diffContext("2026-10-08", "2026-10-09"), /earlier/);
    const old = await repo.read(["runs", "2026-10-08", "candidate", "ABC"]) as { tracking: unknown };
    assert.equal(old.tracking, null);
    const extended = await repo.read(["runs", "2026-10-09", "candidate", "ABC"]) as { chart_history: { first_date: string } };
    assert.equal(extended.chart_history.first_date, "2016-10-10");
    const etf = await repo.read(["runs", "2026-10-09", "candidate", "ETF"]) as { row: { data_status: string }; data_quality: { prices: { status: string } } };
    assert.equal(etf.row.data_status, "STALE");
    assert.equal(etf.data_quality.prices.status, "stale");
    const rates = await repo.read(["macro", "yield-curve"], new URLSearchParams("as_of=2026-10-08")) as { curve: unknown[]; spread_2s10s: unknown[]; as_of: unknown };
    assert.equal(rates.curve.length, 0);
    assert.equal(rates.spread_2s10s.length, 1);
    assert.equal(rates.as_of, null);
  } finally { await rm(root, { recursive: true, force: true }); }
});
