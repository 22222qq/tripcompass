# -*- coding: utf-8 -*-
"""费用分担：垫付 → 结算。

守两条口径，答辩时会被问：
1. 只结算「已经花出去的钱」，不预分账；
2. 结算建议条数要少，不能生成一堆来回转账。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402

from tripcompass.split import clean_expenses, group_cost, normalize_people, settle  # noqa: E402


class SplitTest(unittest.TestCase):
    def test_even_split_no_transfer(self):
        r = settle(3, [dict(who="阿一", what="门票", amount=300)])
        self.assertEqual(r["total_paid"], 300)
        self.assertEqual(r["share"], 100)
        self.assertEqual(r["transfers"], [])      # 3 人 300 元，正好人均 100，谁都不用转
        self.assertEqual(r["detail"][0]["balance"], 200)

    def test_transfers_clear_the_book(self):
        r = settle(3, [dict(who="阿一", what="门票", amount=500),
                       dict(who="阿二", what="住宿", amount=100),
                       dict(who="阿三", what="油费", amount=0)])
        self.assertEqual(r["total_paid"], 600)      # 0 元记录被丢弃，但人数仍是 3
        self.assertEqual(r["share"], 200)
        # 阿一 +300、阿二 -100、阿三未记账 → 一笔转账就结清
        self.assertEqual(len(r["transfers"]), 1)
        self.assertEqual(r["transfers"][0]["frm"], "阿二")
        self.assertEqual(r["transfers"][0]["to"], "阿一")
        self.assertAlmostEqual(r["transfers"][0]["amount"], 100, places=2)
        self.assertEqual(r["unrecorded"], 1)
        self.assertAlmostEqual(r["owed"], 200, places=2)

    def test_multi_payer_multi_debtor(self):
        r = settle(4, [dict(who="甲", what="车费", amount=400),
                       dict(who="乙", what="酒店", amount=200),
                       dict(who="丙", what="餐费", amount=100),
                       dict(who="丁", what="门票", amount=100)])
        self.assertEqual(r["share"], 200)
        self.assertEqual(sum(t["amount"] for t in r["transfers"]), 200)
        # 每笔转账都是正数，且不会出现「给 0 元」
        for t in r["transfers"]:
            self.assertGreater(t["amount"], 0)

    def test_ignores_invalid_amounts(self):
        rows = clean_expenses([dict(who="甲", amount=0), dict(who="乙", amount=-5),
                               dict(who="丙", amount="abc"), dict(who="丁", amount="120.5")])
        self.assertEqual([r["who"] for r in rows], ["丁"])
        self.assertEqual(rows[0]["amount"], 120.5)

    def test_people_is_clamped(self):
        self.assertEqual(normalize_people(0), 1)
        self.assertEqual(normalize_people(-3), 1)
        self.assertEqual(normalize_people("abc"), 1)
        self.assertEqual(normalize_people(999), 20)

    def test_people_above_payers_assumes_nobody_paid(self):
        """记录了 1 人的垫付、但实际 4 人同行：另外 3 人按人头补给他。"""
        r = settle(4, [dict(who="甲", what="门票", amount=400)])
        self.assertEqual(r["share"], 100)
        self.assertEqual(r["detail"][0]["balance"], 300)
        self.assertEqual(len(r["transfers"]), 0)   # 没记录付款人，无法生成「谁转给谁」
        self.assertEqual(r["unrecorded"], 3)
        self.assertEqual(r["owed"], 300)

    def test_empty_book(self):
        r = settle(2, [])
        self.assertEqual(r["total_paid"], 0)
        self.assertEqual(r["share"], 0)
        self.assertEqual(r["detail"], [])

    def test_group_cost(self):
        self.assertEqual(group_cost(980, 3)["group_total"], 2940)
        self.assertEqual(group_cost(980, 0)["people"], 1)      # 人数非法按 1 人算


class SplitPageTest(support.TempStoreCase, unittest.TestCase):
    """页面级：记账 → 结算显示 → 删除，且非主人不能记账。"""

    def setUp(self):
        super().setUp()
        self.client = support.make_client()
        self.token, _ = support.build_plan(self.client, people="2")

    def test_owner_records_and_settles(self):
        self.client.post("/trip/%s/expense" % self.token,
                         data=dict(action="add", who="小林", what="门票", amount="240"))
        html = self.client.get("/trip/%s?edit=1" % self.token).get_data(as_text=True)
        self.assertIn("费用分担", html)
        self.assertIn("小林", html)
        self.assertIn("应收回", html)        # 2 人 240 元，垫付方应收回 120

    def test_delete_entry(self):
        self.client.post("/trip/%s/expense" % self.token,
                         data=dict(action="add", who="小林", what="门票", amount="240"))
        token_result = store_load(self.token)
        rid = token_result["expenses"][0]["id"]
        self.client.post("/trip/%s/expense" % self.token, data=dict(action="del", id=rid))
        self.assertEqual(store_load(self.token).get("expenses"), [])

    def test_non_owner_cannot_record(self):
        other = support.make_client()
        resp = other.post("/trip/%s/expense" % self.token,
                          data=dict(action="add", who="路人", what="门票", amount="99"),
                          follow_redirects=True)
        self.assertIn("只有行程主人", resp.get_data(as_text=True))
        self.assertEqual(store_load(self.token).get("expenses") or [], [])


def store_load(token):
    from support import store
    return store.load_plan(token)


if __name__ == "__main__":
    unittest.main()
