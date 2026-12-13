param(
    [string]$RunAI = "true",
    [string]$Provider = "groq",
    [int]$TopAI = 15,
    [int]$TopFocus = 8,
    [int]$TopLaunch = 4,
    [int]$TopAccumulation = 4,
    [ValidateSet("Hibernate", "Sleep", "Shutdown", "None")]
    [string]$PowerAction = "Sleep",
    [switch]$DryRun,
    [switch]$TelegramDryRun,
    [switch]$ForceTelegram,
    [int]$Limit = 0,
    [int]$PostWakeSettlingSeconds = 30,
    [int]$NetworkWaitSeconds = 600,
    [int]$ScanRetries = 2,
    [int]$RetryDelaySeconds = 30,
    [int]$MarketDataTimeoutSeconds = 1080,
    # A full rebuild-and-swap measured 645s; leave room for a slower disk.
    [int]$ArchiveImportTimeoutSeconds = 1800,
    [int]$ReadinessTimeoutSeconds = 60,
    [int]$LiquidityTimeoutSeconds = 300,
    [int]$ScanTimeoutSeconds = 7200,
    [int]$AIRerankTimeoutSeconds = 600,
    [int]$CloudSyncTimeoutSeconds = 900,
    [int]$TelegramTimeoutSeconds = 300,
    [int]$RepairTimeoutSeconds = 1800,
    [int]$RepairLimit = 100,
    [ValidateSet("local-only", "local-first-yfinance", "provider-chain")]
    [string]$ScanDataMode = "local-first-yfinance",
    [ValidateSet("auto", "eligible", "legacy")]
    [string]$ScanUniverse = "auto",
    # Passed by the scheduled task and by nothing else. The nightly-run ledger
    # cannot otherwise tell a scheduled night from one someone started by hand,
    # and the acceptance criterion is specifically about nights that ran
    # unattended - so without this the streak reaches seven without a single
    # one of them being real.
    [switch]$Scheduled,
    # Run even if the ledger says this session is already covered.
    [switch]$Force
)

$ErrorActionPreference = "Stop"
try {
    $utf8 = New-Object System.Text.UTF8Encoding $false
    [Console]::OutputEncoding = $utf8
    $OutputEncoding = $utf8
} catch {
    # Best effort only; automation should still run on older PowerShell hosts.
}
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$LogsDir = Join-Path $ProjectRoot "logs"
New-Item -ItemType Directory -Force $LogsDir | Out-Null

$Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$LogPath = Join-Path $LogsDir "daily_automation_$Stamp.log"
$LockPath = Join-Path $LogsDir "daily_automation.lock"

# Add-LogText: retries a locked log file and never throws. Writing to the log
# used to be able to fail the night - see scripts/lib/nightly_log.ps1.
. (Join-Path $PSScriptRoot "lib\nightly_log.ps1")

function Write-Log {
    param(
        [string]$Message,
        [string]$Level = "INFO"
    )
    # $Level existed only in four call sites' imagination until now: a simple
    # function drops extra positional arguments into $args, so `Write-Log "..."
    # "WARN"` logged at the same volume as everything else and nobody noticed.
    $prefix = if ($Level -and $Level -ne "INFO") { "[$Level] " } else { "" }
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $prefix$Message"
    # Add-LogText + Write-Host, never Tee-Object: Tee passes the line down the
    # pipeline, so every function that logged before returning was emitting an
    # ARRAY - the log line and the real return value. Coercing that to [string]
    # joins the elements with a space, gluing "Running: ..." onto the opening
    # brace of the JSON that follows. Convert-LastJsonObject then read a broken
    # object and returned $null every single time.
    #
    # That is why the nightly reported "Report promotion failed" after
    # promoting successfully, and why archive_import_required could never fire:
    # $refreshResult was always null too. Neither Add-LogText nor Write-Host
    # enters the pipeline, which is the whole point.
    Add-LogText -Path $LogPath -Text $line
    # After the log write, and unconditional: the console trace has to survive a
    # log file we cannot open.
    Write-Host $line
}

function Convert-ToBool {
    param(
        [string]$Value,
        [bool]$Default = $false
    )
    if ($null -eq $Value -or $Value -eq "") { return $Default }
    switch ($Value.Trim().Trim('"').Trim("'").ToLowerInvariant()) {
        "true" { return $true }
        '$true' { return $true }
        "1" { return $true }
        "yes" { return $true }
        "on" { return $true }
        "false" { return $false }
        '$false' { return $false }
        "0" { return $false }
        "no" { return $false }
        "off" { return $false }
        default { return $Default }
    }
}

