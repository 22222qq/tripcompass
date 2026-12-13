# -*- coding: utf-8 -*-
"""业务规则引擎：时长、预算、季节、按天装箱、出行清单。

这些函数是“可解释规划”的核心——所有输出必须能复现、能对账，
所以断言写得比较死（具体数字而不是“大于 0”）。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import agent, make_spot  # noqa: E402

rules = agent.RuleEngine()


class EstimateTest(unittest.TestCase):
    def test_one_day_trip_has_no_hotel(self):
        """一日游当天往返，不能算一晚住宿（曾经算成 1 晚，预算虚高）。"""
        e = rules.estimate([], 1)
        self.assertEqual(e["nights"], 0)
        self.assertEqual(e["total"], 150)      # 只有 1 天餐费（中档 150）

    def test_three_days_two_nights(self):
        e = rules.estimate([], 3)
        self.assertEqual(e["nights"], 2)
        self.assertEqual(e["total"], 300 * 2 + 150 * 3)

    def test_tickets_and_meal_level(self):
        s = make_spot(ticket_price=100, consume_level="高", hotel="¥400")
        e = rules.estimate([s], 3)
        self.assertEqual(e["tickets"], 100)
        self.assertEqual(e["hotel_avg"], 400)
        self.assertEqual(e["meal"], "高")
        self.assertEqual(e["total"], 100 + 400 * 2 + 280 * 3)

    def test_hotel_avg_can_be_pinned(self):
        """替换景点时住宿档次要沿用已选的，不能因为新景点换了酒店就跳价。"""
        s = make_spot(hotel="¥900", ticket_price=0)
        e = rules.estimate([s], 2, hotel_avg=200)
        self.assertEqual(e["hotel_avg"], 200)


class SeasonTest(unittest.TestCase):
    def test_numeric_range(self):
        self.assertTrue(rules.check_season("4-10月", {5}))
        self.assertFalse(rules.check_season("4-10月", {12}))

    def test_all_season(self):
        self.assertTrue(rules.check_season("四季皆宜", {1}))
        self.assertTrue(rules.check_season("", {1}))

    def test_season_words(self):
        self.assertTrue(rules.check_season("春秋最佳", {4}))
        self.assertFalse(rules.check_season("春秋最佳", {7}))

    def test_cross_year_range(self):
        self.assertTrue(rules.check_season("11-3月", {1}))


class PackDaysTest(unittest.TestCase):
    def test_fills_all_days(self):
        spots = [make_spot(id=i, name="景点%d" % i, duration_hours=2) for i in range(1, 7)]
        days, skipped = rules.pack_days(spots, 2, day_hours=8, max_spots=3)
        self.assertEqual(len(days), 2)
        self.assertEqual(skipped, [])
        self.assertTrue(all(d["spots"] for d in days))
        self.assertTrue(all(not d["rest"] for d in days))

    def test_balance_moves_spots_to_empty_day(self):
        """4 个景点排 4 天：不能出现「第1天3个、后3天全空」。"""
        spots = [make_spot(id=i, name="景点%d" % i, duration_hours=2) for i in range(1, 5)]
        days, skipped = rules.pack_days(spots, 4, day_hours=8, max_spots=3)
        self.assertEqual(skipped, [])
        self.assertTrue(all(d["spots"] for d in days), [len(d["spots"]) for d in days])

    def test_overflow_is_skipped_not_dropped_silently(self):
        spots = [make_spot(id=i, name="景点%d" % i, duration_hours=4) for i in range(1, 8)]
        days, skipped = rules.pack_days(spots, 2, day_hours=8, max_spots=3)
        placed = sum(len(d["spots"]) for d in days)
        self.assertEqual(placed + len(skipped), len(spots))
        self.assertTrue(skipped)

    def test_no_spot_placed_twice(self):
        spots = [make_spot(id=i, name="景点%d" % i, duration_hours=1.5) for i in range(1, 9)]
        days, _ = rules.pack_days(spots, 3, day_hours=6, max_spots=3)
        ids = [s["id"] for d in days for s in d["spots"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_cluster_keeps_far_spots_apart(self):
        """市区景点和 200km 外的景点不能塞进同一天。"""
        near = [make_spot(id=i, name="近%d" % i, duration_hours=1, lat=37.7, lng=112.7)
                for i in range(1, 4)]
        far = make_spot(id=99, name="远", duration_hours=1, lat=40.0, lng=113.0)

        def resolver(s):
            return (s.get("lat"), s.get("lng"))

        days, _ = rules.pack_days(near + [far], 2, day_hours=8, max_spots=3,
                                  resolver=resolver, cluster_km=40)
        day_of_far = [i for i, d in enumerate(days) if any(s["id"] == 99 for s in d["spots"])]
        self.assertEqual(len(day_of_far), 1)
        same_day = days[day_of_far[0]]["spots"]
        self.assertEqual([s["id"] for s in same_day], [99], "远郊景点应单独成日")


class ChecklistTest(unittest.TestCase):
    def test_rain_and_cold(self):
        weather = [dict(text="中雨", tmin=1, tmax=8)]
        items = rules.build_checklist({}, weather, [make_spot(spot_type="山水")])
        text = " ".join(items)
        self.assertIn("雨伞", text)
        self.assertIn("羽绒服", text)
        self.assertIn("运动鞋", text)

    def test_reservation_tip(self):
        items = rules.build_checklist({}, [], [make_spot(ticket_desc="需提前预约")])
        self.assertTrue(any("预约" in x for x in items))

    def test_relaxed_pace_note(self):
        items = rules.build_checklist({}, [], [make_spot()], req=dict(pace="轻松"))
        self.assertTrue(any("轻松" in x for x in items))


class AvoidRuleTest(unittest.TestCase):
    def test_avoid_expensive(self):
        pool = [make_spot(id=1, ticket_price=150), make_spot(id=2, ticket_price=30)]
        kept, notes = rules.apply_requirement(pool, dict(avoid=["贵"], must_have=[]))
        self.assertEqual([s["id"] for s in kept], [2])
        self.assertTrue(notes)

    def test_avoid_that_would_empty_pool_is_discarded(self):
        """约束不能把候选清空——否则会生成一份没有景点的行程。"""
        pool = [make_spot(id=1, spot_type="山水", duration_hours=5)]
        kept, notes = rules.apply_requirement(pool, dict(avoid=["爬山"], must_have=[]))
        self.assertEqual([s["id"] for s in kept], [1])
        self.assertEqual(notes, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
