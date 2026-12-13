from __future__ import annotations

from pathlib import Path

path = Path(__file__).resolve().parents[1] / "web" / "src" / "lib" / "types.ts"
text = path.read_text(encoding="utf-8")
fields = (
    "ma_cluster_score",
    "ma_cluster_phase",
    "ma_cluster_width_pct",
    "ma_cluster_top",
    "ma_cluster_bottom",
    "ma_cluster_mas_crossed",
    "ma_cluster_breakout_rel_volume_20d",
    "ma_cluster_breakout_close_location",
    "ma_cluster_breakout_age_bars",
    "ma_cluster_distance_from_top_pct",
    "ma_cluster_structural_stop_distance_pct",
    "ma_cluster_sma200_slope_pct",
    "ma_cluster_weekly_30w_slope_pct",
    "ma_cluster_held_above",
)
for field in fields:
    text = text.replace(f"  {field}: ", f"  {field}?: ")
path.write_text(text, encoding="utf-8")
