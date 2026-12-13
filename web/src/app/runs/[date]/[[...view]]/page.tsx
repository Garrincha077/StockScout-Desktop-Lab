import { notFound } from "next/navigation";
import { CandidatesView } from "@/components/CandidatesView";
import { DashboardView } from "@/components/DashboardView";
import { AccumulationView } from "@/components/AccumulationView";
import { AlertsView } from "@/components/AlertsView";
import { CrashBasesView } from "@/components/CrashBasesView";
import { EtfsView } from "@/components/EtfsView";
import { GroupsView } from "@/components/GroupsView";
import { HelpView } from "@/components/HelpView";
import { IPOsView } from "@/components/IPOsView";
import { LaunchSetupsView } from "@/components/LaunchSetupsView";
import { MacroView } from "@/components/MacroView";
import { StagesView } from "@/components/StagesView";
import { SwingTradeView } from "@/components/SwingTradeView";
import { WatchlistView } from "@/components/WatchlistView";
import { TickerDetail } from "@/components/TickerDetail";
import { validTicker } from "@/lib/personalReview";
import { decodeRunId } from "@/lib/runs";

// One dynamic page keeps every existing URL within the hosting function limit.
export default async function RunPage({ params }: { params: Promise<{ date: string; view?: string[] }> }) {
  const { date: rawDate, view = [] } = await params;
  const date = decodeRunId(rawDate);
  if (view.length > 1) notFound();
  switch (view[0] ?? "") {
    case "": return <CandidatesView date={date} />;
    case "dashboard": return <DashboardView date={date} />;
    case "accumulation": return <AccumulationView date={date} />;
    case "alerts": return <AlertsView date={date} />;
    case "crash-bases": return <CrashBasesView date={date} />;
    case "etfs": return <EtfsView date={date} />;
    case "groups": return <GroupsView date={date} />;
    case "help": return <HelpView date={date} />;
    case "ipos": return <IPOsView date={date} />;
    case "launch": return <LaunchSetupsView date={date} />;
    case "macro": return <MacroView date={date} />;
    case "stages": return <StagesView date={date} />;
    case "swing-trade": return <SwingTradeView date={date} />;
    case "watchlist": return <WatchlistView date={date} />;
    default: {
      const ticker = view[0].toUpperCase();
      if (!validTicker(ticker)) notFound();
      return <TickerDetail date={date} ticker={ticker} />;
    }
  }
}
