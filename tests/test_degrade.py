# -*- coding: utf-8 -*-
"""降级矩阵：MySQL 不可达、大模型不可用、解说词夹带幻觉。

这是项目最值得讲的一块，也是最需要测试盯住的一块——
「演示现场断网还能不能跑」不能靠口头保证。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import agent  # noqa: E402


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        import tripcompass.kb as kb_module
        self.kb = kb_module
        self._db_enabled = kb_module.DB_ENABLED
        self._state = dict(kb_module._DB_STATE)

    def tearDown(self):
        self.kb.DB_ENABLED = self._db_enabled
        self.kb._DB_STATE.clear()
        self.kb._DB_STATE.update(self._state)

    def test_disabled_by_default_in_tests(self):
        self.assertFalse(self.kb.DB_ENABLED)
        self.assertFalse(agent.db_available())

    def test_breaker_opens_after_failure(self):
        """连不上时只等一次超时，后续请求在冷却窗口内直接走 CSV。"""
        calls = {"n": 0}

        def boom(**kwargs):
            calls["n"] += 1
            raise RuntimeError("connection refused")

        original = agent.pymysql.connect
        agent.pymysql.connect = boom
        try:
            self.kb.DB_ENABLED = True
            self.kb._DB_STATE.update(online=None, retry_at=0.0)
            self.assertFalse(agent.db_available())
            self.assertFalse(agent.db_available())
            self.assertFalse(agent.db_available())
        finally:
            agent.pymysql.connect = original
        self.assertEqual(calls["n"], 1, "冷却窗口内不应重复尝试连接")
        self.assertFalse(self.kb._DB_STATE["online"])

    def test_knowledge_base_falls_back_to_csv(self):
        kb = agent.KnowledgeBase()
        rows = kb.all_spots()
        self.assertGreater(len(rows), 600)
        self.assertIn("CSV", kb.source)

    def test_find_spots_by_city(self):
        rows = agent.KnowledgeBase().find_spots("晋中")
        self.assertTrue(rows)
        self.assertTrue(all(agent.city_base(r["city"]) == "晋中" for r in rows))


class NarrationTest(unittest.TestCase):
    @staticmethod
    def material(names):
        return dict(plans=[dict(name="方案A", total=800,
                                days=[dict(day=1, spots=[dict(name=n) for n in names])])])

    @staticmethod
    def draft(names, summary, narrative="今天游览安排紧凑，注意休息。"):
        return [dict(summary=summary,
                     days=[dict(day=1, narrative=narrative)])]

    def test_clean_narrative_passes(self):
        names = ["平遥古城", "双林寺"]
        ok = agent.validate_narrative(
            self.draft(names, "本方案游览平遥古城与双林寺。"), self.material(names))
        self.assertTrue(ok)

    def test_injected_foreign_spot_is_blocked(self):
        """解说词里塞进一个素材外的景点，必须整段拦下（0 容忍）。"""
        names = ["平遥古城", "双林寺"]
        bad = self.draft(names, "本方案游览平遥古城与双林寺，顺路可去云冈石窟。")
        with self.assertRaises(AssertionError) as ctx:
            agent.validate_narrative(bad, self.material(names))
        self.assertIn("云冈石窟", str(ctx.exception))

    def test_substring_of_material_spot_not_flagged(self):
        """素材有「平遥古城」，正文提到「平遥古城墙」不应误杀。"""
        names = ["平遥古城", "双林寺"]
        ok = self.draft(names, "平遥古城与双林寺都值得看，古城墙保存完好。")
        self.assertTrue(agent.validate_narrative(ok, self.material(names)))

    def test_day_count_mismatch_blocked(self):
        names = ["平遥古城", "双林寺"]
        bad = [dict(summary="平遥古城与双林寺", days=[dict(day=1, narrative="a"),
                                                       dict(day=2, narrative="b")])]
        with self.assertRaises(AssertionError):
            agent.validate_narrative(bad, self.material(names))

    def test_over_long_narrative_blocked(self):
        names = ["平遥古城", "双林寺"]
        bad = self.draft(names, "平遥古城与双林寺", narrative="很长" * 120)
        with self.assertRaises(AssertionError):
            agent.validate_narrative(bad, self.material(names))

    def test_llm_narrate_returns_none_without_key(self):
        self.assertIsNone(agent.llm_narrate(self.material(["平遥古城"])))

    def test_rule_narrative_still_usable(self):
        option = dict(spots_all=[dict(spot_type="人文")], estimate=dict(tickets=0, total=500),
                      days=[dict(spots=[dict(name="平遥古城")], route_km=3.2)])
        out = agent.rule_narrative(option, "晋中", 1)
        self.assertIn("晋中", out["summary"])
        self.assertIn("平遥古城", out["days"][0]["narrative"])


class AskAndFairyTest(unittest.TestCase):
    def test_answer_question_degrades(self):
        text, source = agent.answer_question("第三天适合带孩子吗", dict(dest="晋中"))
        self.assertTrue(text)
        self.assertEqual(source, "规则兜底")

    def test_answer_question_empty(self):
        text, source = agent.answer_question("  ", {})
        self.assertEqual(source, "提示")

    def test_fairy_falls_back_to_kb(self):
        reply, source = agent.fairy_chat("平遥古城门票多少")
        self.assertIn("平遥", reply)
        self.assertTrue(source.startswith("知识库检索"), source)
        self.assertFalse(source.startswith("大模型回答"), "没配 Key 不能声称是大模型回答")

    def test_fairy_out_of_scope(self):
        reply, source = agent.fairy_chat("杭州怎么玩")
        self.assertIn("山西", reply)
        self.assertEqual(source, "范围提示")


class RequirementFallbackTest(unittest.TestCase):
    def test_rules_parse_free_text_without_llm(self):
        """没配 Key 时自由文本不能整段丢掉。"""
        req = agent.llm_parse_requirement("紧凑一点，想多看古建筑，不想爬山")
        self.assertEqual(req["pace"], "紧凑")
        self.assertIn("人文", req["prefs"])
        self.assertIn("爬山", req["avoid"])
        self.assertFalse(req["llm_parsed"])

    def test_empty_text_uses_default(self):
        req = agent.llm_parse_requirement("   ")
        self.assertEqual(req["pace"], "适中")
        self.assertEqual(req["prefs"], [])
        self.assertIn("未提供", req["reason"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
