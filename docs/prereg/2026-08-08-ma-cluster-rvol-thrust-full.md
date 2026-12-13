# Pre-registration — MA Cluster RVOL Thrust full-universe confirmation v1

Written 2026-08-08 before opening this run's cache or observing any of its
outcomes. It confirms the frozen Tier 1–3 transcription from the pilot; it
does not tune, relax or add criteria. It cannot change production ranking,
detector configuration or a production tactical stop.

## Fixed hypothesis and population

Use exactly the daily and weekly MA bundles, RVOL windows, Tier 1–3 table,
7% maximum extension and static research stop defined in
`2026-08-08-ma-cluster-rvol-thrust-pilot.md`. The population is every ticker
in the isolated store's `include_in_scan` universe that passes the ordinary
point-in-time liquid prefilter. Rebalance quarterly from 2016-03-31 through
2025-12-31.

IS ends 2022-06-30; OOS begins 2023-01-01; the 200-calendar-day purge and the
63/126-bar close-path mean-R objective are unchanged. Controls remain
same-date nearest-RS, within five points, without replacement.

## Issuer deduplication

Before selection **and** before choosing controls, retain one ticker for each
`(date, issuer)` pair. The store has no stable issuer identifier, so the only
pre-declared aliases are: `GOOG/GOOGL -> ALPHABET`, `FOX/FOXA -> FOX`, and
`NWS/NWSA -> NEWS_CORP`. Choose lower tier first, then higher fixed
nearest-score, then ticker alphabetically. No outcome-based inference or
additional aliases are permitted during this run.

## Execution and decision rule

The existing isolated store at
`reports_benchmark/setup_lab_pilot/store/market.duckdb` is read through its
dedicated config. The event-study harness runs only the MA-cluster detector;
this is a computational restriction, not a signal filter. It writes only to
`reports_benchmark/ma_cluster_rvol_thrust_full/` and never touches the live
store, reports, notifications or network.

The confirmation is informative only if OOS has at least 100 selected,
path-eligible issuer-date observations across at least 12 distinct OOS dates.
It must show positive 3m and 6m mean-R excess versus controls, with no single
date contributing more than 25% of selected OOS rows. Failing any condition is
`insufficient_evidence`, not evidence of a negative setup. Passing does not
ship a stop or alter ranking; it only permits a separate decision review.
