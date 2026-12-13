# -*- coding: utf-8 -*-
"""多人协同：昵称、日期交集、方案投票。

设计上只做「意见收集」：投票不等于改行程，改期仍要主人确认。
用例同时守两件事——脏输入不落库、同名重填以最后一次为准。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402

from tripcompass.collab import (clean_dates, clean_name, clean_votes,  # noqa: E402
                                summary, upsert)

WINDOW = ["2026-12-%02d" % d for d in range(1, 11)]


class CollabPureTest(unittest.TestCase):
    def test_names_are_trimmed_and_capped(self):
        self.assertEqual(clean_name("  小 林  "), "小 林")
        self.assertEqual(clean_name("　"), "")
        self.assertEqual(len(clean_name("一二三四五六七八九十十一十二十三")), 12)

    def test_dates_outside_window_dropped(self):
        self.assertEqual(clean_dates(["2026-12-02", "2027-01-01", "坏值", "2026-12-02"], WINDOW),
                         ["2026-12-02"])

    def test_vote_single_choice(self):
        self.assertEqual(clean_votes("b"), "B")
        self.assertEqual(clean_votes(["X", "A"]), "A")
        self.assertEqual(clean_votes(""), "")
        self.assertEqual(clean_votes("D"), "")

    def test_common_dates_are_intersection(self):
        members = {}
        members = upsert(members, "甲", ["2026-12-02", "2026-12-03"], "A", WINDOW)
        members = upsert(members, "乙", ["2026-12-03", "2026-12-04"], "B", WINDOW)
        s = summary(members, WINDOW, {"A": "经典全览", "B": "经济实惠"})
        self.assertEqual(s["count"], 2)
        self.assertEqual(s["common"], ["2026-12-03"])
        self.assertEqual((s["votes"]["A"], s["votes"]["B"]), (1, 1))
        self.assertIn("都能出发", s["text"])

    def test_no_common_date_reports_gap_not_failure(self):
        members = upsert({}, "甲", ["2026-12-02"], "", WINDOW)
        members = upsert(members, "乙", ["2026-12-05"], "A", WINDOW)
        s = summary(members, WINDOW, {"A": "经典全览"})
        self.assertEqual(s["common"], [])
        self.assertIn("1/2", s["text"])          # 说「差一个人」，而不是「无法成行」
        self.assertNotIn("无法", s["text"])

    def test_same_name_overwrites(self):
        members = upsert({}, "甲", ["2026-12-02"], "A", WINDOW)
        members = upsert(members, "甲", ["2026-12-09"], "C", WINDOW)
        self.assertEqual(len(members), 1)
        self.assertEqual(members["甲"]["dates"], ["2026-12-09"])
        self.assertEqual(members["甲"]["vote"], "C")

    def test_member_cap(self):
        members = {}
        for i in range(25):
            members = upsert(members, "人%d" % i, [], "", WINDOW)
        self.assertEqual(len(members), 20)

    def test_empty_summary(self):
        s = summary({}, WINDOW)
        self.assertEqual(s["count"], 0)
        self.assertIn("还没有同行人", s["text"])

    def test_top_plan_breaks_tie_by_key_order(self):
        members = upsert({}, "甲", [], "B", WINDOW)
        members = upsert(members, "乙", [], "A", WINDOW)
        s = summary(members, WINDOW, {})
        self.assertEqual(s["top"], "A")


class CollabRouteTest(support.TempStoreCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.client = support.make_client()
        self.token, _ = support.build_plan(self.client)

    def test_page_renders_form(self):
        html = self.client.get("/trip/%s/collab" % self.token).get_data(as_text=True)
        self.assertIn("同行人协商", html)
        self.assertIn("不会改任何人的行程", html)

    def test_submit_then_summary_shows_up(self):
        from support import store
        resp = self.client.post("/trip/%s/collab" % self.token,
                                data=dict(name="小林", dates=["2026-12-05", "2026-12-06"],
                                          vote="A"), follow_redirects=True)
        html = resp.get_data(as_text=True)
        self.assertIn("已提交", html)
        self.assertIn("小林", html)
        saved = store.load_collab(self.token)
        self.assertIn("小林", saved["members"])
        self.assertEqual(saved["members"]["小林"]["vote"], "A")

    def test_blank_name_rejected(self):
        from support import store
        resp = self.client.post("/trip/%s/collab" % self.token,
                                data=dict(name="   ", vote="A"), follow_redirects=True)
        self.assertIn("请先填一个昵称", resp.get_data(as_text=True))
        self.assertEqual(store.load_collab(self.token)["members"], {})

    def test_result_page_shows_participants(self):
        self.client.post("/trip/%s/collab" % self.token, data=dict(name="小林", vote="A"))
        html = self.client.get("/trip/%s" % self.token).get_data(as_text=True)
        self.assertIn("同行人协商", html)
        self.assertIn("1 人参与", html)

    def test_unknown_token_redirects(self):
        resp = self.client.get("/trip/deadbeef/collab", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)


if __name__ == "__main__":
    unittest.main()
