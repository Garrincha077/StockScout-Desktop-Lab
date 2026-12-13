import type { TradePlan, TradeStatus } from "@/lib/types";
import { TRADE_STATUS_META, tradeReasonLabel, tradeStatusLabel } from "@/lib/tradePlan";
import { Badge, type Variant } from "./Badge";

const TONE_VARIANT: Record<string, Variant> = {
  green: "green",
  blue: "blue",
  yellow: "yellow",
  red: "red",
  neutral: "neutral",
};

export function TradeStatusBadge({
  tradePlan,
  status,
  compact = false,
  size = "sm",
}: {
  tradePlan?: TradePlan | null;
  status?: TradeStatus;
  compact?: boolean;
  size?: "sm" | "md";
}) {
  const resolved = status ?? tradePlan?.status ?? "insufficient_data";
  const meta = TRADE_STATUS_META[resolved];
  const title = tradePlan
    ? `${meta.label}. ${tradePlan.reason_codes.map(tradeReasonLabel).join(" ") || "Nema dodatnog razloga."}`
    : "Trade plan nije dostupan za ovaj zapis.";

  return (
    <Badge variant={TONE_VARIANT[meta.tone]} size={size} title={title}>
      {tradeStatusLabel(resolved, compact)}
    </Badge>
  );
}
