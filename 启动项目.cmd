@echo off
setlocal
cd /d "%~dp0"
if exist "backend\.venv\Scripts\python.exe" (
    "backend\.venv\Scripts\python.exe" -X utf8 start.py %*
) else (
    where py >nul 2>&1
    if errorlevel 1 (
        python -X utf8 start.py %*
    ) else (
        py -3.12 -X utf8 start.py %*
    )
)
if errorlevel 1 pause
endlocal
