param(
    [string]$TaskName = "Stock Scout Daily Scan"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$LogDir = Join-Path $ProjectRoot "logs"
$MarkerPath = Join-Path $ProjectRoot "reports\.telegram_sent.json"

Write-Host "Stock Scout automation status"
Write-Host "Project: $ProjectRoot"
Write-Host ""

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -eq $task) {
    Write-Host "Task: NOT INSTALLED"
} else {
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host "Task: INSTALLED"
    Write-Host "State: $($task.State)"
    Write-Host "Next run: $($info.NextRunTime)"
    Write-Host "Last run: $($info.LastRunTime)"
    Write-Host "Last result: $($info.LastTaskResult)"
    Write-Host "WakeToRun: $($task.Settings.WakeToRun)"
    Write-Host "StartWhenAvailable: $($task.Settings.StartWhenAvailable)"
    Write-Host "AllowStartIfOnBatteries: $(-not $task.Settings.DisallowStartIfOnBatteries)"
    Write-Host "StopIfGoingOnBatteries: $($task.Settings.StopIfGoingOnBatteries)"
    Write-Host "LogonType: $($task.Principal.LogonType)"
    $action = ($task.Actions | Select-Object -First 1)
    if ($null -ne $action) {
        Write-Host "Action: $($action.Execute) $($action.Arguments)"
    }
}

Write-Host ""
Write-Host "Power / wake diagnostics"
try {
    powercfg /a
} catch {
    Write-Host "powercfg /a failed: $($_.Exception.Message)"
}
try {
    powercfg /waketimers
} catch {
    Write-Host "powercfg /waketimers requires Administrator privileges on some systems."
}

Write-Host ""
if (Test-Path $MarkerPath) {
    Write-Host "Telegram marker: $MarkerPath"
    Get-Content $MarkerPath -Tail 20
} else {
    Write-Host "Telegram marker: none"
}

Write-Host ""
if (Test-Path $LogDir) {
    $latest = Get-ChildItem $LogDir -Filter "daily_automation_*.log" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($null -ne $latest) {
        Write-Host "Latest log: $($latest.FullName)"
        Get-Content $latest.FullName -Tail 40
    } else {
        Write-Host "Latest log: none"
    }
} else {
    Write-Host "Latest log: none"
}

exit 0
