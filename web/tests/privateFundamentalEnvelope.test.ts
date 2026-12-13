import test from "node:test";
import assert from "node:assert/strict";
import { createHash, randomBytes } from "node:crypto";
import { encryptFundamentals, decryptFundamentals, authorizedPrivateAccess } from "../src/lib/privateFundamentalEnvelope.ts";
import { chartRequest } from "../src/lib/chartRequestQueue.ts";
import { createWorkspaceBackup, validateWorkspaceEntry, workspaceKeyAllowed } from "../src/lib/personalWorkspace.ts";
test("only the owner bearer key authenticates; provider credentials are irrelevant", () => {
  const hash = createHash("sha256").update("owner-access").digest("hex");
  assert.equal(authorizedPrivateAccess("Bearer owner-access", hash), true);
  assert.equal(authorizedPrivateAccess(null, hash), false);
  assert.equal(authorizedPrivateAccess("Bearer wrong", hash), false);
  assert.equal(authorizedPrivateAccess("Bearer owner-access", undefined), false);
});
test("financial package is encrypted, authenticated, and randomized", () => {
  const key = randomBytes(32).toString("base64");
  const financial = { schemaVersion: "stockscout-fundamentals/v2", rows: [{ ticker: "SECRETCO", pe: 17 }] };
  const a = encryptFundamentals(financial, key), b = encryptFundamentals(financial, key);
  assert.notEqual(a.data, b.data); assert.ok(!JSON.stringify(a).includes("SECRETCO"));
  assert.deepEqual(decryptFundamentals(JSON.stringify(a), key), financial);
  assert.throws(() => decryptFundamentals(JSON.stringify(a), randomBytes(32).toString("base64")));
  assert.throws(() => decryptFundamentals(JSON.stringify({ ...a, tag: randomBytes(16).toString("base64") }), key));
});
test("grid preferences migrate into backup, owner key never does", () => {
  assert.equal(workspaceKeyAllowed("scout:private-access:v1"), false);
  assert.equal(validateWorkspaceEntry("scout:gallery:range", JSON.stringify("5y")), true);
  assert.equal(validateWorkspaceEntry("scout:grid:screener:position", JSON.stringify({ signature: "2026-10-09:AAPL", page: 1, top: 120 })), true);
  assert.equal(validateWorkspaceEntry("scout:grid:screener:position", JSON.stringify({ signature: "x", page: -1, top: 120 })), false);
  const records = new Map([["scout:private-access:v1", '"owner-access"'], ["scout:grid:screener:layout", '"grid"']]);
  const backup = createWorkspaceBackup({ length: records.size, key: i => [...records.keys()][i] ?? null, getItem: k => records.get(k) ?? null, setItem: (k,v) => { records.set(k,v); }, removeItem: k => { records.delete(k); } });
  assert.deepEqual(Object.keys(backup.entries), ["scout:grid:screener:layout"]);
});
test("chart queue holds four requests across parallel grids and releases failed reads", async () => {
  let active = 0, max = 0;
  const calls = Array.from({ length: 15 }, (_, i) => chartRequest(async () => {
    active++; max = Math.max(max, active);
    await new Promise(resolve => setTimeout(resolve, 5)); active--;
    if (i === 2) throw new Error("source unavailable");
    return i;
  }));
  const results = await Promise.allSettled(calls);
  assert.equal(max, 4); assert.equal(results.filter(r => r.status === "rejected").length, 1);
  assert.equal(await chartRequest(async () => 42), 42);
});
