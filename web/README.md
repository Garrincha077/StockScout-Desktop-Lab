# Scout Web

Next.js frontend for the Stock Scout daily watchlist.

## Stack

- Next.js 16 (App Router) + TypeScript + Tailwind v4
- TanStack Query for client-side data
- `lightweight-charts` (TradingView) for OHLCV
- FastAPI backend at `../api/` (serves reports/cache and persists drawings, alerts, watchlists)

## Run locally

From the repo root, the recommended production workflow is:

```powershell
.\start.bat
```

For development, use two terminals:

```powershell
# 1) Start the API from repo root
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH="$PWD\src"
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8765

# 2) Start the web app from ./web
cd web
npm install
npm run dev
```

Open http://127.0.0.1:3000. The root route redirects to the most recent run.

## Environment

Optional. Defaults to `http://127.0.0.1:8765` if unset.

```
NEXT_PUBLIC_API_BASE=http://127.0.0.1:8765
```

## Routes

- `/` — redirects to `/runs/<latest>`
- `/runs/[date]` — dashboard: actionable/near/watch tabs, setup filter, sortable table, daily diff badges
- `/runs/[date]/[ticker]` — detail: candlestick chart with SMA50/200 + trigger/stop levels, AI verdict, stats, setup breakdown
