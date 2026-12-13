# -*- coding: utf-8 -*-
"""订单台账的纯函数测试：金额口径、非法输入、边界。"""

import unittest

from tripcompass.orders import MAX_ORDERS, clean_row, normalize, order_summary


class TestCleanRow(unittest.TestCase):
    def test_rejects_row_without_name(self):
        self.assertIsNone(clean_row(dict(kind="ticket", name="  ", amount=100)))

    def test_rejects_non_dict(self):
        self.assertIsNone(clean_row("不是字典"))
        self.assertIsNone(clean_row(None))

    def test_unknown_kind_falls_back_to_other(self):
        row = clean_row(dict(kind="机票", name="测试", amount=10))
        self.assertEqual(row["kind"], "other")
        self.assertEqual(row["kind_text"], "其他")

    def test_unknown_status_falls_back_to_booked(self):
        row = clean_row(dict(kind="ticket", name="测试", status="奇怪状态"))
        self.assertEqual(row["status"], "booked")

    def test_negative_amount_clamped_to_zero(self):
        row = clean_row(dict(kind="ticket", name="测试", amount=-50))
        self.assertEqual(row["amount"], 0.0)

    def test_bad_amount_text_becomes_zero(self):
        row = clean_row(dict(kind="ticket", name="测试", amount="八块"))
        self.assertEqual(row["amount"], 0.0)

    def test_truncates_long_fields(self):
        row = clean_row(dict(kind="ticket", name="名" * 100, code="单" * 100))
        self.assertLessEqual(len(row["name"]), 30)
        self.assertLessEqual(len(row["code"]), 40)


class TestNormalize(unittest.TestCase):
    def test_drops_invalid_and_fills_id(self):
        rows = normalize([
            dict(kind="ticket", name="云冈石窟"),
            dict(kind="ticket", name=""),
            dict(kind="hotel", name="大同酒店"),
        ])
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["id"] for r in rows))

    def test_caps_at_max(self):
        rows = normalize([dict(kind="ticket", name=f"票{i}") for i in range(MAX_ORDERS + 15)])
        self.assertEqual(len(rows), MAX_ORDERS)

    def test_empty_input(self):
        self.assertEqual(normalize(None), [])
        self.assertEqual(normalize([]), [])


class TestOrderSummary(unittest.TestCase):
    def rows(self):
        return normalize([
            dict(kind="ticket", name="云冈石窟门票", amount=120, status="booked"),
            dict(kind="hotel", name="酒店一晚", amount=320, status="used"),
            dict(kind="transport", name="高铁票", amount=150, status="refunded"),
        ])

    def test_refunded_excluded_from_total(self):
        s = order_summary(self.rows(), people=1)
        self.assertEqual(s["total"], 440.0)
        self.assertEqual(s["refunded"], 1)

    def test_per_person(self):
        s = order_summary(self.rows(), people=2)
        self.assertEqual(s["per"], 220.0)

    def test_pending_counts_booked_only(self):
        s = order_summary(self.rows(), people=1)
        self.assertEqual(s["pending"], 1)

    def test_by_kind_sorted_and_summed(self):
        s = order_summary(self.rows(), people=1)
        labels = [k["label"] for k in s["by_kind"]]
        self.assertEqual(labels, ["门票", "住宿"])   # 按 KIND_ORDER 排，交通已退不算

    def test_empty_summary(self):
        s = order_summary([], people=1)
        self.assertEqual(s["total"], 0)
        self.assertEqual(s["text"], "")
        self.assertEqual(s["by_kind"], [])

    def test_people_never_zero(self):
        s = order_summary(self.rows(), people=0)
        self.assertEqual(s["per"], 440.0)


if __name__ == "__main__":
    unittest.main()
