# StockScout Desktop Mobile Lab

An isolated copy of the StockScout desktop application, with a mobile layout,
an independent GitHub nightly scanner and a read-only hosted snapshot API.

The desktop source, its database, schedules, Telegram state and Pi application
are unchanged. Source baseline: `Garrincha077/StockScout`, `00a2d65`.

The hosted version preserves the screener, original filters, stage/group views,
candidate details and daily/weekly/monthly charts. Watchlists and chart drawings
are stored in this browser. Scan controls, credentials, Telegram and broker
operations stay outside the hosted application.

## Independent nightly workflow

`mobile-nightly.yml` runs at 01:15 UTC Tuesday–Saturday after the U.S. session.
It uses its own cache and keyless Yahoo/Stooq providers. AI and notifications
are disabled. Analytical settings were copied from the source configuration;
detectors, scoring and rankings are preserved.

The first run can warm its independent cache from the bundled bootstrap seed.
Subsequent runs update it from providers. Only a complete scan passing the
original release gate, snapshot validation and 99% candidate chart freshness
is pushed to `mobile-live`. Failed or partial runs retain the prior publication.
A manual `limit` run is always verification-only and cannot be published.

Vercel builds `web/` from this repository. Use a protected preview for
mobile review; the read-only API itself is not an authentication service.

## Bootstrap data

The initial mobile snapshot comes from the desktop's completed report dated
2026-08-31. That source report is partial and not release eligible; its flags
are displayed. It has 2,044 candidates and 5,871 available charts, bounded to
1,265 daily bars per ticker. The separate ETF cohort is dated 2026-07-23.
Older comparison tables have no exported detail/chart history.
The first healthy independent scan replaces this bootstrap dataset.

No `.env`, DuckDB database, personal watchlists, drawings or broker data is
included in the repository or deployed package.

## Local checks

```powershell
npm ci --prefix web
npm test --prefix web
npm run build --prefix web
$env:PYTHONPATH='src'
python -m pytest tests/test_mobile_nightly.py tests/test_export_mobile_snapshot.py
python scripts/validate_mobile_snapshot.py --allow-bootstrap
```

For local mobile preview, start the isolated web app on an unused port:
`npx --prefix web next dev web --hostname 127.0.0.1 --port 3108`.
