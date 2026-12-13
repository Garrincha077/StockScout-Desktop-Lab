import { createCipheriv, createDecipheriv, createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { gzipSync, gunzipSync } from "node:zlib";

const AAD = Buffer.from("stockscout-private-fundamentals/v2");
function keyBytes(secret: string) {
  const key = Buffer.from(secret, "base64");
  if (key.length !== 32) throw new Error("Private data key unavailable");
  return key;
}
export function authorizedPrivateAccess(header: string | null, expectedHash: string | undefined): boolean {
  if (!expectedHash || !/^[a-f0-9]{64}$/.test(expectedHash) || !header?.startsWith("Bearer ") || header.length > 512) return false;
  const actual = createHash("sha256").update(header.slice(7)).digest();
  return timingSafeEqual(actual, Buffer.from(expectedHash, "hex"));
}
export function encryptFundamentals(value: unknown, secret: string) {
  const nonce = randomBytes(12);
  const cipher = createCipheriv("aes-256-gcm", keyBytes(secret), nonce);
  cipher.setAAD(AAD);
  const data = Buffer.concat([cipher.update(gzipSync(JSON.stringify(value))), cipher.final()]);
  return { version: 2, nonce: nonce.toString("base64"), tag: cipher.getAuthTag().toString("base64"), data: data.toString("base64") };
}
export function decryptFundamentals(raw: string, secret: string): unknown {
  if (raw.length > 25_000_000) throw new Error("Private package too large");
  const e = JSON.parse(raw);
  if (e.version !== 2) throw new Error("Private package version unavailable");
  const decipher = createDecipheriv("aes-256-gcm", keyBytes(secret), Buffer.from(e.nonce, "base64"));
  decipher.setAAD(AAD); decipher.setAuthTag(Buffer.from(e.tag, "base64"));
  const packed = Buffer.concat([decipher.update(Buffer.from(e.data, "base64")), decipher.final()]);
  return JSON.parse(gunzipSync(packed, { maxOutputLength: 60_000_000 }).toString("utf8"));
}
