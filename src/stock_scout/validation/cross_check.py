from __future__ import annotations

import statistics
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from stock_scout.config.schema import ValidationConfig
from stock_scout.data.base import BaseDataProvider
from stock_scout.scoring.models import Candidate, Flag
from stock_scout.utils.logging import get_logger

log = get_logger(__name__)


@dataclass
class ValidationResult:
    ticker: str
    primary_close: float | None
    secondary_close: float | None
    primary_volume: int | None
    secondary_volume: int | None
    close_diff_pct: float | None
    volume_diff_pct: float | None
    status: str


@dataclass
class ValidationReport:
    primary_provider: str
    secondary_provider: str
    results: list[ValidationResult]

    @property
    def summary_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.results:
            out[r.status] = out.get(r.status, 0) + 1
        return out


def cross_check_top_n(
    candidates: list[Candidate],
    primary: BaseDataProvider,
    secondary: BaseDataProvider,
    cfg: ValidationConfig,
    extra_providers: list[BaseDataProvider] | None = None,
) -> ValidationReport:
    """Cross-check the top-N candidates' latest price across providers.

    With only `primary` + `secondary` this is a pairwise check. When
    `extra_providers` are supplied (>=1, so >=3 sources total) the primary close
    is judged against the **median consensus** of all available sources — a
    single divergent feed (e.g. Alpaca IEX vs a composite) no longer false-flags
    a candidate as MISMATCH. Mutates `candidates` in place (data_status + flags).
    """
    if not cfg.enabled or not candidates:
        return ValidationReport(primary.name, secondary.name, [])

    top = candidates[: cfg.top_n_to_validate]
    extras = extra_providers or []

    # Two-tier tolerance: warn at 2%, error at 5% (config-driven if set).
    warn_pct = getattr(cfg, "close_tolerance_warning_pct", None) or cfg.close_tolerance_pct
    err_pct = getattr(cfg, "close_tolerance_error_pct", None) or (cfg.close_tolerance_pct * 5)

    def _quote(prov: BaseDataProvider, ticker: str) -> float | None:
        try:
            q = prov.get_latest_quote(ticker)
            return q.price if q is not None else None
        except Exception as e:  # noqa: BLE001
            log.debug("validation.quote_failed", provider=prov.name, ticker=ticker, error=str(e))
            return None

    def _one(c: Candidate) -> ValidationResult:
        prim_close = c.price
        sec_close = _quote(secondary, c.ticker)
        # Provider close map for consensus (primary always included if present).
        closes: dict[str, float] = {}
        if prim_close is not None:
            closes[primary.name] = prim_close
        if sec_close is not None:
            closes[secondary.name] = sec_close
        for ep in extras:
            v = _quote(ep, c.ticker)
            if v is not None:
                closes[ep.name] = v

        # Need the primary + at least one other source to validate anything.
        if prim_close is None or len(closes) < 2:
            c.data_status = "INSUFFICIENT_DATA"
            c.flags.append(Flag(code="validation:no_secondary_quote", severity="warning"))
            return ValidationResult(
                ticker=c.ticker, primary_close=prim_close, secondary_close=sec_close,
                primary_volume=None, secondary_volume=None,
                close_diff_pct=None, volume_diff_pct=None, status="INSUFFICIENT_DATA",
            )

        other_vals = [v for k, v in closes.items() if k != primary.name]
        if len(closes) >= 3:
            # Consensus = median of ALL sources; judge primary vs consensus.
            consensus = statistics.median(closes.values())
            close_diff = abs(prim_close - consensus) / max(1e-9, consensus) * 100.0
        else:
            # Pairwise (primary vs the single secondary) — preserves old behaviour.
            consensus = other_vals[0]
            close_diff = abs(prim_close - consensus) / max(1e-9, prim_close) * 100.0

        if close_diff > err_pct:
            status = "MISMATCH"
        elif close_diff > warn_pct:
            status = "WARNING"
        else:
            status = "OK"

        if status != "OK":
            detail = ", ".join(f"{k}={v:.2f}" for k, v in closes.items())
            c.flags.append(
                Flag(
                    code=f"validation:close_diff_{close_diff:.2f}%",
                    severity="warning" if status == "WARNING" else "error",
                    detail=f"consensus={consensus:.2f} :: {detail}",
                )
            )
        c.data_status = status
        log.info(
            "validation.result",
            ticker=c.ticker, status=status, close_diff_pct=round(close_diff, 3),
            sources=len(closes),
        )
        return ValidationResult(
            ticker=c.ticker, primary_close=prim_close, secondary_close=sec_close,
            primary_volume=None, secondary_volume=None,
            close_diff_pct=round(close_diff, 3), volume_diff_pct=None, status=status,
        )

    results: list[ValidationResult] = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        futures = {ex.submit(_one, c): c.ticker for c in top}
        for fut in as_completed(futures):
            try:
                results.append(fut.result())
            except Exception as e:  # noqa: BLE001
                log.warning("validation.task_failed", ticker=futures[fut], error=str(e))

    return ValidationReport(primary_provider=primary.name, secondary_provider=secondary.name, results=results)
