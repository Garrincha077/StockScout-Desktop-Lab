from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def _write(path: str, text: str) -> None:
    (ROOT / path).write_text(text, encoding="utf-8")


def replace_once(path: str, old: str, new: str, *, marker: str) -> None:
    text = _read(path)
    if marker in text:
        return
    if old not in text:
        raise RuntimeError(f"Patch marker not found in {path}: {old[:120]!r}")
    _write(path, text.replace(old, new, 1))


def patch_cli() -> None:
    path = "src/stock_scout/cli.py"
    replace_once(
        path,
        "from stock_scout.reporting.markdown import render_markdown_report, write_markdown_report\nfrom stock_scout.reporting.runs import (\n",
        "from stock_scout.reporting.markdown import render_markdown_report, write_markdown_report\n"
        "from stock_scout.reporting.review import write_review_artifacts\n"
        "from stock_scout.reporting.runs import (\n",
        marker="from stock_scout.reporting.review import write_review_artifacts",
    )

    metadata_block = '''    regime_snapshot = run_result.stats.regime or {}
    market_regime = (
        regime_snapshot.get("regime")
        or regime_snapshot.get("label")
        or regime_snapshot.get("state")
        or regime_snapshot.get("name")
        or "unknown"
    )
    partial_reasons: list[str] = []
    if run_result.stats.data_status != "OK":
        partial_reasons.append(f"data_status={run_result.stats.data_status}")
    if marketdata_status.get("marketdata_partial_update"):
        partial_reasons.append(
            str(marketdata_status.get("marketdata_update_stop_reason") or "marketdata_partial_update")
        )
    stale_count = marketdata_status.get("marketdata_stale_eligible_tickers")
    if isinstance(stale_count, (int, float)) and stale_count > 0:
        partial_reasons.append(f"stale_eligible_tickers={int(stale_count)}")
    partial = bool(partial_reasons)
    if ranked:
        ai_ranking = "completed"
    elif ai_skip_reason in {"disabled_by_cli", "disabled_in_config", "no_ranker_chain"}:
        ai_ranking = "skipped"
    elif ai_skip_reason:
        ai_ranking = "failed"
    else:
        ai_ranking = "not_run"
    release_eligible = bool(
        not partial
        and float(run_result.stats.coverage_pct or 0.0) >= 99.0
        and not run_result.stats.rs_rating_low_confidence
    )
    stats_dict.update(
        {
            "scan_date": as_of,
            "market_data_date": marketdata_status.get("marketdata_latest_bar") or as_of,
            "market_regime": market_regime,
            "candidate_count": len(run_result.candidates),
            "valid_count": run_result.stats.prefilter_passed,
            "partial": partial,
            "partial_reason": "; ".join(partial_reasons) if partial_reasons else None,
            "ai_ranking": ai_ranking,
            "release_eligible": release_eligible,
            "review_schema_version": 1,
        }
    )

'''
    replace_once(
        path,
        "    if settings.reports.output_markdown:\n",
        metadata_block + "    if settings.reports.output_markdown:\n",
        marker='"review_schema_version": 1',
    )
    replace_once(
        path,
        '    write_run_metadata(out / "run_metadata.json", stats_dict)\n    print_console_summary(',
        '    write_run_metadata(out / "run_metadata.json", stats_dict)\n'
        '    review_paths = write_review_artifacts(\n'
        '        out,\n'
        '        run_result.candidates,\n'
        '        getattr(run_result, "excluded", None),\n'
        '        stats_dict,\n'
        '    )\n'
        '    console.print(\n'
        '        f"[green]Wrote[/] {review_paths[\'review_candidates\']} "\n'
        '        f"({len(review_paths) - 1} setup indexes)"\n'
        '    )\n'
        '    print_console_summary(',
        marker="review_paths = write_review_artifacts(",
    )


