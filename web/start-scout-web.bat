@echo off
cd /d "%~dp0"
set "NODE_OPTIONS=--max-old-space-size=2048"
set "NEXT_TELEMETRY_DISABLED=1"
set "NEXT_PUBLIC_API_BASE=http://127.0.0.1:8765"

REM --- Auto-rebuild guard: if any frontend source is newer than the last
REM     production build (.next\BUILD_ID), rebuild first so the launcher never
REM     serves a stale UI (this is what caused the "no IPO tab" surprise).
if exist ".next\BUILD_ID" (
    powershell -NoProfile -Command "$src=(Get-ChildItem -Recurse -File src,package.json,next.config.* -ErrorAction SilentlyContinue | Measure-Object -Maximum LastWriteTimeUtc).Maximum; $b=(Get-Item '.next/BUILD_ID').LastWriteTimeUtc; if($src -ne $null -and $src -gt $b){exit 1}else{exit 0}"
    if errorlevel 1 (
        echo [..] Frontend changed since last build - rebuilding production build...
        call npm run build
    )
)

if exist ".next\BUILD_ID" (
    npm run start > "..\web.start.out.log" 2> "..\web.start.err.log"
) else (
    npm run dev > "..\web.start.out.log" 2> "..\web.start.err.log"
)
