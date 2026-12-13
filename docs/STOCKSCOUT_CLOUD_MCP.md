# StockScout Cloud MCP

This path publishes the latest local StockScout review artifacts to the existing
private `stockscout-paper` Supabase/Vercel MCP service without an OpenAI runtime
API key, a Secure MCP Tunnel, or a permanently stored deployment token.

## Data flow

```text
local StockScout scan
  -> compact review snapshot
  -> private GitHub branch stockscout-scan-data
  -> GitHub Actions OIDC token
  -> Supabase Edge Function
  -> owner-scoped Supabase compatibility views
  -> https://stockscout-paper.vercel.app/mcp
  -> ChatGPT Developer Mode
```

Only compact review data is published:

- scan date, market-data date, regime, coverage and partial/release status;
- AI ranking state;
- actionability buckets and compact candidate audit fields;
- bullish and bearish volume events;
- scan trigger, structural invalidation and setup evidence.

Raw price history, caches, credentials, broker account data and TWS sockets never
leave the Windows machine through this workflow.

## Safety boundary

Cloud review snapshots are always `research_only`:

- prices are explicitly scan prices, not live prices;
- `source_stageable=false`;
- compatibility candidates expose `proposal_eligible=false`;
- no compatibility row is inserted into `trade_proposals`;
- the existing broker preview RPC independently requires a real stageable
  proposal, an active human release attestation, a matching broker policy and an
  Alpaca SIP-published run.

Consequently, a candidate published by this adapter can be reviewed in ChatGPT
but cannot become a TWS staging request.

## One-command usage

After pulling the merged integration branch, run a fresh scan and publish it:

```powershell
.\scripts\run_stockscout_and_publish.ps1
```

The wrapper uses the repository `.venv`, runs `scout run --no-ai`, creates a
compact deterministic snapshot, commits it to the private
`stockscout-scan-data` branch and pushes it. GitHub Actions then publishes it to
Supabase using a short-lived OIDC token.

To publish the latest scan that already exists locally without running a new
scan:

```powershell
.\scripts\run_stockscout_and_publish.ps1 -SkipScan
```

To run the normal AI ranking path before publishing:

```powershell
.\scripts\run_stockscout_and_publish.ps1 -WithAI
```

A successful local command reports the run ID, payload hash and record counts.
The GitHub Actions run `Publish StockScout Review Snapshot` is the audit trail
for cloud acceptance.

## ChatGPT connection

Create a custom MCP app in ChatGPT Developer Mode using:

```text
https://stockscout-paper.vercel.app/mcp
```

The existing Vercel service uses the StockScout Supabase OAuth flow. The user
must approve that final OAuth/app connection in their own ChatGPT UI. No API key
is pasted into ChatGPT.

The deployed remote service currently provides the existing read tools
`get_scan_status`, `list_actionable`, `list_watch`, `list_volume_events` and
`explain_candidate`, plus its separately gated broker workflow tools. The local
Python MCP also provides `list_by_setup`; adding the same remote filter requires
a future Vercel service deployment and is not simulated by this data adapter.

## Authentication

The repository contains no long-lived cloud secret for this workflow.

The GitHub workflow requests an OIDC token whose claims must match all of:

- issuer `https://token.actions.githubusercontent.com`;
- audience `stockscout-review-sync`;
- repository `Garrincha077/StockScout`;
- ref `refs/heads/stockscout-scan-data`;
- event `push`.

The Supabase Edge Function rejects other repositories, branches, events,
audiences, invalid hashes and oversized snapshots.
