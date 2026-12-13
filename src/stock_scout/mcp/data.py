from __future__ import annotations

import json
import math
import os
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from stock_scout.reporting.review import (
    build_review_records,
    explain_review_record,
    filter_review_records,
)
from stock_scout.reporting.runs import (
    normalize_run_metadata,
    report_dir_for_run_id,
    resolve_run_id,
)
from stock_scout.research.sidecar import merge_preferred_profiles

FIELD_PATH_RE = re.compile(r"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$")
FILTER_OPERATORS = {"eq", "ne", "gt", "gte", "lt", "lte", "in", "contains", "is_true", "is_false"}
CANONICAL_BASE_URL = "https://stockscout-paper.vercel.app"
FIELD_QUERY_ALIASES = {
    "preferred breakout": "ma_cluster_research",
    "research fit": "ma_cluster_research",
    "recovery reclaim": "ma_cluster_research",
    "tight efficient": "ma_cluster_research",
    "fresh momentum": "ma_cluster_research",
}


class StockScoutDataError(RuntimeError):
    """Raised when a StockScout report cannot be resolved or parsed."""


def _finite_float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _first_float(*values: Any) -> float | None:
    for value in values:
        parsed = _finite_float(value)
        if parsed is not None:
            return parsed
    return None


def _bounded_limit(limit: int, *, default: int, maximum: int = 200) -> int:
    try:
        parsed = int(limit)
    except (TypeError, ValueError):
        parsed = default
    return max(1, min(parsed, maximum))


def _load_json(path: Path, *, required: bool = True) -> Any:
    if not path.exists():
        if required:
            raise StockScoutDataError(f"Missing StockScout artifact: {path}")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StockScoutDataError(f"Cannot read StockScout artifact: {path}") from exc


