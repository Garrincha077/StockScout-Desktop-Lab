"""Cross-scan history of the GICS group RS leaderboard.

Each scan appends one row per group (sector and industry) so the Groups view can
plot how a group's relative strength rises and falls over time — the visual
signature of money rotating between sectors/industries. Stored as a single tidy
parquet keyed by (date, level, group); re-running the same date overwrites that
date's rows so the history stays idempotent.

Derived metrics (z-score vs the group's own trailing history, Δrank / Δmedian vs
the previous scan, and a sparkline series) are computed at read time from the raw
history, so they always reflect the full record rather than a frozen snapshot.
"""
from __future__ import annotations

from datetime import date as _date
from datetime import timedelta
from pathlib import Path
from statistics import fmean, pstdev

import pandas as pd

from stock_scout.utils.logging import get_logger

log = get_logger(__name__)

_COLUMNS = ["date", "level", "group", "rank", "count", "median_rs", "mean_rs", "stdev_rs", "max_rs"]


def _rows_from_leaderboard(date: str, groups: dict) -> list[dict]:
    rows: list[dict] = []
    for level_plural, level_key in (("sectors", "sector"), ("industries", "industry")):
        for g in groups.get(level_plural, []) or []:
            if not g.get("group"):
                continue
            rows.append(
                {
                    "date": date,
                    "level": level_key,
                    "group": g.get("group"),
                    "rank": g.get("rank"),
                    "count": g.get("count"),
                    "median_rs": g.get("median_rs"),
                    "mean_rs": g.get("mean_rs"),
                    "stdev_rs": g.get("stdev_rs", 0.0),
                    "max_rs": g.get("max_rs"),
                }
            )
    return rows


def append_group_history(history_path: str | Path, date: str, groups: dict) -> int:
    """Append (or overwrite for an existing date) one row per group. Best-effort:
    a failure here logs and returns 0 — it must never break a scan."""
    rows = _rows_from_leaderboard(str(date), groups)
    if not rows:
        return 0
    path = Path(history_path)
    new_df = pd.DataFrame(rows, columns=_COLUMNS)
    try:
        if path.exists():
            existing = pd.read_parquet(path)
            existing = existing[existing["date"] != str(date)]
            combined = pd.concat([existing, new_df], ignore_index=True)
        else:
            combined = new_df
        combined = combined.sort_values(["level", "date", "rank"]).reset_index(drop=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".parquet.tmp")
        combined.to_parquet(tmp, index=False)
        tmp.replace(path)
        return len(rows)
    except Exception as e:  # noqa: BLE001 — history is best-effort
        log.warning("group_history.append_failed", error=repr(e))
        return 0


def load_group_history(history_path: str | Path, level: str | None = None) -> pd.DataFrame:
    path = Path(history_path)
    if not path.exists():
        return pd.DataFrame(columns=_COLUMNS)
    try:
        df = pd.read_parquet(path)
    except Exception as e:  # noqa: BLE001
        log.warning("group_history.read_failed", error=repr(e))
        return pd.DataFrame(columns=_COLUMNS)
    if level:
        df = df[df["level"] == level]
    return df


def _cutoff(range_key: str, as_of: str) -> str | None:
    """ISO date floor for a timeframe key, or None for 'all scans'."""
    try:
        ref = _date.fromisoformat(as_of)
    except Exception:  # noqa: BLE001
        return None
    rk = (range_key or "").lower()
    if rk in ("", "scan", "all"):
        return None
    if rk == "ytd":
        return _date(ref.year, 1, 1).isoformat()
    days = {"1m": 31, "3m": 92, "6m": 183, "1y": 366}.get(rk)
    if days is None:
        return None
    return (ref - timedelta(days=days)).isoformat()


def build_history_series(
    df: pd.DataFrame,
    level: str,
    range_key: str = "scan",
    top: int | None = None,
) -> dict:
    """Tidy → wide time-series for the multi-line chart.

    Returns ``{"dates": [...], "series": [{"group", "points": [{date, median_rs,
    rank}]}]}`` with groups ordered by their most-recent rank (best first) and
    optionally capped to the top ``top`` groups (used for industries)."""
    if df is None or df.empty:
        return {"dates": [], "series": []}
    df = df[df["level"] == level] if "level" in df.columns else df
    if df.empty:
        return {"dates": [], "series": []}
    as_of = max(df["date"])
    cut = _cutoff(range_key, as_of)
    if cut:
        df = df[df["date"] >= cut]
    if df.empty:
        return {"dates": [], "series": []}
    dates = sorted(df["date"].unique().tolist())
    latest = df[df["date"] == max(df["date"])]
    order = latest.sort_values("rank")["group"].tolist()
    if top:
        order = order[:top]
    series: list[dict] = []
    for g in order:
        gdf = df[df["group"] == g].set_index("date")
        points = []
        for d in dates:
            if d in gdf.index:
                points.append(
                    {
                        "date": d,
                        "median_rs": float(gdf.loc[d, "median_rs"]),
                        "rank": int(gdf.loc[d, "rank"]),
                    }
                )
            else:
                points.append({"date": d, "median_rs": None, "rank": None})
        series.append({"group": g, "points": points})
    return {"dates": dates, "series": series}


def compute_group_deltas(
    df: pd.DataFrame,
    level: str,
    current_date: str,
    lookback: int = 20,
) -> dict[str, dict]:
    """Per-group derived metrics for the current scan: z-score of today's median
    RS vs the group's own trailing history, Δrank / Δmedian vs the previous scan,
    and a trailing sparkline of median RS. Keyed by group name."""
    out: dict[str, dict] = {}
    if df is None or df.empty:
        return out
    df = df[df["level"] == level]
    if df.empty:
        return out
    dates = sorted(df["date"].unique().tolist())
    if current_date not in dates:
        current_date = dates[-1]
    idx = dates.index(current_date)
    prev_date = dates[idx - 1] if idx > 0 else None
    cur = df[df["date"] == current_date].set_index("group")
    prev = df[df["date"] == prev_date].set_index("group") if prev_date else None
    for g, row in cur.iterrows():
        hist = (
            df[(df["group"] == g) & (df["date"] <= current_date)]
            .sort_values("date")
            .tail(lookback)
        )
        med_series = [float(x) for x in hist["median_rs"].tolist()]
        zscore = None
        if len(med_series) >= 3:
            mu = fmean(med_series)
            sd = pstdev(med_series)
            zscore = round((float(row["median_rs"]) - mu) / sd, 2) if sd > 1e-9 else 0.0
        delta_rank = None
        delta_median = None
        if prev is not None and g in prev.index:
            delta_rank = int(prev.loc[g, "rank"]) - int(row["rank"])  # +ve = moved up
            delta_median = round(float(row["median_rs"]) - float(prev.loc[g, "median_rs"]), 1)
        out[str(g)] = {
            "zscore": zscore,
            "delta_rank": delta_rank,
            "delta_median": delta_median,
            "spark": [round(x, 1) for x in med_series],
        }
    return out
