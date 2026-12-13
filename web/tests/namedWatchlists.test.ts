/**
 * Unit tests for the pure named-watchlist helpers (migration + CRUD).
 * Run with: node --test tests/
 */
import { test } from "node:test";
import assert from "node:assert/strict";

import {
  parseLists,
  parseLegacy,
  migrate,
  renameList,
  removeList,
  toggleTickerIn,
  resolveActiveId,
  type NamedWatchlist,
} from "../src/lib/namedWatchlists.ts";

function lists(): NamedWatchlist[] {
  return [
    { id: "a", name: "Core", tickers: ["AAPL", "MSFT"] },
    { id: "b", name: "Spec", tickers: ["TSLA"] },
  ];
}

test("parseLists: bad input is empty, tickers uppercased + deduped", () => {
  assert.deepEqual(parseLists(null), []);
  assert.deepEqual(parseLists("not json"), []);
  assert.deepEqual(parseLists("{}"), []);
  const out = parseLists(JSON.stringify([{ id: "x", name: "L", tickers: ["aapl", "AAPL", "msft"] }]));
  assert.equal(out.length, 1);
  assert.deepEqual(out[0].tickers, ["AAPL", "MSFT"]);
});

test("parseLegacy: flat array uppercased + deduped", () => {
  assert.deepEqual(parseLegacy(JSON.stringify(["aapl", "AAPL", "nvda"])), ["AAPL", "NVDA"]);
  assert.deepEqual(parseLegacy(null), []);
});

test("migrate: seeds a default list from legacy only when empty", () => {
  const migrated = migrate([], JSON.stringify(["aapl", "nvda"]));
  assert.equal(migrated.length, 1);
  assert.equal(migrated[0].name, "My Watchlist");
  assert.deepEqual(migrated[0].tickers, ["AAPL", "NVDA"]);
  // idempotent when lists already exist
  const existing = lists();
  assert.equal(migrate(existing, JSON.stringify(["X"])), existing);
  // nothing to migrate
  assert.deepEqual(migrate([], null), []);
});

test("renameList: trims, ignores empty, leaves others", () => {
  const out = renameList(lists(), "a", "  Leaders ");
  assert.equal(out[0].name, "Leaders");
  assert.equal(out[1].name, "Spec");
  assert.equal(renameList(lists(), "a", "   ")[0].name, "Core");
});

test("removeList: drops by id", () => {
  const out = removeList(lists(), "a");
  assert.deepEqual(out.map((l) => l.id), ["b"]);
});

test("toggleTickerIn: adds (prepend) / removes in the target list only", () => {
  const added = toggleTickerIn(lists(), "b", "nvda");
  assert.deepEqual(added.find((l) => l.id === "b")!.tickers, ["NVDA", "TSLA"]);
  assert.deepEqual(added.find((l) => l.id === "a")!.tickers, ["AAPL", "MSFT"]);
  const removed = toggleTickerIn(added, "b", "TSLA");
  assert.deepEqual(removed.find((l) => l.id === "b")!.tickers, ["NVDA"]);
});

test("resolveActiveId: stored if valid, else first, else null", () => {
  assert.equal(resolveActiveId(lists(), "b"), "b");
  assert.equal(resolveActiveId(lists(), "missing"), "a");
  assert.equal(resolveActiveId(lists(), null), "a");
  assert.equal(resolveActiveId([], "b"), null);
});
