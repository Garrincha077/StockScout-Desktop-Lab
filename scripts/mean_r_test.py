"""The one test: rank the Stage 2 arms on mean R, not on excess return.

Pre-registered in `docs/prereg/2026-08-01-the-objective.md`, including the
baseline choice and the predictions, both committed before this ran.

`excess` assumes equal-dollar positions, which is not what a Weinstein trader
or this app's own `RiskRewardCalculator` does. `excess / risk` credits a name
with its full forward return *and* a large position for having a tight stop,
without ever checking whether that stop was hit. R is the term both were
missing: a stop-out pays -1, whatever the price did afterwards.

    R    = -1                              if min(path[:horizon]) <= 1 - risk
         = (path[horizon] - 1) / risk      otherwise
    risk = clamp(1 - sma_30w/entry, 1%, 25%)

Exit and stop both come from the path. Never one from the path and the other
from the cache's `fwd`: for 29 basis-seam tickers - dividend payers, ADRs and
spin-offs - those are different series, and the mixture is a third thing.

The baseline is every *eligible* name that date, eligible meaning the 30-week
average sits below the entry so the stop exists at all. On the held-out block
the 30-week line is at or above the entry for 42.6% of records - 5.1% of Stage
2 but 79.5% of Stage 4 - and giving those a floored 1% stop would score them
-1 by construction. Ranking against that baseline would look good for almost
any selection.

    python scripts/mean_r_test.py
"""
from __future__ import annotations

import contextlib
import gzip
import io
import json
import sys
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from statistics import median
from typing import Any

if sys.platform == "win32":
    with contextlib.suppress(AttributeError, io.UnsupportedOperation):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from stock_scout.backtest.exits import HORIZON_BARS  # noqa: E402
from stock_scout.backtest.signal_cache import read_cache  # noqa: E402

CACHE = REPO / "reports_benchmark" / "deep_2026"
IS_WINDOWS = ("n1", "n2")
OOS_WINDOWS = ("n3",)
HORIZONS = ("3m", "6m")
PORTFOLIO_SIZES = (10, 25, 50, 100)

# Inherited from scripts/stage2_ranking_grid.py, unchanged.
RISK_FLOOR_PCT = 3.0
NEAR_LINE_MAX_EXT = 5.0
ACTIONABILITY_POINTS = {"actionable_now": 100.0, "near_actionable": 70.0, "forming": 40.0}
BLEND = {"score": 0.35, "rs_rating": 0.30, "setup_quality": 0.25, "actionability": 0.10}

# The objective's own bounds, from scoring/risk_levels.clamp_invalidation.
MIN_RISK = 0.01
MAX_RISK = 0.25


def _ext(r: dict[str, Any]) -> float | None:
    w = (r.get("setup_raw_features") or {}).get("weinstein") or {}
    v = w.get("distance_to_30w_sma_pct")
    return float(v) if v is not None else None


def _blend(r: dict[str, Any]) -> float:
    return (
        BLEND["score"] * float(r.get("score") or 0.0)
        + BLEND["rs_rating"] * float(r.get("rs_rating") or 0.0)
        + BLEND["setup_quality"] * float(r.get("setup_quality") or 0.0)
        + BLEND["actionability"] * ACTIONABILITY_POINTS.get(str(r.get("actionability") or ""), 0.0)
    )


def _rs(r: dict[str, Any]) -> float:
    return float(r.get("rs_rating") or 0.0)


def _near_line(r: dict[str, Any]) -> bool:
    e = _ext(r)
    return e is not None and 0.0 <= e <= NEAR_LINE_MAX_EXT


def _weinstein(r: dict[str, Any]) -> bool:
    return "weinstein" in (r.get("triggered_setups") or [])


ARMS: dict[str, tuple[Callable, Callable | None]] = {
    "incumbent": (_blend, None),
    "rs": (_rs, None),
    "weinstein-rs": (_rs, _weinstein),
    "near-line": (_rs, _near_line),
    "near-line-blend": (_blend, _near_line),
    "weinstein-near-line": (_rs, lambda r: _weinstein(r) and _near_line(r)),
}


def r_multiple(
    path: list[float], risk: float, bars: int, *, realistic_stop: bool = False
) -> float | None:
    """-1 if the stop was touched first, otherwise return over risk.

    `realistic_stop` replaces the idealised -1 with what the breaching close
    actually pays. The pre-registration specified -1 and that stays the headline,
    but -1 assumes you get filled at the stop, and you do not: measured on the
    held-out block, **99.9% of stopped-out positions realise worse than -1**,
    median -1.12 and mean -1.29. Since the arms differ enormously in how often
    they stop out - 25% for the incumbent against 74% for `near-line` - that
    optimism is not shared evenly, so it has to be priced before any arm is
    believed.
    """
    if risk <= 0 or len(path) < bars:
        return None
    stop = 1.0 - risk
    if min(path[:bars]) <= stop:
        if not realistic_stop:
            return -1.0
        for v in path[:bars]:
            if v <= stop:
                return (v - 1.0) / risk
    return (path[bars - 1] - 1.0) / risk


