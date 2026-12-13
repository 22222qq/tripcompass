@echo off
chcp 65001 >nul
title 查看隧道域名
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" tools\check_tunnel.py
echo.
echo 按任意键关闭...
pause >nul
