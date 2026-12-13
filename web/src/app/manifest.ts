import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "StockScout",
    short_name: "StockScout",
    description: "Weekly bases, Swing Trade and daily timing from completed market sessions.",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#080a0e",
    theme_color: "#080a0e",
    prefer_related_applications: false,
    icons: [
      { src: "/icons/stockscout-v2-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icons/stockscout-v2-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icons/stockscout-v2-maskable-192.png", sizes: "192x192", type: "image/png", purpose: "maskable" },
      { src: "/icons/stockscout-v2-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
