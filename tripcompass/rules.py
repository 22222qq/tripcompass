# -*- coding: utf-8 -*-
"""业务规则引擎：约束求解、按天装箱、预算估算、出行清单。"""

import re

from .geo import haversine_km


class RuleEngine:
    MEAL_BUDGET = {"低": 80, "中": 150, "高": 280}
    # 大模型解析出的"避开"意图 → 可解释的硬规则
    AVOID_RULES = {
        "费用": ("高票价景点", lambda s: s["ticket_price"] > 100),
        "门票": ("高票价景点", lambda s: s["ticket_price"] > 100),
        "贵": ("高票价景点", lambda s: s["ticket_price"] > 100),
        "省钱": ("高票价景点", lambda s: s["ticket_price"] > 100),
        "便宜": ("高票价景点", lambda s: s["ticket_price"] > 100),
        "爬山": ("高强度山水(徒步≥3.5h)", lambda s: s["spot_type"] == "山水" and s["duration_hours"] >= 3.5),
        "登山": ("高强度山水(徒步≥3.5h)", lambda s: s["spot_type"] == "山水" and s["duration_hours"] >= 3.5),
        "累": ("高强度山水(徒步≥3.5h)", lambda s: s["spot_type"] == "山水" and s["duration_hours"] >= 3.5),
        "体力": ("高强度山水(徒步≥3.5h)", lambda s: s["spot_type"] == "山水" and s["duration_hours"] >= 3.5),
        "排队": ("强预约热门景点", lambda s: "预约" in (s["ticket_desc"] or "")),
        "人多": ("强预约热门景点", lambda s: "预约" in (s["ticket_desc"] or "")),
        "拥挤": ("强预约热门景点", lambda s: "预约" in (s["ticket_desc"] or "")),
    }

    @staticmethod
    def parse_hotel_price(text):
        nums = [float(x) for x in re.findall(r"¥(\d+)", text or "")]
        return sum(nums) / len(nums) if nums else 300.0

    @staticmethod
    def spots_of_types(spots, types):
        return [s for s in spots if s["spot_type"] in types] if types else list(spots)

    @staticmethod
    def _blob(s):
        """景点可搜索文本（供LLM关键词命中校验，防止约束落空或乱过滤）"""
        return " ".join(str(s.get(k, "")) for k in
                        ("name", "spot_type", "history", "ticket_desc", "food"))

    def apply_requirement(self, pool, req):
        """
        应用大模型解析出的自然语言需求（LLM参与决策的落点）。
        - must_have：命中的景点提到队首优先安排
        - avoid：仅保留能在pool中解释的约束；会过滤掉全部景点的约束自动丢弃
        返回 (过滤后的池, 已生效说明列表)
        """
        notes, result = [], list(pool)
        for kw in req.get("avoid", []):
            if kw in self.AVOID_RULES:
                label, pred = self.AVOID_RULES[kw]
                kept = [s for s in result if not pred(s)]
            else:
                label = f"含「{kw}」的景点"
                kept = [s for s in result if kw not in self._blob(s)]
            # 约束必须可解释且不能清空候选，否则丢弃（防止LLM误杀）
            if kept and len(kept) < len(result):
                result, n = kept, len(result) - len(kept)
                notes.append(f"按需求避开{label}（移除{n}个）")
        must = [k for k in req.get("must_have", [])
                if any(k in self._blob(s) for s in result)]
        if must:
            hit = [s for s in result if any(k in self._blob(s) for k in must)]
            rest = [s for s in result if s not in hit]
            result = hit + rest
            notes.append(f"优先安排含「{'、'.join(must)}」的景点（{len(hit)}个提前）")
        return result, notes

    def sort_strategy(self, spots, strategy):
        if strategy == "B":
            return sorted(spots, key=lambda s: (s["ticket_price"], s["duration_hours"]))
        if strategy == "C":
            return sorted(spots, key=lambda s: (-s["duration_hours"], s["ticket_price"]))
        return sorted(spots, key=lambda s: (s["ticket_price"] / max(s["duration_hours"], 1), s["id"]))

    def pack_days(self, spots, days, day_hours=8.0, max_spots=3, transit=0.5,
                  resolver=None, cluster_km=40.0):
        """
        按天装箱：每天时长/景点数双约束 + 转场缓冲 + 地理聚类约束。
        - resolver(s) -> (lat,lng)：提供坐标时，同一天内任意两景点距离须≤cluster_km，
          避免把市区景点和远郊景点（如杭州市区与千岛湖130km）硬塞同一天；
          远郊景点可以作为某天的第一个景点单独成日。
        - 装箱后做"均衡补齐"：景点不够时把前面天的末尾景点挪给空天，
          尽量保证用户要几天就出几天；确实没有景点的天标记 rest=True。
        """
        def too_far(day_spots, cand):
            """候选景点与当天已有景点的最近距离仍超过阈值→不适合放同一天"""
            if resolver is None or not day_spots:
                return False
            c = resolver(cand)
            if c is None:
                return False
            return min(haversine_km(c, resolver(s)) for s in day_spots) > cluster_km

        day_list = [{"hours": 0.0, "spots": [], "rest": False} for _ in range(days)]
        for s in spots:
            h = float(s["duration_hours"])
            for d in day_list:
                extra = transit if d["spots"] else 0
                if d["spots"] and (len(d["spots"]) >= max_spots
                                   or d["hours"] + extra + h > day_hours
                                   or too_far(d["spots"], s)):
                    continue
                d["hours"] += extra + h
                d["spots"].append(s)
                break
        # 均衡补齐：只要还有空天、且某天有≥2个景点，就从景点最多的一天挪一个过去。
        # 用全局贪心而不是只看相邻两天，避免出现 [3,3,3,3,2,1,0] 这种最后一天空白。
        def _day_hours(d):
            return (sum(float(x["duration_hours"]) for x in d["spots"])
                    + transit * max(len(d["spots"]) - 1, 0))

        while True:
            empty = next((i for i, d in enumerate(day_list) if not d["spots"]), None)
            if empty is None:
                break
            donor = max(range(days), key=lambda i: len(day_list[i]["spots"]))
            if len(day_list[donor]["spots"]) < 2:
                break
            moved_spot = day_list[donor]["spots"].pop()
            day_list[empty]["spots"].append(moved_spot)
            day_list[donor]["hours"] = _day_hours(day_list[donor])
            day_list[empty]["hours"] = _day_hours(day_list[empty])
        for i, d in enumerate(day_list):
            if not d["spots"]:
                d["rest"] = True
        placed = {s["id"] for d in day_list for s in d["spots"]}
        skipped = [s for s in spots if s["id"] not in placed]
        return day_list, skipped

    def estimate(self, spots, days, hotel_avg=None):
        """hotel_avg 可外部钉住：替换景点不影响已选定的住宿档次，只重算门票与餐费"""
        if not spots:
            nights = max(days - 1, 0)   # 一日游当天往返，不计住宿
            return dict(tickets=0, hotel_avg=300, nights=nights,
                        meal="中", meal_cost=self.MEAL_BUDGET["中"]*days,
                        total=300*nights + self.MEAL_BUDGET["中"]*days)
        tickets = sum(s["ticket_price"] for s in spots)
        if hotel_avg is None:
            hotel_avg = sum(self.parse_hotel_price(s["hotel"]) for s in spots) / len(spots)
        nights = max(days - 1, 0)       # 一日游当天往返，不计住宿
        level_rank = {"低": 1, "中": 2, "高": 3}
        top_level = max((level_rank[s["consume_level"]] for s in spots), default=1)
        meal = {v: k for k, v in level_rank.items()}[top_level]
        meal_cost = self.MEAL_BUDGET[meal] * days
        total = tickets + hotel_avg * nights + meal_cost
        return dict(tickets=round(tickets), hotel_avg=round(hotel_avg), nights=nights,
                    meal=meal, meal_cost=meal_cost, total=round(total))

    @staticmethod
    def check_season(best_season, months):
        if not best_season or "四季" in best_season:
            return True
        for a, b in re.findall(r"(\d{1,2})\s*-\s*(\d{1,2})\s*月", best_season):
            a, b = int(a), int(b)
            if a <= b:
                if any(a <= m <= b for m in months):
                    return True
            # 跨年区间，如「11-3月」：1 月也在最佳季内
            elif any(m >= a or m <= b for m in months):
                return True
        # 兼容「春秋最佳」「夏避暑冬玩雪」这类没有数字区间的写法
        seasons = {"春": {3, 4, 5}, "夏": {6, 7, 8}, "秋": {9, 10, 11}, "冬": {12, 1, 2}}
        for word, season_months in seasons.items():
            if word in best_season and months & season_months:
                return True
        return False

    def build_checklist(self, plan, weather, spots, req=None):
        items = ["身份证(购票/住宿必需)", "手机充电宝", "常用药品与创可贴"]
        if any("预约" in (s["ticket_desc"] or "") for s in spots):
            items.append("提前在官方渠道预约门票(莫高窟/中山陵等为强预约景点)")
        items.append("学生证/军官证等优惠证件(部分景点半价)")
        if weather:
            if any("雨" in w["text"] or "雷" in w["text"] or "雪" in w["text"] for w in weather):
                items.append("雨伞/雨衣(行程期内有降水)")
            if any(w["tmax"] >= 30 for w in weather):
                items.append("防晒霜、遮阳帽、充足饮水(最高温≥30℃)")
            if any(w["tmin"] <= 5 for w in weather):
                items.append("羽绒服、保暖帽(最低温≤5℃)")
        if any(s["spot_type"] == "山水" for s in spots):
            items.append("舒适防滑运动鞋(山水类景点步行较多)")
        if req and req.get("pace") == "轻松":
            items.append("行程节奏已按“轻松”编排，老人小孩也可从容完成")
        return items
