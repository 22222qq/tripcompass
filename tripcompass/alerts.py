# -*- coding: utf-8 -*-
"""主动变化响应：风险扫描 → 影响分析 → 备选 → 用户确认后替换。"""

from datetime import datetime, timedelta

from .constants import RAIN_WORDS
from .geo import GeoTool
from .rules import RuleEngine
from .weather import WeatherTool
from . import llm as llm_mod


def _alert_options(all_spots, plan_names, target, exclude_type=None,
                   prefer_type=None, why="", limit=2):
    cands = [s for s in all_spots
             if s["name"] not in plan_names and not (exclude_type and s["spot_type"] == exclude_type)]
    cands.sort(key=lambda s: (s["spot_type"] != prefer_type if prefer_type else False,
                              s["ticket_price"], s["duration_hours"]))
    opts = []
    for s in cands[:limit]:
        opts.append(dict(
            name=s["name"], type=s["spot_type"], ticket=s["ticket_desc"],
            hours=s["duration_hours"], why=why, target=target,
            spot=dict(s, off_season=False)))
    opts.append(dict(name="", keep=True,
                     why="确认没有影响时保留原计划，系统不再重复提示"))
    return opts


def build_alerts(plan, result, all_spots, dismissed=None):
    """扫描一套方案的风险点，每条都带影响分析与可执行备选"""
    dismissed = set(dismissed or [])
    meta = result.get("meta") or {}
    dest = meta.get("dest", "")
    weather = result.get("weather") or []
    dates = result.get("dates") or []
    plan_names = {s["name"] for s in plan.get("spots_all", [])}
    days = plan.get("days") or []
    alerts = []
    try:
        start = datetime.strptime(meta.get("start_date", ""), "%Y-%m-%d")
        weekday_of = [(start + timedelta(days=i)).weekday() for i in range(len(days))]
    except Exception:
        weekday_of = []

    for i, d in enumerate(days):
        spots = d.get("spots") or []
        if d.get("rest") or not spots:
            continue
        outdoor = [s for s in spots if s["spot_type"] == "山水"]
        w = weather[i] if i < len(weather) else None
        if w and outdoor:
            rain = any(k in w["text"] for k in RAIN_WORDS)
            hot = w.get("tmax", 0) >= 33
            cold = w.get("tmin", 99) <= 0
            if rain or hot or cold:
                kind = "降雨" if rain else ("高温" if hot else "低温")
                tgt = outdoor[0]["name"]
                day_txt = dates[i] if i < len(dates) else f"第{i+1}天"
                alerts.append(dict(
                    id=f"w{i+1}", type="weather", type_label="天气变化", level="warn", day=i + 1,
                    title=f"{day_txt} {w['icon']}{w['text']}，{len(outdoor)}个户外景点受影响",
                    detail=(f"预报{w['text']}（{w['tmin']}~{w['tmax']}℃），当天安排了"
                            f"{'、'.join(s['name'] for s in outdoor)}，{kind}会直接影响徒步与观景体验。"),
                    impact=f"涉及{len(outdoor)}个山水类景点，建议换成室内替代或调整时段",
                    affected=[s["name"] for s in outdoor],
                    options=_alert_options(all_spots, plan_names, tgt, exclude_type="山水",
                                           prefer_type="人文", why="人文/室内类，受天气影响小")))
        if i < len(weekday_of) and weekday_of[i] == 0:
            museums = [s for s in spots if "博物馆" in s["name"] or "博物院" in s["name"]]
            if museums:
                tgt = museums[0]["name"]
                alerts.append(dict(
                    id=f"c{i+1}", type="closure", type_label="闭馆风险", level="warn", day=i + 1,
                    title=f"第{i+1}天是周一，{tgt}可能闭馆",
                    detail="多数博物馆周一闭馆，出发前需在官方渠道确认开放时间，避免白跑。",
                    impact=f"{tgt}若闭馆，当天行程会出现约半天空档",
                    affected=[tgt],
                    options=_alert_options(all_spots, plan_names, tgt, exclude_type="人文",
                                           prefer_type="古镇", why="非博物馆类替代，规避周一闭馆")))
    reserved = [s for s in plan.get("spots_all", []) if "预约" in (s.get("ticket_desc") or "")]
    if reserved:
        alerts.append(dict(
            id="booking", type="booking", type_label="预约提醒", level="info", day=0,
            title=f"{len(reserved)}个景点需提前实名预约",
            detail="、".join(s["name"] for s in reserved) + " 属强预约景点，建议出发前3天在官方渠道完成预约。",
            impact="未预约可能无法入园，并打乱当天路线衔接",
            affected=[s["name"] for s in reserved], options=[]))

    geo = GeoTool()
    center = WeatherTool.locate(dest)
    for i, d in enumerate(days):
        spots = d.get("spots") or []
        if (d.get("route_km") or 0) >= 80 and len(spots) >= 2:
            def _km(s):
                c = geo.locate_spot(s)
                return haversine_km(center, c) if (center and c) else 0
            far = max(spots, key=_km)
            alerts.append(dict(
                id=f"t{i+1}", type="transit", type_label="路程提醒", level="warn", day=i + 1,
                title=f"第{i+1}天景点间陆路约{d['route_km']}公里",
                detail=f"{far['name']}离市区较远，当天转场时间偏长，容易挤压游览与用餐时间。",
                impact="预计多花1.5~2小时在路上，可替换或减少1个远郊景点",
                affected=[far["name"]],
                options=_alert_options(all_spots, plan_names, far["name"], why="市区内的替代点，减少折返")))

    if plan.get("off_season_spots"):
        alerts.append(dict(
            id="season", type="season", type_label="季节提醒", level="info", day=0,
            title="部分景点当前不是最佳游览季",
            detail="、".join(plan["off_season_spots"]) + " 的最佳季节不在本次出行时段，景色或体验可能打折。",
            impact="不影响出行，但可据此调整期待或换点", affected=plan["off_season_spots"], options=[]))

    budget_cap = meta.get("effective_budget")
    if plan.get("over_budget") and budget_cap:
        over = plan["estimate"]["total"] - budget_cap
        alerts.append(dict(
            id="budget", type="budget", type_label="预算提醒", level="warn", day=0,
            title=f"预估花费超出预算约{over}元",
            detail=f"当前方案预估{plan['estimate']['total']}元/人，执行预算为{budget_cap}元/人。",
            impact="可选择更省门票的方案B，或减少1个高票价景点",
            affected=[s["name"] for s in plan.get("spots_all", []) if s["ticket_price"] > 100][:3],
            options=[]))

    alerts = [a for a in alerts if a["id"] not in dismissed]
    order = {"warn": 0, "info": 1}
    alerts.sort(key=lambda a: (order.get(a["level"], 2), a.get("day") or 99))
    return alerts[:6]


