#!/usr/bin/env bash
# 行程罗盘 · macOS / Linux 一键运行
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "[1/3] 首次运行：创建虚拟环境..."
  python3 -m venv .venv
fi
if ! .venv/bin/python -c "import flask, waitress, PIL, requests, pymysql" >/dev/null 2>&1; then
  echo "[2/2] 安装依赖，需要联网，约 1-2 分钟..."
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt \
    || .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt \
       -i https://pypi.tuna.tsinghua.edu.cn/simple
fi
echo "[3/3] 启动中，浏览器会自动打开 http://127.0.0.1:5000/（Ctrl+C 停止）"
exec .venv/bin/python app.py --open
