from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Force UTF-8 stdout/stderr on Windows so non-ASCII chars in rich tables / logs
# don't crash on the default cp1252 console encoding.
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, io.UnsupportedOperation):
        pass

import typer
from rich.console import Console

from stock_scout.config.loader import load_config
from stock_scout.data.cache import ParquetCache
from stock_scout.data.factory import build_provider
from stock_scout.data.universe import build_universe, build_universe_registry, load_smoke_universe
from stock_scout.pipeline.orchestrator import PipelineRunner
from stock_scout.ranker.base import (
    build_ranker_chain,
    candidates_to_ranker_input,
    rank_with_fallback,
)
from stock_scout.ranker.cache import RankerCache
from stock_scout.ranker.io_schema import RankedCandidate
from stock_scout.reporting.console import print_console_summary
from stock_scout.reporting.csv_writer import write_candidates_csv, write_excluded_csv
from stock_scout.reporting.json_writer import (
    write_candidates_json,
    write_excluded_json,
    write_groups_json,
    write_prompt_artifacts,
    write_ranked_json,
    write_returns_json,
    write_run_metadata,
    write_stages_json,
)
from stock_scout.reporting.markdown import render_markdown_report, write_markdown_report
from stock_scout.reporting.review import write_review_artifacts
from stock_scout.reporting.runs import (
    allocate_report_dir,
    list_report_runs,
    metadata_fields_for_run,
    read_run_metadata,
    resolve_run_id,
)
from stock_scout.scoring.models import Candidate
from stock_scout.utils.logging import configure_logging, get_logger
from stock_scout.validation.cross_check import cross_check_top_n

app = typer.Typer(no_args_is_help=True, add_completion=False)
cache_app = typer.Typer(help="Cache management commands")
universe_app = typer.Typer(help="Universe management commands")
report_app = typer.Typer(help="Report commands")


def _emit_json(payload) -> None:
    """Machine-readable JSON on stdout.

    Never `console.print`: rich wraps long values at the terminal width, which
    splits a Windows path mid-string and leaves the caller parsing broken JSON.
    That defect has now bitten three separate callers in one day - the archive
    import summary, the should-run-night decision, and report promotion. The
    last one failed a nightly run *after* it had already promoted the report
    successfully, which is the worst shape a bug can take: all the work done,
    the outcome reported as failure.
    """
    print(json.dumps(payload, indent=2))


def _one_line(text: str | None, limit: int = 240) -> str | None:
    """Collapse a message to a single bounded line, or None if there is none.

    For values that end up in JSON-lines files or in a log the caller reads a
    line at a time. DuckDB's WAL errors are the reason this exists: they embed
    newlines and two absolute Windows paths, and one of them landed in a record
    that is written one JSON object per line.
    """
    if not text:
        return None
    flat = " ".join(str(text).split())
    if not flat:
        return None
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


ranker_app = typer.Typer(help="AI ranker commands")
notify_app = typer.Typer(help="Notification commands")
sector_app = typer.Typer(help="Sector cache commands")
ipo_app = typer.Typer(help="IPO-year watchlist commands")
marketdata_app = typer.Typer(help="Local market-data store commands")
app.add_typer(cache_app, name="cache")
app.add_typer(universe_app, name="universe")
app.add_typer(report_app, name="report")
app.add_typer(ranker_app, name="ranker")
app.add_typer(notify_app, name="notify")
app.add_typer(sector_app, name="sector")
app.add_typer(ipo_app, name="ipo")
app.add_typer(marketdata_app, name="marketdata")

console = Console()
log = get_logger("cli")

_DEFAULT_AI_MODELS = {
    "claude": "claude-haiku-4-5-20251001",
    "mistral": "mistral-small-latest",
    "groq": "meta-llama/llama-4-scout-17b-16e-instruct",
    "ollama": "llama3:latest",
}


def _bootstrap(config_path: str | None = None):
    settings = load_config(config_path)
    configure_logging(settings.logging.level, str(settings.project_root / settings.logging.log_file))
    return settings


def _report_dir(settings, as_of: str) -> Path:
    reports_dir = settings.project_root / settings.reports.output_dir
    return allocate_report_dir(reports_dir, as_of)


def _read_ranked_json(path: Path) -> list[RankedCandidate]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        return [RankedCandidate.model_validate(item) for item in data]
    except Exception as e:  # noqa: BLE001
        log.warning("ranked_json.read_failed", path=str(path), error=str(e))
        return []


def _preserve_ranked_on_ai_failure(path: Path) -> tuple[list[RankedCandidate], bool]:
    existing = _read_ranked_json(path)
    if existing:
        return existing, True
    write_ranked_json(path, [])
    return [], False


def _apply_ai_override(settings, provider: str | None, model: str | None) -> None:
    if provider:
        settings.ai_ranker.provider = provider  # type: ignore[assignment]
        if not model and provider in _DEFAULT_AI_MODELS:
            settings.ai_ranker.model = _DEFAULT_AI_MODELS[provider]
    if model:
        settings.ai_ranker.model = model


def _apply_output_dir(settings, output_dir: str | None) -> None:  # noqa: ANN001
    if output_dir:
        settings.reports.output_dir = output_dir


def _apply_scan_data_mode(settings, scan_data_mode: str, *, local_data_only: bool = False) -> str:  # noqa: ANN001
    mode = "local-only" if local_data_only else str(scan_data_mode or "provider-chain").strip().lower()
    aliases = {
        "local": "local-only",
        "local_only": "local-only",
        "local-first": "local-first-yfinance",
        "local_first_yfinance": "local-first-yfinance",
        "provider": "provider-chain",
        "provider_chain": "provider-chain",
    }
    mode = aliases.get(mode, mode)
    if mode not in {"local-only", "local-first-yfinance", "provider-chain"}:
        raise ValueError("--scan-data-mode must be local-only, local-first-yfinance, or provider-chain")
    if mode == "local-only":
        settings.marketdata.scan_provider_fallback = False
    elif mode == "local-first-yfinance":
        settings.marketdata.scan_provider_fallback = True
        settings.providers.primary_data_provider = "yfinance"
        settings.providers.fallback_provider = None
        settings.providers.tertiary_fallback_provider = None
        settings.providers.deep_history_provider = None
        if hasattr(settings, "fetch"):
            settings.fetch.sector_enrich_from_profiles = False
    else:
        settings.marketdata.scan_provider_fallback = True
    return mode


def _local_eligible_scan_universe(settings) -> list[str]:
    """Return the latest DuckDB liquidity-eligible scan universe, if available."""
    if not getattr(settings.marketdata, "enabled", False):
        return []
    try:
        from stock_scout.data.market_store import MarketDataStore

        store = MarketDataStore.from_settings(settings, read_only=True, lock_timeout_seconds=10.0)
        try:
            return store.scan_universe_tickers(eligible_only=True)
        finally:
            store.close()
    except Exception as e:  # noqa: BLE001 - local scan should fall back cleanly
        console.print(f"[yellow]Local market-data universe unavailable:[/] {e}")
        log.warning("marketdata.local_universe_unavailable", error=str(e))
        return []


def _resolve_scan_universe_source(scan_universe: str, scan_data_mode: str) -> str:
    source = str(scan_universe or "auto").strip().lower()
    aliases = {
        "local": "eligible",
        "local-eligible": "eligible",
        "local_eligible": "eligible",
        "liquidity": "eligible",
        "liquidity-eligible": "eligible",
        "built": "legacy",
        "build": "legacy",
    }
    source = aliases.get(source, source)
    if source not in {"auto", "eligible", "legacy"}:
        raise ValueError("--scan-universe must be auto, eligible, or legacy")
    if source == "auto":
        return "eligible" if scan_data_mode in {"local-only", "local-first-yfinance"} else "legacy"
    return source


def _env_bool(name: str) -> bool:
    return str(os.environ.get(name, "")).strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str) -> int:
    try:
        return int(str(os.environ.get(name, "0")).strip() or "0")
    except ValueError:
        return 0


def _marketdata_status_for_run(settings) -> dict:
    status = {
        "marketdata_partial_update": _env_bool("STOCK_SCOUT_MARKETDATA_PARTIAL"),
        "marketdata_update_stop_reason": os.environ.get("STOCK_SCOUT_MARKETDATA_STOP_REASON", ""),
        "marketdata_deferred_tickers": _env_int("STOCK_SCOUT_MARKETDATA_DEFERRED_TICKERS"),
        "marketdata_latest_expected": None,
        "marketdata_latest_bar": None,
        "marketdata_fresh_eligible_pct": None,
        "marketdata_stale_eligible_tickers": None,
    }
    if not getattr(settings.marketdata, "enabled", False):
        return status
    try:
        from stock_scout.data.market_store import MarketDataStore
        from stock_scout.utils.dates import last_trading_day

        store = MarketDataStore.from_settings(settings, read_only=True, lock_timeout_seconds=10.0)
        try:
            readiness = store.readiness_summary(
                latest_expected=last_trading_day(),
                max_lag_days=settings.prefilter.max_data_lag_days,
                min_eligible_tickers=500,
                fresh_warning_pct=80.0,
                benchmark_tickers=("SPY",),
            )
        finally:
            store.close()
        status.update(
            {
                "marketdata_latest_expected": readiness.get("latest_expected"),
                "marketdata_latest_bar": readiness.get("latest_bar"),
                "marketdata_fresh_eligible_pct": readiness.get("fresh_eligible_pct"),
                "marketdata_stale_eligible_tickers": readiness.get("stale_eligible_tickers"),
            }
        )
    except Exception as e:  # noqa: BLE001
        log.warning("marketdata.run_status_unavailable", error=str(e))
    return status


def _select_ai_candidates(candidates: list[Candidate], limit: int) -> list[Candidate]:
    """Send the LLM a compact Focus List, not the whole noisy candidate pool."""
    ranked = sorted(
        candidates,
        key=lambda c: (
            c.focus_score is not None,
            c.focus_score if c.focus_score is not None else c.score,
            c.score,
        ),
        reverse=True,
    )
    return ranked[:limit]


def _list_report_dates(settings) -> list[str]:
    reports_dir = settings.project_root / settings.reports.output_dir
    return [str(row["run_id"]) for row in list_report_runs(reports_dir)]


def _resolve_report_date(settings, date: str) -> str:
    return resolve_run_id(settings.project_root / settings.reports.output_dir, date)


def _apply_ai_mode(settings, ai_mode: str, top_n: int | None) -> None:
    mode = ai_mode.lower().strip()
    if mode not in {"fast", "deep"}:
        raise ValueError("--ai-mode must be fast or deep")

    if mode == "fast":
        settings.ai_ranker.compact_input = True
        settings.ai_ranker.include_raw_features = False
        settings.ai_ranker.max_output_tokens = min(max(settings.ai_ranker.max_output_tokens, 3000), 3500)
        if top_n is None:
            settings.ai_ranker.max_candidates = min(settings.ai_ranker.max_candidates, 8)
    else:
        settings.ai_ranker.compact_input = False
        settings.ai_ranker.include_raw_features = False
        settings.ai_ranker.max_output_tokens = max(settings.ai_ranker.max_output_tokens, 6000)
        if top_n is None:
            settings.ai_ranker.max_candidates = min(settings.ai_ranker.max_candidates, 5)

    if top_n is not None:
        settings.ai_ranker.max_candidates = max(1, top_n)


