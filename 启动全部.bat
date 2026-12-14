@echo off
chcp 65001 >nul
title Travel Compass - service + tunnel (close this window to stop all)
cd /d "%~dp0"

echo ============================================================
echo  Travel Compass - one click start (service + public tunnel)
echo  Keep this window open. Closing it stops everything.
echo ============================================================
echo.

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found. Run start.bat once to create it.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" tools\supervise.py

echo.
echo Stopped. Press any key to close...
pause >nul
