"""Persist a backtest's per-signal records so tuning never re-runs the scan.

The expensive half of a backtest and the half you actually tune are already
separate: `scripts/backtest.py` collects `scored_records`, and every function in
`calibration.py` — the threshold grids, the focus blend, the top-K portfolios —
works on nothing but those plain dicts. No store, no detectors, no pandas.

What was missing is that the records died with the process. `--out` wrote only
the aggregates, so "what if the accumulation threshold were 60 instead of 55"
cost another multi-hour scan to answer a question whose arithmetic takes
seconds. Profiled 2026-07-26: detectors are 91% of the loop, 0.34s per
(ticker, date) pair; the grids over the finished records are milliseconds.

So: write the records once, replay forever.

JSON, gzipped, rather than parquet. The point of the cache is that a replay is
the *same* analysis, and parquet would quietly coerce on the way through —
None to NaN, int to float, a missing column to all-null — any of which changes
an aggregate without changing a line of analysis code. JSON round-trips Python
primitives exactly. `_encode` handles the few things a detector can smuggle in
(numpy scalars, Timestamps) by converting them on the way out, which is why the
round-trip test asserts the *report* is identical rather than the raw dicts.
"""
from __future__ import annotations

import gzip
import json
import math
import statistics
from collections.abc import Collection
from datetime import date, datetime
from pathlib import Path
from typing import Any

CACHE_VERSION = 1

RAW_FEATURE_SUFFIX = "_raw_features"


def all_liquid_baseline_means(
    baseline_by_date: dict[str, dict[str, list[float]]],
    horizons: Collection[str],
) -> dict[tuple[str, str], float]:
    """Mean return of every prefilter-passing liquid name, per date/horizon.

    ``records`` in a signal cache intentionally contains only setup-bearing
    rows. It is therefore never a valid substitute for the all-liquid cohort
    when an experiment reports excess return. The cache persists that cohort
    separately in ``baseline_by_date`` at scan time, before detectors decide
    whether a setup fired. Keeping this conversion here gives every standalone
    grid one unambiguous way to consume the right population.
    """
    out: dict[tuple[str, str], float] = {}
    for as_of, per_horizon in baseline_by_date.items():
        for horizon in horizons:
            values = [
                float(value)
                for value in per_horizon.get(horizon, [])
                if value is not None and math.isfinite(float(value))
            ]
            if values:
                out[(str(as_of), str(horizon))] = statistics.fmean(values)
    return out


def _encode(obj: Any) -> Any:
    """Last-resort conversion for values json cannot write itself.

    Detector `raw_features` are free-form, so a numpy float or a Timestamp can
    turn up in one without warning. Failing the whole write for one such value
    would lose hours of scanning, so convert instead — and keep it narrow, so a
    genuinely unserialisable object still raises rather than becoming "".
    """
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    item = getattr(obj, "item", None)  # numpy scalar
    if callable(item):
        try:
            return item()
        except Exception:
            pass
    tolist = getattr(obj, "tolist", None)  # numpy array
    if callable(tolist):
        try:
            return tolist()
        except Exception:
            pass
    raise TypeError(f"cannot serialise {type(obj).__name__} into the signal cache")


