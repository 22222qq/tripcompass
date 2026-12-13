# -*- coding: utf-8 -*-
"""
测试公共支撑（标准库 unittest，无需安装 pytest）。

三条硬规则：
1. 不碰 MySQL、不碰大模型、不碰天气接口 —— 全部走离线降级路径，
   CI 上没有外网也能全绿，也不会消耗任何额度；
2. 不写真实数据目录 —— 存档与偏好都重定向到临时目录；
3. 不改产品代码 —— 只在本进程内替换函数，测试结束即恢复。
"""
import datetime
import os
import shutil
import sys
import tempfile

# 必须在 import config 之前置空：config 只在“变量不存在”时才读 .env，
# 显式置空等价于“没配密码 / 没配 Key”，强制 CSV + 规则降级。
os.environ["TC_DB_PASSWORD"] = ""
os.environ["LLM_API_KEY"] = ""
os.environ["AMAP_KEY"] = ""
os.environ["TC_TDT_KEY"] = ""

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import agent    # noqa: E402
import store    # noqa: E402

TODAY = datetime.date(2026, 12, 2)      # 周三，用作相对日期的基准


# ---------------- 天气桩：固定三天晴天 ----------------
def _fake_forecast(self, city, start_date, days):
    d0 = datetime.date.fromisoformat(str(start_date))
    return [dict(date=(d0 + datetime.timedelta(days=i)).isoformat(),
                 icon="☀", text="晴", tmin=2, tmax=12)
            for i in range(days)]


agent.WeatherTool.get_forecast = _fake_forecast


# ---------------- 造数据 ----------------
def make_spot(**over):
    """构造一条景点行，字段与 CSV 兜底库一致。"""
    row = dict(
        id=1, name="测试景点", city="晋中(平遥)", rating=4.5, duration_hours=2.5,
        ticket_desc="免费", ticket_price=0, consume_level="中", spot_type="人文",
        history="", food="", transport="步行", hotel="¥300", best_season="四季皆宜",
        heritage_tag="", heritage_info="", heritage_desc="", heritage_img="",
        heritage_credit="", heritage_credit_url="",
    )
    row.update(over)
    return row


# ---------------- 临时存档目录 ----------------
class TempStoreCase(object):
    """混入 unittest.TestCase：把 store 的落盘路径指向临时目录。"""

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.mkdtemp(prefix="tc-test-")
        self._orig_paths = (store.DATA_DIR, store.PLAN_DIR, store.PREFS_PATH, store.COLLAB_DIR)
        store.DATA_DIR = self._tmp
        store.PLAN_DIR = os.path.join(self._tmp, "plans")
        store.PREFS_PATH = os.path.join(self._tmp, "user_prefs.json")
        store.COLLAB_DIR = os.path.join(self._tmp, "collab")

    def tearDown(self):
        (store.DATA_DIR, store.PLAN_DIR, store.PREFS_PATH,
         store.COLLAB_DIR) = self._orig_paths
        shutil.rmtree(self._tmp, ignore_errors=True)
        super().tearDown()


def make_client():
    """新建测试客户端。顺带清空限流计数：限流是进程级的，
    不清的话前一个用例打满的额度会把后一个用例判成 429。"""
    import app as app_module
    from tripcompass import ratelimit
    ratelimit.reset()
    app_module.app.config.update(TESTING=True, SECRET_KEY="test-secret")
    return app_module.app.test_client()


def build_plan(client, **form):
    """走一次真实的 /plan 表单流程，返回 (token, 结果页 HTML)。"""
    data = dict(origin="太原", dest="晋中", start_date="2026-12-05",
                days="2", budget="1500", prefs=["人文"])
    data.update(form)
    resp = client.post("/plan", data=data, follow_redirects=False)
    location = resp.headers.get("Location", "")
    token = location.rstrip("/").split("/trip/")[-1].split("?")[0] if "/trip/" in location else ""
    return token, resp