function Get-DotEnvValue {
    param([string]$Name)
    $envPath = Join-Path $ProjectRoot ".env"
    if (-not (Test-Path $envPath)) { return "" }
    foreach ($line in Get-Content $envPath) {
        if ($line -match "^\s*$([regex]::Escape($Name))\s*=\s*(.*)\s*$") {
            return $Matches[1].Trim().Trim('"').Trim("'")
        }
    }
    return ""
}

function Get-ConfigAutomationEnabled {
    $configPath = Join-Path $ProjectRoot "config\config.yaml"
    if (-not (Test-Path $configPath)) { return $true }

    $inAutomation = $false
    foreach ($line in Get-Content $configPath) {
        if ($line -match "^\S") {
            $inAutomation = $line -match "^automation\s*:"
            continue
        }
        if ($inAutomation -and $line -match "^\s+enabled\s*:\s*(.+?)\s*$") {
            $value = $Matches[1].Trim().Trim('"').Trim("'").ToLowerInvariant()
            return $value -in @("true", "yes", "1", "on")
        }
    }
    return $true
}

function Send-TelegramError {
    param([string]$Message)
    if ($DryRun -or $TelegramDryRun) {
        Write-Log "Telegram error alert suppressed (dry run): $Message"
        return
    }
    try {
        $token = Get-DotEnvValue "TELEGRAM_BOT_TOKEN"
        $chat = Get-DotEnvValue "TELEGRAM_CHAT_ID"
        if (-not $token -or -not $chat) {
            Write-Log "Telegram error alert skipped: missing credentials."
            return
        }
        $uri = "https://api.telegram.org/bot$token/sendMessage"
        $payload = @{
            chat_id = $chat
            text = $Message
            disable_web_page_preview = $true
        } | ConvertTo-Json -Depth 4
        Invoke-RestMethod -Method Post -Uri $uri -ContentType "application/json" -Body $payload -TimeoutSec 15 | Out-Null
        Write-Log "Telegram error alert sent."
    } catch {
        Write-Log "Telegram error alert failed: $($_.Exception.Message)"
    }
}

function Test-DnsReady {
    param([string]$HostName)
    try {
        [System.Net.Dns]::GetHostAddresses($HostName) | Out-Null
        return $true
    } catch {
        return $false
    }
}

function Wait-NetworkReady {
    param(
        [int]$TimeoutSeconds = 180,
        [string[]]$HostNames = @("query1.finance.yahoo.com", "www.nasdaqtrader.com", "api.telegram.org")
    )
    if ($TimeoutSeconds -le 0) {
        Write-Log "Network wait skipped."
        return
    }

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $attempt = 0
    while ((Get-Date) -lt $deadline) {
        $attempt += 1
        $ready = @()
        foreach ($hostName in $HostNames) {
            if (Test-DnsReady $hostName) {
                $ready += $hostName
            }
        }
        if ($ready.Count -gt 0) {
            Write-Log "Network ready: resolved $($ready -join ', ') after $attempt attempt(s)."
            return
        }
        Write-Log "Waiting for network/DNS: none of $($HostNames -join ', ') are ready yet."
        Start-Sleep -Seconds 5
    }
    Write-Log "Network wait timed out after ${TimeoutSeconds}s; continuing anyway."
}

function Resolve-ScoutCommand {
    $pythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    if (Test-Path $pythonExe) {
        return @{ Exe = $pythonExe; UseModule = $true }
    }
    throw ".venv\Scripts\python.exe does not exist; scout.exe is intentionally unsupported."
}

$Scout = Resolve-ScoutCommand

function Test-DailyAutomationProcess {
    param([int]$ProcessId)
    try {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction Stop
        if ($null -eq $proc) { return $false }
        return [string]$proc.CommandLine -match "daily_scan_telegram\.ps1"
    } catch {
        return $false
    }
}

