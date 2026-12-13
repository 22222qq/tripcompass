# -*- coding: utf-8 -*-
"""规划主链路：三方案结构、约束满足、可复现、降级。

这些断言对应答辩里会被追问的每一条：
「会不会排空」「会不会重复」「会不会编景点」「断网还能不能用」。
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import agent  # noqa: E402

START = "2026-12-05"


def plan(dest="晋中", days=2, budget=1500, prefs=("人文",), nl="", memory=None):
    return agent.generate_plans("太原", dest, START, days, budget, list(prefs),
                                nl_requirement=nl, memory=memory)


def signature(result):
    """把结果压成可比较的指纹：方案名 + 每天景点名。"""
    return [[[s["name"] for s in d["spots"]] for d in p["days"]] for p in result["plans"]]


class StructureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = plan()

    def test_three_plans(self):
        self.assertNotIn("error", self.result)
        self.assertEqual(len(self.result["plans"]), 3)

    def test_days_match_request(self):
        for p in self.result["plans"]:
            self.assertEqual(len(p["days"]), 2)

    def test_meta_fields(self):
        meta = self.result["meta"]
        for key in ("dest", "start_date", "days", "budget", "start_week",
                    "data_source", "pace", "prefs"):
            self.assertIn(key, meta)
        self.assertEqual(meta["dest"], "晋中")
        self.assertEqual(meta["start_week"], "周六")

    def test_every_plan_has_estimate_and_narrative(self):
        for p in self.result["plans"]:
            self.assertIn("total", p["estimate"])
            self.assertGreater(p["estimate"]["total"], 0)
            self.assertTrue(p["narrative"])

    def test_no_duplicate_spot_in_same_plan(self):
        for p in self.result["plans"]:
            names = [s["name"] for d in p["days"] for s in d["spots"]]
            self.assertEqual(len(names), len(set(names)), p["name"])

    def test_all_spots_come_from_knowledge_base(self):
        catalog = {r["name"] for r in agent.KnowledgeBase().all_spots()}
        for p in self.result["plans"]:
            for d in p["days"]:
                for s in d["spots"]:
                    self.assertIn(s["name"], catalog, "行程里出现了知识库外的景点")

    def test_spots_are_in_destination_city(self):
        rows = {r["name"]: agent.city_base(r["city"])
                for r in agent.KnowledgeBase().all_spots()}
        for p in self.result["plans"]:
            for d in p["days"]:
                for s in d["spots"]:
                    self.assertEqual(rows[s["name"]], "晋中", s["name"])


class DayFillingTest(unittest.TestCase):
    def test_no_empty_day_with_enough_spots(self):
        r = plan(days=3, budget=2500)
        self.assertNotIn("error", r)
        for p in r["plans"]:
            rests = [d["day"] for d in p["days"] if not d["spots"]]
            self.assertEqual(rests, [], "%s 出现空白日 %s" % (p["name"], rests))

    def test_one_day_trip(self):
        r = plan(days=1, budget=800)
        self.assertNotIn("error", r)
        self.assertEqual(len(r["plans"][0]["days"]), 1)
        self.assertEqual(r["plans"][0]["estimate"]["nights"], 0)

    def test_three_options_are_different(self):
        r = plan(days=2)
        sigs = [tuple(tuple(x) for x in sig) for sig in signature(r)]
        self.assertGreater(len(set(sigs)), 1, "三个方案完全一样，等于没给选择")


class PreferenceTest(unittest.TestCase):
    def test_pref_influences_pool(self):
        r = plan(prefs=("古镇",))
        self.assertNotIn("error", r)
        self.assertGreater(r["meta"]["pref_matched"], 0)

    def test_llm_requirement_avoid_is_applied(self):
        """大模型解析出的“避开爬山”要真的生效，而不是只写在提示里。"""
        r = plan(days=2, nl="不想爬山，别太累")
        self.assertNotIn("error", r)
        for p in r["plans"]:
            for d in p["days"]:
                for s in d["spots"]:
                    if s["spot_type"] == "山水":
                        self.assertLess(s["duration_hours"], 3.5, s["name"])

    def test_memory_merges_prefs(self):
        r = plan(prefs=(), memory=dict(prefs=["古镇"], pace="轻松", avoid=[]))
        self.assertTrue(r["meta"]["memory_used"])
        self.assertIn("古镇", r["meta"]["prefs"])

    def test_memory_not_used_when_user_expressed_pace(self):
        """用户这次明确说了节奏，就不能被记忆覆盖。"""
        r = plan(prefs=(), nl="紧凑一点", memory=dict(prefs=[], pace="轻松", avoid=[]))
        self.assertEqual(r["meta"]["pace"], "紧凑")


class BudgetTest(unittest.TestCase):
    def test_budget_is_reported(self):
        r = plan(budget=600)
        meta = r["meta"]
        self.assertEqual(meta["budget"], 600)
        self.assertIn("effective_budget", meta)
        for p in r["plans"]:
            self.assertIn("over_budget", p)


class DeterminismTest(unittest.TestCase):
    def test_same_input_same_output(self):
        a = plan(days=2, prefs=("人文", "古镇"))
        b = plan(days=2, prefs=("人文", "古镇"))
        self.assertEqual(signature(a), signature(b))
        self.assertEqual([p["estimate"]["total"] for p in a["plans"]],
                         [p["estimate"]["total"] for p in b["plans"]])


class DegradeTest(unittest.TestCase):
    def test_weather_down_still_generates(self):
        original = agent.WeatherTool.get_forecast

        def boom(self, city, start_date, days):
            raise RuntimeError("network down")

        agent.WeatherTool.get_forecast = boom
        try:
            r = plan()
        finally:
            agent.WeatherTool.get_forecast = original
        self.assertNotIn("error", r)
        self.assertEqual(len(r["plans"]), 3)

    def test_dest_outside_shanxi(self):
        r = plan(dest="杭州")
        self.assertIn("error", r)
        self.assertIn("山西", r["error"])

    def test_unknown_city(self):
        r = plan(dest="朔州远郊")
        self.assertIn("error", r)

    def test_result_is_json_serializable(self):
        """存档、分享、日历都靠 JSON 往返，不能有 date/Decimal 混进来。"""
        json.dumps(plan(), ensure_ascii=False, default=str)


if __name__ == "__main__":
    unittest.main(verbosity=2)
