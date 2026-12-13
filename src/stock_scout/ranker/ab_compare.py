"""A/B compare two AI rankers (e.g. Haiku vs Sonnet) on the same candidate set.

Produces:
  - top-N overlap percentage
  - per-ticker delta (rank A vs rank B, verdict A vs verdict B)
  - reject overrides (A says actionable, B says reject — or vice versa)
  - cost delta

Use via the `scout ranker compare` CLI or programmatically. Reads
`candidates.json` from a report folder, calls each ranker independently, and
writes a comparison markdown report.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from stock_scout.config.schema import AIRankerConfig, Settings
from stock_scout.ranker.base import (
    BaseRanker,
    RankerCallResult,
    build_ranker,
    candidates_to_ranker_input,
)
from stock_scout.ranker.io_schema import RankedCandidate
from stock_scout.scoring.models import Candidate
from stock_scout.utils.logging import get_logger

log = get_logger(__name__)


@dataclass
class PerTickerComparison:
    ticker: str
    rank_a: int | None = None
    rank_b: int | None = None
    verdict_a: str | None = None
    verdict_b: str | None = None
    score_a: float | None = None
    score_b: float | None = None

    @property
    def rank_delta(self) -> int | None:
        if self.rank_a is None or self.rank_b is None:
            return None
        return self.rank_b - self.rank_a

    @property
    def verdict_disagreement(self) -> bool:
        if self.verdict_a is None or self.verdict_b is None:
            return False
        return self.verdict_a != self.verdict_b


@dataclass
class ABReport:
    model_a: str
    model_b: str
    cost_a: float | None
    cost_b: float | None
    parsed_a: bool
    parsed_b: bool
    n_a: int
    n_b: int
    top10_overlap_pct: float
    verdict_disagreements: int
    reject_overrides_a_to_b: list[str] = field(default_factory=list)  # A actionable, B reject
    reject_overrides_b_to_a: list[str] = field(default_factory=list)  # B actionable, A reject
    per_ticker: list[PerTickerComparison] = field(default_factory=list)
    raw_response_a: str = ""
    raw_response_b: str = ""

    def to_markdown(self) -> str:
        cost_delta = (self.cost_b or 0) - (self.cost_a or 0)
        lines = [
            f"# Ranker A/B comparison",
            "",
            f"**Model A:** `{self.model_a}` — cost ≈ ${self.cost_a or 0:.4f}, parsed={self.parsed_a}, ranked={self.n_a}",
            f"**Model B:** `{self.model_b}` — cost ≈ ${self.cost_b or 0:.4f}, parsed={self.parsed_b}, ranked={self.n_b}",
            f"**Cost delta (B − A):** ${cost_delta:+.4f}",
            "",
            f"**Top-10 overlap:** {self.top10_overlap_pct:.0f}%",
            f"**Verdict disagreements:** {self.verdict_disagreements}",
            f"**Reject overrides A→B (A actionable, B reject):** {len(self.reject_overrides_a_to_b)}",
            f"**Reject overrides B→A (B actionable, A reject):** {len(self.reject_overrides_b_to_a)}",
            "",
            "## Per-ticker (sorted by |rank delta| descending)",
            "",
            "| Ticker | Rank A | Rank B | Δ | Verdict A | Verdict B | Score A | Score B |",
            "|---|---|---|---|---|---|---|---|",
        ]
        rows = sorted(
            self.per_ticker,
            key=lambda p: (abs(p.rank_delta) if p.rank_delta is not None else 999),
            reverse=True,
        )
        for p in rows[:50]:
            ra = "-" if p.rank_a is None else str(p.rank_a)
            rb = "-" if p.rank_b is None else str(p.rank_b)
            dr = "-" if p.rank_delta is None else f"{p.rank_delta:+d}"
            va = p.verdict_a or "-"
            vb = p.verdict_b or "-"
            sa = "-" if p.score_a is None else f"{p.score_a:.0f}"
            sb = "-" if p.score_b is None else f"{p.score_b:.0f}"
            lines.append(f"| {p.ticker} | {ra} | {rb} | {dr} | {va} | {vb} | {sa} | {sb} |")
        if self.reject_overrides_a_to_b:
            lines += ["", "## Tickers A liked but B rejected", ""]
            for t in self.reject_overrides_a_to_b:
                lines.append(f"- {t}")
        if self.reject_overrides_b_to_a:
            lines += ["", "## Tickers B liked but A rejected", ""]
            for t in self.reject_overrides_b_to_a:
                lines.append(f"- {t}")
        return "\n".join(lines)


def _index_by_ticker(ranked: list[RankedCandidate]) -> dict[str, RankedCandidate]:
    return {r.ticker.upper(): r for r in ranked}


def _is_actionable_verdict(r: RankedCandidate) -> bool:
    return r.verdict in ("actionable", "watch")


def _is_reject_verdict(r: RankedCandidate) -> bool:
    return r.verdict.startswith("reject_") or r.verdict in {
        "avoid",
        "extended",
        "insufficient_data",
    }


def compare_results(call_a: RankerCallResult, call_b: RankerCallResult) -> ABReport:
    map_a = _index_by_ticker(call_a.ranked)
    map_b = _index_by_ticker(call_b.ranked)
    tickers = sorted(set(map_a) | set(map_b))

    per_ticker: list[PerTickerComparison] = []
    disagree = 0
    reject_a_to_b: list[str] = []
    reject_b_to_a: list[str] = []
    for t in tickers:
        ra = map_a.get(t)
        rb = map_b.get(t)
        cmp = PerTickerComparison(
            ticker=t,
            rank_a=ra.overall_rank if ra else None,
            rank_b=rb.overall_rank if rb else None,
            verdict_a=ra.verdict if ra else None,
            verdict_b=rb.verdict if rb else None,
            score_a=ra.score if ra else None,
            score_b=rb.score if rb else None,
        )
        per_ticker.append(cmp)
        if cmp.verdict_disagreement:
            disagree += 1
        if ra and rb:
            if _is_actionable_verdict(ra) and _is_reject_verdict(rb):
                reject_a_to_b.append(t)
            if _is_actionable_verdict(rb) and _is_reject_verdict(ra):
                reject_b_to_a.append(t)

    # Top-10 overlap (by overall_rank among non-rejected entries)
    top_a = {r.ticker.upper() for r in call_a.ranked if r.overall_rank and r.overall_rank <= 10}
    top_b = {r.ticker.upper() for r in call_b.ranked if r.overall_rank and r.overall_rank <= 10}
    overlap = len(top_a & top_b)
    overlap_pct = (overlap / max(1, len(top_a | top_b))) * 100.0

    return ABReport(
        model_a=call_a.model_used,
        model_b=call_b.model_used,
        cost_a=call_a.cost_usd_estimate,
        cost_b=call_b.cost_usd_estimate,
        parsed_a=call_a.parsed_ok,
        parsed_b=call_b.parsed_ok,
        n_a=len(call_a.ranked),
        n_b=len(call_b.ranked),
        top10_overlap_pct=overlap_pct,
        verdict_disagreements=disagree,
        reject_overrides_a_to_b=reject_a_to_b,
        reject_overrides_b_to_a=reject_b_to_a,
        per_ticker=per_ticker,
        raw_response_a=call_a.raw_response,
        raw_response_b=call_b.raw_response,
    )


def compare_models(
    *,
    settings: Settings,
    candidates: list[Candidate],
    as_of: str,
    primary_provider: str,
    secondary_provider: str | None,
    universe_size: int,
    model_a: tuple[str, str],   # (provider, model)
    model_b: tuple[str, str],
    top_n: int | None = None,
) -> ABReport:
    """Run two rankers against the same candidate list and compare."""
    cfg_base = settings.ai_ranker
    if top_n is None:
        top_n = min(settings.scoring.top_n_for_ai, settings.ai_ranker.max_candidates)
    candidates = sorted(
        candidates,
        key=lambda c: (
            c.focus_score is not None,
            c.focus_score if c.focus_score is not None else c.score,
            c.score,
        ),
        reverse=True,
    )[:top_n]

    ranker_input = candidates_to_ranker_input(
        candidates,
        cfg_base,
        as_of=as_of,
        primary_provider=primary_provider,
        secondary_provider=secondary_provider,
        universe_size=universe_size,
        top_n=top_n,
    )

    def _make(provider: str, model: str) -> BaseRanker:
        sub = settings.model_copy(deep=True)
        sub.ai_ranker.provider = provider  # type: ignore[assignment]
        sub.ai_ranker.model = model
        r = build_ranker(sub)
        if r is None:
            raise RuntimeError(f"build_ranker returned None for {provider}/{model}")
        return r

    log.info("ranker.ab.calling", model=f"{model_a[0]}/{model_a[1]}")
    ranker_a = _make(*model_a)
    call_a = ranker_a.rank(ranker_input)
    log.info("ranker.ab.calling", model=f"{model_b[0]}/{model_b[1]}")
    ranker_b = _make(*model_b)
    call_b = ranker_b.rank(ranker_input)

    return compare_results(call_a, call_b)


def write_ab_report(out_dir: Path, report: ABReport) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "comparison.md"
    md_path.write_text(report.to_markdown(), encoding="utf-8")
    (out_dir / "raw_a.json").write_text(report.raw_response_a or "", encoding="utf-8")
    (out_dir / "raw_b.json").write_text(report.raw_response_b or "", encoding="utf-8")
    summary = {
        "model_a": report.model_a,
        "model_b": report.model_b,
        "cost_a": report.cost_a,
        "cost_b": report.cost_b,
        "parsed_a": report.parsed_a,
        "parsed_b": report.parsed_b,
        "n_a": report.n_a,
        "n_b": report.n_b,
        "top10_overlap_pct": report.top10_overlap_pct,
        "verdict_disagreements": report.verdict_disagreements,
        "reject_overrides_a_to_b": report.reject_overrides_a_to_b,
        "reject_overrides_b_to_a": report.reject_overrides_b_to_a,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return md_path
