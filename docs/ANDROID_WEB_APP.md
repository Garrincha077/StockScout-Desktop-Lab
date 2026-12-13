# Android web app

StockScout installs from Chrome at the existing HTTPS origin. Open `/install`,
then use the direct install button when Chrome exposes it, or Chrome's menu:
**Install and create shortcut → Install**. The device owner confirms the native
installation dialog on their Android phone.

The manifest has a stable `/` identity and scope, launches `/` to open the latest
saved dashboard, and uses standalone display. Both regular and full-bleed
maskable PNG icons are supplied at 192 and 512 px. Essential artwork fits inside
the maskable center safe zone; maskable pixels have a fully opaque background.
The SVG master is `web/public/icons/stockscout.svg`. Regenerate PNGs with
`node web/scripts/generate-app-icons.mjs` using the sharp library bundled by
Next.js. Browser and Apple icons use the same design.

The root provider retains Chrome's one-use `beforeinstallprompt` event across
client navigation. Only a button click opens the native prompt. Dismissal or an
error consumes the event; the page keeps the menu instructions available.
Acceptance is shown as a pending request until `appinstalled` confirms completion.
Standalone detection hides installation controls in the launched app.

Installation needs no Play Store package or new npm dependencies. This release
does not add offline caching or background push. Market and private API requests
continue to use the existing read-only transport and cache rules; market data
requires connectivity. Personal state stays in browser storage, with the
existing backup controls available.

The publication gate fetches the exact staged build's manifest, four actual PNG
icons and install page before promotion. It checks launch identity, display,
icon dimensions and same-origin asset paths. The same checks run again after
promotion. This supplements the existing exact code/snapshot/session checks.

Local verification on 2026-10-15: Chromium reported no manifest or installability
errors; widths 360, 390, 768 and 1280 px had no horizontal overflow. Browser
scenarios covered capturing the event before navigation, no automatic prompt,
dismissal, reuse prevention, completion racing the prompt response, standalone
display and retained browser storage. No personal API writes or browser errors
were observed. Native Android confirmation still requires a check on the phone.

Sources: [Google Chrome installation instructions](https://support.google.com/chrome/answer/9658361?co=GENIE.Platform%3DAndroid&hl=en),
[Chrome install criteria](https://web.dev/articles/install-criteria),
[maskable icon safe zone](https://web.dev/articles/maskable-icon).

Published and verified on 2026-10-15: application source `ab14f7550`, production
build `97ab8388f71b1bd8d600276c31fe7dd4f9fc06d7`, deployment
`dpl_7BGWQoErSv5qF8THGMZfgQ6Su9QG`. The retained snapshot is
`9bb1d9d6-2950-40d4-84ce-cd6300e1b005` (2026-10-14 session).
[Checks](https://github.com/Garrincha077/StockScout-Desktop-Lab/actions/runs/38797004641)
passed with 115 web and 200 Python tests.
[Publication](https://github.com/Garrincha077/StockScout-Desktop-Lab/actions/runs/38797746381)
passed without rescanning. Public verification covered all 14 screens, unchanged
2,012-candidate content, private API 401 responses with no-store, and personal
POST rejection. Chromium verified installation-page navigation to the latest
dashboard and back through the menu, with no browser errors or personal API writes.
