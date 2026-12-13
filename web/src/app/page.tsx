import { redirect } from "next/navigation";
import { snapshotRepository } from "@/lib/snapshot-server";
import { runHref } from "@/lib/runs";

export const dynamic = "force-dynamic";

export default async function Home() {
  try {
    const { date } = await snapshotRepository.latest();
    redirect(runHref(date, "/dashboard"));
  } catch (err) {
    if (err instanceof Error && err.message.startsWith("NEXT_REDIRECT")) {
      throw err;
    }
    return (
      <main className="p-8">
        <h1 className="text-xl font-medium mb-2">Scout</h1>
        <p className="text-[var(--fg-muted)] text-sm">
          A completed scan has not been bundled with this preview yet.
          Publish a finished desktop snapshot to make its screens and charts available here.
        </p>
      </main>
    );
  }
}
