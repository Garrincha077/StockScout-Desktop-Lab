# Offline mobile snapshot export

`scripts/export_mobile_snapshot.py` transforms an existing finished Stock Scout
report into the same response models used by the desktop frontend. It does not
run a scan, market provider, AI review, notifications or the original API server.
It can also run after an independently finished cloud scan: pass that checkout
as `--source-root` and a separate copied market database as `--market-db`.

Run using a Python environment with this project's dependencies and `PYTHONPATH`
set to this isolated checkout's `src`. Example arguments:

```text
scripts/export_mobile_snapshot.py --source-root <finished-report-checkout> --market-db <copied-market.duckdb> --output web/snapshot-data --run 2026-08-31 --comparison-run 2026-08-28
```

Omit `--run` to use the latest finished nonempty report by the original API's
metadata ordering. Repeat `--run` for multiple full exports. `--comparison-run`
exports previous report tables and the primary run's diff, with manifest flags
explicitly marking previous charts and details unavailable.

The database must be a separate copy outside both the original checkout and
deployable output. It is opened with `read_only=True`. The history query joins
the explicit exported stock/stage/ETF universe plus SPY/QQQ, caps dates at the
report session, and keeps at most 1,265 daily bars per ticker (about five years).
Missing store history falls back only to existing local parquets; unavailable
history is an empty response and recorded in chart coverage. It never backfills.
Original OHLC values are retained with the API's candle sanity normalization.

The export preserves original `CandidateRow`, `CandidateDetail`, `RunSummary`,
`StageRow` and OHLCV JSON fields. It includes candidates, exclusions, original
200-row focus selection, details, stages, groups, returns, statistics, IPO year
tables, ETF cohort and group rotation history. Report scoring is unchanged.
ETF and report dates are independent and explicitly recorded.

All payloads are compact `.json.gz` files; `manifest.json` remains uncompressed.
Gzip metadata contains neither timestamps nor host filenames. Files live in
`data/runs/<run-id>/` and `data/common/`. Personal watchlists, drawings, alerts,
credentials, configuration and the database are never exported. The sanitizer
removes credential fields and local system paths. The exporter writes files;
the isolated nightly workflow publishes only the `web/` tree to `mobile-live`.

The bootstrap report dated 2026-08-31 is old and explicitly partial. Its original
`release_eligible=false` and partial reason stay in statistics and the manifest.
Export success confirms an offline response contract, not current market data,
a complete scan, a successful strategy, or approval to publish.

Safety and point-in-time tests:

```text
python -m unittest discover -s tests -p test_export_mobile_snapshot.py
```

An optional **private cloud warm start** uses `--seed-output <outside-web-dir>`.
Use `--seed-only` to create it without rebuilding the UI snapshot. This writes
up to 2,530 real daily bars per exported ticker (about ten years), encoded as
`[date, open, high, low, close, volume]` in `daily/<ticker>.json.gz`. Its separate
manifest measures and records the source price basis; mixed or unknown bases
abort the seed instead of fabricating a consistent series. This seed contains
market bars only and stays outside the deployable `web/` tree. It never updates
the original scanner store or contacts a provider.

## Personal app and nightly operation

The home screen opens Weekly Base Review on Dashboard. This is a transparent
filter over the existing detector fields (base context, weekly MA structure,
RS, extension), followed by manual weekly overhead review and daily timing.
Momentum remains a separate lane. It changes neither scoring nor ranking.
Saved screens keep bucket, setup, readiness, risk scope and advanced filters.

Watchlists, drawings, explicit review decisions, draft notes, saved screens,
personal conditions and personal HY observations stay in browser storage.
Opening a ticker never marks it reviewed. Draft notes survive navigation;
only Save review records a decision. Watchlist provides a validated backup
and a preview before replacing personal state. Conditions are checked automatically
against the latest completed session while the application is open; the manual
check remains available for the selected snapshot. Duplicate matches are suppressed.
Checks do not run when the application is closed.

On phones and tablets below 1024px, ticker detail uses one document scroll,
a compact ticker/navigation header, and a chart sized to the available viewport.
The summary remains visible below the chart; detailed plan, review/alerts,
financial reference, setup and provenance sections can be expanded without
unmounting their inputs. Desktop detail keeps its split chart/data layout.
Vertical touch drags scroll the inline page, horizontal drags pan the chart,
and pinch zoom remains available. Editing a drawing is an explicit mode.
Fullscreen changes the same chart container's layout rather than replacing the
chart, retains its zoom and overlays, locks the background, and restores focus
and page position on exit. Saved drawing controls are under Options on mobile.

The cloud scan uses the last completed NYSE session with a 45-minute close
grace. It refreshes ETF daily deltas with a bounded 20-minute budget and
records per-fund source dates. ETF partial/stale data remains labelled and
does not masquerade as current stock data. US Treasury XML supplies par yields
and exact-date 10Y−2Y spreads. Earnings, fundamentals and sector caches expose
their actual observation dates, including missing or expired observations.

Public market-stress data contains RSI/VIX provenance and the recorded tier
formula, while raw ICE/FRED HY observations remain private. The browser can
import the official FRED CSV or a manually entered percent spread, then
recalculate its personal stress view using the same tiers. Future observations
are excluded from older sessions and stale/proxy inputs remain provisional.

Daily history is merged from the previously **published** mobile snapshot,
not the bootstrap on main. It retains 60 complete distinct sessions and a
bounded one-year first-seen registry (10,000 names). Same-day reruns replace
the observation. A missing name breaks consecutive-phase tracking. Without
a valid older complete scan, there is no fabricated all-new comparison.
Historical detail never receives later tracking state.

Charts contain five years of daily bars for the full exported universe. A
bounded 100-name base/recovery cohort plus SPY/QQQ receives up to ten years
of weekly bars from the same store and price basis. Availability is returned
per ticker; young listings can have less. No daily chart archives are copied
into history. All chart and Treasury observations are capped at the session.

Market cache and report/metadata state have separate cache keys. The original
market cache remains reusable. Publication verification is copied outside the
checkout before switching branches, then polls the stable public URL for the
exact build commit, snapshot ID, completed date, candidate detail and SPY chart.
Git push alone does not establish a successful public publication.
