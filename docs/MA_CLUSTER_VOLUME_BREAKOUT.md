# MA Cluster Volume Breakout

Daily setup for stocks whose short- and long-term moving averages compress into
a narrow band and price then launches through that band on unusually high
volume.

## Moving averages

- EMA 10
- EMA 20
- SMA 50
- SMA 150
- SMA 200

The detector measures the band on the completed bar immediately before the
possible breakout:

```text
cluster_width_pct = (max(MAs) - min(MAs)) / mean(MAs) * 100
```

Relative volume uses the breakout day's volume divided by the average of the
**prior** 20 sessions. The breakout day is never included in its own baseline.

## Default thresholds

| Field | Default | Meaning |
|---|---:|---|
| `very_tight_cluster_width_pct` | 6.0 | Full tightness score |
| `tight_cluster_width_pct` | 8.0 | Actionable compression ceiling |
| `max_watch_cluster_width_pct` | 12.0 | Wider structures are rejected |
| `min_mas_crossed` | 4 | Minimum MAs crossed by the thrust |
| `min_breakout_rel_volume` | 1.5 | Actionable RVOL20 threshold |
| `strong_breakout_rel_volume` | 2.0 | Strong demand confirmation |
| `min_close_location` | 0.65 | Breakout closes in upper 35% of range |
| `max_breakout_age_bars` | 3 | Follow-through freshness window |
| `max_extension_above_cluster_pct` | 7.0 | Above this, entry is too late |
| `max_actionable_stop_distance_pct` | 8.0 | Maximum actionable structural risk |

## Actionability

- `actionable_now`: width <= 8%, RVOL20 >= 1.5x, strong close, at least four
  MAs crossed, long-term trend not materially falling, breakout held, and
  structural stop <= 8%.
- `near_actionable`: valid fresh breakout with softer confirmation, or a very
  tight pre-breakout cluster sitting near its trigger.
- `watch`: cluster <= 12% but volume, close quality, trend, or risk is not yet
  good enough.
- `extended_too_late`: current price is more than 7% above the pre-breakout
  cluster top.

## Output fields

The setup's `raw_features` include:

- cluster top, bottom and width;
- EMA10, EMA20, SMA50, SMA150 and SMA200 values;
- number of MAs crossed;
- breakout date, age and type;
- breakout OHLC, RVOL20, prior 20-day average volume and close location;
- distance from cluster top and structural stop distance;
- SMA200 and 30-week slopes;
- follow-through and RS-improvement flags.

## Configuration

```yaml
setups:
  ma_cluster_volume_breakout:
    enabled: true
    very_tight_cluster_width_pct: 6.0
    tight_cluster_width_pct: 8.0
    max_watch_cluster_width_pct: 12.0
    min_mas_crossed: 4
    min_breakout_rel_volume: 1.5
    strong_breakout_rel_volume: 2.0
    min_close_location: 0.65
    max_breakout_age_bars: 3
    max_extension_above_cluster_pct: 7.0
    max_actionable_stop_distance_pct: 8.0
```

The detector is deterministic. Market regime remains a separate pipeline score
multiplier, so an `Under Pressure` run will rank the same technical signal more
conservatively without changing the audited raw setup facts.
