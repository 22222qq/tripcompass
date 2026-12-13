@echo off
chcp 65001 >nul
title 更新入口页地址
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" tools\check_tunnel.py --fix
if errorlevel 1 goto end

echo.
echo ============ 提交并推送 ============
git add docs/index.html
git diff --cached --quiet
if %errorlevel%==0 (
  echo [跳过] 入口页没有变化，无需提交。
  goto end
)

git commit -m "chore: 更新隧道入口地址"
git push
if errorlevel 1 (
  echo.
  echo [提示] 推送失败。常见原因：网络抖动，或 GitHub 授权过期。
  echo        稍等几十秒再双击本脚本一次即可。
)

:end
echo.
echo 按任意键关闭...
pause >nul