def build_demo_alert(plan, result, all_spots):
    """演示用：模拟一次出发前天气突变，验证「影响分析→备选→用户确认」闭环"""
    days = plan.get("days") or []
    idx = next((i for i, d in enumerate(days) if d.get("spots")), None)
    if idx is None:
        return None
    day = days[idx]
    target = day["spots"][0]
    names = {s["name"] for s in plan.get("spots_all", [])}
    dates = result.get("dates") or []
    day_txt = dates[idx] if idx < len(dates) else f"第{idx+1}天"
    return dict(
        id="sim-rain", type="weather", type_label="天气变化(模拟)", level="warn", day=idx + 1,
        title=f"{day_txt}午后转中雨，户外行程需要调整",
        detail="演示场景：出发前预报突变。系统已分析当天受影响景点，并给出可替换选项，是否采纳由你决定。",
        impact=f"{target['name']}等{len(day['spots'])}个景点的户外体验会明显下降",
        affected=[s["name"] for s in day["spots"]],
        options=_alert_options(all_spots, names, target["name"], exclude_type="山水",
                               prefer_type="人文", why="室内/人文类，雨天更稳妥"))


def _recompute_day(day, dest, geo):
    spots = day.get("spots") or []
    if not spots:
        day.update(legs=[], route_km=0, route=[], hours=0.0, rest=True)
        return
    ordered, legs, km = geo.order_route(spots, dest)
    route = []
    for s in ordered:
        c = geo.locate_spot(s)
        if c:
            route.append(dict(name=s["name"], lat=c[0], lng=c[1]))
    day.update(spots=ordered, legs=legs, route_km=km, route=route, rest=False,
               hours=round(sum(float(s["duration_hours"]) for s in ordered) + 0.5 * (len(ordered) - 1), 1))


def apply_spot_change(result, plan_index, day_index, target_name, new_spot):
    """用户明确确认后替换某天的一个景点，并重算路线/预算/解说/清单"""
    plan = result["plans"][plan_index]
    day = plan["days"][day_index]
    try:
        start = datetime.strptime(result["meta"]["start_date"], "%Y-%m-%d")
        months = {(start + timedelta(days=i)).month for i in range(len(plan["days"]))}
    except Exception:
        months = set(range(1, 13))
    ns = dict(new_spot)
    ns["off_season"] = not RuleEngine.check_season(ns.get("best_season"), months)
    old = list(day.get("spots") or [])
    pos = next((i for i, s in enumerate(old) if s["name"] == target_name), len(old))
    removed = next((s for s in old if s["name"] == target_name), None)
    old = [s for s in old if s["name"] != target_name]
    old.insert(min(pos, len(old)), ns)
    day["spots"] = old
    _recompute_day(day, result["meta"]["dest"], GeoTool())

    plan["spots_all"] = [s for d in plan["days"] for s in d["spots"]]
    # 被换下的景点进入「未纳入」清单，保证页面账目与实际安排一致
    skipped = [s for s in plan.get("skipped", [])
               if s.get("name") not in {target_name, ns["name"]}]
    if removed:
        skipped.append(removed)
    plan["skipped"] = skipped
    plan["estimate"] = RuleEngine().estimate(
        plan["spots_all"], len(plan["days"]),
        hotel_avg=(plan.get("estimate") or {}).get("hotel_avg"))
    plan["off_season_spots"] = [s["name"] for s in plan["spots_all"] if s.get("off_season")]
    plan["over_budget"] = plan["estimate"]["total"] > result["meta"].get("effective_budget", 10 ** 9)
    plan["checklist"] = RuleEngine().build_checklist(plan, result.get("weather"), plan["spots_all"])
    plan["narrative"] = llm_mod.rule_narrative(plan, result["meta"]["dest"], len(plan["days"]))
    plan["narrative_src"] = "规则引擎重排（已采纳变更）"
    result.setdefault("changes", []).append(dict(
        time=datetime.now().strftime("%m-%d %H:%M"),
        text=f"第{day_index+1}天：{target_name} → {ns['name']}（{plan['name']}）"))
    return result
