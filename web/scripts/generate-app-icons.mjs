// Uses sharp already supplied by Next.js; no extra application dependency.
import sharp from "sharp";
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const source = await readFile(new URL("../public/icons/stockscout.svg", import.meta.url), "utf8");
const maskable = source.replace('rx="112"', 'rx="0"');
for (const size of [192, 512]) {
  await sharp(Buffer.from(source)).resize(size, size).png().toFile(fileURLToPath(new URL(`../public/icons/stockscout-v2-${size}.png`, import.meta.url)));
  await sharp(Buffer.from(maskable)).resize(size, size).png().toFile(fileURLToPath(new URL(`../public/icons/stockscout-v2-maskable-${size}.png`, import.meta.url)));
}
await writeFile(new URL("../src/app/icon.png", import.meta.url), await sharp(Buffer.from(source)).resize(64, 64).png().toBuffer());
await writeFile(new URL("../src/app/apple-icon.png", import.meta.url), await sharp(Buffer.from(maskable)).resize(180, 180).png().toBuffer());