def write_cache(
    path: str | Path,
    *,
    records: list[dict[str, Any]],
    opportunities: list[dict[str, Any]] | None = None,
    baseline_by_date: dict[str, dict[str, list[float]]],
    spy_fwd_by_date: dict[str, dict[str, float | None]],
    stage_records: list[dict[str, Any]],
    metadata: dict[str, Any],
) -> Path:
    """Write replayable signals and optional all-opportunity evaluations.

    ``opportunities`` is optional so validated version-1 caches remain
    readable. Unlike ``records``, it includes non-triggered detector results,
    enabling threshold replay without another scan.
    """
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "cache_version": CACHE_VERSION,
        "metadata": metadata,
        # defaultdicts all over the caller; plain dicts on disk.
        "baseline_by_date": {d: dict(h) for d, h in baseline_by_date.items()},
        "spy_fwd_by_date": {d: dict(h) for d, h in spy_fwd_by_date.items()},
        "records": records,
        "opportunities": opportunities or [],
        "stage_records": stage_records,
    }
    tmp = out.with_suffix(out.suffix + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(payload, fh, default=_encode)
    tmp.replace(out)
    return out


def _drop_raw_features(records: list[dict[str, Any]], keep: set[str]) -> int:
    """Delete the raw-feature blocks the caller said it does not need, in place.

    In place, and after the parse, because the saving that matters is the one
    held for the whole run: several windows are merged in a single process and
    only one of them is being parsed at a time.
    """
    dropped = 0
    for rec in records:
        doomed = [k for k in rec if k.endswith(RAW_FEATURE_SUFFIX) and k not in keep]
        for key in doomed:
            del rec[key]
            dropped += 1
    return dropped


def read_cache(
    path: str | Path,
    *,
    keep_raw_features: Collection[str] | None = None,
    include_opportunities: bool = False,
) -> dict[str, Any]:
    """Return the same five pieces `write_cache` was given.

    `keep_raw_features` exists for one measured reason: a monthly pass over the
    full liquid universe does not fit in memory at once. Measured 2026-07-26 on
    the deep pass — 18.1 MB of Python heap per 1000 records, and 269,885
    records across six windows is ~4.9 GB on a machine with 7.9 GB total. Of a
    record's serialised bytes, 88.5% are `*_raw_features` dicts, and
    `build_calibration_report` reads exactly one of them — `guppy_raw_features`
    ([calibration.py:438](src/stock_scout/backtest/calibration.py:438)).

    So a caller that knows which raw blocks it reads can name them and have the
    rest dropped on load. The file on disk is untouched: tuning a threshold
    that lives in one of the dropped blocks is still a replay away rather than
    another scan away, which is the entire point of having a cache.

    `None` — the default — keeps everything, because a caller that has not
    thought about which blocks it needs should not silently lose any.
    """
    src = Path(path)
    with gzip.open(src, "rt", encoding="utf-8") as fh:
        payload = json.load(fh)
    version = int(payload.get("cache_version", 0))
    if version != CACHE_VERSION:
        raise ValueError(
            f"signal cache {src} is version {version}, this build reads {CACHE_VERSION}"
        )
    records = payload.get("records", [])
    if keep_raw_features is not None:
        _drop_raw_features(records, set(keep_raw_features))
    return {
        "metadata": payload.get("metadata", {}),
        "baseline_by_date": payload.get("baseline_by_date", {}),
        "spy_fwd_by_date": payload.get("spy_fwd_by_date", {}),
        "records": records,
        "opportunities": payload.get("opportunities", []) if include_opportunities else [],
        "stage_records": payload.get("stage_records", []),
    }


def describe(cache: dict[str, Any]) -> str:
    meta = cache.get("metadata", {})
    dates = meta.get("rebalance_dates") or []
    opportunity_count = meta.get("opportunity_count", len(cache.get("opportunities", [])))
    return (
        f"{opportunity_count} opportunities; "
        f"{len(cache.get('records', []))} signals · "
        f"{len(cache.get('stage_records', []))} stage records · "
        f"{len(dates)} rebalance dates · "
        f"source={meta.get('source')} basis={meta.get('basis')} "
        f"cadence={meta.get('cadence')}"
    )


def split_dates(dates: list[str], holdout_fraction: float) -> tuple[list[str], list[str]]:
    """Earliest dates to tune on, latest to check against. Never random.

    A random split leaks: signals a few days apart share most of their forward
    window and nearly all of their market environment, so a randomly held-out
    date is all but visible from its neighbours in the tuning set. Splitting on
    time is the only version of this that answers the question actually being
    asked — would this threshold have worked on data that came *after* the data
    it was chosen on.
    """
    ordered = sorted(set(str(d) for d in dates))
    if not ordered:
        return [], []
    frac = min(max(float(holdout_fraction), 0.0), 1.0)
    if frac <= 0.0:
        return ordered, []
    cut = len(ordered) - round(len(ordered) * frac)
    cut = min(max(cut, 1), len(ordered))
    return ordered[:cut], ordered[cut:]
