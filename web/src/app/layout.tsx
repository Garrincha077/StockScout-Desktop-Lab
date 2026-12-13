import type { Metadata, Viewport } from "next";
import Providers from "./providers";
import "./globals.css";

export const metadata: Metadata = {
  title: "StockScout · Weekly Bases",
  description: "Early weekly bases, daily timing and private review notes from completed market sessions.",
  applicationName: "StockScout",
  appleWebApp: { capable: true, title: "StockScout", statusBarStyle: "default" },
};

export const viewport: Viewport = { themeColor: "#080a0e", colorScheme: "dark" };

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="h-full antialiased" suppressHydrationWarning>
      <body className="min-h-full flex flex-col" suppressHydrationWarning>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
