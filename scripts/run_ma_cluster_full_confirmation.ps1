param(
    [string]$ProjectRoot = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $ProjectRoot
$env:PYTHONPATH = "src;."
$env:STOCK_SCOUT_NO_NOTIFY = "1"

$outDir = Join-Path $ProjectRoot "reports_benchmark\ma_cluster_rvol_thrust_full"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

$python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$config = "reports_benchmark/setup_lab_pilot/pilot_config.yaml"
$cache = "reports_benchmark/ma_cluster_rvol_thrust_full/opportunities.json.gz"
$paths = "reports_benchmark/ma_cluster_rvol_thrust_full/opportunities.paths.json.gz"

& $python scripts/backtest.py --source duckdb --cadence quarterly --start 2016-01-01 --end 2025-12-31 `
    --config $config --setup-only ma_cluster_volume_breakout --signal-cache $cache `
    --out reports_benchmark/ma_cluster_rvol_thrust_full/backtest.json --workers 1 --no-notify
if ($LASTEXITCODE -ne 0) { throw "MA-cluster setup-only backtest failed: $LASTEXITCODE" }

& $python scripts/enrich_paths.py $cache --source duckdb --config $config
if ($LASTEXITCODE -ne 0) { throw "MA-cluster path enrichment failed: $LASTEXITCODE" }

& $python scripts/run_ma_cluster_rvol_thrust_pilot.py --spec docs/prereg/ma_cluster_rvol_thrust_full_v1.json `
    --cache $cache --paths $paths --out reports_benchmark/ma_cluster_rvol_thrust_full/result
if ($LASTEXITCODE -ne 0) { throw "MA-cluster confirmation report failed: $LASTEXITCODE" }
