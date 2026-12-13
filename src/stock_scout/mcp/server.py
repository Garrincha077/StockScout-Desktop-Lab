from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from stock_scout.mcp.data import StockScoutData

mcp = FastMCP(
    "StockScout",
    instructions=(
        "StockScout is read-only research data. Always state the scan date and that prices are "
        "scan prices, never live prices. Never hide risk or excluded flags. Persona/setup rules "
        "are transcriptions, not measured edges. Position sizing is allowed only for entry_ready "
        "records with a non-null tactical_stop_level. Use search/fetch for company knowledge and "
        "screen_scan for precise numeric filters."
    ),
)
_DATA = StockScoutData.from_environment()
READ_ONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)


class SearchResult(BaseModel):
    id: str
    title: str
    url: str


class SearchOutput(BaseModel):
    results: list[SearchResult]


class FetchOutput(BaseModel):
    id: str
    title: str
    text: str
    url: str
    metadata: dict[str, Any] | None = None


class ScanFilter(BaseModel):
    field: str
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in", "contains", "is_true", "is_false"] = "eq"
    value: str | float | int | bool | list[str | float | int | bool] | None = None


class ScanSort(BaseModel):
    field: str
    direction: Literal["asc", "desc"] = "asc"


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def search(query: str) -> SearchOutput:
    """Use this when ChatGPT or Work needs to find candidates in the latest full scan."""
    return SearchOutput.model_validate(_DATA.search(query))


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def fetch(id: str) -> FetchOutput:
    """Use this after search to retrieve one complete candidate with citation metadata."""
    return FetchOutput.model_validate(_DATA.fetch(id))


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def describe_scan_fields(query: str = "") -> dict[str, Any]:
    """Use this when you need the allowlisted field path for a requested indicator or criterion."""
    return _DATA.describe_scan_fields(query)


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def screen_scan(
    filters: list[ScanFilter] | None = None,
    sort: list[ScanSort] | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Use this for precise filtering and sorting of every row in the latest full scan."""
    return _DATA.screen_scan(
        [item.model_dump() for item in (filters or [])],
        [item.model_dump() for item in (sort or [])],
        limit=limit,
    )


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def get_scan_status(run_id: str = "latest") -> dict[str, Any]:
    """Return scan date, market-data date, regime, completeness, AI status and release eligibility.

    Prices in all StockScout MCP responses are scan prices, never live prices.
    """

    return _DATA.get_scan_status(run_id)


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def list_actionable(
    run_id: str = "latest",
    limit: int = 3,
    min_rs: float | None = None,
    min_score: float | None = None,
    max_stop_pct: float | None = None,
    require_30w_up: bool = False,
) -> dict[str, Any]:
    """List the highest-ranked candidates marked actionable_now.

    Use the optional filters to raise the bar in an Under Pressure or risk-off regime.
    The default limit is three to avoid filling the list with weak setups.
    """

    return _DATA.list_actionable(
        run_id,
        limit=limit,
        min_rs=min_rs,
        min_score=min_score,
        max_stop_pct=max_stop_pct,
        require_30w_up=require_30w_up,
    )


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def list_watch(
    run_id: str = "latest",
    limit: int = 20,
    min_rs: float | None = None,
    min_score: float | None = None,
    max_stop_pct: float | None = None,
    require_30w_up: bool = False,
) -> dict[str, Any]:
    """List near_actionable, forming and watch candidates from a StockScout run."""

    return _DATA.list_watch(
        run_id,
        limit=limit,
        min_rs=min_rs,
        min_score=min_score,
        max_stop_pct=max_stop_pct,
        require_30w_up=require_30w_up,
    )


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def list_by_setup(
    setup_name: str,
    run_id: str = "latest",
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
    """Filter candidates for one setup, for example ma_cluster_volume_breakout."""

    return _DATA.list_by_setup(
        setup_name,
        run_id,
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


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def list_volume_events(
    run_id: str = "latest",
    direction: str = "both",
    min_rvol: float = 1.5,
    limit: int = 20,
) -> dict[str, Any]:
    """List bullish and/or bearish high-volume events from setup and daily scan data."""

    return _DATA.list_volume_events(
        run_id,
        direction=direction,
        min_rvol=min_rvol,
        limit=limit,
    )


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def explain_candidate(
    identifier: str,
    run_id: str = "latest",
    setup: str | None = None,
) -> dict[str, Any]:
    """Return the complete audit record for a ticker or stable proposal_id."""

    return _DATA.explain_candidate(identifier, run_id, setup=setup)


def main() -> None:
    """Run the read-only StockScout MCP server over stdio."""

    mcp.run()


if __name__ == "__main__":
    main()