function Clear-StaleAutomationArtifacts {
    if (Test-Path $LockPath) {
        $raw = Get-Content -Path $LockPath -Raw -ErrorAction SilentlyContinue
        $parts = @($raw -split "\s+" | Where-Object { $_ })
        $lockPid = 0
        if ($parts.Count -gt 0) {
            [void][int]::TryParse($parts[0], [ref]$lockPid)
        }
        if ($lockPid -gt 0 -and (Test-DailyAutomationProcess $lockPid)) {
            throw "Another daily automation run appears active. Lock: $LockPath PID=$lockPid"
        }
        Write-Log "Removing stale automation lock: $LockPath"
        Remove-Item -LiteralPath $LockPath -Force -ErrorAction SilentlyContinue
    }

    Get-ChildItem -Path $LogsDir -Filter "daily_automation_*.log.stderr.tmp" -ErrorAction SilentlyContinue |
        Remove-Item -Force -ErrorAction SilentlyContinue
    Get-ChildItem -Path $LogsDir -Filter "daily_automation_*.log.stdout.tmp" -ErrorAction SilentlyContinue |
        Remove-Item -Force -ErrorAction SilentlyContinue
}

function Get-ChildProcessIds {
    param([int]$ParentProcessId)
    $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $ParentProcessId" -ErrorAction SilentlyContinue)
    foreach ($child in $children) {
        Get-ChildProcessIds -ParentProcessId ([int]$child.ProcessId)
        [int]$child.ProcessId
    }
}

