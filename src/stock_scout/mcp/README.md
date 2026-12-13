# StockScout MCP

Read-only Model Context Protocol server for the latest StockScout scan.

The server reads report artifacts only. It never launches a scan, changes a
watchlist, stages an order, or writes into `reports/`.

## Tools

- `search` (ChatGPT/Work company-knowledge contract)
- `fetch` (complete candidate JSON with citation metadata)
- `describe_scan_fields`
- `screen_scan` (allowlisted nested filters, three explicit sorts, limit 100)
- `get_scan_status`
- `list_actionable`
- `list_watch`
- `list_by_setup`
- `list_volume_events`
- `explain_candidate`

Every response labels prices as **scan prices**. They are not live market prices.

## Install

From the StockScout repository:

```powershell
git switch codex/stage-analysis
git pull
python -m pip install -e .
```

Verify that the MCP package imports correctly:

```powershell
.\start_stockscout_mcp.ps1 -Check
```

Expected output:

```text
StockScout MCP import OK
```

By default the server reads `reports\` in the repository. To use another
reports directory:

```powershell
.\start_stockscout_mcp.ps1 -ReportsDir "D:\StockScout\reports"
```

The same override can be set permanently with:

```powershell
$env:STOCKSCOUT_REPORTS_DIR = "D:\StockScout\reports"
```

## Run locally

The normal command starts an MCP stdio server and therefore appears to sit
silently in the terminal:

```powershell
.\start_stockscout_mcp.ps1
```

Do not add ordinary `Write-Host` or `print` output to the launcher or server.
Stdout carries the MCP protocol.

The equivalent installed command is:

```powershell
stockscout-mcp
```

## Connect to ChatGPT Developer Mode

ChatGPT does not connect directly to a local MCP process. Use OpenAI Secure MCP
Tunnel so the StockScout process remains private on the Windows machine.

1. Create a tunnel in OpenAI Platform tunnel settings and obtain:
   - `tunnel_id`
   - runtime API key
2. Download the current `tunnel-client`.
3. In PowerShell, configure a local stdio profile. Replace the repository path,
   tunnel ID, and key:

```powershell
$env:CONTROL_PLANE_API_KEY = "sk-..."

tunnel-client init `
  --sample sample_mcp_stdio_local `
  --profile stockscout `
  --tunnel-id tunnel_0123456789abcdef0123456789abcdef `
  --mcp-command 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\StockScout\start_stockscout_mcp.ps1"'

tunnel-client doctor --profile stockscout --explain
tunnel-client run --profile stockscout
```

Keep `tunnel-client run` open while using StockScout in ChatGPT.

4. In ChatGPT web:
   - open **Settings → Apps → Create**
   - choose **Tunnel** under Connection
   - select the StockScout tunnel or paste its `tunnel_id`
   - choose **Scan Tools**
   - verify that the ten read-only tools appear, including `search` and `fetch`
   - choose **Create**

A useful first prompt is:

```text
@StockScout Provjeri svježinu zadnjeg scana i izdvoji najviše tri
actionable_now kandidata. Odvoji podatke iz scana od svoje interpretacije.
```

## Artifact behavior

For the latest run, the server prefers:

1. `review_candidates.json`
2. `setup_candidates\<setup>.json`
3. on-demand generation from `candidates.json` and `excluded.json` for older runs

`get_scan_status` returns the scan date, market-data date, regime, coverage,
partial/stale state, AI ranking state, release eligibility and review counts.

## Security boundary

The MCP server is intentionally read-only:

- no filesystem path can be supplied by a tool caller;
- run IDs are resolved through StockScout's existing validated run resolver;
- setup names cannot contain path separators or `..`;
- no broker, TWS, email, network or order functions are exposed;
- responses contain scan data, not live market data.
