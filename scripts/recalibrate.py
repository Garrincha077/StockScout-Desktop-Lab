"""Re-run the calibration analysis from a saved signal cache. Seconds, not hours.

The scan that produced the cache was 91% detectors and hours long. Everything
`calibration.py` does — the accumulation threshold grid, the focus blend, the
top-K portfolios — reads the finished records and nothing else, so it replays
in milliseconds. This script is that replay, and deliberately contains no
analysis of its own: it loads the cache and calls the same
`build_calibration_report` the backtest calls.

  python scripts/recalibrate.py CACHE.json.gz --out reports/tuned.json
  python scripts/recalibrate.py CACHE.json.gz --holdout 0.3     # honest tuning
  python scripts/recalibrate.py CACHE.json.gz --min-sample 200

`--holdout` is the one that matters. The grids try 360 combinations and report
the best; picking a winner on the same data that chose it is how you get a
threshold that looks excellent and does nothing. With `--holdout 0.3` the
report is built twice — on the earlier 70% of rebalance dates, then on the
untouched last 30% — so a threshold that only worked in-sample is visible as
one that stopped working.
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import sys
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, io.UnsupportedOperation):
        pass

from stock_scout.backtest.calibration import (
    MIN_RELEASE_SAMPLE,
    apply_tuned_params,
    build_calibration_report,
    markdown_report,
)
from stock_scout.backtest.exits import apply_rule_to_records, parse_rule
from stock_scout.backtest.exits import describe as describe_rule
from stock_scout.backtest.signal_cache import describe, read_cache, split_dates


def _subset(cache: dict, dates: list[str]) -> dict:
    """The cache restricted to a set of rebalance dates.

    Baselines are filtered alongside the records on purpose: a setup is judged
    against every liquid name *on the same dates*, so comparing a 2005-2019
    cohort against a baseline that includes 2020-2026 would measure the decade,
    not the setup.
    """
    keep = set(dates)
    return {
        "metadata": {**cache["metadata"], "rebalance_dates": sorted(keep)},
        "records": [r for r in cache["records"] if str(r.get("date")) in keep],
        "stage_records": [r for r in cache["stage_records"] if str(r.get("date")) in keep],
        "baseline_by_date": {d: v for d, v in cache["baseline_by_date"].items() if d in keep},
        "spy_fwd_by_date": {d: v for d, v in cache["spy_fwd_by_date"].items() if d in keep},
    }


# The only raw-feature block `build_calibration_report` reads
# ([calibration.py:438](src/stock_scout/backtest/calibration.py:438)). The rest
# are 84% of a record's bytes and would put a full merged pass over the memory
# ceiling; see `read_cache`. They stay on disk either way.
CALIBRATION_RAW_FEATURES = frozenset({"guppy_raw_features"})


def _load(paths: list[str], *, keep_all_raw: bool = False) -> dict:
    """One cache, or several date windows of the same run merged back together.

    Refuses to merge windows that share a rebalance date: two runs covering the
    same date would double every signal on it and silently inflate the sample
    the release grade is judged against.
    """
    merged = {"metadata": {}, "records": [], "stage_records": [],
              "baseline_by_date": {}, "spy_fwd_by_date": {}}
    for i, p in enumerate(paths):
        part = read_cache(
            p,
            keep_raw_features=None if keep_all_raw else CALIBRATION_RAW_FEATURES,
        )
        clash = set(part["baseline_by_date"]) & set(merged["baseline_by_date"])
        if clash:
            raise SystemExit(
                f"!! {p} repeats {len(clash)} rebalance date(s) already loaded "
                f"(e.g. {sorted(clash)[0]}); merging would double-count them"
            )
        if i == 0:
            merged["metadata"] = dict(part["metadata"])
        merged["records"] += part["records"]
        merged["stage_records"] += part["stage_records"]
        merged["baseline_by_date"].update(part["baseline_by_date"])
        merged["spy_fwd_by_date"].update(part["spy_fwd_by_date"])
    merged["metadata"]["rebalance_dates"] = sorted(merged["baseline_by_date"])
    merged["metadata"]["merged_from"] = [str(p) for p in paths]
    return merged


def _report(cache: dict, min_sample: int, label: str) -> dict:
    rep = build_calibration_report(
        records=cache["records"],
        baseline_by_date=cache["baseline_by_date"],
        spy_fwd_by_date=cache["spy_fwd_by_date"],
        metadata={**cache["metadata"], "split": label},
        min_sample=min_sample,
    )
    rep["split"] = label
    rep["split_dates"] = len(cache["baseline_by_date"])
    rep["split_signals"] = len(cache["records"])
    return rep


def _load_paths(paths: list[str]) -> dict[str, list[float]]:
    merged: dict[str, list[float]] = {}
    for p in paths:
        with gzip.open(p, "rt", encoding="utf-8") as fh:
            merged.update(json.load(fh).get("paths", {}))
    return merged


def _rule_slug(rule_text: str) -> str:
    return rule_text.replace(":", "_").replace("+", "_")


def _apply_exit_rule(cache: dict, paths: dict[str, list[float]], rule_text: str) -> dict:
    """Rewrite every record's `fwd` to what the exit rule actually returned.

    Records with no stored path are **dropped**, not left on their cached
    forward return. Keeping them would mix two conventions in one sample - some
    signals held to term, others stopped out - and the resulting mean would
    describe no strategy anyone could run.

    Comparing rules therefore means running this for `hold` too, so both sides
    come from the same paths and the same surviving sample. The cached `fwd` is
    not the right comparison: it covers signals the path file may not.

    Safe to call repeatedly on one cache: every rule recomputes `fwd` from the
    path rather than from whatever the previous rule left behind.
    """
    rule = parse_rule(rule_text)
    print(f"\n== exit rule: {describe_rule(rule)}")

    rewritten, skipped = apply_rule_to_records(cache["records"], paths, rule)
    kept = [r for r in cache["records"] if "exit_bar" in r]
    print(f"== {rewritten:,} signals repriced, {skipped:,} dropped for want of a path")
    if not kept:
        raise SystemExit("!! no signal had a stored path - wrong path files for this cache?")

    out = dict(cache)
    out["records"] = kept
    out["metadata"] = {
        **cache["metadata"],
        "exit_rule": describe_rule(rule),
        "exit_rule_spec": rule_text,
        "signals_repriced": rewritten,
        "signals_dropped_no_path": skipped,
    }
    return out


def _print_strict(tuning_summary: dict, strict: dict) -> None:
    """The verdict line, printed where it cannot be missed.

    A threshold is worth changing only if the in-sample winner still clears the
    all-liquid baseline on dates it never saw. Anything else is a grid admiring
    its own choice.
    """
    print("\n== strict holdout: the in-sample winner, scored on unseen dates ==")
    for area in ("focus", "accumulation", "guppy"):
        chosen = tuning_summary.get(area) or {}
        got = strict.get(area)
        if not got:
            print(f"   {area:<13}: nothing chosen in-sample")
            continue
        # A grid that reported `insufficient_edge` did not choose a threshold -
        # it reported the least-bad of a bad field. Such a parameter set scoring
        # positively on unseen dates is not a validated edge, it is a coin that
        # landed heads, and calling it HOLDS would promote noise.
        was_candidate = chosen.get("status") == "candidate"
        earned = got["objective"] > 0 and got["release_grade"]
        verdict = (
            "HOLDS" if (was_candidate and earned)
            else "fails" if was_candidate
            else "n/a - no in-sample candidate"
        )
        print(f"   {area:<13}: in-sample obj {chosen.get('objective')} "
              f"({chosen.get('status')}) -> unseen obj {got['objective']} "
              f"(n={got['n']:,}) {verdict}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "cache",
        nargs="+",
        help="one or more signal caches written by backtest.py --signal-cache. "
             "Several are merged: a long run has to be split into date windows to "
             "fit in memory, and splitting by date is clean because the only "
             "cross-ticker step, the RS percentile, is computed within a date.",
    )
    ap.add_argument("--out", default=None, help="where to write the report JSON")
    ap.add_argument("--min-sample", type=int, default=MIN_RELEASE_SAMPLE)
    ap.add_argument(
        "--holdout",
        type=float,
        default=0.0,
        help="fraction of the LATEST rebalance dates to hold out (e.g. 0.3). "
             "0 = tune and report on everything, which overfits.",
    )
    ap.add_argument("--no-markdown", action="store_true")
    ap.add_argument(
        "--keep-all-raw-features",
        action="store_true",
        help="load every setup's raw_features instead of just the one the "
             "calibration report reads. Faithful but heavy — a full merged "
             "monthly pass needs roughly 4.9 GB this way. Use it when tuning a "
             "threshold that lives in a block the report does not read yet.",
    )
    ap.add_argument(
        "--from-date",
        default=None,
        help="drop rebalance dates before this (YYYY-MM-DD). Measured 2026-07-27: "
             "in 2005 the store holds 2,196 tickers and 89.6%% of them are still "
             "in today's scan universe, against 52.1%% in 2025 — the early sample "
             "is a list of twenty-year survivors, not a market. Restricting the "
             "window is how that stops contaminating an edge estimate.",
    )
    ap.add_argument("--to-date", default=None, help="drop rebalance dates after this (YYYY-MM-DD)")
    ap.add_argument(
        "--paths",
        nargs="+",
        default=None,
        help="path files from scripts/enrich_paths.py, needed by --exit-rule",
    )
    ap.add_argument(
        "--exit-rule",
        nargs="+",
        default=None,
        help="hold | stop:10 | trail:15 | stop:8+trail:20. Reprices every signal "
             "to what that rule returned. Give several to compare them — the "
             "caches and paths are loaded once and every rule replays over the "
             "same records, which is most of the cost. Always include `hold`: it "
             "is the only fair comparison, since the cached forward return covers "
             "signals the path file may not.",
    )
    args = ap.parse_args()

    if args.exit_rule and not args.paths:
        raise SystemExit("!! --exit-rule needs --paths (see scripts/enrich_paths.py)")

    cache = _load(args.cache, keep_all_raw=args.keep_all_raw_features)
    print(f"== cache: {describe(cache)}")

    if args.from_date or args.to_date:
        lo, hi = args.from_date or "0000", args.to_date or "9999"
        kept_dates = [d for d in cache["baseline_by_date"] if lo <= d <= hi]
        if not kept_dates:
            raise SystemExit(f"!! no rebalance dates left between {lo} and {hi}")
        before_dates, before_signals = len(cache["baseline_by_date"]), len(cache["records"])
        cache = _subset(cache, kept_dates)
        print(f"== window {min(kept_dates)}..{max(kept_dates)}: "
              f"{len(kept_dates)} of {before_dates} dates, "
              f"{len(cache['records']):,} of {before_signals:,} signals")

    if not args.keep_all_raw_features:
        print(f"== kept raw features: {', '.join(sorted(CALIBRATION_RAW_FEATURES))} "
              f"(--keep-all-raw-features to load the rest)")

    if args.exit_rule:
        paths = _load_paths(args.paths)
        print(f"== {len(paths):,} forward paths loaded")
        rc = 0
        for rule_text in args.exit_rule:
            priced = _apply_exit_rule(cache, paths, rule_text)
            out = _out_path(args, suffix=f".{_rule_slug(rule_text)}")
            rc |= _build_and_write(priced, args, out)
        return rc

    return _build_and_write(cache, args, _out_path(args))


def _out_path(args, suffix: str = "") -> Path:
    base = Path(args.out) if args.out else Path(args.cache[0]).with_suffix("").with_suffix(".recal.json")
    if not suffix:
        return base
    return base.with_name(base.stem + suffix + base.suffix)


def _build_and_write(cache: dict, args, out_path: Path) -> int:
    all_dates = sorted(cache["baseline_by_date"].keys())
    if args.holdout > 0:
        tune_dates, test_dates = split_dates(all_dates, args.holdout)
        if not test_dates:
            print("!! holdout produced no test dates — cache has too few rebalance dates")
            return 1
        print(f"== tuning on {len(tune_dates)} dates {tune_dates[0]}..{tune_dates[-1]}")
        print(f"== holding out {len(test_dates)} dates {test_dates[0]}..{test_dates[-1]}")
        test_cache = _subset(cache, test_dates)
        in_sample = _report(_subset(cache, tune_dates), args.min_sample, "in_sample")
        report = {
            "mode": "calibration_holdout",
            "holdout_fraction": args.holdout,
            "tune_dates": [tune_dates[0], tune_dates[-1]],
            "test_dates": [test_dates[0], test_dates[-1]],
            "in_sample": in_sample,
            # Re-tuned on the test block: answers whether the grid would make the
            # same choice again. Stability, not validation.
            "out_of_sample": _report(test_cache, args.min_sample, "out_of_sample"),
            # The strict test, and the only one a threshold change may rely on:
            # the in-sample winner, unchanged, scored on dates it never saw.
            "strict_out_of_sample": apply_tuned_params(
                in_sample.get("tuning_summary", {}),
                test_cache["records"],
                test_cache["baseline_by_date"],
                test_cache["spy_fwd_by_date"],
                min_sample=args.min_sample,
            ),
        }
        summary = report["in_sample"]
        _print_strict(in_sample.get("tuning_summary", {}), report["strict_out_of_sample"])
    else:
        report = _report(cache, args.min_sample, "all")
        summary = report

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"== wrote {out_path}")

    if not args.no_markdown:
        md_path = out_path.with_suffix(".md")
        md_path.write_text(markdown_report(summary), encoding="utf-8")
        print(f"== wrote {md_path}")

    base = summary.get("baseline_all_liquid", {}).get("3m", {})
    print(f"\n-- baseline all-liquid 3m: mean {base.get('mean_pct')}% "
          f"win {base.get('win_rate_pct')}% (n={base.get('n')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
