@echo off
setlocal
cd /d "%~dp0"
if exist "backend\.venv\Scripts\python.exe" (
  "backend\.venv\Scripts\python.exe" -X utf8 start.py --mysql-demo --port 8836
) else (
  py -3.12 -X utf8 start.py --mysql-demo --port 8836
)
if errorlevel 1 pause
endlocal