function Stop-ProcessTree {
    param(
        [int]$RootProcessId,
        [int]$WaitSeconds = 30
    )
    $ids = @(Get-ChildProcessIds -ParentProcessId $RootProcessId)
    [array]::Reverse($ids)
    foreach ($id in $ids) {
        Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
    }
    Stop-Process -Id $RootProcessId -Force -ErrorAction SilentlyContinue

    # Stop-Process returns as soon as the kill is issued, not once the process
    # is gone, and Windows releases a dead process's file handles only when the
    # last reference to it goes away. The old code slept a flat 2 seconds and
    # carried on; on 2026-07-30 that was not enough, and `marketdata verify`
    # reached market.duckdb while the refresh still had it, two seconds after
    # the kill. So wait for the handles rather than guess at them.
    $all = @($ids) + @($RootProcessId)
    $deadline = (Get-Date).AddSeconds([Math]::Max(1, $WaitSeconds))
    while ((Get-Date) -lt $deadline) {
        $alive = @($all | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
        if ($alive.Count -eq 0) { return $true }
        Start-Sleep -Milliseconds 500
    }
    $stillAlive = @($all | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
    Write-Log "Process tree rooted at PID $RootProcessId still has $($stillAlive.Count) live process(es) after ${WaitSeconds}s." "WARN"
    return $false
}

$script:InWalRepair = $false

function Repair-MarketStoreWal {
    <#
        Fold a leftover write-ahead log back into the store after a kill.

        A WAL is not damage by itself - the next writer replays it. The problem
        is everything that reads before that writer arrives, because each of
        them replays it too, and one of them arriving too early is what cost the
        night of 2026-07-30. Doing it once, on purpose, leaves the store quiet
        for the checks that follow.

        Never throws. This runs on the failure path, and a tidy-up that can fail
        the run it is tidying up after would be worse than the mess.
    #>
    try {
        $out = Invoke-Scout -Arguments @("marketdata", "checkpoint") -TimeoutSeconds 120
        $result = Convert-LastJsonObject $out
        if ($null -ne $result) {
            if ($result.wal_found) {
                Write-Log "Folded a $($result.wal_bytes)-byte WAL back into the store (ok=$($result.ok))."
            } else {
                Write-Log "No WAL left behind by the killed command."
            }
            if (-not $result.ok) {
                Write-Log "Checkpoint could not complete: $($result.detail)" "WARN"
            }
        }
    } catch {
        Write-Log "Post-kill checkpoint skipped: $($_.Exception.Message)" "WARN"
    }
}

function Join-ProcessArguments {
    param([string[]]$Arguments)
    $quoted = @()
    foreach ($arg in $Arguments) {
        $text = [string]$arg
        if ($text -notmatch '[\s"]') {
            $quoted += $text
            continue
        }
        $quoted += '"' + ($text -replace '"', '\"') + '"'
    }
    return ($quoted -join " ")
}

function Convert-LastJsonObject {
    param([string]$Text)
    if (-not $Text) { return $null }
    $lines = @($Text -split "`r?`n")
    for ($i = $lines.Count - 1; $i -ge 0; $i--) {
        if ($lines[$i].Trim() -ne "}") { continue }
        $depth = 0
        for ($j = $i; $j -ge 0; $j--) {
            $line = $lines[$j]
            $depth += ([regex]::Matches($line, "\}")).Count
            $depth -= ([regex]::Matches($line, "\{")).Count
            if ($depth -gt 0) { continue }
            $candidate = ($lines[$j..$i] -join "`n")
            try {
                return $candidate | ConvertFrom-Json -ErrorAction Stop
            } catch {
                break
            }
        }
    }
    for ($i = $lines.Count - 1; $i -ge 0; $i--) {
        if ($lines[$i].Trim() -ne "{") { continue }
        $candidate = ($lines[$i..($lines.Count - 1)] -join "`n")
        try {
            return $candidate | ConvertFrom-Json -ErrorAction Stop
        } catch {
            continue
        }
    }
    return $null
}

function Invoke-Scout {
    param(
        [string[]]$Arguments,
        [int]$TimeoutSeconds = 0,
        [string]$Module = "stock_scout.cli"
    )
    $cmdLine = if ($Scout.UseModule) {
        "$($Scout.Exe) -m $Module $($Arguments -join ' ')"
    } else {
        "$($Scout.Exe) $($Arguments -join ' ')"
    }
    Write-Log "Running: $cmdLine"
    Push-Location $ProjectRoot
    try {
        $argList = @()
        if ($Scout.UseModule) {
            $argList += @("-m", $Module)
        }
        $argList += $Arguments

        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $Scout.Exe
        $psi.Arguments = Join-ProcessArguments -Arguments $argList
        $psi.WorkingDirectory = $ProjectRoot
        $psi.UseShellExecute = $false
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        $psi.CreateNoWindow = $true
        $psi.EnvironmentVariables["PYTHONPATH"] = (Join-Path $ProjectRoot "src")

        $proc = New-Object System.Diagnostics.Process
        $proc.StartInfo = $psi
        [void]$proc.Start()
        $stdoutTask = $proc.StandardOutput.ReadToEndAsync()
        $stderrTask = $proc.StandardError.ReadToEndAsync()
        $finished = $true
        $killedCommand = $false
        if ($TimeoutSeconds -gt 0) {
            $finished = $proc.WaitForExit($TimeoutSeconds * 1000)
        } else {
            $proc.WaitForExit()
        }
        if (-not $finished) {
            Write-Log "Command timeout after ${TimeoutSeconds}s; stopping process tree rooted at PID $($proc.Id)."
            [void](Stop-ProcessTree -RootProcessId $proc.Id)
            $killedCommand = $true
        } else {
            $proc.WaitForExit()
        }

        $stdoutText = $stdoutTask.Result
        $stderrText = $stderrTask.Result

        # Settle the outcome from the process itself BEFORE writing anything
        # about it. On 2026-07-26 these two lines were the other way round: the
        # scan had exited 0 after 12.7 minutes, the append hit a sharing
        # violation, and with $ErrorActionPreference = "Stop" that became "the
        # command failed" - so the retry re-ran the whole scan, and the night
        # was recorded as a failure. Whether the command worked and whether we
        # could write about it are two different questions.
        $code = $null
        if ($finished) {
            $proc.Refresh()
            $code = $proc.ExitCode
        }

        Add-LogText -Path $LogPath -Text $stdoutText
        Add-LogText -Path $LogPath -Text $stderrText

        if ($killedCommand) {
            # After the log is written, before the throw: the tidy-up belongs to
            # the command that made the mess, and the caller should see it in
            # order. The guard is what keeps this from recursing - the
            # checkpoint runs through Invoke-Scout too, and if it were to hit
            # its own timeout it must not try to tidy up after itself.
            if (-not $script:InWalRepair) {
                $script:InWalRepair = $true
                try { Repair-MarketStoreWal } finally { $script:InWalRepair = $false }
            }
        }
        if (-not $finished) {
            throw "Command timed out after ${TimeoutSeconds}s: $cmdLine"
        }
        if ($code -ne 0) {
            throw "Command failed with exit code $code`: $cmdLine"
        }
        return ($stdoutText + "`n" + $stderrText)
    } finally {
        Pop-Location
    }
}

function Invoke-ScoutWithRetry {
    param(
        [string[]]$Arguments,
        [int]$Attempts = 2,
        [int]$DelaySeconds = 30,
        [int]$TimeoutSeconds = 0,
        [string]$Module = "stock_scout.cli"
    )
    $lastError = $null
    for ($i = 1; $i -le [Math]::Max(1, $Attempts); $i++) {
        try {
            if ($i -gt 1) {
                Write-Log "Retrying command, attempt $i/$Attempts."
            }
            return Invoke-Scout -Arguments $Arguments -TimeoutSeconds $TimeoutSeconds -Module $Module
        } catch {
            $lastError = $_.Exception.Message
            if ($i -ge $Attempts) {
                throw
            }
            Write-Log "Command attempt $i/$Attempts failed: $lastError"
            Write-Log "Sleeping ${DelaySeconds}s before retry."
            Start-Sleep -Seconds $DelaySeconds
            Wait-NetworkReady -TimeoutSeconds ([Math]::Min(120, $NetworkWaitSeconds))
        }
    }
}

function Invoke-PowerAction {
    if ($DryRun -or $PowerAction -eq "None") {
        Write-Log "Power action skipped. DryRun=$DryRun PowerAction=$PowerAction"
        return
    }
    Write-Log "Power action: $PowerAction"
    switch ($PowerAction) {
        "Hibernate" {
            shutdown.exe /h
            if ($LASTEXITCODE -ne 0) {
                Write-Log "Hibernate failed or is unavailable; falling back to Sleep."
                rundll32.exe powrprof.dll,SetSuspendState 0,1,0
            }
        }
        "Sleep" {
            rundll32.exe powrprof.dll,SetSuspendState 0,1,0
        }
        "Shutdown" {
            shutdown.exe /s /t 30 /c "Stock Scout daily automation finished."
        }
    }
}

$exitCode = 0
$nightStopwatch = [System.Diagnostics.Stopwatch]::StartNew()
$nightStartedAt = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
$nightFailingStep = $null
$nightVerifyOk = $null
$nightSkipped = $false
$lockOwned = $false
try {
    $RunAIEnabled = Convert-ToBool -Value $RunAI -Default $true

    # The task has a start-up trigger as well as a daily one, so it fires on
    # every boot - which may be several times a day, or once after a week off.
    # The ledger knows which sessions were actually completed, so this is a
    # lookup rather than a guess about clocks: already done, nothing to do;
    # never done, do it however many days late.
    if (-not $Force) {
        try {
            $decisionRaw = Invoke-Scout -Arguments @("report", "should-run-night") -TimeoutSeconds 90
            $decision = Convert-LastJsonObject $decisionRaw
            if ($null -ne $decision -and -not $decision.should_run) {
                if ($decision.ledger_gap) {
                    # The report is there but the ledger is not, so a night ran
                    # and could not record itself. Skipping is still right - the
                    # work is done - but this must not pass as routine, because
                    # the streak is now counting a session it never saw.
                    Write-Log "Session $($decision.session): $($decision.reason). The night's outcome was lost; the streak under-counts until this is reconciled." "WARN"
                }
                Write-Log "Session $($decision.session) already covered ($($decision.reason)); nothing to do."
                # Do not record a night here. This exit did no work, and the
                # start-up trigger reaches it on every boot. Recorded, it would
                # either pile up duplicate records for one session or - launched
                # by hand, without -Scheduled - overwrite a real unattended night
                # with an attended one and reset the streak to zero.
                $nightSkipped = $true
                Invoke-PowerAction
                exit 0
            }
            if ($null -ne $decision) {
                Write-Log "Session $($decision.session) needs doing. Last completed: $($decision.last_completed)."
            } else {
                # Saying nothing here is how a broken guard hides: the run just
                # proceeds and nobody learns the check never answered.
                Write-Log "Nightly ledger returned no readable decision; running anyway." "WARN"
            }
        } catch {
            # A missing or unreadable ledger must not stop the night.
            Write-Log "Could not read the nightly ledger; running anyway. $($_.Exception.Message)" "WARN"
        }
    }

    Clear-StaleAutomationArtifacts
    Set-Content -Path $LockPath -Value "$PID $Stamp" -Encoding UTF8
    $lockOwned = $true

    Write-Log "Stock Scout daily automation started. DryRun=$DryRun TelegramDryRun=$TelegramDryRun RunAI=$RunAIEnabled PowerAction=$PowerAction ScanDataMode=$ScanDataMode ScanUniverse=$ScanUniverse"
    if ($PostWakeSettlingSeconds -gt 0) {
        Write-Log "Post-wake settling: sleeping ${PostWakeSettlingSeconds}s before network checks."
        Start-Sleep -Seconds $PostWakeSettlingSeconds
    }
    $ProductionOutputDir = "reports"
    $ActiveOutputDir = $ProductionOutputDir
    $ReportOutputDir = Join-Path "reports_pending" $Stamp
    $PromotedRunId = "latest"
    if ($Limit -gt 0) {
        $ReportOutputDir = Join-Path "reports_benchmark" $Stamp
        $ActiveOutputDir = $ReportOutputDir
        Write-Log "Limited benchmark/smoke run detected; writing reports to $ReportOutputDir to avoid overwriting daily reports."
    } else {
        Write-Log "Pending report output: $ReportOutputDir; production output: $ProductionOutputDir"
    }

    if (-not $DryRun -and -not (Get-ConfigAutomationEnabled)) {
        Write-Log "Automation is disabled in config/config.yaml. Skipping scan, Telegram, and power action."
        $PowerAction = "None"
        return
    }

    Wait-NetworkReady -TimeoutSeconds $NetworkWaitSeconds

    $env:STOCK_SCOUT_MARKETDATA_PARTIAL = "false"
    $env:STOCK_SCOUT_MARKETDATA_STOP_REASON = ""
    $env:STOCK_SCOUT_MARKETDATA_DEFERRED_TICKERS = "0"

    # `refresh --mode auto` imports the Stooq archive only when it is newer than
    # the store, then pulls the remaining days from the network. Both sources
    # are on the split-only basis, so combining them cannot create a seam, and a
    # forgotten archive download degrades to a plain network delta.
    $marketDataArgs = @(
        "marketdata", "refresh",
        "--mode", "auto",
        "--after-close",
        "--providers", "yfinance",
        "--time-budget-seconds", "900",
        "--allow-partial"
    )
    try {
        $marketDataOutput = Invoke-Scout -Arguments $marketDataArgs -TimeoutSeconds $MarketDataTimeoutSeconds
        $refreshResult = Convert-LastJsonObject $marketDataOutput
        # The network delta's own stats live under .network; the rest of this
        # function reads them from $marketDataResult as before.
        $marketDataResult = $null
        if ($null -ne $refreshResult -and $null -ne $refreshResult.network) {
            $marketDataResult = $refreshResult.network
        }
        if ($null -ne $refreshResult -and $refreshResult.archive_import_required) {
            # Import it rather than just warning. The network delta costs ~0.55s
            # per ticker and cannot be made faster - measured 2026-07-25 - so a
            # current archive is the only route to a short night. The rebuild
            # verifies before it swaps and keeps the old file, so a bad dump
            # leaves the running store untouched.
            Write-Log "Stooq archive is newer than the last import; rebuilding the store from it."
            try {
                Invoke-Scout -Arguments @("marketdata", "rebuild-from-archive") -TimeoutSeconds $ArchiveImportTimeoutSeconds | Out-Null
                Write-Log "Archive rebuild finished; re-running the delta to cover days the archive does not have."
                Invoke-Scout -Arguments $marketDataArgs -TimeoutSeconds $MarketDataTimeoutSeconds | Out-Null
            } catch {
                Write-Log "Archive rebuild failed; continuing on the existing store. $($_.Exception.Message)" "WARN"
            }
        }
        if ($null -ne $marketDataResult) {
            $stopReason = ""
            if ($null -ne $marketDataResult.stop_reason) {
                $stopReason = [string]$marketDataResult.stop_reason
            }
            $deferredTickers = 0
            if ($null -ne $marketDataResult.deferred_tickers) {
                $deferredTickers = [int]$marketDataResult.deferred_tickers
            }
            $env:STOCK_SCOUT_MARKETDATA_PARTIAL = if ($marketDataResult.partial) { "true" } else { "false" }
            $env:STOCK_SCOUT_MARKETDATA_STOP_REASON = $stopReason
            $env:STOCK_SCOUT_MARKETDATA_DEFERRED_TICKERS = [string]$deferredTickers
            Write-Log "Market-data update summary: partial=$($marketDataResult.partial) deferred=$deferredTickers reason=$stopReason"
        }
    } catch {
        $env:STOCK_SCOUT_MARKETDATA_PARTIAL = "true"
        $env:STOCK_SCOUT_MARKETDATA_STOP_REASON = "update_timeout_or_failed"
        Write-Log "Market-data update did not finish cleanly; continuing to readiness gate. $($_.Exception.Message)"
    }

    # Structural integrity before freshness: duplicate bars, a mixed price
    # basis or a leveraged ETF that crept in are all invisible in the output
    # but corrupt the analysis, so catch them before the run rather than after.
    Invoke-ScoutWithRetry -Arguments @("marketdata", "verify") -Attempts 1 -TimeoutSeconds $ReadinessTimeoutSeconds
    $nightVerifyOk = $true

    Invoke-ScoutWithRetry -Arguments @("marketdata", "readiness") -Attempts 1 -TimeoutSeconds $ReadinessTimeoutSeconds

    $liquidityArgs = @("universe", "liquidity-refresh")
    Invoke-ScoutWithRetry -Arguments $liquidityArgs -Attempts 2 -DelaySeconds $RetryDelaySeconds -TimeoutSeconds $LiquidityTimeoutSeconds

    $scanArgs = @("run", "--no-ai", "--scan-data-mode", $ScanDataMode, "--scan-universe", $ScanUniverse, "--output-dir", $ReportOutputDir)
    # A dry run must be dry all the way down. -DryRun only ever reached the
    # notify step, while `run` itself sends alerts and, on the last trading day
    # of the week, the returns leaderboard - so "dry" runs were messaging the
    # user's phone.
    if ($DryRun -or $TelegramDryRun) { $scanArgs += "--no-notify" }
    if ($Limit -gt 0) {
        $scanArgs += @("--limit", [string]$Limit)
    }
    Invoke-ScoutWithRetry -Arguments $scanArgs -Attempts $ScanRetries -DelaySeconds $RetryDelaySeconds -TimeoutSeconds $ScanTimeoutSeconds

    if ($Limit -gt 0) {
        Write-Log "Promotion skipped for limited benchmark/smoke run; notify/rerank will target latest in $ActiveOutputDir."
    } else {
        $promoteArgs = @(
            "report", "promote", "latest",
            "--source-output-dir", $ReportOutputDir,
            "--dest-output-dir", $ProductionOutputDir,
            "--failed-output-dir", "reports_failed",
            "--min-coverage-pct", "95",
            "--max-failed-pct", "2"
        )
        $promoteOutput = Invoke-Scout -Arguments $promoteArgs -TimeoutSeconds 120
        $promoteResult = Convert-LastJsonObject $promoteOutput
        if ($null -eq $promoteResult -or -not $promoteResult.promoted) {
            throw "Report promotion failed or returned no promoted run id."
        }
        $PromotedRunId = [string]$promoteResult.run_id
        $ActiveOutputDir = $ProductionOutputDir
        Write-Log "Promoted healthy report: $PromotedRunId"
    }

    if ($RunAIEnabled) {
        try {
            $rerankArgs = @("report", "rerank", $PromotedRunId, "--provider", $Provider, "--ai-mode", "fast", "--top-n", [string]$TopAI, "--output-dir", $ActiveOutputDir)
            Invoke-ScoutWithRetry -Arguments $rerankArgs -Attempts 2 -DelaySeconds $RetryDelaySeconds -TimeoutSeconds $AIRerankTimeoutSeconds
        } catch {
            Write-Log "AI rerank failed/skipped without blocking Telegram: $($_.Exception.Message)"
        }
    } else {
        Write-Log "AI rerank skipped by RunAI=false."
    }

    $CloudSyncStatus = "not_attempted"
    if ($DryRun -or $TelegramDryRun -or $Limit -gt 0) {
        Write-Log "Cloud sync skipped for dry-run/smoke run."
    } else {
        try {
            Invoke-ScoutWithRetry `
                -Arguments @("--run-id", $PromotedRunId) `
                -Attempts 3 `
                -DelaySeconds $RetryDelaySeconds `
                -TimeoutSeconds $CloudSyncTimeoutSeconds `
                -Module "stock_scout.mcp.cloud_publish" | Out-Null
            $CloudSyncStatus = "synced"
            Write-Log "ChatGPT full-scan cloud index publish queued for $PromotedRunId."
        } catch {
            $CloudSyncStatus = "failed"
            Write-Log "Cloud sync failed without blocking Telegram; previous ChatGPT scan stays active. $($_.Exception.Message)" "WARN"
        }
    }

    $notifyArgs = @(
        "notify", "telegram", $PromotedRunId,
        "--digest", "daily",
        "--top-focus", [string]$TopFocus,
        "--top-launch", [string]$TopLaunch,
        "--top-accumulation", [string]$TopAccumulation,
        "--cloud-sync-status", $CloudSyncStatus,
        "--output-dir", $ActiveOutputDir
    )
    if ($DryRun -or $TelegramDryRun) { $notifyArgs += "--dry-run" }
    if ($ForceTelegram) { $notifyArgs += "--force" }
    Invoke-ScoutWithRetry -Arguments $notifyArgs -Attempts 3 -DelaySeconds $RetryDelaySeconds -TimeoutSeconds $TelegramTimeoutSeconds

    if ($DryRun -or $TelegramDryRun -or $Limit -gt 0 -or $RepairLimit -le 0) {
        Write-Log "Post-report market-data repair skipped for dry-run/smoke run. DryRun=$DryRun TelegramDryRun=$TelegramDryRun Limit=$Limit RepairLimit=$RepairLimit"
    } else {
        try {
            $repairArgs = @(
                "marketdata", "repair",
                "--mode", "all",
                "--scope", "eligible",
                "--providers", "tiingo,stooq,yfinance",
                "--limit", [string]$RepairLimit,
                "--sleep-seconds", "1.2",
                "--time-budget-seconds", [string]$RepairTimeoutSeconds
            )
            Invoke-Scout -Arguments $repairArgs -TimeoutSeconds $RepairTimeoutSeconds | Out-Null
        } catch {
            Write-Log "Post-report market-data repair skipped/failed without invalidating report: $($_.Exception.Message)"
        }
    }

    Write-Log "Stock Scout daily automation finished successfully."
} catch {
    $exitCode = 1
    $nightFailingStep = $_.Exception.Message
    $message = "Stock Scout daily automation FAILED on $env:COMPUTERNAME at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss').`n$($_.Exception.Message)`nLog: $LogPath"
    Write-Log $message
    Send-TelegramError $message
} finally {
    # Record the night either way. The night worth recording most is the one
    # that failed early, and until this existed a week later there was no way
    # to tell a clean streak from four good nights and three silent failures.
    $nightStopwatch.Stop()
    if ($nightSkipped) {
        Write-Log "Nothing to record: the session was already covered, so no work was done."
    }
    else {
    try {
        # A night counts as unattended only if the scheduler started it and it
        # was a real run: a dry run sends nothing and a limited run skips
        # promotion, so neither is evidence the automation works on its own.
        $nightAttended = (-not $Scheduled) -or $DryRun -or $TelegramDryRun -or ($Limit -gt 0)
        # The same three conditions mean this was a rehearsal of the night
        # rather than the night, so it must not mark the session covered - or
        # the evening's real run gets cancelled by its own smoke test.
        $nightRehearsal = $DryRun -or $TelegramDryRun -or ($Limit -gt 0)
        $recordArgs = @(
            "report", "record-night",
            "--status", $(if ($exitCode -eq 0) { "ok" } else { "failed" }),
            "--duration-seconds", [string][math]::Round($nightStopwatch.Elapsed.TotalSeconds, 1),
            "--started-at", $nightStartedAt
        )
        # Not $decision.session: that is the session we set out to cover, and a
        # 22:30 start may beat the data to it. The store knows which session it
        # can actually answer for, and recording that keeps an uncovered day
        # uncovered so a later trigger still picks it up.
        $recordArgs += "--as-of-from-store"
        if ($nightAttended) {
            $recordArgs += "--manual-intervention"
            $recordArgs += @("--note", "attended: scheduled=$Scheduled dryRun=$DryRun telegramDryRun=$TelegramDryRun limit=$Limit")
        }
        if ($null -ne $PromotedRunId -and $PromotedRunId -ne "") {
            $recordArgs += @("--promoted-run-id", [string]$PromotedRunId)
        }
        if ($null -ne $nightFailingStep -and $nightFailingStep -ne "") {
            $recordArgs += @("--failing-step", [string]$nightFailingStep)
        }
        if ($null -ne $nightVerifyOk) {
            $recordArgs += $(if ($nightVerifyOk) { "--verify-ok" } else { "--no-verify-ok" })
        }
        if ($nightRehearsal) {
            $recordArgs += "--rehearsal"
        }
        Invoke-Scout -Arguments $recordArgs -TimeoutSeconds 60 | Out-Null
    } catch {
        Write-Log "Could not record the night's outcome: $($_.Exception.Message)" "WARN"
    }
    }
    # Only clear the lock we took. A run that aborted because another one was
    # already active used to delete that run's lock on its way out, which turned
    # "someone else is working" into "and now nothing is guarding it" - the next
    # trigger would start a second concurrent scan over the same store.
    if ($lockOwned -and (Test-Path $LockPath)) {
        Remove-Item -LiteralPath $LockPath -Force -ErrorAction SilentlyContinue
    }
    if ($exitCode -ne 0 -and -not $DryRun -and $PowerAction -ne "None") {
        Write-Log "Failure grace period: sleeping 60 seconds before power action."
        Start-Sleep -Seconds 60
    }
    Invoke-PowerAction
}

exit $exitCode