def _persist_and_rank(settings, run_result, ai_enabled: bool = True, *, min_release_coverage_pct: float = 99.0):
    as_of = run_result.stats.as_of_date
    out = _report_dir(settings, as_of)

    # 1) Persist deterministic outputs first (replayable)
    candidates_json = out / "candidates.json"
    candidates_csv = out / "candidates.csv"
    write_candidates_json(candidates_json, run_result.candidates)
    write_candidates_csv(candidates_csv, run_result.candidates)
    console.print(f"[green]Wrote[/] {candidates_json}")
    console.print(f"[green]Wrote[/] {candidates_csv}")
    # Excluded list (Faza 5) — kept for audit; not sent to AI ranker
    if getattr(run_result, "excluded", None):
        excluded_json = out / "excluded.json"
        excluded_csv = out / "excluded.csv"
        write_excluded_json(excluded_json, run_result.excluded)
        write_excluded_csv(excluded_csv, run_result.excluded)
        console.print(
            f"[green]Wrote[/] {excluded_json} ({len(run_result.excluded)} entries)"
        )

    # 1.5) Full-universe Weinstein stage classification
    stage_rows = getattr(run_result, "stage_rows", None)
    if stage_rows:
        stages_json = out / "stages.json"
        write_stages_json(stages_json, stage_rows)
        console.print(f"[green]Wrote[/] {stages_json} ({len(stage_rows)} classified)")

        # 1.6) GICS sector / industry RS leaderboard (Deepvue-style groups view)
        from stock_scout.pipeline.group_rs import build_group_leaderboard

        groups = build_group_leaderboard(stage_rows)
        groups_json = out / "groups.json"
        write_groups_json(groups_json, groups)
        console.print(
            f"[green]Wrote[/] {groups_json} "
            f"({len(groups['sectors'])} sectors, {len(groups['industries'])} industries)"
        )

        # 1.7) Append this scan's group RS to the cross-scan history so the Groups
        # view can chart sector/industry rotation over time. Best-effort.
        from stock_scout.reporting.group_history import append_group_history

        history_path = settings.project_root / "data" / "group_history.parquet"
        n_hist = append_group_history(history_path, as_of, groups)
        if n_hist:
            console.print(f"[green]Updated[/] {history_path.name} (+{n_hist} group rows)")

        # 1.8) IPO-year watchlists: seed once, then resolve a few exact first-trade
        # dates per scan (bounded so the daily run isn't slowed). Best-effort.
        if getattr(settings, "ipo", None) and settings.ipo.enabled:
            try:
                from stock_scout.data.ipo_cache import resolve_ipos, seed_ipo_cache

                ipo_path = settings.project_root / "data" / "ipo_cache.parquet"
                seed_path = settings.project_root / settings.ipo.seed_file
                seed_ipo_cache(ipo_path, seed_path)
                universe = [r.get("ticker") for r in stage_rows if r.get("ticker")]
                yf = build_provider("yfinance", settings)
                n_ipo = resolve_ipos(ipo_path, universe, yf, max_new=settings.ipo.resolve_per_scan)
                if n_ipo:
                    console.print(f"[green]Resolved[/] {n_ipo} IPO dates (ipo_cache.parquet)")
            except Exception as e:  # noqa: BLE001
                console.print(f"[yellow]IPO resolve skipped:[/] {e}")

    # 2) Validation cross-check
    validation_summary = {}
    if (
        settings.validation.enabled
        and settings.providers.secondary_validation_provider
        and run_result.candidates
    ):
        try:
            sec = build_provider(settings.providers.secondary_validation_provider, settings)
            prim = build_provider(settings.providers.primary_data_provider, settings)
            # Extra free sources for a median-of-providers consensus (P-0).
            extras = []
            for ep_name in (settings.validation.extra_validation_providers or []):
                try:
                    extras.append(build_provider(ep_name, settings))
                except Exception as e:  # noqa: BLE001
                    log.warning("validation.extra_provider_failed", provider=ep_name, error=str(e))
            v_report = cross_check_top_n(
                run_result.candidates, prim, sec, settings.validation, extra_providers=extras
            )
            validation_summary = {
                "primary": v_report.primary_provider,
                "secondary": v_report.secondary_provider,
                "counts": v_report.summary_counts,
            }
            console.print(f"[cyan]Validation:[/] {validation_summary['counts']}")
        except Exception as e:
            log.warning("validation.failed", error=str(e))

    # 2.5) Earnings proximity annotation (top N only — yfinance throttles).
    # Annotates `next_earnings_date` and adds warning flags for earnings
    # within 5 trading days. Hard-excludes "earnings tomorrow" candidates.
    if run_result.candidates:
        try:
            from stock_scout.pipeline.earnings_filter import annotate_earnings

            yf_prov = build_provider("yfinance", settings)
            cache_path = settings.project_root / "data" / "earnings_cache.parquet"
            flagged = annotate_earnings(
                run_result.candidates,
                yf_prov,
                cache_path,
                top_n=settings.scoring.top_n_for_ai,
            )
            if flagged:
                console.print(f"[cyan]Earnings filter:[/] {flagged} candidates flagged within 5d window")
        except Exception as e:
            log.warning("earnings_filter.skipped", error=str(e))

    # 2.6) Conviction / risk context (insider buying + float + short interest)
    # for the top-N. Best-effort, cached, never fatal. Insider buying grants a
    # small score bonus; float / short% are surfaced for context.
    if run_result.candidates:
        try:
            from stock_scout.pipeline.fundamentals_filter import annotate_fundamentals

            fmp_prov = None
            try:
                fmp_prov = build_provider("fmp", settings)
            except Exception:  # noqa: BLE001
                fmp_prov = None
            yf_prov2 = build_provider("yfinance", settings)
            fcache = settings.project_root / "data" / "fundamentals_cache.parquet"
            insider_n = annotate_fundamentals(
                run_result.candidates,
                fmp_prov,
                yf_prov2,
                fcache,
                top_n=settings.scoring.top_n_for_ai,
            )
            # Re-sort: insider bonus may have nudged scores.
            run_result.candidates.sort(key=lambda c: c.score, reverse=True)
            if insider_n:
                console.print(f"[cyan]Conviction:[/] {insider_n} candidates with recent insider buying")
        except Exception as e:
            log.warning("fundamentals_filter.skipped", error=str(e))

    # 3) AI ranker — gated on data coverage
    ranked: list = []
    ai_cost = None
    ai_model = None
    ai_provider_used = None
    ai_elapsed_sec = None
    ai_candidates_reviewed = 0
    ai_skip_reason = None
    ai_ranked_preserved_on_failure = False
    coverage_blocks_ai = run_result.stats.data_status in ("PARTIAL", "FAILED")
    if coverage_blocks_ai:
        ai_skip_reason = f"data_status={run_result.stats.data_status}"
        console.print(
            f"[yellow]Skipping AI ranker:[/] data_status={run_result.stats.data_status} "
            f"coverage={run_result.stats.coverage_pct}% — fix providers before ranking."
        )
    if not ai_enabled:
        ai_skip_reason = "disabled_by_cli"
    elif not settings.ai_ranker.enabled:
        ai_skip_reason = "disabled_in_config"
    if ai_enabled and settings.ai_ranker.enabled and not coverage_blocks_ai:
        chain = build_ranker_chain(settings)
        if chain:
            ai_limit = min(settings.scoring.top_n_for_ai, settings.ai_ranker.max_candidates)
            top_for_ai = _select_ai_candidates(run_result.candidates, ai_limit)
            ai_candidates_reviewed = len(top_for_ai)
            ranker_input = candidates_to_ranker_input(
                top_for_ai,
                settings.ai_ranker,
                as_of=as_of,
                primary_provider=run_result.stats.primary_provider,
                secondary_provider=run_result.stats.fallback_provider,
                universe_size=run_result.stats.universe_size,
                top_n=ai_limit,
            )
            chain_labels = " → ".join(label for label, _ in chain)
            console.print(
                f"[cyan]AI ranking[/] {len(top_for_ai)} focus candidates · chain: {chain_labels}…"
            )
            t0 = time.monotonic()
            call, used_label = rank_with_fallback(
        chain,
        ranker_input,
        cache=RankerCache(
            settings.project_root / "data" / "ai_cache",
            enabled=settings.ai_ranker.cache_enabled,
        ),
    )
            ai_elapsed_sec = round(time.monotonic() - t0, 2)
            if call is not None:
                ai_provider_used = used_label.split("/", 1)[0] if used_label else None
                ai_cost = call.cost_usd_estimate
                ai_model = call.model_used or used_label
                if call.parsed_ok and call.ranked:
                    ranked = call.ranked
                    write_prompt_artifacts(out / "prompts", ranker_input.model_dump_json(indent=2, exclude_none=True), call.raw_response)
                    write_ranked_json(out / "ranked.json", ranked)
                    if used_label != chain[0][0]:
                        console.print(f"[yellow]AI fallback:[/] primary failed, used {used_label}")
                    console.print(
                        f"[green]AI ranker ({used_label}):[/] parsed_ok={call.parsed_ok} "
                        f"elapsed={ai_elapsed_sec}s "
                        f"tokens=({call.input_tokens}/{call.output_tokens}) "
                        f"cost~${call.cost_usd_estimate}"
                    )
                else:
                    ai_skip_reason = (call.error or "empty_or_unparseable_response")[:500]
                    write_prompt_artifacts(out / "prompts", ranker_input.model_dump_json(indent=2, exclude_none=True), call.raw_response)
                    _, ai_ranked_preserved_on_failure = _preserve_ranked_on_ai_failure(out / "ranked.json")
                    console.print(
                        f"[yellow]AI skipped:[/] providers returned no usable ranking "
                        f"after {ai_elapsed_sec}s; deterministic order kept."
                    )
                    if ai_ranked_preserved_on_failure:
                        console.print("[yellow]Kept existing ranked.json; AI failure did not overwrite it.[/]")
                    log.warning("ai_ranker.all_providers_failed", error=call.error)
            else:
                ai_skip_reason = "no_provider_result"
                _, ai_ranked_preserved_on_failure = _preserve_ranked_on_ai_failure(out / "ranked.json")
                console.print("[yellow]AI skipped:[/] all providers failed; deterministic order kept.")
                if ai_ranked_preserved_on_failure:
                    console.print("[yellow]Kept existing ranked.json; AI failure did not overwrite it.[/]")
        else:
            ai_skip_reason = "no_ranker_chain"
    elif ai_skip_reason in {"disabled_by_cli", "disabled_in_config"}:
        # Avoid showing stale AI verdicts when re-running the same date without AI.
        write_ranked_json(out / "ranked.json", [])

    # 4) Render report + run metadata
    run_fields = metadata_fields_for_run(out.name)
    marketdata_status = _marketdata_status_for_run(settings)
    stats_dict = {
        **run_fields,
        "primary_provider": run_result.stats.primary_provider,
        "fallback_provider": run_result.stats.fallback_provider,
        "tertiary_fallback_provider": run_result.stats.tertiary_fallback_provider,
        "secondary_provider": settings.providers.secondary_validation_provider,
        "scan_data_mode": getattr(run_result.stats, "scan_data_mode", "provider-chain"),
        "scan_universe_source": getattr(run_result.stats, "scan_universe_source", "legacy"),
        "universe_size": run_result.stats.universe_size,
        "universe_pre_negcache": run_result.stats.universe_pre_negcache,
        "negative_cache_excluded": run_result.stats.negative_cache_excluded,
        "negative_cache_recheck_days": run_result.stats.negative_cache_recheck_days,
        "tickers_insufficient_weekly_history": run_result.stats.tickers_insufficient_weekly_history,
        "tickers_missing_mansfield_rs": run_result.stats.tickers_missing_mansfield_rs,
        "prefilter_passed": run_result.stats.prefilter_passed,
        "prefilter_failed": run_result.stats.prefilter_failed,
        "fallback_used": run_result.stats.fallback_used,
        "tickers_fetched_local": run_result.stats.tickers_fetched_local,
        "tickers_fetched_primary": run_result.stats.tickers_fetched_primary,
        "tickers_fetched_fallback": run_result.stats.tickers_fetched_fallback,
        "tickers_fetched_tertiary": run_result.stats.tickers_fetched_tertiary,
        "tickers_failed_all_providers": run_result.stats.tickers_failed_all_providers,
        "coverage_pct": run_result.stats.coverage_pct,
        "data_status": run_result.stats.data_status,
        "setup_triggered_counts": run_result.stats.setup_triggered_counts,
        "actionability_counts": run_result.stats.actionability_counts,
        "m_and_a_excluded_count": run_result.stats.m_and_a_excluded_count,
        "rs_universe_count": run_result.stats.rs_universe_count,
        "rs_rating_low_confidence": run_result.stats.rs_rating_low_confidence,
        "failed_tickers": run_result.stats.failed_tickers,
        "failed_tickers_count": len(run_result.stats.failed_tickers),
        "regime": run_result.stats.regime,
        "stage_counts": run_result.stats.stage_counts,
        "excluded_total": len(getattr(run_result, "excluded", []) or []),
        "timings_seconds": run_result.stats.timings_seconds,
        "ai_cost_usd": ai_cost,
        "ai_model": ai_model,
        "ai_provider_used": ai_provider_used,
        "ai_elapsed_sec": ai_elapsed_sec,
        "ai_candidates_reviewed": ai_candidates_reviewed,
        "ai_skip_reason": ai_skip_reason,
        "ai_ranked_preserved_on_failure": ai_ranked_preserved_on_failure,
        "validation": validation_summary,
        **marketdata_status,
    }
    regime_snapshot = run_result.stats.regime or {}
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
        and float(run_result.stats.coverage_pct or 0.0) >= min_release_coverage_pct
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

    if settings.reports.output_markdown:
        md = render_markdown_report(
            run_result.candidates,
            ranked,
            stats_dict,
            as_of=as_of,
            top_n=settings.scoring.top_n_for_report,
            excluded=getattr(run_result, "excluded", None),
        )
        md_path = out / "report.md"
        write_markdown_report(md_path, md)
        console.print(f"[green]Wrote[/] {md_path}")

    write_run_metadata(out / "run_metadata.json", stats_dict)
    review_paths = write_review_artifacts(
        out,
        run_result.candidates,
        getattr(run_result, "excluded", None),
        stats_dict,
    )
    console.print(
        f"[green]Wrote[/] {review_paths['review_candidates']} "
        f"({len(review_paths) - 1} setup indexes)"
    )
    print_console_summary(run_result.candidates, ranked, stats_dict, as_of=as_of, top_n=settings.scoring.top_n_for_report)

    # Post-scan alerts → Telegram (screen-filter matches + trendline touches).
    _maybe_send_alerts(settings, as_of, out)

    # Cross-asset Returns Leaderboard: always write returns.json (powers Macro
    # tab); auto-send a Telegram snapshot only at week/month boundaries.
    _maybe_write_and_send_leaderboard(settings, as_of, out)


def _maybe_write_and_send_leaderboard(settings, as_of: str, out) -> None:
    """Compute + persist the cross-asset Returns Leaderboard, then optionally
    push a weekly/monthly snapshot to Telegram.

    Best-effort: gated on `macro.enabled`; never raises into the scan."""
    macro_cfg = getattr(settings, "macro", None)
    if not macro_cfg or not macro_cfg.enabled:
        return
    try:
        from datetime import date as _date

        from stock_scout.reporting.returns_leaderboard import compute_returns_leaderboard

        as_of_date = _date.fromisoformat(as_of) if as_of else _date.today()
        yf = build_provider("yfinance", settings)
        data = compute_returns_leaderboard(yf, as_of_date)
        returns_json = out / "returns.json"
        write_returns_json(returns_json, data)
        windows = data.get("windows", {})
        n_assets = max((len(v) for v in windows.values()), default=0)
        console.print(f"[green]Wrote[/] {returns_json} ({n_assets} assets, {len(windows)} windows)")

        _maybe_send_leaderboard(settings, as_of_date, data)
    except Exception as e:  # noqa: BLE001 — macro snapshot must never break a run
        console.print(f"[yellow]Macro leaderboard skipped:[/] {e}")


def _maybe_send_leaderboard(settings, as_of_date, data: dict) -> None:
    """Send the weekly (last trading day of week) and/or monthly (last trading
    day of month) Returns Leaderboard snapshot to Telegram, deduped via a ledger."""
    macro_cfg = getattr(settings, "macro", None)
    if not macro_cfg or not macro_cfg.enabled:
        return
    from stock_scout.utils.dates import is_end_of_trading_month, is_end_of_trading_week

    sends: list[tuple[str, str]] = []  # (freq, window)
    if macro_cfg.telegram_weekly and is_end_of_trading_week(as_of_date):
        sends.append(("weekly", "1W"))
    if macro_cfg.telegram_monthly and is_end_of_trading_month(as_of_date):
        sends.append(("monthly", "1M"))
    if not sends:
        return

    from stock_scout.config.loader import load_env
    from stock_scout.notifications.telegram import (
        render_returns_leaderboard,
        send_message,
        sends_suppressed,
        telegram_config_from_env,
    )
    from stock_scout.pipeline import alerts as alerts_mod

    cfg = telegram_config_from_env(load_env())
    as_of = as_of_date.isoformat()
    windows = data.get("windows", {})

    ledger_path = settings.project_root / "data" / ".telegram_leaderboard_sent.json"
    ledger = alerts_mod.load_ledger(ledger_path)
    fired: list[str] = []
    for freq, window in sends:
        key = f"{freq}:{as_of}"
        if alerts_mod.already_sent(ledger, as_of, key):
            continue
        msg = render_returns_leaderboard(as_of, window, windows.get(window, []))
        if cfg is None:
            console.print(f"[cyan]Leaderboard ({freq}, no Telegram):[/]\n{msg}")
            fired.append(key)
            continue
        cfg.parse_mode = ""  # plain text
        if sends_suppressed():
            console.print(f"[cyan]Leaderboard ({freq}, suppressed):[/]\n{msg}")
            continue
        ok = send_message(cfg, msg)
        console.print(
            f"[green]Leaderboard sent[/] ({freq})" if ok else f"[yellow]Leaderboard send failed[/] ({freq})"
        )
        if ok:
            fired.append(key)
    if fired:
        alerts_mod.save_ledger(ledger_path, alerts_mod.mark_sent(ledger, as_of, fired))


