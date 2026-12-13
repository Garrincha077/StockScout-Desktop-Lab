import type { MAClusterResearchProfile } from "@/lib/types";
import { archetypeLabel } from "@/lib/maClusterResearch";
import { Badge } from "./Badge";
import { Card, CardHeader } from "./ui/Card";

const COMPONENT_LABELS: Record<string, string> = {
  pattern_risk_pct: "Pattern risk ≤ 8.06%",
  ma_width_pct: "MA width ≤ 5.21%",
  distance_to_prior_52w_high_pct: "Below prior high ≤ −9.42%",
  signal_range_atr20: "Signal range ≤ 1.66 ATR",
  signal_volume_ratio_50: "Signal volume ratio ≤ 1.47",
  prior_up_volume_share_20: "Prior up-volume share ≥ 50.5%",
};

export function MAClusterResearchCard({ profile }: { profile?: MAClusterResearchProfile | null }) {
  return (
    <Card>
      <CardHeader title="Preferred MA Research Fit" />
      <div className="space-y-3 p-4 text-xs">
        <div className="rounded border border-[var(--yellow)]/40 bg-[var(--surface-1)] p-2 text-[var(--fg-muted)]">
          Experimental preference fit — not a win probability, confirmed edge, or sizing input.
        </div>
        {!profile || profile.score == null || profile.points == null ? (
          <p className="text-[var(--fg-faint)]">Research score nije dostupan za ovaj scan.</p>
        ) : (
          <>
            <div className="flex items-center justify-between gap-3">
              <div>
                <div className="text-2xl font-semibold tnum">{profile.score.toFixed(1)}</div>
                <div className="text-[var(--fg-faint)]">{profile.points}/6 · {profile.timeframe}</div>
              </div>
              <Badge variant="neutral" title={`Morphology confidence ${profile.archetype_confidence ?? 0}%`}>
                {archetypeLabel(profile.archetype)}
              </Badge>
            </div>
            <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
              {Object.entries(COMPONENT_LABELS).map(([key, label]) => {
                const passed = profile.components[key];
                return (
                  <div key={key} className="flex items-center gap-2 rounded border border-[var(--border)] px-2 py-1.5">
                    <span style={{ color: passed === true ? "var(--green)" : passed === false ? "var(--red)" : "var(--fg-faint)" }}>
                      {passed === true ? "✓" : passed === false ? "×" : "–"}
                    </span>
                    <span className="text-[var(--fg-muted)]">{label}</span>
                  </div>
                );
              })}
            </div>
            {profile.warnings.length > 0 && (
              <div className="text-[var(--yellow)]">{profile.warnings.map((warning) => warning.replace(/_/g, " ")).join(" · ")}</div>
            )}
          </>
        )}
      </div>
    </Card>
  );
}