def _scalar_paths(value: Any, *, prefix: str = "") -> Iterable[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, item in value.items():
            key = str(key)
            if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
                continue
            path = f"{prefix}.{key}" if prefix else key
            yield from _scalar_paths(item, prefix=path)
    elif (value is None or isinstance(value, (str, int, float, bool))) and prefix:
        yield prefix, value


def _path_value(record: dict[str, Any], path: str) -> Any:
    value: Any = record
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _comparable(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    numeric = _finite_float(value)
    return numeric if numeric is not None else str(value).casefold()


def _sort_key(value: Any) -> tuple[int, int, Any]:
    """Return a total ordering even when a JSON field mixes scalar types."""
    if value is None:
        return (1, 3, "")
    if isinstance(value, bool):
        return (0, 0, int(value))
    numeric = _finite_float(value)
    if numeric is not None:
        return (0, 1, numeric)
    return (0, 2, str(value).casefold())


def _matches_filter(actual: Any, operator: str, expected: Any) -> bool:
    if operator == "is_true":
        return actual is True
    if operator == "is_false":
        return actual is False
    if operator == "contains":
        if isinstance(actual, (list, dict)):
            return str(expected).casefold() in json.dumps(actual, ensure_ascii=False).casefold()
        return str(expected).casefold() in str(actual or "").casefold()
    if operator == "in":
        if not isinstance(expected, list):
            raise StockScoutDataError("The 'in' operator requires a list value")
        return any(_comparable(actual) == _comparable(item) for item in expected)
    left = _comparable(actual)
    right = _comparable(expected)
    if left is None or right is None:
        return operator == "eq" and left is right
    try:
        return {
            "eq": left == right,
            "ne": left != right,
            "gt": left > right,
            "gte": left >= right,
            "lt": left < right,
            "lte": left <= right,
        }[operator]
    except TypeError:
        return False


def _records_from_setup_payload(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    buckets = payload.get("buckets")
    if not isinstance(buckets, dict):
        return []
    rows: list[dict[str, Any]] = []
    for bucket_rows in buckets.values():
        if isinstance(bucket_rows, list):
            rows.extend(row for row in bucket_rows if isinstance(row, dict))
    return rows


def _compact_record(record: dict[str, Any]) -> dict[str, Any]:
    """Keep tool responses useful without returning the entire scan row."""

    keys = (
        "proposal_id",
        "ticker",
        "as_of",
        "setup",
        "phase",
        "setup_triggered",
        "actionability",
        "actionability_reason",
        "source",
        "scan_price",
        "trigger",
        "invalidation",
        "distance_to_trigger_pct",
        "stop_distance_pct",
        "setup_score",
        "candidate_score",
        "focus_score",
        "review_rank",
        "rs_rating",
        "rs_score_3m",
        "rs_score_6m",
        "sector",
        "industry",
        "width_pct",
        "mas_crossed",
        "breakout_rvol",
        "close_location",
        "breakout_age_bars",
        "distance_from_structure_pct",
        "held_above_structure",
        "weekly_30w_slope_pct",
        "sma200_slope_pct",
        "next_earnings_date",
        "m_and_a_confidence",
        "data_status",
        "warnings",
        "failed_conditions",
    )
    return {key: record.get(key) for key in keys if key in record}


@dataclass(frozen=True)
class RunContext:
    run_id: str
    run_dir: Path
    metadata: dict[str, Any]
    records: list[dict[str, Any]]
    review_source: str


@dataclass(frozen=True)
class StockScoutData:
    """Read-only access to StockScout report artifacts."""

    reports_dir: Path

    @classmethod
    def from_environment(cls) -> StockScoutData:
        project_root = Path(
            os.environ.get(
                "STOCKSCOUT_PROJECT_ROOT",
                str(Path(__file__).resolve().parents[3]),
            )
        ).expanduser()
        reports_dir = Path(
            os.environ.get("STOCKSCOUT_REPORTS_DIR", str(project_root / "reports"))
        ).expanduser()
        return cls(reports_dir=reports_dir)

    def _resolve(self, run_id: str = "latest") -> tuple[str, Path]:
        try:
            resolved = resolve_run_id(self.reports_dir, run_id)
            return resolved, report_dir_for_run_id(self.reports_dir, resolved)
        except (ValueError, FileNotFoundError) as exc:
            raise StockScoutDataError(str(exc)) from exc

    def _load_records(self, run_dir: Path) -> tuple[list[dict[str, Any]], str]:
        review_path = run_dir / "review_candidates.json"
        if review_path.exists():
            payload = _load_json(review_path)
            if isinstance(payload, dict) and isinstance(payload.get("candidates"), list):
                rows = [row for row in payload["candidates"] if isinstance(row, dict)]
                return merge_preferred_profiles(rows, run_dir), "review_candidates.json"
            if isinstance(payload, list):
                rows = [row for row in payload if isinstance(row, dict)]
                return merge_preferred_profiles(rows, run_dir), "review_candidates.json"
            raise StockScoutDataError(f"Invalid review payload: {review_path}")

        candidates = _load_json(run_dir / "candidates.json")
        if not isinstance(candidates, list):
            raise StockScoutDataError(f"Invalid candidates payload: {run_dir / 'candidates.json'}")
        excluded = _load_json(run_dir / "excluded.json", required=False)
        if not isinstance(excluded, list):
            excluded = []
        return build_review_records(merge_preferred_profiles(candidates, run_dir), excluded), "generated_from_candidates"

    def load_run(self, run_id: str = "latest") -> RunContext:
        resolved, run_dir = self._resolve(run_id)
        try:
            metadata = normalize_run_metadata(run_dir)
        except ValueError as exc:
            raise StockScoutDataError(str(exc)) from exc
        records, review_source = self._load_records(run_dir)
        return RunContext(
            run_id=resolved,
            run_dir=run_dir,
            metadata=metadata,
            records=records,
            review_source=review_source,
        )

    def _full_records(self, context: RunContext) -> list[dict[str, Any]]:
        """Return every scanned and excluded row without rewriting report files."""
        candidates = _load_json(context.run_dir / "candidates.json")
        excluded = _load_json(context.run_dir / "excluded.json", required=False) or []
        if not isinstance(candidates, list) or not isinstance(excluded, list):
            raise StockScoutDataError("Invalid full-scan candidate artifacts")
        candidates = merge_preferred_profiles(candidates, context.run_dir)
        rows: list[dict[str, Any]] = []
        for source, values in (("candidate", candidates), ("excluded", excluded)):
            for scan_order, value in enumerate(values):
                if not isinstance(value, dict):
                    continue
                ticker = str(value.get("ticker") or "").upper().strip()
                if not ticker:
                    continue
                rows.append({**value, "_scan_source": source, "_scan_order": scan_order})
        return rows

    def _field_catalog(self, records: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        catalog: dict[str, dict[str, Any]] = {}
        for record in records:
            for path, value in _scalar_paths(record):
                item = catalog.setdefault(path, {"field": path, "types": set(), "count": 0})
                if value is not None:
                    item["types"].add(type(value).__name__)
                    item["count"] += 1
                    item.setdefault("example", value)
        return catalog

    @staticmethod
    def _document_id(run_id: str, ticker: str) -> str:
        return f"scan:{run_id}:candidate:{ticker.upper()}"

    @staticmethod
    def _canonical_url(run_id: str, ticker: str) -> str:
        base = os.environ.get("STOCKSCOUT_CANONICAL_BASE_URL", CANONICAL_BASE_URL).rstrip("/")
        from urllib.parse import quote

        return f"{base}/scans/{quote(run_id, safe='')}/candidates/{quote(ticker.upper(), safe='')}"

    def describe_scan_fields(self, query: str = "", run_id: str = "latest") -> dict[str, Any]:
        context = self.load_run(run_id)
        records = self._full_records(context)
        catalog = self._field_catalog(records)
        normalized_query = query.casefold().replace("/", " ")
        alias = next((path for phrase, path in FIELD_QUERY_ALIASES.items() if phrase in normalized_query), None)
        terms = [alias] if alias else [term.casefold() for term in re.findall(r"[\w-]+", query) if term]
        fields = []
        for path, item in catalog.items():
            if terms and not all(term in path.casefold() for term in terms):
                continue
            fields.append(
                {
                    "field": path,
                    "types": sorted(item["types"]),
                    "count": item["count"],
                    "example": item.get("example"),
                }
            )
        fields.sort(key=lambda item: (-item["count"], item["field"]))
        return {"run": self._run_summary(context), "count": len(fields[:100]), "fields": fields[:100]}

    def screen_scan(
        self,
        filters: list[dict[str, Any]] | None = None,
        sorts: list[dict[str, Any]] | None = None,
        *,
        run_id: str = "latest",
        limit: int = 20,
    ) -> dict[str, Any]:
        context = self.load_run(run_id)
        records = self._full_records(context)
        catalog = self._field_catalog(records)
        filters = filters or []
        sorts = sorts or []
        if len(filters) > 20:
            raise StockScoutDataError("At most 20 filters are allowed")
        if len(sorts) > 3:
            raise StockScoutDataError("At most three sort fields are allowed")

        validated_filters: list[tuple[str, str, Any]] = []
        for item in filters:
            field = str(item.get("field") or "")
            operator = str(item.get("op") or "eq")
            if not FIELD_PATH_RE.fullmatch(field) or field not in catalog:
                raise StockScoutDataError(f"Unknown or non-scalar scan field: {field}")
            if operator not in FILTER_OPERATORS:
                raise StockScoutDataError(f"Unsupported filter operator: {operator}")
            validated_filters.append((field, operator, item.get("value")))

        selected = [
            record
            for record in records
            if all(
                _matches_filter(_path_value(record, field), operator, expected)
                for field, operator, expected in validated_filters
            )
        ]
        for item in reversed(sorts):
            field = str(item.get("field") or "")
            direction = str(item.get("direction") or "asc").lower()
            if not FIELD_PATH_RE.fullmatch(field) or field not in catalog:
                raise StockScoutDataError(f"Unknown or non-scalar sort field: {field}")
            if direction not in {"asc", "desc"}:
                raise StockScoutDataError("Sort direction must be asc or desc")
            selected.sort(
                key=lambda record: _sort_key(_path_value(record, field)),
                reverse=direction == "desc",
            )

        limit = _bounded_limit(limit, default=20, maximum=100)
        visible_fields = {
            "ticker",
            "price",
            "primary_setup",
            "actionability",
            "trade_status",
            "entry_risk_pct",
            "tactical_stop_level",
            "score",
            "focus_score",
            "rs_rating",
            "risk_level",
            "_scan_source",
        }
        visible_fields.update(field for field, _, _ in validated_filters)
        visible_fields.update(str(item.get("field") or "") for item in sorts)
        results = []
        for record in selected[:limit]:
            ticker = str(record["ticker"]).upper()
            values = {field: _path_value(record, field) for field in sorted(visible_fields)}
            results.append(
                {
                    "id": self._document_id(context.run_id, ticker),
                    "title": f"{ticker} — StockScout scan {context.run_id}",
                    "url": self._canonical_url(context.run_id, ticker),
                    "values": values,
                }
            )
        return {
            "run": self._run_summary(context),
            "query": {"filters": filters, "sorts": sorts, "limit": limit},
            "matched_count": len(selected),
            "count": len(results),
            "candidates": results,
        }

    def search(self, query: str, run_id: str = "latest", *, limit: int = 20) -> dict[str, Any]:
        context = self.load_run(run_id)
        query = str(query or "").strip()
        if not query:
            return {"results": []}
        records = self._full_records(context)
        terms = [term.casefold() for term in re.findall(r"[A-Za-z0-9_\-]+", query)]
        scored: list[tuple[int, int, dict[str, Any]]] = []
        for record in records:
            ticker = str(record.get("ticker") or "").upper()
            headline = " ".join(
                str(record.get(key) or "")
                for key in ("ticker", "name", "sector", "industry", "primary_setup", "actionability", "trade_status")
            ).casefold()
            document = json.dumps(record, ensure_ascii=False, sort_keys=True).casefold()
            score = sum(8 if term == ticker.casefold() else 3 if term in headline else 1 if term in document else 0 for term in terms)
            if score:
                scored.append((score, int(record.get("_scan_order") or 0), record))
        scored.sort(key=lambda item: (-item[0], item[1], str(item[2].get("ticker") or "")))
        results = []
        for _, _, record in scored[: _bounded_limit(limit, default=20, maximum=50)]:
            ticker = str(record["ticker"]).upper()
            results.append(
                {
                    "id": self._document_id(context.run_id, ticker),
                    "title": f"{ticker} — {record.get('primary_setup') or 'scan candidate'} — {context.run_id}",
                    "url": self._canonical_url(context.run_id, ticker),
                }
            )
        return {"results": results}

    def fetch(self, identifier: str) -> dict[str, Any]:
        match = re.fullmatch(r"scan:(.+):candidate:([A-Za-z0-9._-]{1,20})", str(identifier))
        if not match:
            raise StockScoutDataError("Invalid StockScout document id")
        run_id, ticker = match.group(1), match.group(2).upper()
        context = self.load_run(run_id)
        record = next(
            (row for row in self._full_records(context) if str(row.get("ticker") or "").upper() == ticker),
            None,
        )
        if record is None:
            raise StockScoutDataError(f"No candidate found for {ticker!r}")
        return {
            "id": self._document_id(context.run_id, ticker),
            "title": f"{ticker} — StockScout scan {context.run_id}",
            "text": json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2),
            "url": self._canonical_url(context.run_id, ticker),
            "metadata": {
                "run_id": context.run_id,
                "scan_date": context.metadata.get("scan_date") or context.metadata.get("base_date"),
                "market_data_date": context.metadata.get("market_data_date"),
                "price_type": "scan",
                "source": record.get("_scan_source"),
                "risk_level": record.get("risk_level"),
                "trade_status": record.get("trade_status"),
            },
        }

    def _run_summary(self, context: RunContext) -> dict[str, Any]:
        meta = context.metadata
        counts = Counter(str(row.get("actionability") or "unknown") for row in context.records)
        return {
            "run_id": context.run_id,
            "scan_date": meta.get("scan_date") or meta.get("base_date"),
            "market_data_date": meta.get("market_data_date"),
            "market_regime": meta.get("market_regime"),
            "candidate_count": meta.get("candidate_count"),
            "valid_count": meta.get("valid_count"),
            "coverage_pct": meta.get("coverage_pct"),
            "fresh_pct": meta.get("fresh_pct"),
            "stale_count": meta.get("stale_count"),
            "data_status": meta.get("data_status"),
            "partial": bool(meta.get("partial", False)),
            "partial_reason": meta.get("partial_reason"),
            "ai_ranking": meta.get("ai_ranking"),
            "ai_skip_reason": meta.get("ai_skip_reason"),
            "release_eligible": meta.get("release_eligible"),
            "review_schema_version": meta.get("review_schema_version"),
            "review_source": context.review_source,
            "review_record_count": len(context.records),
            "actionability_counts": dict(sorted(counts.items())),
            "price_type": "scan",
        }

    def get_scan_status(self, run_id: str = "latest") -> dict[str, Any]:
        context = self.load_run(run_id)
        status = self._run_summary(context)
        limitations: list[str] = []
        if status["partial"]:
            limitations.append("scan_partial")
        if status["release_eligible"] is False:
            limitations.append("not_release_eligible")
        if status["stale_count"]:
            limitations.append("stale_symbols_present")
        if status["market_data_date"] is None:
            limitations.append("market_data_date_missing")
        status["limitations"] = limitations
        return status

    def _envelope(
        self,
        context: RunContext,
        candidates: Iterable[dict[str, Any]],
        *,
        query: dict[str, Any],
    ) -> dict[str, Any]:
        rows = [_compact_record(row) for row in candidates]
        return {
            "run": self._run_summary(context),
            "query": query,
            "count": len(rows),
            "candidates": rows,
        }

    def list_actionable(
        self,
        run_id: str = "latest",
        *,
        limit: int = 3,
        min_rs: float | None = None,
        min_score: float | None = None,
        max_stop_pct: float | None = None,
        require_30w_up: bool = False,
    ) -> dict[str, Any]:
        context = self.load_run(run_id)
        limit = _bounded_limit(limit, default=3, maximum=20)
        rows = filter_review_records(
            context.records,
            actionability="actionable_now",
            min_rs=min_rs,
            min_score=min_score,
            require_30w_up=require_30w_up,
            max_stop_pct=max_stop_pct,
            limit=200,
        )
        rows = [
            row
            for row in rows
            if str(row.get("phase") or "") not in {"extended", "extended_leader", "vertical_run"}
        ]
        return self._envelope(
            context,
            rows[:limit],
            query={
                "actionability": ["actionable_now"],
                "min_rs": min_rs,
                "min_score": min_score,
                "max_stop_pct": max_stop_pct,
                "require_30w_up": require_30w_up,
                "limit": limit,
            },
        )

    def list_watch(
        self,
        run_id: str = "latest",
        *,
        limit: int = 20,
        min_rs: float | None = None,
        min_score: float | None = None,
        max_stop_pct: float | None = None,
        require_30w_up: bool = False,
    ) -> dict[str, Any]:
        context = self.load_run(run_id)
        limit = _bounded_limit(limit, default=20)
        rows = filter_review_records(
            context.records,
            actionability=("near_actionable", "forming", "watch"),
            min_rs=min_rs,
            min_score=min_score,
            require_30w_up=require_30w_up,
            max_stop_pct=max_stop_pct,
            limit=limit,
        )
        return self._envelope(
            context,
            rows,
            query={
                "actionability": ["near_actionable", "forming", "watch"],
                "min_rs": min_rs,
                "min_score": min_score,
                "max_stop_pct": max_stop_pct,
                "require_30w_up": require_30w_up,
                "limit": limit,
            },
        )

    def list_by_setup(
        self,
        setup_name: str,
        run_id: str = "latest",
        *,
        actionability: str | None = None,
        min_rs: float | None = None,
        min_score: float | None = None,
        max_width: float | None = None,
        min_rvol: float | None = None,
        min_close_location: float | None = None,
        max_breakout_age: int | None = None,
        require_30w_up: bool = False,
        max_stop_pct: float | None = None,
        include_excluded: bool = False,
        limit: int = 20,
    ) -> dict[str, Any]:
        if not setup_name or any(ch in setup_name for ch in ("/", "\\", "..")):
            raise StockScoutDataError("Invalid setup name")
        context = self.load_run(run_id)
        setup_path = context.run_dir / "setup_candidates" / f"{setup_name}.json"
        if setup_path.exists():
            setup_rows = _records_from_setup_payload(_load_json(setup_path))
        else:
            setup_rows = context.records
        limit = _bounded_limit(limit, default=20)
        rows = filter_review_records(
            setup_rows,
            setup=setup_name,
            actionability=actionability,
            min_rs=min_rs,
            min_score=min_score,
            max_width=max_width,
            min_rvol=min_rvol,
            min_close_location=min_close_location,
            max_breakout_age=max_breakout_age,
            require_30w_up=require_30w_up,
            max_stop_pct=max_stop_pct,
            include_excluded=include_excluded,
            limit=limit,
        )
        return self._envelope(
            context,
            rows,
            query={
                "setup": setup_name,
                "actionability": actionability,
                "min_rs": min_rs,
                "min_score": min_score,
                "max_width": max_width,
                "min_rvol": min_rvol,
                "min_close_location": min_close_location,
                "max_breakout_age": max_breakout_age,
                "require_30w_up": require_30w_up,
                "max_stop_pct": max_stop_pct,
                "include_excluded": include_excluded,
                "limit": limit,
            },
        )

    def explain_candidate(
        self,
        identifier: str,
        run_id: str = "latest",
        *,
        setup: str | None = None,
    ) -> dict[str, Any]:
        context = self.load_run(run_id)
        identifier = str(identifier).strip()
        if not identifier:
            raise StockScoutDataError("Candidate identifier is required")

        exact = next(
            (
                row
                for row in context.records
                if str(row.get("proposal_id") or "") == identifier
                and (setup is None or row.get("setup") == setup)
            ),
            None,
        )
        record = exact or explain_review_record(context.records, identifier, setup)
        if record is None:
            raise StockScoutDataError(
                f"No candidate found for {identifier!r}"
                + (f" and setup {setup!r}" if setup else "")
            )
        return {
            "run": self._run_summary(context),
            "candidate": record,
            "price_type": "scan",
        }

    def _raw_candidates(self, run_dir: Path) -> list[dict[str, Any]]:
        payload = _load_json(run_dir / "candidates.json")
        if not isinstance(payload, list):
            raise StockScoutDataError(f"Invalid candidates payload: {run_dir / 'candidates.json'}")
        return [row for row in payload if isinstance(row, dict)]

    def list_volume_events(
        self,
        run_id: str = "latest",
        *,
        direction: str = "both",
        min_rvol: float = 1.5,
        limit: int = 20,
    ) -> dict[str, Any]:
        direction = direction.lower().strip()
        if direction not in {"both", "bullish", "bearish"}:
            raise StockScoutDataError("direction must be bullish, bearish, or both")
        min_rvol = max(0.0, float(min_rvol))
        limit = _bounded_limit(limit, default=20)
        context = self.load_run(run_id)
        events: list[dict[str, Any]] = []

        # Setup-level ignition events preserve breakout phase and structure.
        for row in context.records:
            rvol = _finite_float(row.get("breakout_rvol"))
            if rvol is None or rvol < min_rvol:
                continue
            close_location = _finite_float(row.get("close_location"))
            warnings = {str(v) for v in (row.get("warnings") or [])}
            phase = str(row.get("phase") or "")
            bearish = (
                (close_location is not None and close_location <= 0.35)
                or "ma_cluster_failed_follow_through" in warnings
                or phase in {"failed_breakout", "breakdown"}
            )
            event_direction = "bearish" if bearish else "bullish"
            if direction != "both" and direction != event_direction:
                continue
            events.append(
                {
                    "ticker": row.get("ticker"),
                    "direction": event_direction,
                    "source": "setup_breakout",
                    "setup": row.get("setup"),
                    "phase": row.get("phase"),
                    "scan_price": row.get("scan_price"),
                    "relative_volume": rvol,
                    "close_location": close_location,
                    "rs_rating": row.get("rs_rating"),
                    "weekly_30w_slope_pct": row.get("weekly_30w_slope_pct"),
                    "warnings": sorted(warnings),
                    "event_score": round(
                        rvol * (1.0 + abs((close_location or 0.5) - 0.5)),
                        3,
                    ),
                }
            )

        # Raw daily high-volume moves supply bearish events even without a long setup.
        for candidate in self._raw_candidates(context.run_dir):
            rvol = _first_float(candidate.get("rvol_today"), candidate.get("volume_ratio_50d"))
            ret_1d = _finite_float(candidate.get("ret_1d_pct"))
            if rvol is None or rvol < min_rvol or ret_1d is None or ret_1d == 0:
                continue
            event_direction = "bullish" if ret_1d > 0 else "bearish"
            if direction != "both" and direction != event_direction:
                continue
            events.append(
                {
                    "ticker": str(candidate.get("ticker") or "").upper(),
                    "direction": event_direction,
                    "source": "daily_price_volume",
                    "setup": candidate.get("primary_setup"),
                    "phase": candidate.get("actionability_reason"),
                    "scan_price": _finite_float(candidate.get("price")),
                    "relative_volume": rvol,
                    "return_1d_pct": ret_1d,
                    "rs_rating": _finite_float(candidate.get("rs_rating")),
                    "event_score": round(rvol * abs(ret_1d), 3),
                }
            )

        deduped: dict[tuple[str, str, str], dict[str, Any]] = {}
        for event in events:
            key = (
                str(event.get("ticker") or ""),
                str(event.get("direction") or ""),
                str(event.get("setup") or event.get("source") or ""),
            )
            existing = deduped.get(key)
            if existing is None or float(event.get("event_score") or 0) > float(
                existing.get("event_score") or 0
            ):
                deduped[key] = event
        selected = sorted(
            deduped.values(),
            key=lambda row: (
                -float(row.get("event_score") or 0),
                str(row.get("ticker") or ""),
            ),
        )[:limit]
        return {
            "run": self._run_summary(context),
            "query": {
                "direction": direction,
                "min_rvol": min_rvol,
                "limit": limit,
            },
            "count": len(selected),
            "events": selected,
        }
