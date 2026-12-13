param(
    [switch]$WithAI,
    [switch]$SkipScan,
    [string]$RunId = "latest"
)

$ErrorActionPreference = "Stop"
$RepoRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $Python)) {
    throw "StockScout virtual environment was not found at $Python"
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "Git is required to publish the private cloud snapshot"
}

Push-Location $RepoRoot
try {
    $env:PYTHONPATH = Join-Path $RepoRoot "src"
    if (-not $SkipScan) {
        $scanArguments = @("run", "--no-notify")
        if (-not $WithAI) {
            $scanArguments += "--no-ai"
        }
        & $Python -m stock_scout.cli @scanArguments
        if ($LASTEXITCODE -ne 0) {
            throw "StockScout scan failed with exit code $LASTEXITCODE"
        }
    }

    & $Python -m stock_scout.mcp.cloud_publish --run-id $RunId
    if ($LASTEXITCODE -ne 0) {
        throw "StockScout cloud publish failed with exit code $LASTEXITCODE"
    }
}
finally {
    Pop-Location
}
