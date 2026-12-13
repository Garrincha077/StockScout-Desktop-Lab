# Appending to the nightly log must never be able to fail the nightly run.
#
# On 2026-07-26 it did. The scan finished cleanly in 12.7 minutes, and then
# `Add-Content` hit "the process cannot access the file ... because it is being
# used by another process". With $ErrorActionPreference = "Stop" that sharing
# violation became an exception, the exception became "the command failed", the
# retry re-ran the same 12-minute scan, and it failed the same way. Two complete
# reports were thrown away, a false FAILED alert went out, and the unattended
# streak stayed at 0 - all because the script could not write *about* the work.
#
# Whoever held the handle (Defender scanning a large append, a tail, the search
# indexer) will hold it again, so the fix is not to find them. It is that a log
# write retries, and then gives up quietly instead of taking the night with it.
#
# Lives in its own file so it can be tested without running a whole night.

$script:NightlyLogEncoding = New-Object System.Text.UTF8Encoding $false

function Add-LogText {
    <#
    .SYNOPSIS
    Append a line to a log file, retrying briefly and never throwing.

    .DESCRIPTION
    Opens with FileShare::ReadWrite so our own handle never blocks a reader -
    tailing the log must not be able to break the run either. Always UTF-8
    without a BOM: the log from the failed night was UTF-16LE from the old
    Tee-Object writer with ANSI blobs appended into it, which is why grep and
    Select-String could not read it back.

    Emits nothing to the pipeline, deliberately. A helper that returns a status
    is a helper whose status ends up glued onto some caller's return value -
    this script has already been bitten by exactly that, twice.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Text,
        [int]$MaxAttempts = 5
    )

    if ($null -eq $Text -or $Text -eq "") { return }

    # Callers write lines, not byte streams. Normalising here means neither call
    # site has to remember, and matches what Add-Content used to do for them.
    $payload = $Text
    if (-not ($payload.EndsWith("`n"))) {
        $payload += [Environment]::NewLine
    }

    $encoding = $script:NightlyLogEncoding
    if ($null -eq $encoding) {
        $encoding = New-Object System.Text.UTF8Encoding $false
    }
    $bytes = $encoding.GetBytes($payload)

    $attempts = [Math]::Max(1, $MaxAttempts)
    $delayMs = 150
    $lastError = "unknown error"

    for ($attempt = 1; $attempt -le $attempts; $attempt++) {
        $stream = $null
        try {
            $stream = [System.IO.FileStream]::new(
                $Path,
                [System.IO.FileMode]::Append,
                [System.IO.FileAccess]::Write,
                [System.IO.FileShare]::ReadWrite)
            $stream.Write($bytes, 0, $bytes.Length)
            $stream.Flush()
            return
        } catch {
            $lastError = $_.Exception.Message
        } finally {
            if ($null -ne $stream) { $stream.Dispose() }
        }

        if ($attempt -lt $attempts) {
            Start-Sleep -Milliseconds $delayMs
            $delayMs = [Math]::Min(1200, $delayMs * 2)
        }
    }

    # Out of attempts. Say so on the console - which Task Scheduler captures and
    # an operator watching the run can see - and let the night carry on.
    Write-Host "[log write failed after $attempts attempts, continuing: $lastError]"
}
