"""Exit rules, applied to a signal's forward price path.

The backtest holds every signal a fixed 21/63/126 trading days with no stop and
no exit. That is why the first deep holdout could not answer the question it
raised: almost every setup showed a median well below its mean — the shape of a
system that loses small often and wins big rarely — and a fixed hold measures
such a system at its worst, because the losers are held to term.

This module cannot say whether that is true. It can make the alternative
measurable: given the path a signal actually took, what would a stop have
returned instead.

**Convention, and it matches `_fwd_returns` in scripts/backtest.py exactly** —
diverging would compare two different things and call it an improvement:

  * closes only, no intraday highs or lows, so a stop fills at the close of the
    bar that breached it rather than at the touch. Conservative on entry timing,
    optimistic on gap-downs; it is the only honest choice from daily closes.
  * `path[i]` is the close `i+1` trading days after entry, as a ratio to the
    entry close. `path` is the same series `_fwd_returns` indexes into.
  * a horizon needs its full complement of bars, or the answer is None - the
    same rule the unadjusted forward return uses.
  * after an exit the position is flat and stays flat. No re-entry.
"""
from __future__ import annotations

from typing import Any

HORIZON_BARS: dict[str, int] = {"1m": 21, "3m": 63, "6m": 126}

HOLD: dict[str, Any] = {"kind": "hold"}


def parse_rule(text: str) -> dict[str, Any]:
    """`hold`, `stop:10`, `trail:15`, `stop:8+trail:20` — percentages, not fractions.

    Percentages because that is how the rule is spoken and written down. Passing
    `stop:0.10` meaning "ten percent" yields a 0.1% stop that exits on the first
    down day, which would read as "a stop destroys the edge" — so anything under
    1% is refused rather than honoured.
    """
    spec = (text or "").strip().lower()
    if not spec or spec == "hold":
        return dict(HOLD)
    rule: dict[str, Any] = {"kind": None}
    for part in spec.split("+"):
        name, _, value = part.partition(":")
        name = name.strip()
        try:
            pct = float(value) / 100.0
        except ValueError as exc:
            raise ValueError(f"exit rule {part!r} needs a percentage, e.g. stop:10") from exc
        if not 0.01 <= pct < 1.0:
            raise ValueError(
                f"exit rule {part!r}: {value} must be a percentage between 1 and 100 "
                f"(stop:10 for ten percent, not stop:0.10)"
            )
        if name == "stop":
            rule["stop_pct"] = pct
        elif name == "trail":
            rule["trail_pct"] = pct
        else:
            raise ValueError(f"unknown exit rule {name!r}; expected hold, stop or trail")
    has_stop, has_trail = "stop_pct" in rule, "trail_pct" in rule
    rule["kind"] = (
        "stop_and_trailing" if has_stop and has_trail
        else "stop" if has_stop
        else "trailing"
    )
    return rule


def describe(rule: dict[str, Any]) -> str:
    kind = rule.get("kind")
    if kind == "hold":
        return "hold to horizon"
    bits = []
    if rule.get("stop_pct") is not None:
        bits.append(f"stop {rule['stop_pct'] * 100:g}%")
    if rule.get("trail_pct") is not None:
        bits.append(f"trail {rule['trail_pct'] * 100:g}%")
    return " + ".join(bits) or str(kind)


def exit_index(path: list[float], bars: int, rule: dict[str, Any]) -> int | None:
    """Index into `path` where the rule exits, or None if it never triggers.

    Separate from the return so that "how long was it held" is answerable, which
    is the first thing to check when a stop appears to add return: a rule that
    exits on day one is not an improvement, it is a different strategy.
    """
    kind = rule.get("kind", "hold")
    if kind == "hold":
        return None
    stop_pct = rule.get("stop_pct")
    trail_pct = rule.get("trail_pct")
    floor = 1.0 - stop_pct if stop_pct is not None else None
    peak = 1.0
    for i, value in enumerate(path[:bars]):
        if floor is not None and value <= floor:
            return i
        if trail_pct is not None:
            if value > peak:
                peak = value
            if value <= peak * (1.0 - trail_pct):
                return i
    return None


def realised_return(
    path: list[float] | None,
    bars: int,
    rule: dict[str, Any],
) -> float | None:
    """What the signal actually returned under `rule` over `bars` trading days."""
    if not path or bars <= 0 or len(path) < bars:
        return None
    idx = exit_index(path, bars, rule)
    ratio = path[idx] if idx is not None else path[bars - 1]
    if ratio <= 0:
        return None
    return ratio - 1.0


def apply_rule_to_records(
    records: list[dict[str, Any]],
    paths: dict[str, list[float]],
    rule: dict[str, Any],
    *,
    key_fn=None,
) -> tuple[int, int]:
    """Rewrite each record's `fwd` in place to the rule's realised return.

    In place, and on `fwd` specifically, because every aggregation downstream —
    setups, actionability, the grids, the strict holdout — reads `fwd` and
    nothing else. Rewriting it means an exit rule is measured by the whole
    existing report rather than by a second, parallel analysis that would drift
    from it.

    Returns (rewritten, skipped). A record with no stored path is left exactly
    as it was rather than dropped, so a partial path file degrades the sample
    rather than silently changing which signals are in it.
    """
    key_fn = key_fn or (lambda r: f"{r.get('ticker')}|{r.get('date')}")
    rewritten = skipped = 0
    for rec in records:
        path = paths.get(key_fn(rec))
        if not path:
            skipped += 1
            continue
        rec["fwd"] = {
            h: realised_return(path, bars, rule) for h, bars in HORIZON_BARS.items()
        }
        rec["exit_bar"] = exit_index(path, HORIZON_BARS["6m"], rule)
        rewritten += 1
    return rewritten, skipped
