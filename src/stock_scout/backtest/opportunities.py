"""Stable cache records for every prefilter-passing detector evaluation.

Signal caches historically stored only ticker/date pairs where at least one
setup fired. That makes a threshold grid conditional on the current threshold:
rows a looser rule would have admitted do not exist. An opportunity record is
the point-in-time detector output before that selection, so it is the unit of
replay for setup research.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from stock_scout.setups.base import SetupResult

OPPORTUNITY_SCHEMA_VERSION = 1


def path_key(ticker: str, as_of: str) -> str:
    """Return the key used by the sidecar forward-path cache."""
    return f"{ticker}|{as_of}"


def setup_evaluation(result: SetupResult) -> dict[str, Any]:
    """Serialize every setup result, including a non-triggered result."""
    return {
        "setup_id": result.setup_name,
        "triggered": bool(result.triggered),
        "actionability": result.actionability,
        "actionability_reason": result.actionability_reason,
        "sub_state": result.sub_state,
        "score": float(result.score),
        "failed_conditions": list(result.failed_conditions),
        "warning_flags": list(result.warning_flags),
        "disqualifiers": list(result.disqualifiers),
        "reasons": list(result.reasons),
        "raw_features": dict(result.raw_features),
        "base_metrics": dict(result.base_metrics),
        "trigger_level": result.trigger_level,
        "invalidation_level": result.invalidation_level,
    }


def _feature_snapshot(features: Mapping[str, Any] | None) -> dict[str, Any]:
    """Keep point-in-time scalar context without accidentally caching frames."""
    if not features:
        return {}
    return {
        str(key): value
        for key, value in features.items()
        if value is None or isinstance(value, (str, int, float, bool))
    }


def opportunity_record(
    *,
    ticker: str,
    as_of: str,
    fwd: Mapping[str, float | None],
    sfwd: Mapping[str, float | None],
    rs_score: float | None,
    rs_rating: float | None,
    features: Mapping[str, Any] | None,
    results: list[SetupResult],
) -> dict[str, Any]:
    """Build one versioned, point-in-time cache record for a ticker/date."""
    return {
        "opportunity_schema_version": OPPORTUNITY_SCHEMA_VERSION,
        "ticker": ticker,
        "date": as_of,
        "path_key": path_key(ticker, as_of),
        "prefilter_passed": True,
        "fwd": dict(fwd),
        "sfwd": dict(sfwd),
        "rs_score": rs_score,
        "rs_rating": rs_rating,
        "feature_snapshot": _feature_snapshot(features),
        "setup_evaluations": {
            result.setup_name: setup_evaluation(result) for result in results
        },
    }
