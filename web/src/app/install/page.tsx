import type { Metadata } from "next";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { PwaInstallCard } from "@/components/PwaInstall";

export const metadata: Metadata = { title: "Instaliraj StockScout", description: "Instaliraj StockScout kao Android web aplikaciju iz Chromea." };

export default function InstallPage() {
  return <main lang="hr" className="mx-auto min-h-dvh w-full max-w-xl space-y-5 px-4 py-5 pb-[max(24px,env(safe-area-inset-bottom))] sm:py-10">
    <Link href="/" prefetch={false} className="inline-flex min-h-11 items-center gap-2 text-sm text-[var(--fg-muted)]"><ArrowLeft className="h-4 w-4" />Natrag na pregled</Link>
    <PwaInstallCard />
  </main>;
}
