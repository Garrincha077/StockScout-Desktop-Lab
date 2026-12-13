import { test } from "node:test";
import assert from "node:assert/strict";
import { checkBrowserConditions, LAST_CHECK_KEY, conditionInputFingerprint } from "../src/lib/browserConditionChecks.ts";
import { CONDITION_KEY, CONDITION_EVENTS_KEY, emptyConditions } from "../src/lib/localConditions.ts";
import type { ConditionReader } from "../src/lib/conditionRunner.ts";

test("browser checks deduplicate two simultaneous opens, retry edits and reconcile corrected snapshots without API writes", async () => {
  const values = new Map<string, string>();
  const globals = ["window", "localStorage", "navigator"].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)] as const);
  const storage = { getItem: (k: string) => values.get(k) ?? null, setItem: (k: string, v: string) => { values.set(k, v); }, removeItem: (k: string) => { values.delete(k); } };
  const emitted: string[] = [];
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: storage });
  Object.defineProperty(globalThis, "window", { configurable: true, value: { localStorage: storage, dispatchEvent: (e: Event) => { emitted.push(e.type); } } });
  let lockTail: Promise<unknown> = Promise.resolve();
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: { locks: { request: (_name: string, work: () => Promise<unknown>) => { const result = lockTail.then(work); lockTail = result.catch(() => null); return result; } } } });
  const oldFetch = globalThis.fetch;
  globalThis.fetch = () => { throw new Error("Injected readonly reader must prevent all API writes"); };
  try {
    const store = emptyConditions();
    store.price = [{ id: "p", ticker: "ABC", operator: "greater_than", price: 10, enabled: true }];
    storage.setItem(CONDITION_KEY, JSON.stringify(store));
    let requests = 0, close = 12, editOnNext = false;
    const reader: ConditionReader = { candidates: async () => [], excluded: async () => [], runStats: async () => ({ previousTradingSession: "2026-10-08" }), ohlcv: async () => {
      requests++;
      if (editOnNext) { editOnNext = false; store.price[0].price = 20; storage.setItem(CONDITION_KEY, JSON.stringify(store)); }
      return [{ time: "2026-10-09", open: close, close, high: close + 1, low: close - 1, volume: 10 }];
    } };
    await Promise.all([checkBrowserConditions("2026-10-09", "snapshot-1", false, reader), checkBrowserConditions("2026-10-09", "snapshot-1", false, reader)]);
    assert.equal(requests, 1);
    assert.equal(JSON.parse(storage.getItem(CONDITION_EVENTS_KEY)!).length, 1);
    const firedAt = JSON.parse(storage.getItem(CONDITION_EVENTS_KEY)!)[0].fired_at;
    await checkBrowserConditions("2026-10-09", "snapshot-1", true, reader);
    assert.equal(JSON.parse(storage.getItem(CONDITION_EVENTS_KEY)!)[0].fired_at, firedAt);
    close = 9;
    await checkBrowserConditions("2026-10-09", "snapshot-corrected", false, reader);
    assert.deepEqual(JSON.parse(storage.getItem(CONDITION_EVENTS_KEY)!), []);
    close = 12; editOnNext = true;
    const before = requests;
    const checked = await checkBrowserConditions("2026-10-09", "snapshot-edited", false, reader);
    assert.equal(requests, before + 2);
    assert.equal(checked?.checks[0].status, "not_met");
    assert.equal(checked?.checks[0].level, 20);
    assert.equal(JSON.parse(storage.getItem(LAST_CHECK_KEY)!).signature, checked?.signature);
    const fingerprint = conditionInputFingerprint();
    storage.setItem(CONDITION_EVENTS_KEY, "[]");
    assert.equal(conditionInputFingerprint(), fingerprint, "own history writes cannot retrigger health polling");
    assert.ok(emitted.length > 0);
    storage.setItem(CONDITION_KEY, "{broken");
    await assert.rejects(checkBrowserConditions("2026-10-09", "bad-input", false, reader));
    assert.equal(storage.getItem(CONDITION_KEY), "{broken", "failed check cannot overwrite personal rules");
    storage.setItem(CONDITION_KEY, JSON.stringify(store));
    Object.defineProperty(globalThis, "navigator", { configurable: true, value: {} });
    storage.setItem("scout:conditions:check-lease:v1", JSON.stringify({ token: "other-tab", expires: Date.now() + 60_000 }));
    const beforeLease = requests;
    assert.equal(await checkBrowserConditions("2026-10-09", "leased", false, reader), null);
    assert.equal(requests, beforeLease, "another tab's active lease suppresses duplicate reads");
    storage.setItem("scout:conditions:check-lease:v1", JSON.stringify({ token: "expired-tab", expires: Date.now() - 1 }));
    assert.ok(await checkBrowserConditions("2026-10-09", "expired-lease", false, reader));
    assert.equal(storage.getItem("scout:conditions:check-lease:v1"), null);
    const originalWrite = storage.setItem;
    storage.setItem = (key: string, value: string) => { if (key === LAST_CHECK_KEY) throw new Error("storage full"); originalWrite(key, value); };
    await assert.rejects(checkBrowserConditions("2026-10-09", "storage-failure", true, reader), /storage full/);
    assert.equal(storage.getItem(CONDITION_KEY), JSON.stringify(store), "save failure preserves rules");
  } finally {
    globalThis.fetch = oldFetch;
    for (const [key, descriptor] of globals) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else Reflect.deleteProperty(globalThis, key); }
  }
});