def _previous_report_candidates(settings, current_out: Path) -> list[dict]:
    """Load only the immediately preceding finished report, read-only.

    We intentionally do not call ``list_report_runs`` here: that helper
    validates every historical candidates file and would deserialize the entire
    report archive just to find one predecessor during a nightly scan.
    """
    reports_dir = settings.project_root / settings.reports.output_dir
    current = current_out.resolve()
    candidates_files = [
        path / "candidates.json"
        for path in reports_dir.iterdir()
        if path.is_dir()
        and path.resolve() != current
        and (path / "candidates.json").is_file()
    ]
    if not candidates_files:
        return []

    def recency(path: Path) -> tuple[str, float]:
        meta = read_run_metadata(path.parent)
        return str(meta.get("created_at") or ""), path.stat().st_mtime

    previous_path = max(candidates_files, key=recency)
    try:
        data = json.loads(previous_path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("alerts.previous_report_read_failed", path=str(previous_path), error=repr(exc))
        return []
    return data if isinstance(data, list) else []


def _maybe_send_alerts(settings, as_of: str, out) -> None:
    """Evaluate user-defined alerts against this run and push new hits to Telegram.

    Best-effort and fully optional: gated on `alerts.enabled`, a present
    data/alerts.json, and Telegram credentials. A dedupe ledger prevents
    re-sending the same alert/ticker on a same-day re-run."""
    alerts_cfg = getattr(settings, "alerts", None)
    if not alerts_cfg or not alerts_cfg.enabled:
        return
    try:
        from stock_scout.config.loader import load_env
        from stock_scout.notifications.telegram import (
            send_message,
            sends_suppressed,
            telegram_config_from_env,
        )
        from stock_scout.pipeline import alerts as alerts_mod

        store_path = settings.project_root / "data" / "alerts.json"
        store = alerts_mod.load_alerts_store(store_path)
        screen_alerts = [a for a in store.get("screen", []) if a.get("enabled", True)]
        price_alerts = [a for a in store.get("price", []) if a.get("enabled", True)]
        drawing_alerts = [a for a in store.get("drawing", []) if a.get("enabled", True)]
        watchlist_alerts = [a for a in store.get("watchlist", []) if a.get("enabled", True)]
        entry_ready_transitions_enabled = bool(
            getattr(alerts_cfg, "entry_ready_transitions", True)
        )
        if (
            not screen_alerts
            and not price_alerts
            and not drawing_alerts
            and not watchlist_alerts
            and not entry_ready_transitions_enabled
        ):
            return

        cfg = telegram_config_from_env(load_env()) if alerts_cfg.telegram else None
        if alerts_cfg.telegram and cfg is None:
            console.print("[yellow]Alerts:[/] Telegram credentials missing — skipping send")
            return
        if cfg is not None:
            cfg.parse_mode = ""  # plain text — alert bodies aren't Markdown-escaped

        ledger_path = settings.project_root / "data" / ".alerts_sent.json"
        state_path = settings.project_root / "data" / ".alerts_state.json"
        events_path = settings.project_root / "data" / "alert_events.json"
        ledger = alerts_mod.load_ledger(ledger_path)
        state = alerts_mod.load_ledger(state_path)
        messages: list[str] = []
        fired_keys: list[str] = []
        events: list[dict] = []
        try:
            import json as _json

            cands = _json.loads((out / "candidates.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            cands = []

        # --- automatic trade-plan readiness transitions ------------------
        # The previous report is the state source. This does not rely on a
        # detector's old `actionability` label and does not alter either
        # report: both sides are read-only trade-plan derivations.
        if entry_ready_transitions_enabled and cands:
            previous_cands = _previous_report_candidates(settings, out)
            transitions = alerts_mod.entry_ready_transitions(cands, previous_cands)
            new_transitions = [
                transition
                for transition in transitions[: alerts_cfg.max_screen_tickers]
                if not alerts_mod.already_sent(
                    ledger,
                    as_of,
                    f"entry_ready:{transition['ticker']}",
                )
            ]
            if new_transitions:
                messages.append(alerts_mod.render_entry_ready_alert(new_transitions))
                fired_keys += [
                    f"entry_ready:{transition['ticker']}"
                    for transition in new_transitions
                ]
                events += [
                    {
                        "kind": "entry_ready",
                        "name": "Trade plan entry ready",
                        "date": as_of,
                        **transition,
                    }
                    for transition in new_transitions
                ]

        # --- screen alerts -------------------------------------------------
        if screen_alerts:
            for a in screen_alerts:
                hits = alerts_mod.evaluate_screen(cands, a, cap=alerts_cfg.max_screen_tickers)
                new_hits = [
                    t for t in hits
                    if alerts_mod.should_fire_state(state, alerts_mod.state_key("screen", a.get("id"), t), True)
                    and not alerts_mod.already_sent(ledger, as_of, f"screen:{a.get('id')}:{t}")
                ]
                if new_hits:
                    messages.append(alerts_mod.render_screen_alert(a.get("name", "screen"), new_hits))
                    fired_keys += [f"screen:{a.get('id')}:{t}" for t in new_hits]
                    events += [
                        {"kind": "screen", "alert_id": a.get("id"), "name": a.get("name", "screen"), "ticker": t, "date": as_of}
                        for t in new_hits
                    ]
                for c in cands:
                    t = str(c.get("ticker") or "").upper()
                    if t and t not in hits:
                        alerts_mod.should_fire_state(state, alerts_mod.state_key("screen", a.get("id"), t), False)

        # --- price + drawing alerts ---------------------------------------
        if price_alerts or drawing_alerts:
            from datetime import date as _date
            from datetime import timedelta as _td

            providers = _alert_bar_providers(settings)
            end = _date.fromisoformat(as_of) if as_of else _date.today()
            start = end - _td(days=max(20, alerts_cfg.trendline_lookback_days))
            drawings = alerts_mod.load_drawings_store(settings.project_root / "data" / "drawings.json", store_path).get("drawings", [])
            bars_cache: dict[str, list[dict]] = {}

            def bars_for(ticker: str) -> list[dict]:
                if ticker in bars_cache:
                    return bars_cache[ticker]
                if not ticker:
                    return []
                bars_cache[ticker] = _fetch_alert_bars(
                    ticker,
                    start=start,
                    end=end,
                    providers=providers,
                    lookback_days=alerts_cfg.trendline_lookback_days,
                )
                return bars_cache[ticker]

            for a in price_alerts:
                key = f"price:{a.get('id')}:{as_of}"
                ticker = str(a.get("ticker") or "").upper()
                fire = alerts_mod.evaluate_price_alert(a, bars_for(ticker))
                state_key = alerts_mod.state_key("price", a.get("id"), ticker)
                if fire and alerts_mod.should_fire_state(state, state_key, True) and not alerts_mod.already_sent(ledger, as_of, key):
                    messages.append(alerts_mod.render_price_alert(fire))
                    fired_keys.append(key)
                    events.append({"kind": "price", "alert_id": a.get("id"), "name": a.get("name"), **fire})
                elif not fire:
                    alerts_mod.should_fire_state(state, state_key, False)

            for a in drawing_alerts:
                key = f"drawing:{a.get('id')}:{as_of}"
                ticker = str(a.get("ticker") or "").upper()
                fire = alerts_mod.evaluate_drawing_alert(a, bars_for(ticker), drawings)
                state_key = alerts_mod.state_key("drawing", a.get("id"), ticker)
                if fire and alerts_mod.should_fire_state(state, state_key, True) and not alerts_mod.already_sent(ledger, as_of, key):
                    messages.append(alerts_mod.render_drawing_alert(fire))
                    fired_keys.append(key)
                    events.append({"kind": "drawing", "alert_id": a.get("id"), "name": a.get("name"), **fire})
                elif not fire:
                    alerts_mod.should_fire_state(state, state_key, False)

        # --- watchlist alerts ---------------------------------------------
        if watchlist_alerts:
            watchlists = alerts_mod.load_watchlists_store(settings.project_root / "data" / "watchlists.json")
            for a in watchlist_alerts:
                hits = alerts_mod.evaluate_watchlist(cands, a, watchlists, cap=alerts_cfg.max_screen_tickers)
                new_hits = [
                    t for t in hits
                    if alerts_mod.should_fire_state(state, alerts_mod.state_key("watchlist", a.get("id"), t), True)
                    and not alerts_mod.already_sent(ledger, as_of, f"watchlist:{a.get('id')}:{t}")
                ]
                if new_hits:
                    messages.append(alerts_mod.render_watchlist_alert(a.get("name", "watchlist"), new_hits))
                    fired_keys += [f"watchlist:{a.get('id')}:{t}" for t in new_hits]
                    events += [
                        {"kind": "watchlist", "alert_id": a.get("id"), "name": a.get("name", "watchlist"), "ticker": t, "date": as_of}
                        for t in new_hits
                    ]
                for c in cands:
                    t = str(c.get("ticker") or "").upper()
                    if t and t not in hits:
                        alerts_mod.should_fire_state(state, alerts_mod.state_key("watchlist", a.get("id"), t), False)

        if not messages:
            alerts_mod.save_ledger(state_path, state)
            return
        header = f"🔔 Scout alerts · {as_of}"
        body = header + "\n\n" + "\n\n".join(messages)
        if cfg is not None and sends_suppressed():
            console.print(f"[cyan]Alerts ({len(messages)}, suppressed):[/]\n{body}")
        elif cfg is not None:
            ok = send_message(cfg, body)
            console.print(f"[green]Alerts sent[/] ({len(messages)})" if ok else "[yellow]Alert send failed[/]")
        else:
            console.print(f"[cyan]Alerts (no Telegram):[/]\n{body}")
        # A suppressed run must not consume the dedupe ledger: nothing reached
        # the user, so the real run still has to fire these.
        if fired_keys and not sends_suppressed():
            alerts_mod.save_ledger(ledger_path, alerts_mod.mark_sent(ledger, as_of, fired_keys))
        alerts_mod.save_ledger(state_path, state)
        alerts_mod.append_events(events_path, events)
    except Exception as e:  # noqa: BLE001 — alerts must never break a run
        console.print(f"[yellow]Alerts step skipped:[/] {e}")


# ---- top-level commands ------------------------------------------------------


@app.command()
def smoke(
    config: str | None = typer.Option(None, help="Path to config.yaml"),
    universe: str = typer.Option("config/smoke_universe.json", help="Path to smoke universe JSON"),
    no_ai: bool = typer.Option(False, "--no-ai", help="Skip the AI ranker step"),
    provider: str | None = typer.Option(None, "--provider", help="Override AI ranker provider (claude/mistral/groq/ollama)"),
    model: str | None = typer.Option(None, "--model", help="Override AI ranker model"),
):
    """End-to-end smoke test on a curated 100-ticker list."""
    settings = _bootstrap(config)
    _apply_ai_override(settings, provider, model)
    smoke_path = settings.project_root / universe
    tickers = load_smoke_universe(smoke_path)
    console.print(f"[bold]Smoke universe:[/] {len(tickers)} tickers from {smoke_path}")

    runner = PipelineRunner(settings)
    try:
        run_result = runner.run(tickers)
    finally:
        if runner.market_store is not None:
            runner.market_store.close()
            runner.market_store = None
    _persist_and_rank(settings, run_result, ai_enabled=not no_ai)


@app.command()
def run(
    config: str | None = typer.Option(None, help="Path to config.yaml"),
    no_ai: bool = typer.Option(False, "--no-ai", help="Skip the AI ranker step"),
    limit: int | None = typer.Option(None, help="Limit universe to first N tickers (for testing)"),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Override reports.output_dir for this run"),
    provider: str | None = typer.Option(None, "--provider", help="Override AI ranker provider"),
    model: str | None = typer.Option(None, "--model", help="Override AI ranker model"),
    scan_data_mode: str = typer.Option(
        "provider-chain",
        "--scan-data-mode",
        help="Data mode: local-only, local-first-yfinance, or provider-chain",
    ),
    scan_universe: str = typer.Option(
        "auto",
        "--scan-universe",
        help="Universe source: auto, eligible, or legacy",
    ),
    local_data_only: bool = typer.Option(
        False,
        "--local-data-only",
        help="Read scanner OHLCV from the local market-data store; do not fetch provider history during scan.",
    ),
    no_notify: bool = typer.Option(
        False,
        "--no-notify",
        help="Send nothing outward. Alerts and the weekly leaderboard print to the console instead.",
    ),
):
    """Full daily run on the built universe."""
    settings = _bootstrap(config)
    if no_notify:
        # Set before anything else: a run on the last trading day of the week
        # sends the returns leaderboard, so a measurement run messages the user.
        from stock_scout.notifications.telegram import suppress_sends

        suppress_sends(True)
        console.print("[dim]--no-notify: outward sends disabled for this run[/]")
    _apply_output_dir(settings, output_dir)
    _apply_ai_override(settings, provider, model)
    try:
        selected_scan_data_mode = _apply_scan_data_mode(settings, scan_data_mode, local_data_only=local_data_only)
        selected_scan_universe = _resolve_scan_universe_source(scan_universe, selected_scan_data_mode)
    except ValueError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(code=1) from e
    tickers = _local_eligible_scan_universe(settings) if selected_scan_universe == "eligible" else []
    if tickers:
        console.print(f"[bold]Local eligible universe:[/] {len(tickers)} tickers from DuckDB liquidity snapshot")
    else:
        if selected_scan_universe == "eligible":
            console.print("[yellow]No local eligible universe found; falling back to built universe[/]")
        tickers, ustats = build_universe(settings.universe, settings.project_root)
        console.print(
            f"[bold]Universe built:[/] {ustats.after_filter} of {ustats.initial} symbols "
            f"(dropped: etf={ustats.dropped_etf}, warrant={ustats.dropped_warrant}, "
            f"unit={ustats.dropped_unit}, preferred={ustats.dropped_preferred}, "
            f"right={ustats.dropped_right}, test={ustats.dropped_test_issue}, other={ustats.dropped_other})"
        )
    if limit:
        tickers = tickers[:limit]
        console.print(f"[yellow]Limited to {limit} tickers[/]")

    runner = PipelineRunner(settings)
    try:
        run_result = runner.run(tickers)
    finally:
        if runner.market_store is not None:
            runner.market_store.close()
            runner.market_store = None
    setattr(run_result.stats, "scan_data_mode", selected_scan_data_mode)
    setattr(run_result.stats, "scan_universe_source", selected_scan_universe)
    _persist_and_rank(settings, run_result, ai_enabled=not no_ai)


@app.command()
def validate(
    ticker: str = typer.Argument(..., help="Ticker symbol"),
    provider: str = typer.Option(..., help="Provider name (yfinance, alpaca, ibkr, tiingo, fmp, csv)"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Health-check a provider and fetch the latest quote for a single ticker."""
    settings = _bootstrap(config)
    p = build_provider(provider, settings)
    h = p.health_check()
    console.print(f"[bold]Health:[/] healthy={h.healthy} detail={h.detail}")
    q = p.get_latest_quote(ticker)
    if q is None:
        console.print("[red]No quote returned[/]")
        raise typer.Exit(code=1)
    console.print(f"[green]Quote:[/] {q.ticker} price={q.price} vol={q.volume} ts={q.timestamp}")


@app.command("debug-launch")
def debug_launch(
    tickers: str = typer.Argument(..., help="Comma-separated tickers, e.g. BABA,FSLY,AEVA"),
    provider: str | None = typer.Option(None, help="Cache provider to inspect (default: primary from config)"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Read cached bars and print launch/RWB detector features for missed examples."""
    from stock_scout.pipeline.enrich import compute_indicators, latest_features
    from stock_scout.setups.crash_base_stage1 import CrashBaseStage1Detector
    from stock_scout.setups.ema_stack_launch import EMAStackLaunchDetector
    from stock_scout.setups.long_base_launch import LongBaseLaunchDetector
    from stock_scout.setups.rwb_squeeze_thrust import RWBSqueezeThrustDetector

    settings = _bootstrap(config)
    prov = provider or settings.providers.primary_data_provider
    cache = ParquetCache(settings.project_root / settings.cache.base_dir)
    symbols = [t.strip().upper() for t in tickers.split(",") if t.strip()]
    if not symbols:
        console.print("[red]No tickers supplied[/]")
        raise typer.Exit(code=1)

    benchmark = cache.read(prov, "SPY", "daily")
    benchmark_close = benchmark["close"] if not benchmark.empty else None
    detectors = [
        ("RWB", RWBSqueezeThrustDetector(settings.setups.rwb_squeeze_thrust)),
        ("EMA Stack", EMAStackLaunchDetector(settings.setups.ema_stack_launch)),
        ("Long Base", LongBaseLaunchDetector(settings.setups.long_base_launch)),
        ("Crash Base", CrashBaseStage1Detector(settings.setups.crash_base_stage1)),
    ]

    for symbol in symbols:
        daily = cache.read(prov, symbol, "daily")
        weekly = cache.read(prov, symbol, "weekly")
        if daily.empty:
            console.print(f"\n[bold]{symbol}[/] [red]missing {prov}/daily cache[/]")
            continue

        enriched = compute_indicators(
            daily,
            benchmark_close,
            settings.setups.minervini.sma200_rising_lookback_days,
        )
        features = latest_features(enriched)
        features["ticker"] = symbol
        weekly_source = "cached weekly" if not weekly.empty else "resampled W-FRI from daily"
        last_daily = daily.index[-1].date().isoformat()
        last_weekly = weekly.index[-1].date().isoformat() if not weekly.empty else "-"
        console.print(
            f"\n[bold]{symbol}[/] provider={prov} daily_bars={len(daily)} last_daily={last_daily} "
            f"weekly_bars={len(weekly)} last_weekly={last_weekly} source={weekly_source}"
        )

        for label, detector in detectors:
            result = detector.detect(daily, weekly, features)
            raw = result.raw_features or {}
            phase = raw.get("rwb_squeeze_phase") or raw.get("ema_stack_phase") or raw.get("long_base_phase") or raw.get("crash_base_phase") or result.sub_state
            band = raw.get("weekly_rwb_band_width_pct", raw.get("weekly_stack_width_pct"))
            short = raw.get("weekly_short_group_width_pct", raw.get("weekly_short_ema_width_pct"))
            long = raw.get("weekly_long_group_width_pct", raw.get("weekly_long_ema_width_pct"))
            rel_vol = raw.get("rwb_thrust_rel_volume", raw.get("current_thrust_rel_volume", raw.get("weekly_breakout_rvol")))
            clv = raw.get("rwb_thrust_close_location", raw.get("current_thrust_close_location", raw.get("weekly_close_location")))
            ext = raw.get("rwb_extension_above_band_pct", raw.get("extension_above_stack_pct"))
            failed = ", ".join(result.failed_conditions[:4]) or "-"
            console.print(
                f"  [bold]{label}[/]: triggered={'yes' if result.triggered else 'no'} "
                f"action={result.actionability or '-'} phase={phase or '-'} "
                f"score={result.score:.1f} reason={result.actionability_reason or '-'}"
            )
            console.print(
                "    "
                f"band={band if band is not None else '-'} "
                f"short={short if short is not None else '-'} "
                f"long={long if long is not None else '-'} "
                f"30w_slope={raw.get('weekly_30w_slope_pct') if raw.get('weekly_30w_slope_pct') is not None else '-'} "
                f"rel_vol={rel_vol if rel_vol is not None else '-'} "
                f"clv={clv if clv is not None else '-'} "
                f"ext={ext if ext is not None else '-'} "
                f"crash={raw.get('crash_base_score') if raw.get('crash_base_score') is not None else '-'} "
                f"alert={raw.get('special_alert_level') if raw.get('special_alert_level') is not None else '-'} "
                f"failed={failed}"
            )


# ---- cache subcommands -------------------------------------------------------


@cache_app.command("refresh")
def cache_refresh(
    ticker: str | None = typer.Option(None, help="Refresh single ticker only"),
    provider: str | None = typer.Option(None, help="Provider name (default: primary from config)"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Invalidate cache so the next run does a full refetch."""
    settings = _bootstrap(config)
    cache = ParquetCache(settings.project_root / settings.cache.base_dir)
    prov = provider or settings.providers.primary_data_provider
    if ticker:
        removed = cache.force_invalidate(prov, ticker)
        console.print(f"[green]Invalidated {removed} file(s) for {prov}/{ticker}[/]")
    else:
        confirm = typer.confirm(f"Invalidate ALL cache for provider '{prov}'?", default=False)
        if not confirm:
            raise typer.Abort()
        d = cache.base_dir / prov
        n = 0
        if d.exists():
            for p in d.rglob("*.parquet"):
                p.unlink()
                n += 1
        console.print(f"[green]Removed {n} parquet files for {prov}[/]")


@cache_app.command("info")
def cache_info(
    provider: str | None = typer.Option(None, help="Provider (default: primary)"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Print cache summary."""
    settings = _bootstrap(config)
    cache = ParquetCache(settings.project_root / settings.cache.base_dir)
    prov = provider or settings.providers.primary_data_provider
    tickers = cache.list_tickers(prov, "daily")
    console.print(f"[bold]{prov}/daily:[/] {len(tickers)} cached tickers")
    if tickers[:10]:
        console.print("First 10: " + ", ".join(tickers[:10]))


@cache_app.command("verify")
def cache_verify(
    provider: str | None = typer.Option(None, help="Provider (default: primary)"),
    limit: int | None = typer.Option(None, help="Stop after N tickers (sanity smoke)"),
    fix: bool = typer.Option(
        False,
        "--fix",
        help="Delete parquets with error-level integrity issues (epoch_corruption / future_dates / non_positive_close / negative_volume). Next run will refetch.",
    ),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Run data-quality checks against every cached parquet for a provider."""
    from datetime import date as _date

    from stock_scout.data.quality import QualityCheckConfig, check_frame

    settings = _bootstrap(config)
    cache = ParquetCache(settings.project_root / settings.cache.base_dir)
    prov = provider or settings.providers.primary_data_provider
    tickers = cache.list_tickers(prov, "daily")
    if limit:
        tickers = tickers[:limit]
    today = _date.today()
    cfg = QualityCheckConfig(min_bars=settings.prefilter.min_history_days)

    by_code: dict[str, int] = {}
    error_count = 0
    warning_count = 0
    clean = 0
    sample_errors: list[tuple[str, str]] = []
    fixed: list[str] = []
    # When --fix is set we read the parquet directly (bypassing cache.read's
    # defensive filtering) so we still see the underlying corruption that the
    # newer read layer would silently strip.
    from pathlib import Path as _Path

    import pandas as _pd

    def _read_raw(ticker: str) -> _pd.DataFrame:
        p: _Path = cache.path(prov, ticker, "daily")
        if not p.exists():
            return _pd.DataFrame()
        df_raw = _pd.read_parquet(p)
        # Try to set the date column back as index for the checker
        for cand in ("date", "Date"):
            if cand in df_raw.columns:
                df_raw[cand] = _pd.to_datetime(df_raw[cand], errors="coerce")
                df_raw = df_raw.set_index(cand)
                df_raw.index.name = None
                break
        return df_raw

    for tk in tickers:
        df = _read_raw(tk)
        issues = check_frame(df, ticker=tk, today=today, cfg=cfg)
        if not issues:
            clean += 1
            continue
        has_err = any(i.severity == "error" for i in issues)
        has_warn = any(i.severity == "warning" for i in issues)
        if has_err:
            error_count += 1
            if len(sample_errors) < 5:
                sample_errors.append((tk, ",".join(f"{i.code}({i.severity})" for i in issues)))
            if fix:
                removed = cache.force_invalidate(prov, tk)
                if removed:
                    fixed.append(tk)
        elif has_warn:
            warning_count += 1
        for i in issues:
            by_code[i.code] = by_code.get(i.code, 0) + 1

    console.print(f"[bold]{prov}/daily integrity:[/] {len(tickers)} tickers")
    console.print(f"  clean: {clean}")
    console.print(f"  warning-only: {warning_count}")
    console.print(f"  with errors: {error_count}")
    if by_code:
        console.print("  by code:")
        for k, v in sorted(by_code.items(), key=lambda x: -x[1]):
            console.print(f"    {k}: {v}")
    if sample_errors:
        console.print("  sample error tickers:")
        for tk, summary in sample_errors:
            console.print(f"    {tk}: {summary}")
    if fix and fixed:
        console.print(f"[yellow]Deleted {len(fixed)} corrupted parquet(s) — next run will refetch.[/]")


# ---- market-data store subcommands ------------------------------------------


def _provider_names_arg(value: str | None) -> list[str] | None:
    names = [p.strip().lower() for p in str(value or "").split(",") if p.strip()]
    return names or None


def _marketdata_progress(event: dict) -> None:
    if event.get("event") == "bulk_batch_start":
        console.print(
            f"[cyan]{event['provider']}[/] batch {event['batch']}/{event['batches']} "
            f"({event['tickers']} tickers, {event['start']}..{event['end']})"
        )
        return
    if event.get("event") == "bulk_batch_done":
        console.print(
            f"  stored={event['stored_tickers']} missing={event['failed_or_missing']} "
            f"empty_streak={event['empty_streak']}"
        )


def _marketdata_repair_progress(event: dict) -> None:
    if event.get("event") == "repair_target_start":
        console.print(
            f"[cyan]repair[/] {event['index']}/{event['total']} {event['ticker']} "
            f"{event['reason']} {event['start']}..{event['end']}"
        )
        return
    if event.get("event") == "repair_target_done":
        if event.get("repaired"):
            console.print(f"  repaired via {event['provider']} bars={event['bars']}")
        else:
            console.print(f"  [yellow]still missing[/] {event.get('error', '')}")


@marketdata_app.command("init")
def marketdata_init(
    import_legacy: bool = typer.Option(True, "--import-legacy/--no-import-legacy", help="Import existing data/cache parquet files"),
    limit: int = typer.Option(0, help="Limit legacy parquet imports (0 = no cap)"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Initialize the local DuckDB market-data store and security registry."""
    from stock_scout.data.market_store import MarketDataStore

    settings = _bootstrap(config)
    store = MarketDataStore.from_settings(settings)
    try:
        registry = build_universe_registry(settings.universe, settings.project_root)
        n_registry = store.upsert_security_registry(registry.records)
        console.print(
            f"[green]Market store initialized[/] {store.path} - "
            f"{n_registry} security rows - {registry.stats.after_filter}/{registry.stats.initial} scan symbols"
        )
        if import_legacy:
            res = store.import_legacy_parquet_cache(
                settings.project_root / settings.cache.base_dir,
                limit=limit if limit > 0 else None,
            )
            console.print(
                f"[green]Legacy cache import[/] files={res['files']} imported={res['imported']} "
                f"bars={res['bars']} failed={res['failed']}"
            )
    finally:
        store.close()


@marketdata_app.command("backfill")
def marketdata_backfill(
    scope: str = typer.Option("scan", help="Backfill scope: scan, eligible, common, or benchmarks"),
    years: int = typer.Option(10, help="Years of daily OHLCV history to request"),
    ipo_years: int = typer.Option(6, help="Include IPO seed names from the last N years"),
    limit: int = typer.Option(0, help="Limit tickers for a resumable batch smoke"),
    batch_size: int = typer.Option(100, help="Bulk provider batch size"),
    batch_delay_seconds: float = typer.Option(0.0, help="Sleep between bulk batches to avoid provider rate limits"),
    max_empty_batches: int = typer.Option(3, help="Stop after N consecutive bulk batches that store nothing (0 = disabled)"),
    time_budget_seconds: float = typer.Option(0.0, help="Stop after this many seconds (0 = no budget)"),
    allow_partial: bool = typer.Option(False, "--allow-partial", help="Return success with deferred tickers when budget/rate-limit stops the job"),
    bulk_empty_action: str = typer.Option("fail", help="What to do after --max-empty-batches: fail or stop-partial"),
    providers: str | None = typer.Option(None, help="Comma-separated provider chain, e.g. yfinance or yfinance,tiingo,stooq"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Backfill local daily OHLCV into DuckDB using free providers."""
    from stock_scout.data.marketdata import backfill_marketdata

    settings = _bootstrap(config)
    result = backfill_marketdata(
        settings,
        scope=scope,
        years=years,
        ipo_years=ipo_years,
        limit=limit,
        update_only=False,
        batch_size=batch_size,
        provider_names=_provider_names_arg(providers),
        batch_delay_seconds=batch_delay_seconds,
        max_empty_batches=max_empty_batches,
        time_budget_seconds=time_budget_seconds,
        allow_partial=allow_partial,
        bulk_empty_action=bulk_empty_action,
        progress_callback=_marketdata_progress,
    )
    console.print(
        f"[green]Backfill done[/] attempted={result.attempted} current={result.skipped_current} "
        f"stored_tickers={result.stored_tickers} bars={result.stored_bars} failed={result.failed} "
        f"partial={result.partial} deferred={result.deferred_tickers}"
    )
    _emit_json(result.to_dict())


@marketdata_app.command("update")
def marketdata_update(
    after_close: bool = typer.Option(False, "--after-close", help="Label this as the after-close daily delta job"),
    scope: str = typer.Option("scan", help="Update scope: scan, eligible, common, or benchmarks"),
    years: int = typer.Option(10, help="History floor for tickers missing local data"),
    ipo_years: int = typer.Option(6, help="Include IPO seed names from the last N years"),
    limit: int = typer.Option(0, help="Limit tickers for testing"),
    batch_size: int = typer.Option(100, help="Bulk provider batch size"),
    batch_delay_seconds: float = typer.Option(0.0, help="Sleep between bulk batches to avoid provider rate limits"),
    max_empty_batches: int = typer.Option(3, help="Stop after N consecutive bulk batches that store nothing (0 = disabled)"),
    time_budget_seconds: float = typer.Option(0.0, help="Stop after this many seconds (0 = no budget)"),
    allow_partial: bool = typer.Option(False, "--allow-partial", help="Return success with deferred tickers when budget/rate-limit stops the job"),
    bulk_empty_action: str = typer.Option("fail", help="What to do after --max-empty-batches: fail or stop-partial"),
    providers: str | None = typer.Option(None, help="Comma-separated provider chain, e.g. yfinance or yfinance,tiingo,stooq"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Incrementally update local daily OHLCV before a scan."""
    from stock_scout.data.marketdata import backfill_marketdata

    settings = _bootstrap(config)
    if after_close:
        console.print("[cyan]After-close market-data update[/]")
    result = backfill_marketdata(
        settings,
        scope=scope,
        years=years,
        ipo_years=ipo_years,
        limit=limit,
        update_only=True,
        batch_size=batch_size,
        provider_names=_provider_names_arg(providers),
        batch_delay_seconds=batch_delay_seconds,
        max_empty_batches=max_empty_batches,
        time_budget_seconds=time_budget_seconds,
        allow_partial=allow_partial,
        bulk_empty_action=bulk_empty_action,
        progress_callback=_marketdata_progress,
    )
    console.print(
        f"[green]Update done[/] attempted={result.attempted} current={result.skipped_current} "
        f"stored_tickers={result.stored_tickers} bars={result.stored_bars} failed={result.failed} "
        f"partial={result.partial} deferred={result.deferred_tickers}"
    )
    _emit_json(result.to_dict())


@marketdata_app.command("etf-stages")
def marketdata_etf_stages(
    kinds: str = typer.Option("plain", help="Comma-separated etf_kind values to include"),
    min_dollar_volume: float = typer.Option(0.0, help="Drop ETFs below this 50d average $ volume"),
    limit: int = typer.Option(0, help="Limit tickers for testing"),
    out: str | None = typer.Option(None, help="Output path (default data/etf_stages.json)"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Stage-classify the ETF cohort and write it for the ETFs view.

    ETFs are ranked against each other, never against stocks: merging the two
    cross-sections would halve every stock's rs_rating and move every threshold
    built on it.
    """
    from stock_scout.pipeline.etf_cohort import compute_etf_cohort

    settings = _bootstrap(config)
    result = compute_etf_cohort(
        settings,
        kinds=[k.strip() for k in kinds.split(",") if k.strip()],
        min_dollar_volume=min_dollar_volume or None,
        limit=limit,
    )
    path = Path(out) if out else settings.project_root / "data" / "etf_stages.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    console.print(
        json.dumps(
            {
                "path": str(path),
                "as_of": result.to_dict()["as_of"],
                "count": len(result.rows),
                "evaluated": result.evaluated,
                "skipped_short_history": result.skipped_short_history,
            },
            indent=2,
        )
    )


@marketdata_app.command("refresh")
def marketdata_refresh(
    mode: str | None = typer.Option(None, help="archive | network | auto (default: config)"),
    archive_dir: str | None = typer.Option(None, help="Override the Stooq archive directory"),
    force: bool = typer.Option(False, "--force", help="Import even if the archive looks stale"),
    after_close: bool = typer.Option(False, "--after-close", help="Label this as the after-close job"),
    providers: str | None = typer.Option(None, help="Comma-separated provider order for the network delta"),
    time_budget_seconds: float = typer.Option(0.0, help="Stop the network delta after N seconds"),
    allow_partial: bool = typer.Option(False, "--allow-partial", help="Accept a partial network delta"),
    scope: str | None = typer.Option(
        None, help="Network delta scope: eligible (default), scan, or common"
    ),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Bring the store up to date from the archive, the network, or both.

    `auto` imports the archive only when it is newer than the store, then fills
    the remaining days from the network. Both sources share the split-only
    basis, so combining them never creates a seam.
    """
    from stock_scout.data.marketdata import refresh_marketdata

    settings = _bootstrap(config)
    provider_names = [p.strip() for p in providers.split(",") if p.strip()] if providers else None
    result = refresh_marketdata(
        settings,
        mode=mode,
        archive_dir=archive_dir,
        force=force,
        after_close=after_close,
        provider_names=provider_names,
        time_budget_seconds=time_budget_seconds,
        allow_partial=allow_partial,
        scope=scope,
    )
    _emit_json(result)
    if result.get("archive_import_required"):
        console.print(
            "[yellow]The archive is newer than the store. Run "
            "`marketdata import-stooq --target <staging>` and rebuild to take it in.[/yellow]"
        )


@marketdata_app.command("rebuild-from-archive")
def marketdata_rebuild_from_archive(
    archive_dir: str | None = typer.Option(None, help="Override the Stooq archive directory"),
    domains: str = typer.Option("all", help="Comma-separated domains to import"),
    memory_limit: str = typer.Option("4GB", help="DuckDB memory limit"),
    keep_backup: bool = typer.Option(True, help="Keep the previous store as .pre_stooq.bak"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Re-import the archive and swap in a freshly rebuilt store.

    Runs the whole cycle: parse, rebuild, recompute liquidity, verify, swap.
    The live store is only replaced after the new one passes its integrity
    checks, so a failure at any step leaves what you are running untouched.

    Stop the API first, or trigger this from Settings, which handles it.
    """
    from stock_scout.data.stooq_archive import rebuild_from_archive_and_swap

    settings = _bootstrap(config)
    result = rebuild_from_archive_and_swap(
        settings,
        archive_dir=archive_dir,
        domains=[d.strip() for d in domains.split(",") if d.strip()],
        memory_limit=memory_limit,
        keep_backup=keep_backup,
        progress=lambda msg: console.print(f"[cyan]{msg}...[/cyan]"),
    )
    summary = {
        "swapped": result.get("swapped", False),
        "rows": result.get("rebuild", {}).get("ohlcv_rows"),
        "tickers": result.get("rebuild", {}).get("ohlcv_tickers"),
        "min_date": result.get("rebuild", {}).get("min_date"),
        "max_date": result.get("rebuild", {}).get("max_date"),
        "eligible": result.get("liquidity", {}).get("eligible"),
        "verify_ok": result.get("verify", {}).get("ok"),
        "backup": result.get("backup"),
    }
    # Written to a file rather than scraped from stdout: rich wraps long values
    # at the terminal width, which splits a path mid-string and leaves the
    # printed JSON unparseable.
    result_path = settings.project_root / "logs" / "ui_archive_import.result.json"
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    _emit_json(summary)


@marketdata_app.command("import-bundle")
def marketdata_import_bundle(
    path: list[str] = typer.Argument(..., help="Bundle .txt file(s) or a directory of them"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Read and report without writing"),
    skip_imported: bool = typer.Option(
        False, "--skip-imported", help="Ignore bundles already recorded as consumed"
    ),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Import Stooq daily bundles - one day, every US symbol, one file.

    This is the cheap replacement for the network delta. A bundle holds the
    same day the delta assembles at ~0.55s per ticker, on the same split-only
    basis, so importing one costs seconds instead of ~20 minutes.

    Stooq's world and intraday bundles share the filename shape, so rows are
    selected by content (.US suffix, PER=D) rather than by name; a bundle with
    nothing for us is reported as skipped, not as an error.
    """
    from stock_scout.data.stooq_archive import import_daily_bundles

    settings = _bootstrap(config)
    result = import_daily_bundles(settings, path, dry_run=dry_run, skip_imported=skip_imported)
    _emit_json(result)


@marketdata_app.command("import-stooq")
def marketdata_import_stooq(
    archive_dir: str = typer.Option("DATA_Stooq", help="Root of the extracted Stooq archive"),
    domains: str = typer.Option(
        "all", help="Comma-separated: all, us, reference, indices, bonds, currencies, crypto, macro"
    ),
    target: str | None = typer.Option(
        None, help="DuckDB file to stage into. Omit with --dry-run to parse only."
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Parse and reconcile without writing"),
    report: str | None = typer.Option(None, help="Write the JSON report to this path"),
    memory_limit: str = typer.Option("4GB", help="DuckDB memory limit for the parse"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Import the Stooq bulk .txt archive into a staging DuckDB file.

    Never writes to the live store: it reads `securities` read-only to resolve
    tickers, and stages everything else into `--target`.
    """
    from stock_scout.data.market_store import market_store_path
    from stock_scout.data.stooq_archive import import_stooq_archive

    settings = _bootstrap(config)
    root = Path(archive_dir)
    if not root.is_absolute():
        root = settings.project_root / root
    if not root.exists():
        console.print(f"[red]Archive directory not found: {root}[/red]")
        raise typer.Exit(code=1)
    if not dry_run and target is None:
        console.print("[red]--target is required unless --dry-run is set[/red]")
        raise typer.Exit(code=1)

    result = import_stooq_archive(
        root,
        store_path=market_store_path(settings),
        target=target,
        domains=[d.strip() for d in domains.split(",") if d.strip()],
        dry_run=dry_run,
        memory_limit=memory_limit,
    )
    payload = result.to_dict()
    _emit_json(payload)
    if report:
        report_path = Path(report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        console.print(f"[green]Report written to {report_path}[/green]")


@marketdata_app.command("health")
def marketdata_health(
    years: int = typer.Option(10, help="Coverage window in years"),
    details: bool = typer.Option(False, "--details", help="Include short actionable ticker lists"),
    details_limit: int = typer.Option(50, help="Max rows per details list"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Show local market-data coverage and sync health."""
    from stock_scout.data.market_store import MarketDataStore
    from stock_scout.utils.dates import last_trading_day

    settings = _bootstrap(config)
    try:
        store = MarketDataStore.from_settings(settings, read_only=True, lock_timeout_seconds=10.0)
    except RuntimeError as e:
        _emit_json({"ready": False, "hard_failures": [str(e)], "warnings": []})
        raise typer.Exit(code=1) from e
    try:
        summary = store.health_summary(
            coverage_years=years,
            latest_expected=last_trading_day(),
            details=details,
            details_limit=details_limit,
        )
    finally:
        store.close()
    _emit_json(summary)


@marketdata_app.command("checkpoint")
def marketdata_checkpoint(
    lock_timeout_seconds: float = typer.Option(
        60.0, help="How long to wait for a dying process to let go of the file"
    ),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Fold a leftover write-ahead log back into the store, and say what happened.

    Run by the nightly script after it has had to kill a command mid-write. A
    WAL on its own is not damage - the next writer replays it - but leaving one
    behind means every reader replays it first, and on 2026-07-30 a reader that
    arrived two seconds after the kill hit the file before the dead process had
    released it. That failure took down `verify`, and then `record-night`, so
    the night vanished without a trace.

    Always exits 0. This is a tidy-up, and a tidy-up that can fail the run it is
    tidying up after would be worse than the mess.
    """
    from stock_scout.data.market_store import MarketDataStore, market_store_path

    settings = _bootstrap(config)
    path = market_store_path(settings)
    wal = path.with_name(path.name + ".wal")
    had_wal = wal.exists()
    wal_bytes = wal.stat().st_size if had_wal else 0
    result: dict[str, object] = {"store": str(path), "wal_found": had_wal, "wal_bytes": wal_bytes}
    if not path.exists():
        result["ok"] = True
        result["detail"] = "no store yet, nothing to fold in"
        _emit_json(result)
        return
    try:
        store = MarketDataStore.from_settings(
            settings, read_only=False, lock_timeout_seconds=lock_timeout_seconds
        )
        try:
            store.checkpoint()
        finally:
            store.close()
        result["ok"] = True
        result["wal_remaining"] = wal.exists()
    except Exception as exc:
        # Reported, not raised: see the docstring. The caller decides.
        result["ok"] = False
        result["detail"] = _one_line(f"{type(exc).__name__}: {exc}", limit=400)
    _emit_json(result)


@marketdata_app.command("verify")
def marketdata_verify(
    sample_limit: int = typer.Option(10, help="Max example tickers per failing check"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Read-only integrity checks over the store; exits 1 on any problem.

    Run before `readiness` in the nightly. These are the invariants the archive
    import and the split-only basis depend on, each of which fails silently
    rather than loudly if violated.
    """
    from stock_scout.data.market_store import MarketDataStore

    settings = _bootstrap(config)
    store = MarketDataStore.from_settings(settings, read_only=True, lock_timeout_seconds=10.0)
    try:
        report = store.integrity_report(sample_limit=sample_limit)
    finally:
        store.close()
    _emit_json(report)
    if not report["ok"]:
        raise typer.Exit(code=1)


@marketdata_app.command("readiness")
def marketdata_readiness(
    min_eligible_tickers: int = typer.Option(500, help="Hard-fail if the latest liquidity snapshot has fewer eligible tickers"),
    fresh_warning_pct: float = typer.Option(80.0, help="Warn if fresh eligible coverage is below this percentage"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Gate whether local market data is good enough to run the nightly scan."""
    from stock_scout.data.market_store import MarketDataStore
    from stock_scout.utils.dates import last_trading_day

    settings = _bootstrap(config)
    try:
        store = MarketDataStore.from_settings(settings, read_only=True, lock_timeout_seconds=10.0)
    except RuntimeError as e:
        _emit_json({"ready": False, "hard_failures": [str(e)], "warnings": []})
        raise typer.Exit(code=1) from e
    try:
        summary = store.readiness_summary(
            latest_expected=last_trading_day(),
            max_lag_days=settings.prefilter.max_data_lag_days,
            min_eligible_tickers=min_eligible_tickers,
            fresh_warning_pct=fresh_warning_pct,
            benchmark_tickers=("SPY",),
        )
    finally:
        store.close()
    _emit_json(summary)
    if not summary.get("ready"):
        raise typer.Exit(code=1)


@marketdata_app.command("repair")
def marketdata_repair(
    mode: str = typer.Option("all", help="Repair mode: all, no-ohlcv, missing-latest, or eligible-gaps"),
    scope: str = typer.Option("scan", help="Repair scope: scan or eligible"),
    years: int = typer.Option(10, help="Coverage window in years"),
    limit: int = typer.Option(250, help="Max repair targets this run"),
    providers: str | None = typer.Option("tiingo,stooq,yfinance", help="Comma-separated provider chain"),
    sleep_seconds: float = typer.Option(1.2, help="Sleep between per-ticker repair attempts"),
    time_budget_seconds: float = typer.Option(0.0, help="Stop repair after this many seconds (0 = no budget)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show target tickers without fetching providers"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Repair stale/missing local OHLCV without a full universe backfill."""
    from stock_scout.data.marketdata import repair_marketdata

    settings = _bootstrap(config)
    try:
        result = repair_marketdata(
            settings,
            mode=mode,
            scope=scope,
            years=years,
            limit=limit,
            provider_names=_provider_names_arg(providers),
            sleep_seconds=sleep_seconds,
            time_budget_seconds=time_budget_seconds,
            dry_run=dry_run,
            progress_callback=_marketdata_repair_progress,
        )
    except RuntimeError as e:
        _emit_json({"dry_run": dry_run, "attempted": 0, "still_failed": 0, "failures": [{"error": str(e)}]})
        raise typer.Exit(code=1) from e
    _emit_json(result.to_dict(include_targets=dry_run))


# ---- universe subcommands ----------------------------------------------------


@universe_app.command("build")
def universe_build(
    config: str | None = typer.Option(None, help="Path to config.yaml"),
    write: bool = typer.Option(False, "--write", help="Write resulting list to data/universe/latest.txt"),
):
    """Build the US common-stock universe from NASDAQ Trader files."""
    settings = _bootstrap(config)
    registry = build_universe_registry(settings.universe, settings.project_root)
    tickers, ustats = registry.tickers, registry.stats
    try:
        from stock_scout.data.market_store import MarketDataStore

        store = MarketDataStore.from_settings(settings)
        try:
            n_registry = store.upsert_security_registry(registry.records)
        finally:
            store.close()
        console.print(f"[green]Market registry:[/] {n_registry} rows")
    except Exception as e:  # noqa: BLE001 - universe build should still work without DuckDB
        log.warning("market_registry.write_failed", error=repr(e))
    console.print(f"[green]Universe:[/] {ustats.after_filter} symbols")
    _emit_json(ustats.__dict__)
    if write:
        out = settings.project_root / "data" / "universe" / "latest.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(tickers), encoding="utf-8")
        console.print(f"[green]Wrote[/] {out}")


@universe_app.command("filter")
def universe_filter(
    config: str | None = typer.Option(None, help="Path to config.yaml"),
    apply: bool = typer.Option(False, "--apply", help="Write the negative-cache parquet (default: dry-run)"),
):
    """Build a negative-cache of illiquid tickers from the existing OHLCV cache.

    Tickers that fail price / volume / dollar-volume / history thresholds are
    excluded from future runs until `recheck_after_days` have passed.
    """
    from stock_scout.data.universe_filter import (
        PreFetchFilterConfig,
        build_negative_cache_from_existing,
        save_negative_cache,
    )

    settings = _bootstrap(config)
    cache_dir = settings.project_root / settings.cache.base_dir
    cfg = PreFetchFilterConfig(
        min_price_usd=settings.prefilter.min_price,
        min_avg_volume_50d=settings.prefilter.min_avg_volume_50d,
        min_avg_dollar_volume_50d=settings.prefilter.min_avg_dollar_volume_50d,
        min_bars_available=settings.prefilter.min_history_days,
        recheck_after_days=settings.prefilter.negative_cache_recheck_after_days,
    )
    df = build_negative_cache_from_existing(
        cache_dir, settings.providers.primary_data_provider, cfg
    )
    console.print(f"[bold]Negative-cache candidates:[/] {len(df)}")
    if not df.empty:
        # Reason histogram (truncate to first reason)
        primary_reason = df["reason"].str.split(",").str[0].value_counts()
        console.print("By first reason:")
        for r, n in primary_reason.items():
            console.print(f"  {r}: {n}")
    out = settings.project_root / "data" / "universe" / "excluded_illiquid.parquet"
    if apply:
        save_negative_cache(out, df)
        console.print(f"[green]Wrote[/] {out}")
    else:
        console.print(f"[yellow]Dry-run[/] — pass --apply to write {out}")


@universe_app.command("liquidity-refresh")
def universe_liquidity_refresh(
    dry_run: bool = typer.Option(False, "--dry-run", help="Compute snapshots but do not write excluded_illiquid.parquet"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Refresh scan eligibility from the local market-data store."""
    import pandas as pd

    from stock_scout.data.market_store import MarketDataStore
    from stock_scout.data.marketdata import compute_liquidity_snapshots
    from stock_scout.data.universe_filter import save_negative_cache

    settings = _bootstrap(config)
    total, eligible = compute_liquidity_snapshots(settings)
    store = MarketDataStore.from_settings(settings)
    try:
        excluded = store.latest_liquidity_snapshot(eligible=False)
    finally:
        store.close()
    out = settings.project_root / "data" / "universe" / "excluded_illiquid.parquet"
    neg = excluded.rename(
        columns={
            "avg_volume_50d": "last_seen_avg_vol_50d",
            "avg_dollar_volume_50d": "last_seen_avg_dvol_50d",
            "last_close": "last_seen_price",
            "bars_available": "last_seen_bars",
            "as_of": "last_seen_end_date",
        }
    )
    if not neg.empty:
        neg["evaluated_at"] = pd.to_datetime(neg["evaluated_at"], utc=True).map(lambda ts: ts.isoformat())
        neg = neg[
            [
                "ticker",
                "last_seen_avg_vol_50d",
                "last_seen_avg_dvol_50d",
                "last_seen_price",
                "last_seen_bars",
                "last_seen_end_date",
                "reason",
                "evaluated_at",
            ]
        ]
    console.print(f"[green]Liquidity snapshots:[/] {eligible}/{total} eligible - excluded={len(neg)}")
    if dry_run:
        console.print(f"[yellow]Dry-run[/] - would write {out}")
        return
    save_negative_cache(out, neg)
    console.print(f"[green]Wrote[/] {out}")


@sector_app.command("refresh")
def sector_refresh(
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Rebuild data/sector_cache.parquet from FMP /stable/company-screener.

    One bulk call covers the full universe (~20k rows). Intended to run weekly
    (Sunday) — sector/industry rarely change."""
    from stock_scout.data.sector_cache import rebuild_sector_cache

    settings = _bootstrap(config)
    if not settings.fmp.enabled:
        console.print("[red]FMP provider is not enabled in config.yaml[/]")
        raise typer.Exit(code=1)
    fmp = build_provider("fmp", settings)
    out = settings.project_root / "data" / "sector_cache.parquet"
    df = rebuild_sector_cache(fmp, out)
    if df.empty:
        console.print("[red]Bulk sector pull returned empty — check FMP_API_KEY / quota[/]")
        raise typer.Exit(code=1)
    console.print(f"[green]Wrote[/] {out} ({len(df)} rows)")
    if "sector" in df.columns:
        top = df["sector"].value_counts().head(5)
        console.print("Top sectors:")
        for s, n in top.items():
            console.print(f"  {s}: {n}")


@sector_app.command("backfill")
def sector_backfill(
    limit: int = typer.Option(0, help="Max NEW tickers to resolve this run (0 = whole universe)"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Backfill sector/industry for the whole universe via yfinance profiles.

    Use when the FMP bulk map isn't available (free tier → HTTP 402). Only
    tickers still missing a sector are fetched (sectors are ~static), so it's
    cheap to re-run. This is what makes every GICS sector — incl. Basic
    Materials — and per-sector industries appear in the Groups view, instead of
    only the handful resolved incidentally during daily scans."""
    from collections import Counter

    from stock_scout.data.sector_cache import build_sector_cache_from_profiles

    settings = _bootstrap(config)
    out = settings.project_root / "data" / "sector_cache.parquet"
    tickers, _ = build_universe(settings.universe, settings.project_root)
    yf = build_provider("yfinance", settings)
    cap = limit if limit and limit > 0 else len(tickers)
    console.print(f"Backfilling sectors for up to {cap} new tickers (universe {len(tickers)})…")
    sector_map = build_sector_cache_from_profiles(tickers, out, yf, max_new=cap)
    resolved = {t: e for t, e in sector_map.items() if e.sector}
    sectors = Counter(e.sector for e in resolved.values())
    console.print(
        f"[green]Sector cache[/] {out} · {len(sector_map)} tickers · "
        f"{len(resolved)} with sector · {len(sectors)} distinct sectors"
    )
    for s, n in sectors.most_common():
        console.print(f"  {s}: {n}")


@ipo_app.command("backfill")
def ipo_backfill(
    limit: int = typer.Option(0, help="Max tickers to resolve this run (0 = no cap)"),
    years: int = typer.Option(6, help="Report IPO buckets from the last N years"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Resolve exact IPO/first-trade dates for the whole universe via yfinance.

    Seeds from data/ipo_seed.json first, then resolves every unknown/seed-only
    ticker (use --limit to bound a single run; re-run to continue)."""
    from stock_scout.data.ipo_cache import build_ipo_index, resolve_ipos, seed_ipo_cache

    settings = _bootstrap(config)
    ipo_path = settings.project_root / "data" / "ipo_cache.parquet"
    seed_path = settings.project_root / settings.ipo.seed_file
    added = seed_ipo_cache(ipo_path, seed_path)
    console.print(f"Seeded {added} new tickers from {settings.ipo.seed_file}")
    tickers, _ = build_universe(settings.universe, settings.project_root)
    yf = build_provider("yfinance", settings)
    cap = limit if limit and limit > 0 else len(tickers)
    n = resolve_ipos(ipo_path, tickers, yf, max_new=cap)
    try:
        from stock_scout.data.marketdata import sync_ipo_cache_to_store

        synced = sync_ipo_cache_to_store(settings)
        console.print(f"[green]Synced[/] {synced} IPO rows into market store")
    except Exception as e:  # noqa: BLE001
        log.warning("ipo_cache.market_store_sync_failed", error=repr(e))
    index = build_ipo_index(ipo_path, universe=tickers)
    console.print(f"[green]Resolved[/] {n} dates · {len(index)} IPO years in universe")
    min_year = datetime.now(timezone.utc).year - max(1, years) + 1
    for y in [y for y in sorted(index, reverse=True) if int(y) >= min_year][:10]:
        console.print(f"  {y}: {len(index[y])} names")


@ipo_app.command("seed")
def ipo_seed(config: str | None = typer.Option(None, help="Path to config.yaml")):
    """Load data/ipo_seed.json into the IPO cache (no network)."""
    from stock_scout.data.ipo_cache import seed_ipo_cache

    settings = _bootstrap(config)
    ipo_path = settings.project_root / "data" / "ipo_cache.parquet"
    seed_path = settings.project_root / settings.ipo.seed_file
    added = seed_ipo_cache(ipo_path, seed_path)
    console.print(f"[green]Seeded[/] {added} new tickers into {ipo_path.name}")


@universe_app.command("health")
def universe_health(
    provider: str = typer.Option("yfinance", help="Provider to test"),
    limit: int = typer.Option(50, help="Sample size"),
    seed: int = typer.Option(42, help="Random seed for ticker selection"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Sample-fetch N random tickers to measure success rate before a full run."""
    import random
    import time
    from datetime import timedelta as _td

    settings = _bootstrap(config)
    tickers, _ = build_universe(settings.universe, settings.project_root)
    rng = random.Random(seed)
    sample = rng.sample(tickers, min(limit, len(tickers)))
    p = build_provider(provider, settings)
    end = settings.project_root  # placeholder; we use today
    from datetime import date as _date

    today = _date.today()
    start = today - _td(days=400)

    ok = 0
    empty = 0
    err = 0
    t0 = time.monotonic()
    for tk in sample:
        try:
            df = p.get_daily_ohlcv(tk, start, today)
            if df.empty:
                empty += 1
            else:
                ok += 1
        except Exception:
            err += 1
    elapsed = time.monotonic() - t0
    rate = len(sample) / elapsed if elapsed > 0 else 0.0
    console.print(
        f"[bold]{provider}[/] sample={len(sample)} "
        f"ok={ok} empty={empty} err={err} "
        f"elapsed={elapsed:.1f}s rate={rate:.2f} t/s"
    )


# ---- report subcommands ------------------------------------------------------


def _candidate_count(path: Path) -> int:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return 0
    return len(data) if isinstance(data, list) else 0


def _report_publish_reasons(
    report_dir: Path,
    *,
    min_coverage_pct: float,
    max_failed_pct: float,
) -> list[str]:
    meta = read_run_metadata(report_dir)
    reasons: list[str] = []
    try:
        coverage = float(meta.get("coverage_pct") or 0.0)
    except (TypeError, ValueError):
        coverage = 0.0
    try:
        universe = int(meta.get("universe_size") or 0)
    except (TypeError, ValueError):
        universe = 0
    try:
        failed = int(meta.get("failed_tickers_count") or meta.get("tickers_failed_all_providers") or 0)
    except (TypeError, ValueError):
        failed = 0
    try:
        prefilter_passed = int(meta.get("prefilter_passed") or 0)
    except (TypeError, ValueError):
        prefilter_passed = 0
    failed_pct = (failed / universe * 100.0) if universe else 100.0
    if str(meta.get("data_status") or "").upper() == "FAILED":
        reasons.append("data_status=FAILED")
    if coverage < float(min_coverage_pct):
        reasons.append(f"coverage_pct<{float(min_coverage_pct):g}")
    if universe <= 0:
        reasons.append("universe_size<=0")
    if failed_pct > float(max_failed_pct):
        reasons.append(f"failed_tickers_pct>{float(max_failed_pct):g}")
    if prefilter_passed <= 0:
        reasons.append("prefilter_passed<=0")
    if _candidate_count(report_dir / "candidates.json") <= 0:
        reasons.append("candidates_empty")
    if not (report_dir / "run_metadata.json").exists():
        reasons.append("missing_run_metadata")
    return reasons


@report_app.command("record-night")
def report_record_night(
    status: str = typer.Option(..., help="ok | failed"),
    duration_seconds: float = typer.Option(0.0, help="Wall clock for the whole night"),
    as_of: str | None = typer.Option(None, help="Trading date the run was for (default: today)"),
    started_at: str | None = typer.Option(None, help="ISO timestamp the night began"),
    failing_step: str | None = typer.Option(None, help="Which step failed, if any"),
    verify_ok: bool | None = typer.Option(None, help="Was marketdata verify green"),
    promoted_run_id: str | None = typer.Option(None, help="Run id that was promoted"),
    manual_intervention: bool = typer.Option(
        False, "--manual-intervention", help="Someone had to touch it"
    ),
    rehearsal: bool = typer.Option(
        False,
        "--rehearsal",
        help=(
            "A dry run or -Limit smoke run: recorded for the audit trail, but "
            "never counted as the session being covered"
        ),
    ),
    as_of_from_store: bool = typer.Option(
        False,
        "--as-of-from-store",
        help="Take the session from the store's newest bar rather than the calendar",
    ),
    note: str | None = typer.Option(None, help="Free-text detail"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Append one night's outcome to logs/nightly_runs.jsonl.

    Called by the nightly script on the way out, on success and on failure
    alike - a night that failed early is exactly the one worth recording.
    """
    from stock_scout.reporting.nightly_log import NightlyRecord, record_night, today_as_of, utc_now

    settings = _bootstrap(config)
    resolved_as_of = as_of
    store_note: str | None = None
    if resolved_as_of is None and as_of_from_store:
        # Record the session the store can actually answer for, not the one the
        # run hoped to cover. A job at 22:30 starts half an hour after the close
        # and the day's EOD may not be published yet; marking that session done
        # would lock in the gap, because nothing would ever come back for it.
        #
        # Best-effort, and that is the whole point. This used to let the store
        # error escape, which meant a night could not be recorded exactly when a
        # broken store was what had gone wrong - the failure this ledger exists
        # to catch. It happened on 2026-07-30: a killed refresh left an
        # unreplayable WAL, the read-only open raised after its 30s timeout, and
        # the night left no trace at all. `should_run` then kept re-running a
        # session a good report already covered.
        #
        # Falling back to the calendar can name the wrong session - the store is
        # the better source precisely because a 22:30 run may beat the data - so
        # the substitution is written into the record rather than hidden.
        from stock_scout.data.market_store import MarketDataStore

        try:
            store = MarketDataStore.from_settings(
                settings, read_only=True, lock_timeout_seconds=30.0
            )
            try:
                covered = store.latest_bar_date_overall()
            finally:
                store.close()
            if covered is not None:
                resolved_as_of = covered.isoformat()
        except Exception as exc:
            # Deliberately bare: a lock timeout, an unreplayable WAL and a
            # missing file are all "the store cannot answer", and any of them
            # must still leave a record.
            store_note = f"as_of from calendar: store unreadable ({type(exc).__name__}: {exc})"
    rec = NightlyRecord(
        as_of=today_as_of(resolved_as_of),
        started_at=started_at or utc_now(),
        finished_at=utc_now(),
        status=str(status).strip().lower(),
        duration_seconds=float(duration_seconds or 0.0),
        failing_step=failing_step,
        verify_ok=verify_ok,
        promoted_run_id=promoted_run_id,
        manual_intervention=bool(manual_intervention),
        rehearsal=bool(rehearsal),
        # The caller's note and the fallback notice both matter, so neither
        # replaces the other. The store error is collapsed to one line and
        # capped: DuckDB's WAL messages carry embedded newlines and full paths,
        # and this file is read line by line.
        note=" | ".join(
            part for part in (note, _one_line(store_note, limit=240)) if part
        )
        or None,
    )
    path = record_night(settings.project_root, rec)
    kind = "rehearsal" if rec.rehearsal else "night"
    console.print(f"[green]Recorded[/] {kind} {rec.as_of} {rec.status} -> {path}")


@report_app.command("should-run-night")
def report_should_run_night(
    as_of: str | None = typer.Option(None, help="Session to check (default: last trading day)"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Answer whether tonight's session still needs doing.

    The automation has a start-up trigger as well as a daily one, and the
    machine may boot several times a day or not for a week. This turns "should
    I run?" into a ledger lookup rather than a guess about clocks: the session
    is either recorded as completed or it is not.

    Always exits 0 - the caller reads `should_run` - so a missing ledger cannot
    take the whole run down.
    """
    from datetime import date as _d

    from stock_scout.reporting.nightly_log import should_run

    settings = _bootstrap(config)
    target = _d.fromisoformat(as_of) if as_of else None
    decision = should_run(
        settings.project_root,
        target,
        reports_dir=settings.project_root / settings.reports.output_dir,
    )
    # Plain print, not console.print: rich wraps long values at the terminal
    # width, and the PowerShell caller parses this. The same wrapping already
    # broke the archive import summary once today.
    print(json.dumps(decision, indent=2))


@report_app.command("nights")
def report_nights(
    required: int = typer.Option(7, help="How many consecutive clean nights the goal asks for"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """How many consecutive unattended nights have gone clean.

    A night counts only if it succeeded, verify was green, and nobody had to
    touch it - the criterion is about the automation running itself.
    """
    from stock_scout.reporting.nightly_log import streak_summary

    settings = _bootstrap(config)
    summary = streak_summary(settings.project_root, required=required)
    _emit_json(summary)
    if not summary["met"]:
        raise typer.Exit(code=1)


@report_app.command("promote")
def report_promote(
    date: str = typer.Argument("latest", help="Pending report date folder, or latest"),
    source_output_dir: str = typer.Option("reports_pending", "--source-output-dir", help="Directory containing pending report runs"),
    dest_output_dir: str | None = typer.Option(None, "--dest-output-dir", help="Production report directory; default uses config reports.output_dir"),
    failed_output_dir: str = typer.Option("reports_failed", "--failed-output-dir", help="Directory for unhealthy rejected runs"),
    min_coverage_pct: float = typer.Option(95.0, "--min-coverage-pct", help="Minimum coverage required for promotion"),
    max_failed_pct: float = typer.Option(2.0, "--max-failed-pct", help="Maximum failed ticker percentage allowed"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Validate only; do not move files"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Promote a healthy pending report into the production reports directory."""
    settings = _bootstrap(config)
    source_root = settings.project_root / source_output_dir
    dest_root = settings.project_root / (dest_output_dir or settings.reports.output_dir)
    failed_root = settings.project_root / failed_output_dir
    try:
        resolved = resolve_run_id(source_root, date)
    except Exception as e:  # noqa: BLE001
        _emit_json({"promoted": False, "reasons": [str(e)], "source_output_dir": source_output_dir})
        raise typer.Exit(code=1) from e

    source_dir = source_root / resolved
    meta = read_run_metadata(source_dir)
    reasons = _report_publish_reasons(
        source_dir,
        min_coverage_pct=min_coverage_pct,
        max_failed_pct=max_failed_pct,
    )
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if reasons:
        failed_target = failed_root / f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}__{resolved}"
        payload = {
            "promoted": False,
            "run_id": resolved,
            "source_path": str(source_dir),
            "failed_path": str(failed_target),
            "reasons": reasons,
            "coverage_pct": meta.get("coverage_pct"),
            "failed_tickers_count": meta.get("failed_tickers_count"),
            "prefilter_passed": meta.get("prefilter_passed"),
        }
        if not dry_run:
            failed_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source_dir), str(failed_target))
            failed_meta = {
                **meta,
                "publish_guard": {"promoted": False, "reasons": reasons, "checked_at": now},
            }
            write_run_metadata(failed_target / "run_metadata.json", failed_meta)
        _emit_json(payload)
        raise typer.Exit(code=1)

    base_date = str(meta.get("base_date") or resolved.split(" ", 1)[0])
    dest_path = allocate_report_dir(dest_root, base_date)
    payload = {
        "promoted": True,
        "run_id": dest_path.name,
        "source_run_id": resolved,
        "source_path": str(source_dir),
        "path": str(dest_path),
        "coverage_pct": meta.get("coverage_pct"),
        "failed_tickers_count": meta.get("failed_tickers_count"),
        "prefilter_passed": meta.get("prefilter_passed"),
    }
    if dry_run:
        try:
            dest_path.rmdir()
        except OSError:
            pass
        _emit_json(payload)
        return

    dest_path.rmdir()
    shutil.move(str(source_dir), str(dest_path))
    promoted_meta = {
        **meta,
        **metadata_fields_for_run(dest_path.name, created_at=meta.get("created_at"), source_run_id=resolved),
        "publish_guard": {
            "promoted": True,
            "checked_at": now,
            "min_coverage_pct": min_coverage_pct,
            "max_failed_pct": max_failed_pct,
        },
    }
    write_run_metadata(dest_path / "run_metadata.json", promoted_meta)
    _emit_json(payload)


@report_app.command("rerank")
def report_rerank(
    date: str = typer.Argument(..., help="Date folder, e.g. 2026-05-17, or 'latest'"),
    provider: str | None = typer.Option(None, help="Override ai_ranker.provider"),
    model: str | None = typer.Option(None, help="Override ai_ranker.model"),
    top_n: int | None = typer.Option(None, help="Override compact AI candidate count"),
    ai_mode: str = typer.Option(
        "fast",
        "--ai-mode",
        help="AI review mode: fast=compact top shortlist, deep=smaller richer review",
    ),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Override reports.output_dir for this rerank"),
):
    """Re-run only the AI ranker step against an existing candidates.json."""
    settings = _bootstrap(config)
    _apply_output_dir(settings, output_dir)
    _apply_ai_override(settings, provider, model)
    try:
        date = _resolve_report_date(settings, date)
        _apply_ai_mode(settings, ai_mode, top_n)
    except ValueError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(code=1) from e

    rdir = settings.project_root / settings.reports.output_dir / date
    cand_path = rdir / "candidates.json"
    if not cand_path.exists():
        console.print(f"[red]No candidates.json at {cand_path}[/]")
        raise typer.Exit(code=1)
    data = json.loads(cand_path.read_text(encoding="utf-8"))
    candidates = [Candidate.model_validate(d) for d in data]
    if not candidates:
        console.print("[yellow]No candidates to rank[/]")
        raise typer.Exit(code=0)

    meta_path = rdir / "run_metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}

    chain = build_ranker_chain(settings)
    if not chain:
        console.print("[red]AI ranker disabled in config[/]")
        raise typer.Exit(code=1)

    ai_limit = min(settings.scoring.top_n_for_ai, settings.ai_ranker.max_candidates)
    top_for_ai = _select_ai_candidates(candidates, ai_limit)
    ranker_input = candidates_to_ranker_input(
        top_for_ai,
        settings.ai_ranker,
        as_of=date,
        primary_provider=meta.get("primary_provider", "unknown"),
        secondary_provider=meta.get("fallback_provider"),
        universe_size=meta.get("universe_size", len(candidates)),
        top_n=ai_limit,
    )
    t0 = time.monotonic()
    call, used_label = rank_with_fallback(
        chain,
        ranker_input,
        cache=RankerCache(
            settings.project_root / "data" / "ai_cache",
            enabled=settings.ai_ranker.cache_enabled,
        ),
    )
    elapsed = round(time.monotonic() - t0, 2)
    ranked_preserved_on_failure = False
    if call is None:
        ranked, ranked_preserved_on_failure = _preserve_ranked_on_ai_failure(rdir / "ranked.json")
        console.print("[yellow]AI skipped:[/] all providers failed; deterministic order kept.")
        if ranked_preserved_on_failure:
            console.print("[yellow]Kept existing ranked.json; rerank failure did not overwrite it.[/]")
        meta2 = {
            **meta,
            "ai_elapsed_sec": elapsed,
            "ai_candidates_reviewed": len(top_for_ai),
            "ai_mode": ai_mode,
            "ai_skip_reason": "no_provider_result",
            "ai_ranked_preserved_on_failure": ranked_preserved_on_failure,
        }
        write_run_metadata(rdir / "run_metadata.json", meta2)
        raise typer.Exit(code=0)

    new_ranked_ok = bool(call.parsed_ok and call.ranked)
    ranked = call.ranked if new_ranked_ok else []
    write_prompt_artifacts(rdir / "prompts", ranker_input.model_dump_json(indent=2, exclude_none=True), call.raw_response)
    if ranked:
        write_ranked_json(rdir / "ranked.json", ranked)
    else:
        ranked, ranked_preserved_on_failure = _preserve_ranked_on_ai_failure(rdir / "ranked.json")
    console.print(
        f"[green]Re-ranked[/] {len(call.ranked) if new_ranked_ok else 0} parsed_ok={call.parsed_ok} "
        f"mode={ai_mode} provider={used_label} elapsed={elapsed}s "
        f"cost~${call.cost_usd_estimate}"
    )
    if ranked_preserved_on_failure:
        console.print("[yellow]Kept existing ranked.json; rerank failure did not overwrite it.[/]")

    # Regenerate markdown report
    skip_reason = None if new_ranked_ok else (call.error or "empty_or_unparseable_response")[:500]
    meta2 = {
        **meta,
        "ai_cost_usd": call.cost_usd_estimate,
        "ai_model": call.model_used,
        "ai_provider_used": used_label.split("/", 1)[0] if used_label else None,
        "ai_elapsed_sec": elapsed,
        "ai_candidates_reviewed": len(top_for_ai),
        "ai_mode": ai_mode,
        "ai_skip_reason": skip_reason,
        "ai_ranked_preserved_on_failure": ranked_preserved_on_failure,
    }
    md = render_markdown_report(
        candidates,
        ranked if new_ranked_ok else [],
        meta2,
        as_of=date,
        top_n=settings.scoring.top_n_for_report,
    )
    write_markdown_report(rdir / "report.md", md)
    write_run_metadata(rdir / "run_metadata.json", meta2)
    console.print(f"[green]Wrote[/] {rdir / 'report.md'}")


# ---- ranker subcommands ------------------------------------------------------


@ranker_app.command("compare")
def ranker_compare(
    date: str = typer.Argument(..., help="Date folder, e.g. 2026-05-17"),
    a_provider: str = typer.Option("claude", help="Provider for model A"),
    a_model: str = typer.Option("claude-haiku-4-5-20251001", help="Model A id"),
    b_provider: str = typer.Option("claude", help="Provider for model B"),
    b_model: str = typer.Option("claude-sonnet-4-6", help="Model B id"),
    top_n: int | None = typer.Option(None, help="How many candidates to send to each model"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
):
    """Run two AI rankers on the same `candidates.json` and write a comparison."""
    from stock_scout.ranker.ab_compare import compare_models, write_ab_report

    settings = _bootstrap(config)
    rdir = settings.project_root / settings.reports.output_dir / date
    cand_path = rdir / "candidates.json"
    if not cand_path.exists():
        console.print(f"[red]No candidates.json at {cand_path}[/]")
        raise typer.Exit(code=1)
    data = json.loads(cand_path.read_text(encoding="utf-8"))
    candidates = [Candidate.model_validate(d) for d in data]
    if not candidates:
        console.print("[yellow]No candidates to compare[/]")
        raise typer.Exit(code=0)

    meta_path = rdir / "run_metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}

    report = compare_models(
        settings=settings,
        candidates=candidates,
        as_of=date,
        primary_provider=meta.get("primary_provider", "unknown"),
        secondary_provider=meta.get("fallback_provider"),
        universe_size=meta.get("universe_size", len(candidates)),
        model_a=(a_provider, a_model),
        model_b=(b_provider, b_model),
        top_n=top_n,
    )
    out_dir = rdir / "ranker_ab"
    md_path = write_ab_report(out_dir, report)
    console.print(f"[green]Wrote[/] {md_path}")
    console.print(
        f"top10_overlap={report.top10_overlap_pct:.0f}% "
        f"verdict_disagreements={report.verdict_disagreements} "
        f"cost_a~${report.cost_a or 0:.4f} cost_b~${report.cost_b or 0:.4f}"
    )


# ---- notify subcommands ------------------------------------------------------


def _telegram_marker_path(settings) -> Path:  # noqa: ANN001
    return settings.project_root / settings.reports.output_dir / ".telegram_sent.json"


def _load_telegram_marker(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _telegram_marker_key(date: str, digest: str) -> str:
    return f"{digest}:{date}"


def _write_telegram_marker_entry(path: Path, key: str, entry: dict) -> None:
    data = _load_telegram_marker(path)
    data[key] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def _mark_telegram_progress(
    path: Path,
    *,
    date: str,
    digest: str,
    content_hash: str,
    total_parts: int,
    sent_parts: int,
) -> None:
    _write_telegram_marker_entry(path, _telegram_marker_key(date, digest), {
        "date": date,
        "digest": digest,
        "content_hash": content_hash,
        "total_parts": total_parts,
        "sent_parts": sent_parts,
        "complete": False,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })


def _mark_telegram_sent(
    path: Path,
    *,
    date: str,
    digest: str,
    content_hash: str | None = None,
    total_parts: int = 1,
) -> None:
    _write_telegram_marker_entry(path, _telegram_marker_key(date, digest), {
        "date": date,
        "digest": digest,
        "content_hash": content_hash,
        "total_parts": total_parts,
        "sent_parts": total_parts,
        "complete": True,
        "sent_at": datetime.now(timezone.utc).isoformat(),
    })


def _alert_bar_provider_names(settings) -> list[str]:  # noqa: ANN001
    providers = getattr(settings, "providers", None)
    names = [
        getattr(providers, "primary_data_provider", None),
        getattr(providers, "fallback_provider", None),
        getattr(providers, "tertiary_fallback_provider", None),
    ]
    out: list[str] = []
    for name in names:
        if not name:
            continue
        key = str(name).strip().lower()
        if key and key not in out:
            out.append(key)
    return out


def _alert_bar_providers(settings) -> list[object]:  # noqa: ANN001
    providers: list[object] = []
    for name in _alert_bar_provider_names(settings):
        try:
            providers.append(build_provider(name, settings))
        except Exception as e:  # noqa: BLE001
            log.warning("alerts.provider_unavailable", provider=name, error=repr(e))
    return providers


def _bars_from_df(df, lookback_days: int) -> list[dict]:  # noqa: ANN001
    return [
        {
            "time": idx.date().isoformat() if hasattr(idx, "date") else str(idx)[:10],
            "open": float(r.get("open", r.get("Open", 0))),
            "high": float(r.get("high", r.get("High", 0))),
            "low": float(r.get("low", r.get("Low", 0))),
            "close": float(r.get("close", r.get("Close", 0))),
        }
        for idx, r in df.tail(lookback_days).iterrows()
    ]


def _fetch_alert_bars(
    ticker: str,
    *,
    start,
    end,
    providers: list[object],
    lookback_days: int,
) -> list[dict]:
    for provider in providers:
        try:
            df = provider.get_daily_ohlcv(ticker, start, end)  # type: ignore[attr-defined]
        except Exception as e:  # noqa: BLE001
            log.debug(
                "alerts.provider_fetch_failed",
                provider=getattr(provider, "name", "?"),
                ticker=ticker,
                error=repr(e),
            )
            continue
        if df is None or df.empty:
            continue
        return _bars_from_df(df, lookback_days)
    return []


@notify_app.command("telegram")
def notify_telegram(
    date: str = typer.Argument(..., help="Report date folder, e.g. 2026-05-18, or 'latest'"),
    digest: str = typer.Option("daily", "--digest", help="Digest type: daily, preferred, or legacy"),
    top_actionable: int = typer.Option(5, help="Number of top actionable to include"),
    top_watch: int = typer.Option(5, help="Number of watch / near-actionable to include"),
    top_focus: int = typer.Option(8, "--top-focus", help="Number of Focus candidates in daily digest"),
    top_launch: int = typer.Option(4, "--top-launch", help="Number of Launch/RWB/EMA candidates in daily digest"),
    top_accumulation: int = typer.Option(4, "--top-accumulation", help="Number of Accumulation/Long Base candidates in daily digest"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Render the Telegram message without sending it"),
    force: bool = typer.Option(False, "--force", help="Send even if this report date/digest was already sent"),
    cloud_sync_status: str = typer.Option(
        "unknown", "--cloud-sync-status", help="Nightly cloud-index result shown in the digest header"
    ),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Override reports.output_dir for this notification"),
):
    """Send a Telegram digest for a given report date."""
    from stock_scout.config.loader import load_env
    from stock_scout.notifications.telegram import (
        _number_telegram_parts,
        _unlabelled_telegram_parts,
        load_report,
        load_report_metadata,
        render_daily_digest,
        render_digest,
        render_ma_cluster_thrust_digest,
        render_preferred_ma_digest,
        send_message_parts,
        split_telegram_message,
        telegram_config_from_env,
    )

    settings = _bootstrap(config)
    _apply_output_dir(settings, output_dir)
    try:
        date = _resolve_report_date(settings, date)
    except ValueError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(code=1) from e

    digest = digest.lower().strip()
    if digest not in {"daily", "preferred", "legacy"}:
        console.print("[red]--digest must be 'daily', 'preferred', or 'legacy'[/]")
        raise typer.Exit(code=1)

    marker_path = _telegram_marker_path(settings)
    marker = _load_telegram_marker(marker_path)
    marker_key = _telegram_marker_key(date, digest)
    marker_entry = marker.get(marker_key) if isinstance(marker.get(marker_key), dict) else None
    marker_complete = bool(
        marker_entry
        and (marker_entry.get("complete") is True or marker_entry.get("sent_at"))
    )
    if marker_complete and not force and not dry_run:
        console.print(f"[yellow]Telegram digest already sent for {date} ({digest}); use --force to resend.[/]")
        raise typer.Exit(code=0)

    env = load_env()
    tg_cfg = telegram_config_from_env(env)
    if tg_cfg is None and not dry_run:
        console.print("[red]Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID in .env[/]")
        raise typer.Exit(code=1)

    rdir = settings.project_root / settings.reports.output_dir / date
    if not rdir.exists():
        console.print(f"[red]No report folder at {rdir}[/]")
        raise typer.Exit(code=1)

    as_of, candidates, ranked = load_report(rdir)
    metadata = load_report_metadata(rdir)
    metadata = dict(metadata or {})
    metadata["cloud_sync_status"] = cloud_sync_status
    if not candidates:
        console.print("[yellow]No candidates to send[/]")
        raise typer.Exit(code=0)

    if digest == "daily":
        msg = render_daily_digest(
            as_of=as_of,
            candidates=candidates,
            ranked=ranked,
            metadata=metadata,
            top_focus=top_focus,
            top_launch=top_launch,
            top_accumulation=top_accumulation,
        )
        thrust_msg = render_ma_cluster_thrust_digest(
            as_of=as_of,
            candidates=candidates,
        )
        preferred_msg = render_preferred_ma_digest(
            as_of=as_of,
            candidates=candidates,
        )
        parts = _number_telegram_parts(
            _unlabelled_telegram_parts(msg)
            + _unlabelled_telegram_parts(thrust_msg)
            + _unlabelled_telegram_parts(preferred_msg)
        )
    elif digest == "preferred":
        msg = render_preferred_ma_digest(
            as_of=as_of,
            candidates=candidates,
        )
        parts = split_telegram_message(msg)
    else:
        msg = render_digest(
            as_of=as_of,
            candidates=candidates,
            ranked=ranked,
            top_actionable=top_actionable,
            top_watch=top_watch,
        )
        parts = split_telegram_message(msg)
    content_hash = hashlib.sha256("\n\0\n".join(parts).encode("utf-8")).hexdigest()

    if dry_run:
        console.print(msg)
        console.print(
            f"[cyan]Dry-run only:[/] Telegram message rendered for {as_of} "
            f"({digest}, {len(parts)} part(s))"
        )
        raise typer.Exit(code=0)

    start_part = 0
    if not force and marker_entry and marker_entry.get("content_hash") == content_hash:
        start_part = max(0, min(int(marker_entry.get("sent_parts") or 0), len(parts)))

    def _record_part(sent_parts: int, total_parts: int) -> None:
        _mark_telegram_progress(
            marker_path,
            date=date,
            digest=digest,
            content_hash=content_hash,
            total_parts=total_parts,
            sent_parts=sent_parts,
        )

    ok = send_message_parts(
        tg_cfg,  # type: ignore[arg-type]
        parts,
        start_part=start_part,
        on_part_sent=_record_part,
    )
    if ok:
        _mark_telegram_sent(
            marker_path,
            date=date,
            digest=digest,
            content_hash=content_hash,
            total_parts=len(parts),
        )
        console.print(f"[green]Telegram digest sent for {as_of} ({len(parts)} part(s))[/]")
    else:
        from stock_scout.notifications import telegram as telegram_module

        err = telegram_module.LAST_SEND_ERROR or "check logs"
        console.print(f"[red]Telegram send failed:[/] {err}")
        raise typer.Exit(code=1)


@notify_app.command("leaderboard")
def notify_leaderboard(
    date: str = typer.Argument(..., help="Report date folder, e.g. 2026-05-29, or 'latest'"),
    frequency: str = typer.Option("weekly", "--frequency", help="weekly (1W window) or monthly (1M window)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Render the snapshot without sending it"),
    force: bool = typer.Option(False, "--force", help="Send even if this date/frequency was already sent"),
    config: str | None = typer.Option(None, help="Path to config.yaml"),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Override reports.output_dir"),
):
    """Send (or preview) the cross-asset Returns Leaderboard snapshot for a date."""
    import json as _json

    from stock_scout.config.loader import load_env
    from stock_scout.notifications.telegram import (
        render_returns_leaderboard,
        send_message,
        telegram_config_from_env,
    )
    from stock_scout.pipeline import alerts as alerts_mod

    settings = _bootstrap(config)
    _apply_output_dir(settings, output_dir)
    try:
        date = _resolve_report_date(settings, date)
    except ValueError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(code=1) from e

    freq = frequency.lower().strip()
    if freq not in {"weekly", "monthly"}:
        console.print("[red]--frequency must be 'weekly' or 'monthly'[/]")
        raise typer.Exit(code=1)
    window = "1W" if freq == "weekly" else "1M"

    rdir = settings.project_root / settings.reports.output_dir / date
    returns_path = rdir / "returns.json"
    if not returns_path.exists():
        console.print(f"[red]No returns.json at {returns_path} — run a scan first.[/]")
        raise typer.Exit(code=1)

    try:
        data = _json.loads(returns_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        console.print(f"[red]Failed to read returns.json:[/] {e}")
        raise typer.Exit(code=1) from e

    rows = (data.get("windows") or {}).get(window, [])
    msg = render_returns_leaderboard(data.get("as_of", date), window, rows)

    if dry_run:
        console.print(msg)
        console.print(f"[cyan]Dry-run only:[/] leaderboard rendered for {date} ({freq})")
        raise typer.Exit(code=0)

    ledger_path = settings.project_root / "data" / ".telegram_leaderboard_sent.json"
    ledger = alerts_mod.load_ledger(ledger_path)
    key = f"{freq}:{date}"
    if alerts_mod.already_sent(ledger, date, key) and not force:
        console.print(f"[yellow]Leaderboard already sent for {date} ({freq}); use --force to resend.[/]")
        raise typer.Exit(code=0)

    cfg = telegram_config_from_env(load_env())
    if cfg is None:
        console.print("[red]Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID in .env[/]")
        raise typer.Exit(code=1)
    cfg.parse_mode = ""
    ok = send_message(cfg, msg)
    if ok:
        alerts_mod.save_ledger(ledger_path, alerts_mod.mark_sent(ledger, date, [key]))
        console.print(f"[green]Leaderboard sent for {date} ({freq})[/]")
    else:
        from stock_scout.notifications import telegram as telegram_module

        err = telegram_module.LAST_SEND_ERROR or "check logs"
        console.print(f"[red]Leaderboard send failed:[/] {err}")
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
