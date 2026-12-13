"""Allowlisted setup-screen specifications for finished scan reports.

Unlike the legacy ``--sql`` escape hatch, this object carries no arbitrary SQL.
It is safe for an agent to assemble from a user's request because every setup,
enum, field and numeric range is validated before the compiler emits a read-only
query against the normalized ``setup_hits`` view.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

SETUP_IDS = frozenset({
    "accumulation_base", "crash_base_stage1", "ema_cross", "ema_stack_launch",
    "glb", "guppy", "high_rs", "long_base_launch", "minervini",
    "rwb_squeeze_thrust", "tight_breakout", "weinstein",
})
ACTIONABILITY = frozenset({
    "actionable_now", "near_actionable", "forming", "watch", "extended_too_late",
    "not_valid", "excluded",
})
TRADE_STATUSES = frozenset({
    "entry_ready", "trigger_pending", "wait_for_retest", "not_tradeable",
    "insufficient_data",
})


@dataclass(frozen=True)
class ScreenSpec:
    """A constrained setup query that compiles only to ``SELECT`` SQL."""

    setup_ids: tuple[str, ...]
    triggered: bool = True
    actionability: tuple[str, ...] = ()
    min_rs_rating: float | None = None
    exclude_extended: bool = False
    min_volume_dryup_score: float | None = None
    trade_status: tuple[str, ...] = ()
    max_entry_risk_pct: float | None = None
    limit: int = 40
    evidence_status: str = "detector"

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> ScreenSpec:
        allowed = {
            "setup_ids", "triggered", "actionability", "min_rs_rating",
            "exclude_extended", "min_volume_dryup_score", "trade_status",
            "max_entry_risk_pct", "limit",
        }
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"unknown ScreenSpec fields: {', '.join(sorted(unknown))}")
        setup_ids = tuple(str(item) for item in value.get("setup_ids") or ())
        if not setup_ids:
            raise ValueError("setup_ids must contain at least one allowlisted setup")
        invalid_setups = set(setup_ids) - SETUP_IDS
        if invalid_setups:
            raise ValueError(f"unsupported setup_ids: {', '.join(sorted(invalid_setups))}")
        actionability = tuple(str(item) for item in value.get("actionability") or ())
        invalid_actions = set(actionability) - ACTIONABILITY
        if invalid_actions:
            raise ValueError(f"unsupported actionability: {', '.join(sorted(invalid_actions))}")
        raw_trade_status = value.get("trade_status") or ()
        if isinstance(raw_trade_status, str):
            raw_trade_status = (raw_trade_status,)
        trade_status = tuple(str(item) for item in raw_trade_status)
        invalid_trade_status = set(trade_status) - TRADE_STATUSES
        if invalid_trade_status:
            raise ValueError(
                f"unsupported trade_status: {', '.join(sorted(invalid_trade_status))}"
            )
        min_rs = value.get("min_rs_rating")
        if min_rs is not None:
            min_rs = float(min_rs)
            if not 0.0 <= min_rs <= 100.0:
                raise ValueError("min_rs_rating must be between 0 and 100")
        dryup = value.get("min_volume_dryup_score")
        if dryup is not None:
            dryup = float(dryup)
            if not 0.0 <= dryup <= 100.0:
                raise ValueError("min_volume_dryup_score must be between 0 and 100")
        max_entry_risk = value.get("max_entry_risk_pct")
        if max_entry_risk is not None:
            max_entry_risk = float(max_entry_risk)
            if not 0.0 < max_entry_risk <= 100.0:
                raise ValueError("max_entry_risk_pct must be greater than 0 and at most 100")
        limit = int(value.get("limit", 40))
        if not 1 <= limit <= 200:
            raise ValueError("limit must be between 1 and 200")
        return cls(
            setup_ids=tuple(dict.fromkeys(setup_ids)),
            triggered=bool(value.get("triggered", True)),
            actionability=tuple(dict.fromkeys(actionability)),
            min_rs_rating=min_rs,
            exclude_extended=bool(value.get("exclude_extended", False)),
            min_volume_dryup_score=dryup,
            trade_status=tuple(dict.fromkeys(trade_status)),
            max_entry_risk_pct=max_entry_risk,
            limit=limit,
            evidence_status="detector",
        )

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["setup_ids"] = list(self.setup_ids)
        value["actionability"] = list(self.actionability)
        value["trade_status"] = list(self.trade_status)
        return value


def parse_screen_spec(text: str) -> ScreenSpec:
    """Load an object supplied by Codex or a user, refusing arbitrary syntax."""
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"ScreenSpec must be valid JSON: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise ValueError("ScreenSpec must be a JSON object")
    return ScreenSpec.from_mapping(value)


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def compile_screen(spec: ScreenSpec) -> str:
    """Compile a validated spec to one read-only query over ``setup_hits``."""
    where = [f"setup_id IN ({_quoted(spec.setup_ids)})"]
    if spec.triggered:
        where.append("triggered IS TRUE")
    else:
        where.append("triggered IS FALSE")
    if spec.actionability:
        where.append(f"actionability IN ({_quoted(spec.actionability)})")
    if spec.min_rs_rating is not None:
        where.append(f"rs_rating >= {spec.min_rs_rating:.6g}")
    if spec.exclude_extended:
        where.extend((
            "coalesce(actionability, '') <> 'extended_too_late'",
            "coalesce(sub_state, '') <> 'extended'",
        ))
    if spec.min_volume_dryup_score is not None:
        where.append(
            "try_cast(json_extract(raw_features, '$.volume_dryup_score') AS DOUBLE) "
            f">= {spec.min_volume_dryup_score:.6g}"
        )
    if spec.trade_status:
        where.append(f"trade_status IN ({_quoted(spec.trade_status)})")
    if spec.max_entry_risk_pct is not None:
        where.append(f"entry_risk_pct <= {spec.max_entry_risk_pct:.6g}")
    return "\n".join((
        "SELECT ticker, as_of, setup_id, triggered, actionability, sub_state, setup_score,",
        "       failed_conditions, raw_features, trigger_level, invalidation_level,",
        "       rs_rating, risk_level, trade_status, trigger_state, entry_risk_pct,",
        "       structural_invalidation_level, tactical_stop_level",
        "FROM setup_hits",
        f"WHERE {' AND '.join(where)}",
        "ORDER BY rs_rating DESC NULLS LAST, setup_score DESC NULLS LAST, ticker",
        f"LIMIT {spec.limit}",
    ))


def parse_natural_language(text: str) -> ScreenSpec:
    """Translate the intentionally small vocabulary needed for setup questions.

    Codex may construct a richer ``ScreenSpec`` directly. This parser only
    covers unambiguous terms and refuses a request when it cannot identify a
    setup, rather than guessing an unsafe or misleading screen.
    """
    normalized = " ".join(text.lower().replace("-", " ").split())
    setup_ids: list[str] = []
    if re.search(r"\brwb\b|rwb squeeze", normalized):
        setup_ids.append("rwb_squeeze_thrust")
    if "tight breakout" in normalized or "tightbreakout" in normalized:
        setup_ids.append("tight_breakout")
    if "minervini" in normalized:
        setup_ids.append("minervini")
    if "weinstein" in normalized:
        setup_ids.append("weinstein")
    if re.search(r"\bcrash\s+base\b|\bcrash\s+baz[ae]\b", normalized):
        setup_ids.append("crash_base_stage1")
    if re.search(r"\blong\s+base\b|\bdug[ae]\s+baz[ae]\b", normalized):
        setup_ids.append("long_base_launch")
    if not setup_ids:
        raise ValueError("could not identify a setup; supply --screen-spec with allowlisted setup_ids")
    actionability = ("forming",) if "forming" in normalized else ()
    rs_match = re.search(r"\brs\s*(?:>=|≥)\s*(\d+(?:\.\d+)?)", normalized)
    min_rs = float(rs_match.group(1)) if rs_match else None
    dryup = 40.0 if re.search(r"volume\s*(?:dry[ -]?up|dryup)|volume\s+su[sš]en", normalized) else None
    exclude_extended = "not extended" in normalized or "nisu extended" in normalized
    trade_status: tuple[str, ...] = ()
    if re.search(r"\bentry\s+ready\b|\bsprem(?:an|ni|ne)\s+za\s+ulaz\b", normalized):
        trade_status = ("entry_ready",)
    elif re.search(r"\btrigger\s+pending\b|\b(?:č|c)eka\s+trigger\b", normalized):
        trade_status = ("trigger_pending",)
    elif re.search(
        r"\bwait(?:ing)?\s+(?:for\s+)?retest\b|\b(?:č|c)eka\s+retest\b",
        normalized,
    ):
        trade_status = ("wait_for_retest",)
    elif re.search(
        r"\bnot\s+tradeable\b|\bnije\s+(?:tradeable|spreman\s+za\s+ulaz)\b",
        normalized,
    ):
        trade_status = ("not_tradeable",)
    risk_match = re.search(
        r"(?:\brisk\b|\brizik(?:a)?\b)\s*"
        r"(?:najviše|najvise|do|<=|≤|at\s+most)?\s*"
        r"(\d+(?:[.,]\d+)?)\s*%?",
        normalized,
    )
    max_entry_risk = (
        float(risk_match.group(1).replace(",", ".")) if risk_match else None
    )
    return ScreenSpec(
        setup_ids=tuple(dict.fromkeys(setup_ids)),
        actionability=actionability,
        min_rs_rating=min_rs,
        exclude_extended=exclude_extended,
        min_volume_dryup_score=dryup,
        trade_status=trade_status,
        max_entry_risk_pct=max_entry_risk,
    )
