# US Stock Scout — Windows Task Scheduler daily wrapper.
#
# Setup:
#   1) Open Task Scheduler -> Create Basic Task
#   2) Trigger: Daily at 17:30 ET (or your preferred time after market close)
#   3) Action: Start a program
#        Program: powershell.exe
#        Arguments: -ExecutionPolicy Bypass -File "<project folder>\src\stock_scout\scheduling\run_daily.ps1"
#        Start in:  <project folder>
#
# This script activates the project venv, runs `scout run`, and writes a stamped log.

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
Set-Location $ProjectRoot

$LogDir = Join-Path $ProjectRoot "logs"
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }

$Stamp = Get-Date -Format "yyyy-MM-dd_HHmmss"
$LogFile = Join-Path $LogDir "scheduled_run_$Stamp.log"

$VenvActivate = Join-Path $ProjectRoot ".venv\Scripts\Activate.ps1"
if (Test-Path $VenvActivate) {
    . $VenvActivate
}

& scout run 2>&1 | Tee-Object -FilePath $LogFile
