# -*- coding: utf-8 -*-
"""
====================================================================
行程罗盘 —— 统一配置（安全改造版）
====================================================================
所有敏感信息（数据库密码、大模型密钥、高德地图Key）一律从
环境变量读取，代码里不再硬编码任何口令。

配置方式（二选一）：
  方式1：在项目根目录新建 .env 文件（不入库、不提交），每行 KEY=VALUE：
         TC_DB_HOST=115.29.240.86
         TC_DB_USER=zb
         TC_DB_PASSWORD=你的数据库密码
         LLM_API_KEY=你的智谱APIKey
         AMAP_KEY=你的高德Web服务Key（可选，用于自动补全景点坐标）
  方式2：直接设置系统环境变量，变量名同上。

无 TC_DB_PASSWORD 时系统自动切换到“本地CSV离线模式”，
不连数据库也能完整演示（部署到公网时建议仍配置数据库）。
====================================================================
"""
import os
import sys

# PyInstaller 打包后资源在 sys._MEIPASS 临时目录；源码运行时在项目根目录
BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def _load_dotenv():
    """极简 .env 读取器（无需安装 python-dotenv）。
    只在变量未设置时填充，不覆盖已有的系统环境变量。"""
    path = os.path.join(BASE_DIR, ".env")
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


_load_dotenv()


# ---------------- MySQL 知识库配置 ----------------
# 未配置密码时 DB_ENABLED=False，KnowledgeBase 自动走本地 CSV 兜底
DB_ENABLED = bool(os.environ.get("TC_DB_PASSWORD"))
DB = dict(
    host=os.environ.get("TC_DB_HOST", "115.29.240.86"),
    port=int(os.environ.get("TC_DB_PORT", "3306")),
    user=os.environ.get("TC_DB_USER", "zb"),
    password=os.environ.get("TC_DB_PASSWORD", ""),
    database=os.environ.get("TC_DB_NAME", "zb"),
    charset="utf8mb4",
    # 连不上时不要卡太久；进程级熔断会保证 60 秒内不再重试
    connect_timeout=int(os.environ.get("TC_DB_TIMEOUT", "3")),
)

# 本地兜底数据（离线模式用）
CSV_PATH = os.path.join(BASE_DIR, "data", "全国著名景点知识库.csv")
GEO_CACHE_PATH = os.path.join(BASE_DIR, "geo_cache.json")

# ---------------- 大模型配置 ----------------
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://open.bigmodel.cn/api/paas/v4")
LLM_MODEL = os.environ.get("LLM_MODEL", "glm-4-flash")

# ---------------- 高德地图配置（可选） ----------------
# 申请地址：https://console.amap.com  免费个人开发者即可
# 用途：geo_cache.json 中缺失的景点坐标自动补全（GCJ-02坐标）
AMAP_KEY = os.environ.get("AMAP_KEY", "")

# ---------------- 天地图配置（可选，行程页底图） ----------------
# 申请地址：https://console.tianditu.gov.cn  个人开发者免费，申请即得 Key
# 未配置时行程页使用本地矢量示意底图（不请求任何第三方瓦片，离线可用）
TDT_KEY = os.environ.get("TC_TDT_KEY", "")

# ---------------- Web 服务配置 ----------------
# 0.0.0.0 = 监听所有网卡，局域网/公网可访问；端口可用环境变量改
HOST = os.environ.get("TC_HOST", "0.0.0.0")
PORT = int(os.environ.get("TC_PORT", "5000"))

# ---------------- 接口限流 ----------------
# 默认开启，保护会消耗大模型额度与 CPU 的接口（见 tripcompass/ratelimit.py）
# 本机压测/演示想临时关掉：TC_RATE_LIMIT=0
RATE_LIMIT_ENABLED = os.environ.get("TC_RATE_LIMIT", "1").lower() not in ("0", "false", "off", "no")
# 部署在 nginx / 云负载均衡后面时置 1，才会信任 X-Forwarded-For 取真实 IP
# 直接暴露公网时保持关闭——否则客户端可伪造 XFF 绕过限流
TRUST_PROXY = os.environ.get("TC_TRUST_PROXY", "").lower() in ("1", "true", "on", "yes")
