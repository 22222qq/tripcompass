# -*- coding: utf-8 -*-
"""
====================================================================
行程罗盘 —— Agent 兼容入口
====================================================================
实现已按职责拆进 tripcompass/ 包（每个模块 50~360 行，可单独测）：

    constants   全局常量（城市坐标、类型枚举、词表）
    kb          知识库：MySQL 优先，连不上自动降级本地 CSV
    geo         坐标缓存、高德补全、球面距离
    weather     天气：Open-Meteo 主源，wttr.in 备用
    llm         大模型四件事：需求理解 / 解说词 / 追问 / 小精灵
    textparse   自然语言解析：城市、日期、预算、偏好、节奏
    rules       规则引擎：约束求解、按天装箱、预算、清单
    planner     规划主链路：检索 → 求解 → 三方案 → 预算/天气/清单
    alerts      变化响应：风险扫描 → 备选 → 用户确认后替换
    ics         标准日历导出（含每日播报提醒）
    digest      出发前后的主动播报：只读切片，不联网、不发消息
    split       费用分担：垫付记录 → 谁该给谁多少钱（纯函数）
    booking     预约待办：强预约景点清单 + 状态回填，替代做不了的票务直连
    collab      多人协同：日期交集与方案投票（分享 token 即身份）

本文件只做 re-export，`from agent import generate_plans` 这类旧写法继续有效，
新代码建议直接从 tripcompass.* 导入。
"""
import pymysql                                            # noqa: F401  (测试用来模拟连不上)

from config import DB_ENABLED, LLM_API_KEY, LLM_MODEL      # noqa: F401

from tripcompass.alerts import (_alert_options, _recompute_day,  # noqa: F401
                                apply_spot_change, build_alerts, build_demo_alert)
from tripcompass.constants import (ALLOWED_TYPES, CITY_COORDS, CN_NUM,  # noqa: F401
                                   PREF_WORDS, RAIN_WORDS, SHANXI_CITIES,
                                   TYPE_EMOJI, WEEK_CN, WEEK_TEXT, WMO, _CSV_MAP)
from tripcompass.digest import build_brief, pending_days  # noqa: F401
from tripcompass.split import clean_expenses, group_cost, settle  # noqa: F401
from tripcompass.booking import booking_summary, build_bookings, channel_of  # noqa: F401
from tripcompass.collab import (DATE_SPAN, PLAN_KEYS, clean_dates,  # noqa: F401
                                clean_name, clean_votes)
from tripcompass.collab import summary as collab_summary  # noqa: F401
from tripcompass.collab import upsert as collab_upsert  # noqa: F401
from tripcompass.geo import GeoTool, _gcj02_to_wgs84, haversine_km  # noqa: F401
from tripcompass.ics import _ics_escape, build_brief_ics, build_ics  # noqa: F401
from tripcompass.kb import (KnowledgeBase, _ALL_SPOTS, _DB_RETRY_COOLDOWN,  # noqa: F401
                            _DB_STATE, _mark_db_down, _raw_query, city_base,
                            db_available, is_shanxi, shanxi_spots)
from tripcompass.llm import (_requirement_by_rules, answer_question,  # noqa: F401
                             fairy_chat, llm_narrate, llm_parse_requirement,
                             rule_narrative, validate_narrative)
from tripcompass.planner import generate_plans  # noqa: F401
from tripcompass.rules import RuleEngine  # noqa: F401
from tripcompass.textparse import (city_aliases, city_names, parse_budget_text,  # noqa: F401
                                   parse_date_text, parse_days_text,
                                   parse_intent_rules, parse_origin_dest,
                                   parse_trip_intent, _cn2int, _cn_number,
                                   _match_city)
from tripcompass.weather import WeatherTool, _OPEN_METEO_OK  # noqa: F401
