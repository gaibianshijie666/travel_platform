@echo off
setlocal
cd /d "%~dp0"
where docker >nul 2>&1
if errorlevel 1 goto needdocker
docker info >nul 2>&1
if errorlevel 1 goto needdocker
if not defined TRAVEL_PORT set "TRAVEL_PORT=8835"
if exist "backend\.env" (
  docker compose --env-file backend\.env up --build -d --wait --wait-timeout 240
) else (
  docker compose up --build -d --wait --wait-timeout 240
)
if errorlevel 1 goto failed
start "" "http://127.0.0.1:%TRAVEL_PORT%/"
exit /b 0
:needdocker
echo Start Docker Desktop in Linux container mode, then run this file again.
pause
exit /b 1
:failed
echo Check Docker and the port. Stop the native server or set TRAVEL_PORT to a free port.
pause
exit /b 1
