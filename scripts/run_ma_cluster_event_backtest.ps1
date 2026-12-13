param(
    [string]$ProjectRoot = (Split-Path -Parent $PSScriptRoot),
    [int]$Workers = 4
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $ProjectRoot
$env:PYTHONPATH = "src;."
$env:STOCK_SCOUT_NO_NOTIFY = "1"

$outDir = Join-Path $ProjectRoot "reports_benchmark\ma_cluster_rvol_thrust_event_v2"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

$python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
& $python scripts/run_ma_cluster_rvol_thrust_event_backtest.py `
    --spec docs/prereg/ma_cluster_rvol_thrust_event_v2.json `
    --config reports_benchmark/setup_lab_pilot/pilot_config.yaml `
    --out reports_benchmark/ma_cluster_rvol_thrust_event_v2/result `
    --workers $Workers --no-notify
if ($LASTEXITCODE -ne 0) { throw "MA-cluster event-day backtest failed: $LASTEXITCODE" }
