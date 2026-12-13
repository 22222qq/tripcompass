@echo off
chcp 65001 >nul
title TripCompass Tunnel - do not close this window
cd /d D:\develop\cpolar

if not exist cpolar.exe (
    echo [ERROR] cpolar.exe not found in D:\develop\cpolar
    pause
    exit /b 1
)

echo ============================================================
echo  TripCompass public tunnel
echo  Local service must be running at http://127.0.0.1:5000
echo  Look for the line: Tunnel established at https://xxxx.cpolar.top
echo  Keep this window open. Closing it stops the tunnel.
echo ============================================================
echo.

:loop
echo [%date% %time%] starting tunnel ...
cpolar.exe http 5000 -log=stdout
echo.
echo [%date% %time%] tunnel exited, reconnecting in 5 seconds ...
timeout /t 5 /nobreak >nul
goto loop
