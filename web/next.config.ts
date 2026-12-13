import type { NextConfig } from "next";
import path from "node:path";

const nextConfig: NextConfig = {
  // Repeated snapshot builds must compile the current CSS and client controls.
  // A restored Turbopack disk cache served older CSS under a new build commit.
  experimental: { turbopackFileSystemCacheForBuild: false },
  // Only the read-only API needs charts, candidate data and the encrypted
  // fundamentals envelope. Page renderers only read the small run manifest.
  outputFileTracingIncludes: {
    "/*": ["./snapshot-data/manifest.json", "./snapshot-data/manifest.json.gz"],
    "/api/**": ["./snapshot-data/**/*"],
  },
  outputFileTracingExcludes: {
    "/": ["./snapshot-data/data/**/*", "./snapshot-data/private/**/*"],
    "/runs/**": ["./snapshot-data/data/**/*", "./snapshot-data/private/**/*"],
  },
  turbopack: {
    root: path.resolve(__dirname),
  },
};

export default nextConfig;
