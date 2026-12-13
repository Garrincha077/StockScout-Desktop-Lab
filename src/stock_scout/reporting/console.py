from __future__ import annotations

from rich.console import Console
from rich.table import Table

from stock_scout.ranker.io_schema import RankedCandidate
from stock_scout.scoring.models import Candidate

console = Console()


def _fmt_price(x: float | None) -> str:
    return f"${x:,.2f}" if x is not None else "n/a"


def _fmt_pct(x: float | None) -> str:
    return f"{x:+.1f}%" if x is not None else "n/a"


def print_console_summary(
    candidates: list[Candidate],
    ranked: list[RankedCandidate],
    stats: dict,
    as_of: str,
    top_n: int = 20,
) -> None:
    console.rule(f"[bold green]US Stock Scout — {as_of}")
    console.print(
        f"[bold]Universe:[/] {stats.get('universe_size')}  "
        f"[bold]Candidates:[/] {len(candidates)}  "
        f"[bold]Provider:[/] {stats.get('primary_provider')}"
    )

    ranked_only = sorted(
        [r for r in (ranked or []) if r.overall_rank is not None],
        key=lambda x: x.overall_rank or 0,
    )
    if ranked_only:
        t = Table(title=f"Top {min(top_n, len(ranked_only))} AI-ranked", header_style="bold cyan")
        t.add_column("#", justify="right")
        t.add_column("Ticker", style="bold")
        t.add_column("Setup")
        t.add_column("Verdict")
        t.add_column("Score", justify="right")
        t.add_column("Entry")
        t.add_column("Trigger", justify="right")
        t.add_column("AI inval. (not sizing)", justify="right")
        t.add_column("Comment", overflow="fold", max_width=60)
        for r in ranked_only[:top_n]:
            t.add_row(
                str(r.overall_rank),
                r.ticker,
                r.setup_type,
                r.verdict,
                f"{r.score:.0f}",
                r.ideal_entry_style,
                _fmt_price(r.trigger_level),
                _fmt_price(r.invalidation_level),
                r.short_comment,
            )
        console.print(t)
    else:
        t = Table(title=f"Top {top_n} deterministic candidates", header_style="bold cyan")
        t.add_column("#", justify="right")
        t.add_column("Ticker", style="bold")
        t.add_column("Setup")
        t.add_column("Score", justify="right")
        t.add_column("Close", justify="right")
        t.add_column("d52w", justify="right")
        t.add_column("RS 6m", justify="right")
        for i, c in enumerate(candidates[:top_n], start=1):
            t.add_row(
                str(i),
                c.ticker,
                c.primary_setup or "—",
                f"{c.score:.1f}",
                _fmt_price(c.price),
                _fmt_pct(c.distance_to_52w_high_pct),
                _fmt_pct(c.rs_score_6m),
            )
        console.print(t)