def load(window: str) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    """Return (stage2 rows by date, eligible baseline rows by date)."""
    with gzip.open(CACHE / f"{window}.paths.json.gz", "rt", encoding="utf-8") as fh:
        payload = json.load(fh)
    paths, entries = payload["paths"], payload["entries"]
    recs = read_cache(CACHE / f"{window}.json.gz", keep_raw_features={"setup_raw_features"})["records"]

    picks: dict[str, list[dict]] = defaultdict(list)
    base: dict[str, list[dict]] = defaultdict(list)
    for r in recs:
        key = f"{r['ticker']}|{r['date']}"
        entry = entries.get(key)
        path = paths.get(key)
        sma = ((r.get("setup_raw_features") or {}).get("weinstein") or {}).get("sma_30w")
        if not entry or not path or not sma:
            continue
        raw_risk = 1.0 - float(sma) / float(entry)
        if raw_risk < MIN_RISK:
            continue  # the stop does not exist for this name: not eligible
        r = dict(r)
        r["_path"] = path
        r["_risk"] = min(raw_risk, MAX_RISK)
        base[r["date"]].append(r)
        if r.get("weinstein_stage") == 2:
            picks[r["date"]].append(r)
    return picks, base


def score_arm(
    picks: dict[str, list[dict]],
    base: dict[str, list[dict]],
    rank: Callable,
    keep: Callable | None,
    k: int,
    *,
    realistic_stop: bool = False,
) -> tuple[float | None, int, float]:
    """Mean over dates of (mean R of the top k) - (mean R of the eligible base).

    Also returns the date count and the fraction of picked positions stopped out,
    because a rule that wins by never being in the market is worth seeing.
    """
    diffs: list[float] = []
    stopped = total = 0
    for date, rows in sorted(picks.items()):
        pool = [r for r in rows if keep(r)] if keep else rows
        if not pool or date not in base:
            continue
        pool = sorted(pool, key=rank, reverse=True)[:k]
        if not pool:
            continue
        per_h: list[float] = []
        for h in HORIZONS:
            bars = HORIZON_BARS[h]
            pr = [r_multiple(r["_path"], r["_risk"], bars, realistic_stop=realistic_stop) for r in pool]
            br = [r_multiple(r["_path"], r["_risk"], bars, realistic_stop=realistic_stop) for r in base[date]]
            pr = [v for v in pr if v is not None]
            br = [v for v in br if v is not None]
            if not pr or not br:
                continue
            per_h.append(sum(pr) / len(pr) - sum(br) / len(br))
            if h == HORIZONS[0]:
                stopped += sum(1 for v in pr if v <= -1.0)
                total += len(pr)
        if per_h:
            diffs.append(sum(per_h) / len(per_h))
    if not diffs:
        return None, 0, 0.0
    return sum(diffs) / len(diffs), len(diffs), (stopped / total if total else 0.0)


def main() -> int:
    blocks = {}
    for label, windows in (("IS", IS_WINDOWS), ("OOS", OOS_WINDOWS)):
        picks: dict[str, list[dict]] = defaultdict(list)
        base: dict[str, list[dict]] = defaultdict(list)
        for w in windows:
            p, b = load(w)
            for d, rows in p.items():
                picks[d].extend(rows)
            for d, rows in b.items():
                base[d].extend(rows)
        blocks[label] = (picks, base)
        sizes = [len(v) for v in base.values()]
        print(f"{label}: {len(picks)} dates, eligible baseline median {median(sizes):.0f}/date")

    print("\nmean-R excess against the eligible baseline (3m and 6m averaged)")
    print(f"{'arm':<22}{'K':>5}{'IS':>9}{'OOS':>9}{'stop-out%':>11}")
    print("-" * 56)
    results = []
    for name, (rank, keep) in ARMS.items():
        for k in PORTFOLIO_SIZES:
            is_v, _, _ = score_arm(*blocks["IS"], rank, keep, k)
            oos_v, n_oos, stop = score_arm(*blocks["OOS"], rank, keep, k)
            if is_v is None or oos_v is None:
                continue
            results.append((name, k, is_v, oos_v, stop, n_oos))
            print(f"{name:<22}{k:>5}{is_v:>9.3f}{oos_v:>9.3f}{stop * 100:>10.1f}%")

    inc = {k: (i, o) for n, k, i, o, _, _ in results if n == "incumbent"}
    print("\nagainst the incumbent, held out:")
    for name, k, _is_v, oos_v, _stop, _n in results:
        if name == "incumbent":
            continue
        gap = oos_v - inc[k][1]
        print(f"  {name:<22}K={k:<5}{gap:+.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
