# Private fundamentals

FMP credentials are read only by the isolated Python workflow. Hosted routes
read finished snapshots; they never fetch providers or accept personal writes.
The automatic v2 financial package is compressed and encrypted with AES-256-GCM
before deployment. Only the owner-authenticated GET endpoints
`/api/private/fundamentals` and `/api/private/fundamentals/:ticker` decrypt it.
Responses use `private, no-store`. The independent provider key, data encryption
key and SHA-256 owner-access hash stay in secrets; no key enters a public bundle.
Connect once under Snapshot info with the owner access key, then choose Automatic
or Manual as an explicit source. The browser remembers access separately from
workspace backups. Disconnect hides automatic values; manual inputs are preserved.

## StockScout Growth v1

The new independent 0–100 model uses quarter revenue YoY (30 points at +25%),
diluted EPS YoY (30 at +50%), mean of the last three quarter revenue changes
(20 at +10%), operating margin TTM (10 at 20%), and net margin TTM (10 at 15%).
Each positive component scores linearly to its cap; known negative values earn
zero. Missing components remain unavailable, and a total requires all five.
EPS with a nonpositive prior denominator is shown as a change/turnaround.
Inventory change is context only. No price trend, RS, volume or technical setup
changes either fundamental score or the scanner ranking.

FMP is tried first with Yahoo fallback using the existing yfinance library.
Whole statement sources, matching currencies, consecutive quarters, known filing
dates and real four-quarter free cash flow are checked. Current observations
with unknown publication dates are current reference, not backdated evidence.
Statements expire after 14 days; profiles and automatic valuation after 7 days.
The shared FMP account ledger reserves at most 100 requests/day before attempts.
The added financial job refreshes at most 600 symbols within 20 minutes using
two cancellable provider workers; 2/3 priority goes to candidates/Swing matches.
The oldest remaining symbols get the rest. Coverage and source failures stay
visible. Private statement cache and progress are never deployed as plaintext.

## Legacy browser import

`data/mobile-fmp.json` persists the private ledger/cache and is ignored by Git.
Older workflow runs in the former private repository produced an artifact named
`private-fundamentals-<run>`; the current workflow no longer uploads it. A saved
`fmp-private.json` from such an artifact can still be imported under
Settings / Snapshot info. Browser backup carries the normalized private values
and manual value inputs to another device. It never carries the API key.
Importing an incomplete later file preserves observations it did not fetch.
Newer successful results or explicit failures replace the older dataset; normal
freshness guards continue to apply. The import dialog reports actual successful
profile and statement counts, separately from total ticker records.

Profiles are current reference, including an IPO reference date; they do not
replace historical snapshot prices or the scanner's listing-year metadata.
Annual statements require a known publication date no later than the viewed
session. Growth uses consecutive annual periods, matching currencies and a
positive prior denominator. A loss becoming a profit is a turnaround, not an
ordinary percentage growth rate. A source's missing data or plan restrictions
are explicit. Profile TTL is 7 days; income TTL is 14 days.

## Ryan Value

Source: RyanJHamby/stock-screener, revision
00381af2136ac740a284ff7631c2e41a92cefb17, `src/screening/screener.py`.
The independent 0–100 value formula uses P/E (40), P/B (30), FCF yield (20),
and debt/equity (10). Original piecewise thresholds are retained. Inputs are
available automatically from normalized dated provider inputs, or manually from
one dated source. Profile/annual income alone cannot establish all ratios. FCF
yield uses four consecutive quarters of free cash flow and compatible market
capitalization; debt/equity is normalized to percent. Manual fields use percent
too. Sources/currencies are checked before combining financial datasets.

StockScout guards differ explicitly: an aggregate requires all four meaningful
terms, is unavailable for a future observation or one over 30 calendar days old,
and excludes negative equity ratios. Missing metrics do not become zero or
neutral observations. Component contributions and weighted coverage remain
inspectable. Weekly scores, filters and rankings are unchanged.

The newer Ryan `signal_engine.py` assigns placeholder margin points and neutral
points to some missing inputs. That mixed technical/fundamental score is not
ported. Revenue/EPS growth and actual margins are shown separately here.

Requests use the documented `apikey` header. Quota reservations persist before
each attempt, including failures. The isolated budget is at most 100 calls/day,
with no automatic retry or paid-calendar fallback. Unsupported datasets stop
after three consecutive restrictions. Source:
The default probe priorities are AAPL and ROKU when present in the report's
universe: both provided statements in the initial live test, while several
other stocks were restricted. `--priority-tickers` can change this scheduling;
it never expands the scanner universe or sends browser watchlists to an API.
https://site.financialmodelingprep.com/pricing-plans
https://site.financialmodelingprep.com/terms-of-service

MIT attribution is included in `web/THIRD_PARTY_NOTICES.md`.
