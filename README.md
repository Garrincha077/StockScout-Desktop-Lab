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

The publication step appends only `web/` changes to the deployment branch;
scanner code and workflow updates remain on `main`. If publication fails after
a verified snapshot commit is created, `publish_commit` can retry that full
commit SHA. Recovery rechecks chart quality and the completed market session.

Vercel builds `web/` from this repository. The published mobile URL,
https://stockscout-desktop-mobile-lab.vercel.app, uses `mobile-live` as its
production branch so verified nightly data updates this same address without
a Vercel sign-in. The read-only snapshot contains no
personal stores or credentials. Deployment protection is retained for the
generated preview URLs; the published mobile domain serves the review app.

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
npm run check:bundles --prefix web
$env:PYTHONPATH='src'
python -m pytest tests/test_mobile_nightly.py tests/test_export_mobile_snapshot.py
python scripts/validate_mobile_snapshot.py --allow-bootstrap
```

For local mobile preview, start the isolated web app on an unused port:
`npx --prefix web next dev web --hostname 127.0.0.1 --port 3108`.

## Deployment storage

The read-only API bundles the complete published snapshot. Home and run-page
functions bundle only `manifest.json`, which they use for session navigation.
Charts, scan tables and the encrypted private envelope stay out of those page
bundles. `check:bundles` verifies the emitted Next.js traces after a build,
including that every snapshot file is still available to the API.
