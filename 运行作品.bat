@echo off
rem 本文件为 GBK 编码（中文 Windows 的 cmd 才能稳定解析）；不要另存为 UTF-8
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
title 行程罗盘 - 本地运行（关闭本窗口即停止）
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto :deps

echo [1/3] 首次运行：查找 Python 并创建虚拟环境...
set "PY="
for /f "delims=" %%i in ('where python 2^>nul ^| findstr /i /v "WindowsApps"') do call :try_py "%%i"
if not defined PY call :try_py py -3
if not defined PY call :try_py python3
if not defined PY goto :nopython

echo       使用 %PY%
%PY% -m venv .venv
if errorlevel 1 goto :venvfail
if not exist ".venv\Scripts\python.exe" goto :venvfail

:deps
".venv\Scripts\python.exe" -c "import flask, waitress, PIL, requests, pymysql" >nul 2>nul
if errorlevel 1 (
  echo [2/3] 安装依赖，需要联网，约 1-2 分钟...
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
  if errorlevel 1 (
    echo [提示] 默认源安装失败，改用清华镜像重试...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  )
  ".venv\Scripts\python.exe" -c "import flask, waitress, PIL, requests, pymysql" >nul 2>nul
  if errorlevel 1 (
    echo [错误] 依赖安装失败，请检查网络后重试，或手动执行：
    echo        .venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    pause
    exit /b 1
  )
)

echo.
echo [3/3] 启动中，浏览器会自动打开 http://127.0.0.1:5000/
echo 不需要任何 API Key：未配置时自动使用规则引擎，全部流程可走通。
echo.
".venv\Scripts\python.exe" app.py --open
pause
exit /b 0

:try_py
if defined PY exit /b 0
%* -c "import sys; raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if errorlevel 1 exit /b 0
set "PY=%*"
exit /b 0

:nopython
echo.
echo [错误] 没找到可用的 Python（需要 3.10 或更高版本）。
echo        请到 https://www.python.org/downloads/ 下载安装，
echo        安装时务必勾选 "Add python.exe to PATH"，装好后重新双击本文件。
echo.
pause
exit /b 1

:venvfail
echo.
echo [错误] 虚拟环境创建失败。请确认 Python 3.10+ 安装完整，或删掉本目录下的 .venv 文件夹后重试。
echo.
pause
exit /b 1
