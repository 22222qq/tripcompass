# 行程罗盘容器镜像
#
# 用法：
#   docker build -t trip-compass .
#   docker run -p 5000:5000 --env-file .env trip-compass
#
# 不配置 .env 也能跑：自动降级为「本地 CSV 知识库 + 规则引擎 + 矢量底图」。
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 先装依赖再拷代码，改代码时不会重复下载依赖层
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# 以非 root 运行；data/ 需要可写（行程存档、偏好记忆）
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data/plans \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 5000

# 健康检查用标准库，避免为了 curl 再多装一层
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:5000/', timeout=3).status==200 else 1)"

CMD ["python", "app.py"]
