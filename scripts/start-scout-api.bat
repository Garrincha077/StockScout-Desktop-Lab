@echo off
cd /d "%~dp0.."
set "PYTHONPATH=%CD%\src"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
".venv\Scripts\python.exe" -m uvicorn api.main:app --host 127.0.0.1 --port 8765 --log-level warning > "api.start.out.log" 2> "api.start.err.log"
