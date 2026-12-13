import { SnapshotError, snapshotRepository } from "@/lib/snapshot-server";
import { gzipSync } from "node:zlib";
import { readPrivateFundamentals } from "@/lib/privateFundamentalServer";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const headers = { "Cache-Control": "private, no-store", "X-StockScout-Mode": "snapshot-read-only" };

export async function GET(request: Request, context: { params: Promise<{ path: string[] }> }) {
  try {
    const { path } = await context.params;
    const data = path[0] === "private" ? await readPrivateFundamentals(request, path) : await snapshotRepository.read(path, new URL(request.url).searchParams);
    const body = JSON.stringify(data);
    // The full screener exceeds the platform's response size limit as plain
    // JSON. Browser fetch transparently decodes this lossless gzip response.
    if (Buffer.byteLength(body) > 2_000_000) {
      return new Response(new Uint8Array(gzipSync(body)), {
        headers: { ...headers, "Content-Type": "application/json", "Content-Encoding": "gzip", Vary: "Accept-Encoding" },
      });
    }
    return new Response(body, { headers: { ...headers, "Content-Type": "application/json" } });
  } catch (error) {
    const status = error instanceof SnapshotError ? error.status : 503;
    const detail = error instanceof SnapshotError ? error.message : "The published snapshot is unavailable";
    return Response.json({ detail }, { status, headers });
  }
}

function readOnly() {
  return Response.json({ detail: "Published snapshots are read-only. This action is available only in the original desktop application." }, { status: 405, headers: { ...headers, Allow: "GET, HEAD, OPTIONS" } });
}

export const POST = readOnly;
export const PUT = readOnly;
export const PATCH = readOnly;
export const DELETE = readOnly;

export function OPTIONS() {
  return new Response(null, { status: 204, headers: { ...headers, Allow: "GET, HEAD, OPTIONS" } });
}