def patch_api() -> None:
    path = "api/main.py"
    replace_once(
        path,
        "from stock_scout.scoring.trade_plan import derive_trade_readiness\n",
        "from stock_scout.scoring.trade_plan import derive_trade_readiness\n"
        "from stock_scout.reporting.review import (\n"
        "    build_review_records,\n"
        "    explain_review_record,\n"
        "    filter_review_records,\n"
        ")\n",
        marker="from stock_scout.reporting.review import (",
    )

    helpers = '''
def _load_review_payload(date: str) -> dict:
    """Load the compact review artifact, or build it for an older run."""
    fp = _run_dir(date) / "review_candidates.json"
    if fp.exists():
        try:
            payload = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(payload.get("candidates"), list):
                return payload
            if isinstance(payload, list):
                return {"schema_version": 1, "run": {}, "count": len(payload), "candidates": payload}
        except Exception as e:  # noqa: BLE001
            log.warning("api.review_payload_unreadable date=%s error=%r", date, e)
    records = build_review_records(_load_candidates(date), _load_excluded(date))
    metadata_path = _run_dir(date) / "run_metadata.json"
    metadata = {}
    if metadata_path.exists():
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            metadata = {}
    return {
        "schema_version": 1,
        "run": metadata,
        "count": len(records),
        "candidates": records,
        "generated_on_demand": True,
    }


def _find_full_candidate(date: str, ticker: str) -> dict | None:
    ticker_up = ticker.upper()
    for row in [*_load_candidates(date), *_load_excluded(date)]:
        if str(row.get("ticker") or "").upper() == ticker_up:
            return row
    return None

'''
    replace_once(
        path,
        "\ndef _trade_alert_suggestions(c: dict, trade_plan: TradePlan) -> list[str]:\n",
        helpers + "\ndef _trade_alert_suggestions(c: dict, trade_plan: TradePlan) -> list[str]:\n",
        marker="def _load_review_payload(date: str)",
    )

    endpoints = '''

@app.get("/api/runs/{date}/review/status")
def review_status(date: str) -> dict:
    payload = _load_review_payload(date)
    records = payload.get("candidates") or []
    setup_counts: dict[str, int] = {}
    actionability_counts: dict[str, int] = {}
    for row in records:
        setup = str(row.get("setup") or "unknown")
        bucket = str(row.get("actionability") or "watch")
        setup_counts[setup] = setup_counts.get(setup, 0) + 1
        actionability_counts[bucket] = actionability_counts.get(bucket, 0) + 1
    return {
        "schema_version": payload.get("schema_version", 1),
        "run": payload.get("run") or {},
        "count": len(records),
        "setup_counts": setup_counts,
        "actionability_counts": actionability_counts,
        "generated_on_demand": bool(payload.get("generated_on_demand")),
    }


@app.get("/api/runs/{date}/review/by-setup/{setup_name}")
def list_by_setup(
    date: str,
    setup_name: str,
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
) -> dict:
    payload = _load_review_payload(date)
    items = filter_review_records(
        payload.get("candidates") or [],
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
    return {
        "run": payload.get("run") or {},
        "setup": setup_name,
        "count": len(items),
        "filters": {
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
            "limit": max(1, min(limit, 200)),
        },
        "items": items,
    }


@app.get("/api/runs/{date}/review/explain/{ticker}")
def explain_candidate_review(date: str, ticker: str, setup: str | None = None) -> dict:
    payload = _load_review_payload(date)
    review = explain_review_record(payload.get("candidates") or [], ticker, setup)
    if review is None:
        detail = f"{ticker.upper()} setup={setup}" if setup else ticker.upper()
        raise HTTPException(status_code=404, detail=f"No review candidate for {detail} in run {date}")
    candidate = _find_full_candidate(date, ticker)
    return {
        "run": payload.get("run") or {},
        "review": review,
        "candidate": candidate,
    }
'''
    replace_once(
        path,
        "\ndef _stage_alert_suggestions(stage: dict) -> list[str]:\n",
        endpoints + "\n\ndef _stage_alert_suggestions(stage: dict) -> list[str]:\n",
        marker='@app.get("/api/runs/{date}/review/status")',
    )


def main() -> None:
    patch_cli()
    patch_api()


if __name__ == "__main__":
    main()
