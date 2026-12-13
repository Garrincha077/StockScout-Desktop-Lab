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
removes credential fields and local system paths. Publication is local only.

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
