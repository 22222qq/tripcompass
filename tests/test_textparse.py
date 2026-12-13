# -*- coding: utf-8 -*-
"""需求解析层：把一句人话拆成结构化字段。

这一层最容易悄悄坏掉（改个词表可能影响别的句式），所以每条规则单独钉用例。
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import TODAY, agent  # noqa: E402


def intent(text, today=TODAY):
    return agent.parse_trip_intent(text, today=today)


class OriginDestTest(unittest.TestCase):
    CASES = [
        ("周末从太原去平遥玩两天", "太原", "晋中"),
        ("太原去乔家大院", "太原", "晋中"),          # 省略“从”
        ("太原自驾去大同", "太原", "大同"),          # 交通方式夹在中间
        ("从北京去太原，四天三晚", "北京", "太原"),
        ("下周三出发去大同，3天", "", "大同"),
        ("想去五台山两天", "", "忻州"),              # 景点名还原到地级市
    ]

    def test_cases(self):
        for text, origin, dest in self.CASES:
            with self.subTest(text=text):
                r = intent(text)
                self.assertEqual(r["origin"], origin)
                self.assertEqual(r["dest"], dest)

    def test_alias_returns_prefecture(self):
        """县名/景点名要还原到地级市，否则知识库按城市检索会查不到。"""
        aliases = agent.city_aliases()
        self.assertEqual(aliases["平遥"], "晋中")
        self.assertEqual(aliases["五台山"], "忻州")
        self.assertEqual(aliases["浑源"], "大同")

    def test_match_city_prefers_prefecture(self):
        self.assertEqual(agent._match_city("晋中(平遥)"), "晋中")
        self.assertEqual(agent._match_city("平遥古城"), "晋中")

    def test_unknown_city_not_forced(self):
        self.assertEqual(agent._match_city("火星"), "")


class DaysTest(unittest.TestCase):
    def test_days(self):
        for text, days in [("玩两天", 2), ("三天两晚", 3), ("四天三晚", 4), ("1天", 1)]:
            with self.subTest(text=text):
                self.assertEqual(agent.parse_days_text(text), days)

    def test_no_days(self):
        self.assertIsNone(agent.parse_days_text("想去大同看看"))


class BudgetTest(unittest.TestCase):
    def test_budget(self):
        cases = [("预算1500", 1500), ("人均800", 800), ("大概 2,000 元", 2000),
                 ("预算一千", 1000), ("预算一千五", 1500), ("预算三千五", 3500),
                 ("预算一万二", 12000)]
        for text, budget in cases:
            with self.subTest(text=text):
                self.assertEqual(agent.parse_budget_text(text), budget)

    def test_absent(self):
        self.assertIsNone(agent.parse_budget_text("想去大同玩两天"))

    def test_cn_number(self):
        cases = [("一千", 1000), ("一千五", 1500), ("三千五", 3500),
                 ("一万二", 12000), ("两百", 200), ("十五", 15)]
        for text, value in cases:
            with self.subTest(text=text):
                self.assertEqual(agent._cn_number(text), value)


class DateTest(unittest.TestCase):
    def test_relative_and_absolute(self):
        # 11月28日在 12月2日之后，应落到下一年（用户说的是“下一个11月28日”）
        cases = [("明天出发", "2026-12-03"), ("11月28日去", "2027-11-28"),
                 ("下周三", "2026-12-09"), ("今天", "2026-12-02")]
        for text, expect in cases:
            with self.subTest(text=text):
                self.assertEqual(agent.parse_date_text(text, today=TODAY), expect)


class PrefTest(unittest.TestCase):
    def test_recall(self):
        self.assertIn("人文", intent("想看古建筑和石窟，顺便吃点面食")["prefs"])

    def test_negation_not_read_as_pref(self):
        """「不想爬山」是避开，不能被偏好词表里的「爬山」误判成喜欢山水。"""
        r = intent("想去大同看石窟，不想爬山")
        self.assertNotIn("山水", r["prefs"])
        self.assertIn("爬山", r["avoid"])

    def test_pace(self):
        for text, pace in [("慢一点，别太赶", "轻松"), ("带爸妈去，轻松点", "轻松"),
                           ("紧凑一点，多跑几个地方", "紧凑"), ("正常安排就行", "适中")]:
            with self.subTest(text=text):
                self.assertEqual(intent(text)["pace"], pace)

    def test_companions_normalized(self):
        for text, who in [("带爸妈去大同", "父母"), ("带孩子", "小孩"),
                          ("和朋友一起", "朋友"), ("情侣出游", "情侣")]:
            with self.subTest(text=text):
                self.assertIn(who, intent(text)["companions"])


class CompositeTest(unittest.TestCase):
    def test_full_sentence(self):
        """接近真实群聊的长句，所有字段一起校验。"""
        r = intent("下周五从太原出发到平遥，住两晚，三个人预算三千五，"
                   "想逛古城和看古建筑，不想太累")
        self.assertEqual(r["origin"], "太原")
        self.assertEqual(r["dest"], "晋中")
        self.assertEqual(r["days"], 3)
        self.assertEqual(r["budget"], 3500)
        self.assertEqual(r["pace"], "轻松")
        self.assertIn("古镇", r["prefs"])

    def test_result_is_serializable(self):
        """返回值要能直接 jsonify，不能夹带 date 对象。"""
        json.dumps(intent("明天去大同玩两天，预算一千"), ensure_ascii=False)

    def test_empty_text_is_safe(self):
        """空输入不报错，且默认值必须在 assumed 里说明，不能偷偷替用户决定。"""
        r = intent("")
        self.assertEqual(r["dest"], "")
        self.assertEqual(r["days"], 3)
        self.assertEqual(r["budget"], 2000)
        self.assertIn("天数（默认3天）", r["assumed"])
        self.assertIn("预算（默认2000元）", r["assumed"])
        self.assertIn("目的地城市", r["missing"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
