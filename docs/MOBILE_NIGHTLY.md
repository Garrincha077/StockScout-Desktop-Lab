# Independent daily publication

The isolated `mobile-nightly.yml` workflow has two daily schedules in
`America/New_York`: **17:15** and **20:15**. The primary run starts 75 minutes
after a regular NYSE close. GitHub scheduling can be delayed; the app displays
the session and publication status rather than promising an exact finish time.
The timezone follows US daylight saving time. In Zagreb this is normally 23:15
and 02:15 the following day, respectively; during differing US/EU clock-change
weeks it is 22:15 and 01:15.

The second schedule is a recovery opportunity. Both schedules first check the
exact snapshot ID, session, release gate and readonly health on the stable public
URL. An already published target session skips all enrichment and publication.
On calendar days without a completed NYSE session dated today in New York, the
scheduled job skips before loading the scanner. Holidays, weekends and early
closes use the NYSE calendar; a 45-minute completion grace remains in force.
Calendar expectations are checked against the [NYSE holidays and trading
hours](https://www.nyse.com/trade/hours-calendars), including the regular July 2,
2026 session and the November 27, 2026 early close.

If the public snapshot is missing, a healthy cached report for that session is
preferred to a new scan. Recovery requires a full eligible report, target-session
prices and the preserved original scanner universe. The newest eligible report
version is used; partial or corrupt cached reports do not qualify. Reusing a
report never invokes the scanner or changes ranking. Explicit `force` or limited
verification runs bypass automatic reuse. The exporter's existing chart/data
validation and public verification remain the final publication gates.

GitHub concurrency serialises both schedules and manual recoveries. A failed
scan or failed snapshot validation cannot publish over the last good version.
A deployment-branch commit is counted as published only when the public URL
serves that exact snapshot, so a failed deployment can be retried using its
already completed report.

## Private financial reference

After ranking and independent Swing enrichment, the bounded financial job runs
before the legacy FMP import so both share the existing 100-call daily ledger.
It processes at most 600 tickers or 20 minutes and writes only ignored private
cache/output files. Its cache has a separate Actions cache key; existing market,
report-state and FMP-ledger path lists remain unchanged for cache compatibility.

Provider-refresh failure triggers a cache-only export with no provider key.
Fundamental failure does not invalidate the healthy public market result. After
public snapshot validation, Node 24 encrypts the private payload with the
`FUNDAMENTALS_DATA_KEY` Actions secret into
`snapshot-data/private/fundamentals.enc.json`. Plaintext quarterly data is never
copied into the web tree, public diagnostics or public upload paths. Missing
private data/key, or encryption failure, leaves the private endpoint unavailable
while allowing the validated public result to publish.

The owner-access hash and decryption key are configured separately in Vercel.
They are not part of the exported snapshot. Hosted endpoints only read the
finished encrypted package; no runtime market fetches or personal-state writes
are introduced.
