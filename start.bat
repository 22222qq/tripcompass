@echo off
setlocal
cd /d "%~dp0"
title Travel Compass

echo ============================================================
echo  Travel Compass - launcher
echo ============================================================

rem --- 1. warn if the port is already taken by an old instance ---
netstat -ano | findstr /R /C:":5000 .*LISTENING" >nul
if %errorlevel%==0 (
  echo [WARN] Port 5000 is already in use.
  echo        An old instance may still be running in background.
  echo        Open Task Manager, end the stray python.exe, then rerun
  echo        this script. Or set TC_PORT=5001 in .env to use another port.
  echo.
  netstat -ano | findstr /R /C:":5000 .*LISTENING"
  echo.
  pause
  exit /b 1
)

rem --- 2. create local venv on first run ---
if not exist ".venv\Scripts\python.exe" (
  echo [1/2] Creating virtual environment .venv ...
  python -m venv .venv
  if errorlevel 1 (
    echo [ERROR] Cannot create venv. Is Python 3.10+ installed and on PATH?
    pause
    exit /b 1
  )
)

rem --- 3. install dependencies if missing ---
".venv\Scripts\python.exe" -c "import flask, pymysql, requests, waitress" >nul 2>&1
if errorlevel 1 (
  echo [2/2] Installing dependencies from requirements.txt ...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [ERROR] pip install failed. Check network / proxy, then rerun.
    pause
    exit /b 1
  )
) else (
  echo [2/2] Dependencies OK.
)

echo.
echo Starting server ... press Ctrl+C to stop.
echo.
".venv\Scripts\python.exe" app.py

echo.
echo Server stopped.
pause
