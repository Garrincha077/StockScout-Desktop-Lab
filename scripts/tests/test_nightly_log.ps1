# Plain PowerShell, no Pester: this has to be runnable on the same box that
# runs the nightly, with nothing installed. Exits non-zero on the first failure.
#
# What it pins is the exact shape of the 2026-07-26 failure: another process
# holding the log file must not be able to end the run.

$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "..\lib\nightly_log.ps1")

$failures = 0
function Assert-True {
    param([bool]$Condition, [string]$What)
    if ($Condition) {
        Write-Host "  ok   - $What"
    } else {
        Write-Host "  FAIL - $What"
        $script:failures++
    }
}

$workDir = Join-Path ([System.IO.Path]::GetTempPath()) ("nightly_log_test_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force $workDir | Out-Null

try {
    # 1. A log file held exclusively by someone else must not throw.
    Write-Host "1. exclusive lock held for the whole write"
    $lockedPath = Join-Path $workDir "locked.log"
    Add-LogText -Path $lockedPath -Text "before the lock"
    $holder = [System.IO.FileStream]::new(
        $lockedPath,
        [System.IO.FileMode]::Open,
        [System.IO.FileAccess]::ReadWrite,
        [System.IO.FileShare]::None)
    $threw = $false
    try {
        Add-LogText -Path $lockedPath -Text "swallowed by the lock" -MaxAttempts 2
    } catch {
        $threw = $true
    } finally {
        $holder.Dispose()
    }
    Assert-True (-not $threw) "Add-LogText does not throw while the file is locked"
    $afterLock = Get-Content -Path $lockedPath -Raw
    Assert-True ($afterLock -notlike "*swallowed by the lock*") "the line it could not write is not silently half-written"
    Assert-True ($afterLock -like "*before the lock*") "the line written before the lock survives"

    # 2. A lock held by another process and released mid-retry must still get
    #    its line. This is the real 2026-07-26 shape - the holder was some other
    #    process, and it let go on its own - so the holder here is a real
    #    separate process rather than a second handle in this one.
    Write-Host "2. another process releases the lock while Add-LogText retries"
    $racePath = Join-Path $workDir "race.log"
    Add-LogText -Path $racePath -Text "first"
    # The child signals readiness with a sentinel file rather than the parent
    # probing the log: a probe has to open the log to learn anything, and an
    # exclusive probe is itself a holder - it made the child's own open fail.
    $readyPath = Join-Path $workDir "holder.ready"
    $holdScript = @"
`$s = [System.IO.FileStream]::new('$racePath', [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
Set-Content -Path '$readyPath' -Value 'held'
Start-Sleep -Milliseconds 1200
`$s.Dispose()
"@
    $holdFile = Join-Path $workDir "hold.ps1"
    Set-Content -Path $holdFile -Value $holdScript -Encoding UTF8
    # Quote the script path: Start-Process joins ArgumentList with spaces and
    # quotes nothing, and this repo lives under "C:\Users\First Last\...".
    $holdErr = Join-Path $workDir "hold.err.txt"
    $holdProc = Start-Process -FilePath "powershell.exe" `
        -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$holdFile`"") `
        -WindowStyle Hidden -PassThru -RedirectStandardError $holdErr
    $lockDeadline = (Get-Date).AddSeconds(15)
    while (-not (Test-Path $readyPath) -and (Get-Date) -lt $lockDeadline) {
        Start-Sleep -Milliseconds 20
    }
    if (-not (Test-Path $readyPath)) {
        $childErr = Get-Content -Path $holdErr -Raw -ErrorAction SilentlyContinue
        if ($childErr) { Write-Host "  holder stderr: $childErr" }
    }
    Assert-True (Test-Path $readyPath) "the holder process took the lock (test setup)"
    $started = Get-Date
    Add-LogText -Path $racePath -Text "landed after the retry"
    $elapsedMs = ((Get-Date) - $started).TotalMilliseconds
    $holdProc.WaitForExit(5000) | Out-Null
    $afterRace = Get-Content -Path $racePath -Raw
    Assert-True ($afterRace -like "*landed after the retry*") "the retried line lands once the holder lets go"
    Assert-True ($afterRace -like "*first*") "the earlier line is still there"
    Assert-True ($elapsedMs -ge 100) "the write backed off and retried rather than failing instantly ($([int]$elapsedMs) ms)"

    # 3. One encoding, both call sites. The nightly writes short Write-Log lines
    #    and multi-kilobyte command output into the same file; those used to go
    #    through two different writers with two different encodings, which is
    #    why the log came out UTF-16 with ANSI blobs inside it.
    Write-Host "3. bytes are UTF-8 without a BOM after mixed writes"
    $encPath = Join-Path $workDir "encoding.log"
    Add-LogText -Path $encPath -Text "[2026-07-26 00:00:00] Running: scan"
    Add-LogText -Path $encPath -Text ("{`n  `"note`": `"kvaliteta prepoznavanja setupa - čišćenje`"`n}`n")
    $bytes = [System.IO.File]::ReadAllBytes($encPath)
    Assert-True ($bytes.Length -ge 3) "the file has content"
    $hasBom = ($bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    Assert-True (-not $hasBom) "no UTF-8 BOM"
    $hasUtf16Bom = ($bytes[0] -eq 0xFF -and $bytes[1] -eq 0xFE)
    Assert-True (-not $hasUtf16Bom) "not UTF-16 (the failed night's log was)"
    $roundTrip = [System.Text.Encoding]::UTF8.GetString($bytes)
    Assert-True ($roundTrip -like "*Running: scan*") "the Write-Log style line reads back"
    Assert-True ($roundTrip -like "*kvaliteta prepoznavanja*") "the command-output style block reads back"

    # 4. Every write ends a line, so the log stays greppable no matter which
    #    call site produced it.
    Write-Host "4. lines are terminated exactly once"
    $linePath = Join-Path $workDir "lines.log"
    Add-LogText -Path $linePath -Text "no trailing newline"
    Add-LogText -Path $linePath -Text "has trailing newline`n"
    $lines = @(Get-Content -Path $linePath)
    Assert-True ($lines.Count -eq 2) "two writes produced two lines, got $($lines.Count)"

    # 5. Empty output must not add blank lines - Invoke-Scout calls this with
    #    whatever the command printed, which is often nothing on stderr.
    Write-Host "5. empty text writes nothing"
    $emptyPath = Join-Path $workDir "empty.log"
    Add-LogText -Path $emptyPath -Text "only line"
    Add-LogText -Path $emptyPath -Text ""
    $emptyLines = @(Get-Content -Path $emptyPath)
    Assert-True ($emptyLines.Count -eq 1) "empty text added no line, got $($emptyLines.Count)"

    # 6. Nothing reaches the pipeline. Invoke-Scout logs and then returns the
    #    command output; if this helper emitted so much as a status, it would be
    #    glued onto that return value. That is not hypothetical - Tee-Object did
    #    exactly this, and every JSON the automation parsed came back null.
    Write-Host "6. the helper emits nothing to the pipeline"
    $quietPath = Join-Path $workDir "quiet.log"
    $emitted = @(Add-LogText -Path $quietPath -Text "written")
    Assert-True ($emitted.Count -eq 0) "a successful write emits nothing, got $($emitted.Count) object(s)"
    $quietHolder = [System.IO.FileStream]::new(
        $quietPath,
        [System.IO.FileMode]::Open,
        [System.IO.FileAccess]::ReadWrite,
        [System.IO.FileShare]::None)
    try {
        $emittedOnFailure = @(Add-LogText -Path $quietPath -Text "cannot land" -MaxAttempts 1)
    } finally {
        $quietHolder.Dispose()
    }
    Assert-True ($emittedOnFailure.Count -eq 0) "a failed write emits nothing either, got $($emittedOnFailure.Count) object(s)"
} finally {
    Remove-Item -LiteralPath $workDir -Recurse -Force -ErrorAction SilentlyContinue
}

if ($failures -gt 0) {
    Write-Host ""
    Write-Host "$failures assertion(s) failed."
    exit 1
}
Write-Host ""
Write-Host "All nightly log assertions passed."
exit 0
