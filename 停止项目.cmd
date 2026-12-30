@echo off
setlocal
cd /d "%~dp0"
if exist "backend\.venv\Scripts\python.exe" (
  "backend\.venv\Scripts\python.exe" -X utf8 start.py --stop %*
) else (
  python -X utf8 start.py --stop %*
)
endlocal
