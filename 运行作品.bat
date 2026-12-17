@echo off
chcp 65001 >nul
title 行程罗盘 - 本地运行（关闭本窗口即停止）
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [1/2] 首次运行：创建虚拟环境并安装依赖，需要联网，约 1-2 分钟...
  python -m venv .venv
  if errorlevel 1 (
    echo [错误] 没找到 python，请先安装 Python 3.10 或更高版本，安装时勾选 Add to PATH。
    pause
    exit /b 1
  )
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
  if errorlevel 1 (
    echo [错误] 依赖安装失败，请检查网络后重试。
    pause
    exit /b 1
  )
)

echo.
echo 启动中，浏览器会自动打开 http://127.0.0.1:5000/
echo 不需要任何 API Key：未配置时自动使用规则引擎，全部流程可走通。
echo.
".venv\Scripts\python.exe" app.py --open
pause
