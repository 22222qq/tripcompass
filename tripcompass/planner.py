# -*- coding: utf-8 -*-
"""规划主链路：检索 → 约束求解 → 三方案 → 预算/天气/清单/解说。"""

import logging
from datetime import datetime, timedelta

from config import LLM_API_KEY, LLM_MODEL

from .constants import ALLOWED_TYPES, SHANXI_CITIES, WEEK_CN
from .kb import KnowledgeBase, is_shanxi
from .rules import RuleEngine
from .weather import WeatherTool
from .geo import GeoTool
from .alerts import build_alerts
from . import llm as llm_mod


def generate_plans(origin, dest, start_date, days, budget, prefs, nl_requirement="", memory=None):
    kb = KnowledgeBase()
    weather_tool = WeatherTool()
    geo = GeoTool()
    rules = RuleEngine()

    # ===== 大模型环节1：自然语言需求解析（LLM参与选点决策）=====
    req = llm_mod.llm_parse_requirement(nl_requirement)
    effective_budget = budget
    if req.get("budget_pct"):
        effective_budget = round(budget * (1 + req["budget_pct"] / 100))

    # ===== 长期偏好记忆：仅在用户本次勾选沿用时合并，且不覆盖用户的显式表达 =====
    memory = memory or {}
    mem_prefs = [p for p in (memory.get("prefs") or []) if p in ALLOWED_TYPES]
    memory_used = bool(mem_prefs)
    if mem_prefs:
        req["prefs"] = list(dict.fromkeys(req["prefs"] + mem_prefs))[:3]
    if memory.get("avoid"):
        req["avoid"] = list(dict.fromkeys(list(req.get("avoid") or []) + list(memory["avoid"])))[:4]
    if memory.get("pace") in ("轻松", "适中", "紧凑") and not nl_requirement.strip():
        req["pace"] = memory["pace"]

    # 节奏 → 每天时长/景点数上限（可被daily_hours覆盖）
    pace_conf = {"轻松": (6.0, 2), "适中": (8.0, 3), "紧凑": (10.0, 4)}
    day_hours, max_spots = pace_conf[req["pace"]]
    if req.get("daily_hours"):
        day_hours = float(req["daily_hours"])
    merged_prefs = list(dict.fromkeys(list(prefs) + req["prefs"]))   # 勾选+语义偏好合并去重

    # 当前版本聚焦山西：目的地只开放省内 11 市（出发地不限）
    if not is_shanxi(dest):
        return dict(meta=dict(origin=origin, dest=dest, start_date=start_date, days=days,
                              budget=budget, effective_budget=effective_budget,
                              prefs=merged_prefs,
                              start_week=WEEK_CN[datetime.strptime(start_date, "%Y-%m-%d").weekday()]),
                    error="当前版本聚焦山西周末短途，目的地请选择：" +
                          "、".join(SHANXI_CITIES) + "。")

    # 先检索，再构造meta：此时 kb.source 才能反映是MySQL还是CSV降级
    spots = kb.find_spots(dest)
    if not spots:
        meta0 = dict(origin=origin, dest=dest, start_date=start_date, days=days,
                     budget=budget, effective_budget=effective_budget, prefs=merged_prefs,
                     start_week=WEEK_CN[datetime.strptime(start_date, "%Y-%m-%d").weekday()])
        return dict(meta=meta0, error=f"知识库中没有找到「{dest}」的景点，"
                                      f"当前覆盖山西：{'、'.join(SHANXI_CITIES)}。")

    meta = dict(
        origin=origin, dest=dest, start_date=start_date, days=days,
        budget=budget, effective_budget=effective_budget, prefs=merged_prefs,
        start_week=WEEK_CN[datetime.strptime(start_date, "%Y-%m-%d").weekday()],
        llm_enabled=bool(LLM_API_KEY), llm_model=LLM_MODEL if LLM_API_KEY else "",
        data_source=kb.source, nl_text=nl_requirement,
        nl_parsed=req["llm_parsed"], nl_reason=req["reason"],
        pace=req["pace"], req_notes=[],
        memory_used=memory_used,
        memory_note=("沿用你同意记住的偏好：" + "、".join(mem_prefs)) if memory_used else "")
    meta["db_total"] = len(spots)

    preferred = rules.spots_of_types(spots, merged_prefs)
    meta["pref_matched"] = len(preferred)
    # 偏好池是否够撑满行程：按时长判断，而不是固定「至少 2 条」，
    # 否则「大同+山水+3天」只排 2 天、第 3 天变成自由休整。
    pref_hours = sum(float(s["duration_hours"] or 0) for s in preferred)
    need_hours = days * day_hours * 0.8
    if (merged_prefs and preferred and len(preferred) >= min(days, 2)
            and pref_hours >= need_hours):
        pool = preferred
        meta["pref_note"] = f"偏好「{'、'.join(merged_prefs)}」匹配 {len(preferred)} 条，已按偏好编排"
    else:
        pool = preferred + [s for s in spots if s not in preferred]   # 偏好优先，其它类型补足
        if merged_prefs and preferred:
            meta["pref_note"] = (f"偏好「{'、'.join(merged_prefs)}」仅 {len(preferred)} 个景点，"
                                 f"已用其它类型补足 {days} 天行程")
        elif merged_prefs:
            meta["pref_note"] = "偏好类型在目的地没有匹配景点，已按全类型编排"
        else:
            meta["pref_note"] = ""

    # LLM需求约束应用到候选池（避开/必去）
    pool, req_notes = rules.apply_requirement(pool, req)
    meta["req_notes"] = req_notes
    if not pool:   # 约束过强导致清空 → 回退全量并说明
        pool, meta["req_notes"] = spots, ["个性化约束过强已自动放宽，按全城景点编排"]

    try:
        _d0 = datetime.strptime(start_date, "%Y-%m-%d")
        trip_months = {(_d0 + timedelta(days=i)).month for i in range(days)}
    except ValueError:
        trip_months = set(range(1, 13))

    strategies = [("A", "经典全览", "覆盖尽可能多的代表性景点"),
                  ("B", "经济实惠", "门票优先，控制花费"),
                  ("C", "深度精选", "少而精，留足体验时间")]
    plans = []
    for key, sname, sdesc in strategies:
        ordered = rules.sort_strategy(pool, key)
        if key == "A":
            ordered = preferred + [s for s in rules.sort_strategy(spots, "A") if s not in preferred]
            ordered = [s for s in ordered if s in pool] or ordered
        packed, skipped = rules.pack_days(ordered, days, day_hours, max_spots,
                                          resolver=geo.locate_spot)

        # 每一天：地理最近邻排序（减少折返）+ 路线坐标 + 季节标注
        for d in packed:
            if d["spots"]:
                ordered_day, legs, total_km = geo.order_route(d["spots"], dest)
                d["spots"], d["legs"], d["route_km"] = ordered_day, legs, total_km
                d["route"] = [dict(name=s["name"], lat=geo.locate_spot(s)[0],
                                   lng=geo.locate_spot(s)[1]) for s in ordered_day]
            else:
                d["legs"], d["route_km"], d["route"] = [], 0, []
            d["spots"] = [dict(s, off_season=not rules.check_season(s.get("best_season"), trip_months))
                          for s in d["spots"]]
        spots_all = [s for d in packed for s in d["spots"]]
        est = rules.estimate(spots_all, days)
        plans.append(dict(
            key=key, name=sname, desc=sdesc, days=packed, skipped=skipped,
            spots_all=spots_all, estimate=est,
            off_season_spots=[s["name"] for s in spots_all if s["off_season"]],
            over_budget=est["total"] > effective_budget))

    # 天气只是“加分项”：任何异常都不能影响行程生成，否则一条超时就能让整页白屏
    try:
        weather = weather_tool.get_forecast(dest, start_date, days)
    except Exception as exc:
        logging.warning("天气接口异常，行程照常生成：%s", exc)
        weather = None
    meta["weather_ok"] = bool(weather)
    meta["weather_src"] = weather_tool.source or ""
    for p in plans:
        p["checklist"] = rules.build_checklist(p, weather, p["spots_all"], req)

    # 大模型环节2：解说词
    material = dict(
        trip=dict(出发城市=origin, 目的地=dest, 出行日期=start_date, 天数=days,
                  预算=effective_budget, 偏好=merged_prefs, 节奏=req["pace"]),
        weather=weather or "暂无气象数据",
        plans=[dict(方案=p["name"], 预估总花费=p["estimate"]["total"],
                    days=[dict(day=i + 1, spots=[dict(name=s["name"], ticket=s["ticket_desc"],
                                hours=s["duration_hours"], type=s["spot_type"], history=s["history"],
                                food=s["food"], transport=s["transport"], hotel=s["hotel"])
                               for s in d["spots"]]) for i, d in enumerate(p["days"])])
               for p in plans])
    llm_plans = llm_mod.llm_narrate(material)
    meta["llm_used"] = llm_plans is not None
    for i, p in enumerate(plans):
        if llm_plans:
            p["narrative"] = llm_plans[i]
            p["narrative_src"] = f"大模型编排({LLM_MODEL})·已校验素材"
        else:
            p["narrative"] = llm_mod.rule_narrative(p, dest, days)
            p["narrative_src"] = "规则引擎模板(未配置大模型或校验失败)"

    result = dict(
        meta=meta, plans=plans, weather=weather,
        dates=[(datetime.strptime(start_date, "%Y-%m-%d") + timedelta(days=i)).strftime("%m月%d日")
               for i in range(days)],
        weeks=[WEEK_CN[(datetime.strptime(start_date, "%Y-%m-%d") + timedelta(days=i)).weekday()]
               for i in range(days)])

    # ===== 主动风险扫描：天气突变 / 周一闭馆 / 强预约 / 长距离折返 / 季节 =====
    for p in plans:
        p["alerts"] = build_alerts(p, result, spots)
    meta["alert_total"] = sum(len(p["alerts"]) for p in plans)
    return result
