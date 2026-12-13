# Mobile review and independent Swing research

The public app reads finished end-of-day artifacts. Personal chart preferences,
Swing rules, saved presets, watchlists and notes remain in browser storage and
are included in the validated personal workspace backup. Hosted APIs accept no
personal writes and cannot start a scan.

## Mobile review

Phones below 768px show a compact list header and a Controls dialog. The dialog
contains one mounted copy of the desktop controls and touch sorting. Data-quality
warnings stay outside the dialog. Compact signal icons occupy one line; table
rows are approximately 53px with 44px star buttons. IPO listing years use a native
select and expandable compact cards. The EOD banner has one phone text line.

Chart labels use `scout:chart:labels:v1` (`auto`, `compact`, `full`). Auto removes
long line titles below 768px while retaining numerical price labels and colored
lines. Razine lists full names and exact values; Alati contains phone drawing
tools. A modal consumes keyboard navigation so Escape closes it without leaving
the ticker. Existing stops, weekly/daily charts, RS and scaling are preserved.

## Swing data contract

`run_mobile_nightly.py` preserves the exact full source registry before negative
cache filtering and passes its ticker list to the unchanged scanner. After
ranking, `enrich_mobile_swing.py` reads the main store without writing it and
persists independent history and refresh attempts in `data/market/swing.duckdb`.

Extra fetches use at most 50 symbols, with at least 20 seconds after each group
and a 1,200-second refresh budget. A spawned network-only worker is bounded by
the remaining budget; the parent alone writes the store. Failed history probes
retain their place in fair refresh ordering and remain eligible on a later run.
Successful probes are remembered to avoid repeatedly requesting pre-IPO data.
Known IPO dates bound requests. Three empty batches stop an unhealthy source.

`swing.json` (`stockscout-swing/v1`) contains every registry ticker, source and
rule definitions, fresh/stale/missing coverage, nullable metrics and reasons for
unavailable history. The readonly endpoint is `GET /api/runs/:runId/swing`.
The Swing Trade tab filters the full fresh universe locally. It does not use
weekly candidate eligibility, scores or ranking. Fresh unranked names have charts
and explicitly unscored details with no invented trade plans. Existing ranked
rows and charts retain their original values; separate Swing history supplies
missing or corrected unranked research charts.

RVOL and average dollar volume exclude the current session and require all 20
preceding NYSE sessions. YTD uses the last prior-calendar-year NYSE close.
New highs compare today's high with the preceding 252 sessions. StockScout
Beta252 vs SPY requires 253 consecutive shared closes, yielding 252 aligned
simple returns; there is no shorter fallback or forward filling. Future and
stale observations never enter a fresh screen.

## Presets and provenance

The personal default liquidity is price >= $5 and mean prior-20-session dollar
volume >= $5 million. Default selection is RVOL 2x — Up Day. The seven screens
and exact inequalities are versioned in the artifact and in `web/src/lib/swing.ts`.
Edited rules are marked Custom. Browser keys are `scout:swing:settings:v1` and
`scout:swing:presets:v1`.

[Kell's April 2024 slides](https://theswingreport.com/wp-content/uploads/2024/04/Stock-Selection-Webinar-April-2024.pdf)
use price > $20 and average share volume > 500,000. Bull Snorts — Strong Move
uses [Deepvue's >3% / >=3x definition](https://deepvue.com/screener/stock-screener-by-trader/oliver-kell-bull-snorts-screener/).
The old approximate RS/volume Bull Snort and six-month Doublers remain StockScout
variants with their saved identifiers and conditions intact.

## Release checks

Run frontend tests, TypeScript/build, relevant Python Swing/export/publication
tests and actionlint. Browser QA covers 360, 390, 768 and 1280px, list geometry,
IPO years, chart label modes, nested controls, settings/backup and visible queue
navigation. Preview precedes the first isolated full GitHub scan. The public
release verifier checks the exact build commit, snapshot ID, completed session,
candidate count and Swing endpoint/detail/chart. A legacy unavailable Swing
artifact remains compatible with recovery, but is not evidence of a successful
first Swing scan: check actual nonzero fresh coverage.
