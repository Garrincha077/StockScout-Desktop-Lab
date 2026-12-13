# Provider Usage Audit — 2026-05-19

## Scope

Five providers are wired into the pipeline: yfinance (free, primary), Alpaca
(paid-free, validation/fallback), Tiingo (paid, tertiary fallback), FMP (paid,
sector), IBKR (local TWS, broker). This audit reviews coverage of the
`BaseDataProvider` ABC, which endpoints we currently exercise vs which
free/included endpoints we leave on the table, and where the orchestrator
could fetch in parallel that it currently doesn't.

## Per-provider coverage

| Provider | ABC methods | Role | Health |
|---|---|---|---|
| yfinance | 7/8 (no get_universe; NASDAQ Trader files used instead) | primary_data_provider | OK |
| Alpaca | 6/8 (no profile/sector) | secondary_validation + fallback | OK |
| Tiingo | 5/8 (no universe/profile/sector) | tertiary_fallback | rate-limit unguarded |
| FMP | 7/8 | sector_provider | under-utilised |
| IBKR | 5/8 | broker_provider (validate cmd only) | dead in run loop, by design |

## What's already used correctly

- **yfinance primary fetch** is the only bulk EOD source — well rate-limited
  (token bucket 2 req/s, curl_cffi impersonate=chrome, pool-pause threshold
  for 429 storms). No issues.
- **Alpaca cross-check** runs at end of `scout run` via [src/stock_scout/cli.py:101](src/stock_scout/cli.py)
  through `cross_check_top_n(...)`. Compares latest close/volume on top-30
  candidates → emits `data_status: OK | WARNING | MISMATCH`.
- **Alpaca + Tiingo fallback chain** in [orchestrator.py `_fetch_with_fallback`](src/stock_scout/pipeline/orchestrator.py)
  triggers when yfinance returns empty.
- **FMP `/profile` per-ticker** powers `scout sector refresh` (FMP free tier
  402 on `/company-screener` is the only blocker for bulk).
- **IBKR** intentionally not in fetch path — pacing limits (max 50 req/min)
  make it unsuitable. Used only by `scout validate --provider ibkr` and
  future execution code.

## Under-utilised endpoints (per provider)

### yfinance
- `Ticker.calendar` — **earnings dates**. Free, would let us flag candidates
  in 5-day earnings window (Minervini rule). Implemented in `D.4` below.
- `Ticker.news` — recent news headlines. Could feed news-keyword path of
  `corporate_actions.detect_m_and_a_from_news()` (currently empty stub on
  the news side).
- `Ticker.options` — IV rank. Outside MVP scope.

### Alpaca
- `NewsClient` — Alpaca offers free news on paper accounts. Would
  complement yfinance news for M&A keyword scan.
- `StockSnapshotsRequest` — bulk snapshots (single call for many tickers)
  could replace per-ticker quote loop in validation.
- `CorporateActionsRequest` — splits/dividends/M&A; better than our
  price-pattern-only heuristic.

### Tiingo
- `/tiingo/daily/tickers` — universe enrichment with name/exchange. Currently
  returns `[]` from `get_universe()`. Minor; NASDAQ files are sufficient.
- News API — paid tier add-on, skip for now.

### FMP
- `get_bulk_sectors()` is implemented at [fmp_provider.py:166](src/stock_scout/data/providers/fmp_provider.py)
  but never called by orchestrator. Blocked on FMP free tier (402 on
  `/stable/company-screener`); see Faza C closeout in HANDOFF.
- `/earnings-calendar` — bulk earnings dates by date range. Free tier gives
  us this. Could replace yfinance per-ticker `Ticker.calendar` lookups.
- `/insider-trading` — free tier; flag insider-buying spikes near pivots.

### IBKR
- `reqMatchingSymbols`, `reqContractDetails` — already used by validation.
  No further win without putting IBKR in execution path.

## Orchestrator parallelism review

Current fetch loop ([pipeline/orchestrator.py](src/stock_scout/pipeline/orchestrator.py)) uses
`ThreadPoolExecutor` with `yfinance.max_workers: 4`. Per-ticker fallback is
**sequential**: yfinance → Alpaca → Tiingo, one at a time.

### Known parallelism gaps

1. **SPY benchmark fetched serially before main scan.** It's <1 second on a
   warm cache and is the dependency for all RS computation. Not worth
   reworking.
2. **Per-ticker fallback waterfall.** If yfinance fails, Alpaca call adds
   ~200ms. Then if Alpaca empty, Tiingo adds ~300ms. Could race them with
   `asyncio.wait(FIRST_COMPLETED)` for tickers known to be problematic. Not
   urgent — most tickers succeed on primary.
3. **Weekly bars after daily, same provider.** Both `get_daily_ohlcv` and
   `get_weekly_ohlcv` hit the same provider sequentially per ticker. Could
   fire both on the same `Ticker` instance in one yfinance call (yfinance
   supports `interval` parameter; we already use it). The actual round-trip
   savings depend on yfinance's internal caching.

### Quick wins implemented this iteration

- **D.4 — yfinance earnings calendar.** Added to provider as
  `get_earnings_date(ticker)` returning `date | None`. Cached weekly in
  `data/earnings_cache.parquet`. Read by orchestrator and attached to
  Candidate as `next_earnings_date` + `days_to_earnings` features. Setup
  detectors can use this as a filter (5-day window) in a future iteration —
  for now exposed in API/UI.

- **D.5 — cache freshness policy.** Config field
  `cache.max_staleness_days: 14`. If a ticker's parquet `last_updated` is
  older than this, the next `_ensure_history_for` does a full refetch
  instead of incremental. Catches weekend-only gaps + delisted tickers
  hanging around with stale prices.

- **D.6 — benchmark script.** New `scripts/benchmark_providers.py`. Runs N
  random tickers against each provider, measures ms/ticker, success-rate,
  coverage_pct, NaN count. CSV output to
  `reports/provider_benchmark_<date>.csv`.

## Recommended follow-ups (deferred)

- **Insider-trading signal** (FMP free) — single boolean "insider net buy
  in last 30d" feature; ~1 day work.
- **News headlines feed** for M&A keyword scan (yfinance OR Alpaca News API).
- **FMP free-plan workaround:** instead of `/company-screener`, iterate
  `/profile?symbol=X` capped to top-N (250/day free) — populates sector
  cache progressively.
- **Race-the-fallback** for known-flaky tickers (preserve list of tickers
  that historically fail primary; race fallbacks in parallel for those).

## Test coverage

- Unit tests stub providers via `pytest-mock` — no live API calls in fast
  path.
- `tests/integration/test_providers_health.py` exercises live Alpaca, FMP,
  Tiingo, IBKR endpoints (require keys + TWS running). All passing per
  Faza A regression run (2026-05-19).
