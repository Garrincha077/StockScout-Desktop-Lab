import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import manifest from "../src/app/manifest.ts";

test("Android installation has a stable identity, latest-session launch and real 192/512 PNG icons", async () => {
  const app = manifest();
  assert.equal(app.id, "/");
  assert.equal(app.start_url, "/");
  assert.equal(app.scope, "/");
  assert.equal(app.display, "standalone");
  assert.equal(app.prefer_related_applications, false);
  for (const purpose of ["any", "maskable"]) {
    for (const pixels of [192, 512]) {
      const icon = app.icons?.find(item => item.purpose === purpose && item.sizes === `${pixels}x${pixels}`);
      assert.ok(icon, `${purpose} ${pixels}px icon is present`);
      const png = await readFile(new URL(`../public${icon.src}`, import.meta.url));
      assert.deepEqual([...png.subarray(0, 8)], [137, 80, 78, 71, 13, 10, 26, 10]);
      assert.equal(png.readUInt32BE(16), pixels);
      assert.equal(png.readUInt32BE(20), pixels);
    }
  }
});
