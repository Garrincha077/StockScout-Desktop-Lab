param(
    [string]$TaskName = "Stock Scout Daily Scan",
    [string]$Time = "22:30",
    [ValidateSet("Hibernate", "Sleep", "Shutdown", "None")]
    [string]$PowerAction = "Sleep",
    [string]$Provider = "groq",
    [int]$TopAI = 15,
    [int]$TopFocus = 8,
    [int]$TopLaunch = 4,
    [int]$TopAccumulation = 4,
    [int]$Limit = 0,
    [int]$PostWakeSettlingSeconds = 30,
    [int]$NetworkWaitSeconds = 600,
    [ValidateSet("local-only", "local-first-yfinance", "provider-chain")]
    [string]$ScanDataMode = "local-first-yfinance",
    [ValidateSet("auto", "eligible", "legacy")]
    [string]$ScanUniverse = "auto",
    [ValidateSet("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")]
    [string[]]$DaysOfWeek = @("Monday", "Tuesday", "Wednesday", "Thursday", "Friday"),
    [switch]$EveryDay,
    [switch]$RunWhetherLoggedOn,
    [switch]$SkipWakeTimerPowerPlan,
    [switch]$TelegramDryRun,
    [switch]$NoAI
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$DailyScript = Join-Path $ProjectRoot "scripts\daily_scan_telegram.ps1"
$At = [datetime]::Parse($Time)

if (-not (Test-Path $DailyScript)) {
    throw "Missing $DailyScript"
}

$runAi = if ($NoAI) { 'false' } else { 'true' }
$argumentParts = @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-File", "`"$DailyScript`"",
    "-RunAI", $runAi,
    "-PowerAction", $PowerAction,
    "-Provider", $Provider,
    "-TopAI", $TopAI,
    "-TopFocus", $TopFocus,
    "-TopLaunch", $TopLaunch,
    "-TopAccumulation", $TopAccumulation,
    "-PostWakeSettlingSeconds", $PostWakeSettlingSeconds,
    "-NetworkWaitSeconds", $NetworkWaitSeconds,
    "-ScanDataMode", $ScanDataMode,
    "-ScanUniverse", $ScanUniverse
)
if ($Limit -gt 0) {
    $argumentParts += @("-Limit", $Limit)
}
if ($TelegramDryRun) {
    $argumentParts += "-TelegramDryRun"
}
$arguments = $argumentParts -join " "

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arguments -WorkingDirectory $ProjectRoot
if ($EveryDay) {
    $trigger = New-ScheduledTaskTrigger -Daily -At $At
} else {
    $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $DaysOfWeek -At $At
}
$settings = New-ScheduledTaskSettingsSet `
    -WakeToRun `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 4)

$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$logonType = if ($RunWhetherLoggedOn) { "S4U" } else { "Interactive" }
$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType $logonType -RunLevel Limited
$description = "Wake this PC, run Stock Scout daily scan, send Telegram digest, then apply the configured power action."

function Test-IsAdmin {
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    $principalObj = New-Object System.Security.Principal.WindowsPrincipal($identity)
    return $principalObj.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not $SkipWakeTimerPowerPlan) {
    if (Test-IsAdmin) {
        try {
            powercfg /SETACVALUEINDEX SCHEME_CURRENT SUB_SLEEP RTCWAKE 1 | Out-Null
            powercfg /SETDCVALUEINDEX SCHEME_CURRENT SUB_SLEEP RTCWAKE 1 | Out-Null
            powercfg /SETACTIVE SCHEME_CURRENT | Out-Null
            Write-Host "Wake timers: enabled in current power plan"
        } catch {
            Write-Warning "Could not enable wake timers automatically: $($_.Exception.Message)"
        }
    } else {
        Write-Warning "Not running as Administrator; could not enable wake timers in the Windows power plan."
        Write-Warning "If sleep wake does not work, rerun this installer from an Administrator PowerShell."
    }
}

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description $description `
    -Force | Out-Null

Write-Host "Installed scheduled task: $TaskName"
Write-Host "Schedule: $(if ($EveryDay) { 'every day' } else { ($DaysOfWeek -join ', ') }) at $Time"
Write-Host "Power action after run: $PowerAction"
Write-Host "AI: RunAI=$(-not $NoAI) Provider=$Provider TopAI=$TopAI"
Write-Host "Telegram: Focus=$TopFocus Launch=$TopLaunch Accumulation=$TopAccumulation"
Write-Host "Scan: data_mode=$ScanDataMode universe=$ScanUniverse"
if ($Limit -gt 0) { Write-Host "Limit: $Limit tickers (smoke run; reports_smoke output)" }
if ($TelegramDryRun) { Write-Host "Telegram: dry-run only" }
Write-Host "WakeToRun: enabled"
Write-Host "Run mode: $(if ($RunWhetherLoggedOn) { 'whether user is logged on or not (S4U)' } else { 'only when user is logged on/locked (Interactive)' })"
Write-Host "Post-wake settling: ${PostWakeSettlingSeconds}s; network wait: ${NetworkWaitSeconds}s"
