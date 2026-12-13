import { test } from "node:test";
import assert from "node:assert/strict";
import { watchlistsApi } from "../src/lib/namedWatchlists.ts";
import { drawingsApi } from "../src/lib/drawings.ts";

test("preview watchlists and drawings persist locally without a network write", async () => {
  const values = new Map<string, string>();
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, "window");
  const previousFetch = globalThis.fetch;
  Object.defineProperty(globalThis, "window", { configurable: true, value: {
    localStorage: { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => values.set(key, value), removeItem: (key: string) => values.delete(key) },
  } });
  globalThis.fetch = () => { throw new Error("Preview preferences must not use the network"); };
  try {
    const list = await watchlistsApi.create("Early bases");
    await watchlistsApi.addTickers(list.id, ["pfe", "PFE", "VKTX"]);
    await watchlistsApi.patchItem(list.id, "PFE", { note: "Review weekly support", tags: ["base"] });
    await watchlistsApi.patch(list.id, { name: "Weekly research", active: true });
    const restored = await watchlistsApi.get();
    assert.equal(restored.active_id, list.id);
    assert.equal(restored.lists[0].name, "Weekly research");
    assert.deepEqual(restored.lists[0].tickers, ["VKTX", "PFE"]);
    assert.equal(restored.lists[0].items?.find(item => item.ticker === "PFE")?.note, "Review weekly support");
    const drawing = await drawingsApi.save({ ticker: "PFE", type: "horizontal", points: [{ time: "2026-08-31", price: 25 }] });
    await drawingsApi.patch(drawing.id!, { style: { color: "#ffcc00", width: 2 }, locked: true });
    const reloaded = await drawingsApi.list("pfe");
    assert.equal(reloaded[0].locked, true);
    assert.equal(reloaded[0].points[0].price, 25);
    assert.equal(reloaded[0].style?.color, "#ffcc00");
    assert.deepEqual(await drawingsApi.list("VKTX"), []);
    await drawingsApi.remove(drawing.id!);
    await watchlistsApi.removeTicker(list.id, "PFE");
    assert.deepEqual((await watchlistsApi.get()).lists[0].tickers, ["VKTX"]);
    await watchlistsApi.remove(list.id);
    assert.deepEqual((await watchlistsApi.get()).lists, []);
    assert.deepEqual(await drawingsApi.list(), []);
    assert.ok([...values.keys()].every(key => key.startsWith("scout:mobile-preview:")));
  } finally {
    globalThis.fetch = previousFetch;
    if (previousWindow) Object.defineProperty(globalThis, "window", previousWindow);
    else Reflect.deleteProperty(globalThis, "window");
  }
});
