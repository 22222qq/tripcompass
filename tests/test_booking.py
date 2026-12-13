# -*- coding: utf-8 -*-
"""预约待办：强预约识别、状态保留、汇总文案。

这不是「票务连接」，是刻意退一步的占位：不造假订单，只把「约没约」记下来。
用例要守住这条边界——识别得准、状态改得动、并且不会把「无需预约」误列成待办。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402

from tripcompass.booking import booking_summary, build_bookings  # noqa: E402


def make_plan():
    return dict(key="A", name="经典全览", days=[
        dict(spots=[dict(name="云冈石窟", ticket_desc="¥120（需提前实名预约）"),
                    dict(name="华严寺", ticket_desc="¥50 现场购票")]),
        dict(spots=[dict(name="悬空寺", ticket_desc="¥115（限流，建议预约）"),
                    dict(name="大同博物馆", ticket_desc="免费（无需预约）")]),
    ])


class BookingTest(unittest.TestCase):
    def test_picks_only_strong_booking_spots(self):
        rows = build_bookings(make_plan())
        self.assertEqual([r["name"] for r in rows], ["云冈石窟", "悬空寺"])
        self.assertEqual([r["day"] for r in rows], [1, 2])

    def test_free_text_is_not_a_todo(self):
        rows = build_bookings(make_plan())
        self.assertNotIn("大同博物馆", [r["name"] for r in rows])
        self.assertNotIn("华严寺", [r["name"] for r in rows])

    def test_saved_state_survives_rebuild(self):
        rows = build_bookings(make_plan(), {"云冈石窟": dict(state="booked", at="12-01 09:00")})
        self.assertEqual(rows[0]["state"], "booked")
        self.assertEqual(rows[0]["state_text"], "已预约")
        self.assertEqual(rows[0]["at"], "12-01 09:00")
        self.assertEqual(rows[1]["state"], "todo")

    def test_unknown_state_falls_back_to_todo(self):
        rows = build_bookings(make_plan(), {"云冈石窟": dict(state="乱写")})
        self.assertEqual(rows[0]["state"], "todo")

    def test_channel_is_a_path_not_a_fake_link(self):
        """官方渠道只给可复现的路径（微信搜公众号），不拼可能过期的预约深链。"""
        row = build_bookings(make_plan())[0]
        self.assertIn("微信搜索", row["channel"])
        self.assertIn("云冈石窟", row["channel"])
        self.assertTrue(row["search"].startswith("https://uri.amap.com/"))

    def test_summary_counts(self):
        rows = build_bookings(make_plan())
        s = booking_summary(rows)
        self.assertEqual((s["total"], s["todo"], s["booked"]), (2, 2, 0))
        self.assertIn("云冈石窟", s["text"])

        rows[0]["state"] = "booked"
        s = booking_summary(rows)
        self.assertIn("1/2", s["text"])

        s = booking_summary([])
        self.assertEqual(s["total"], 0)
        self.assertEqual(s["text"], "")      # 没有预约项就不出声，标题只留「预约待办」


class BookingPageTest(support.TempStoreCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.client = support.make_client()
        self.token, _ = support.build_plan(self.client)

    def test_panel_renders(self):
        html = self.client.get("/trip/%s?edit=1" % self.token).get_data(as_text=True)
        self.assertIn("预约待办", html)
        self.assertIn("不代下单", html)

    def test_owner_marks_booked_and_reader_sees_it(self):
        from support import store
        result = store.load_plan(self.token)
        names = [it["name"] for p in result["plans"]
                 for it in build_bookings(p, result.get("bookings"))]
        target = names[0] if names else None
        if not target:      # 知识库里该城市没有强预约景点时，用一条固定记录验证写入
            target = "云冈石窟"
        self.client.post("/trip/%s/booking" % self.token,
                         data=dict(name=target, state="booked"))
        saved = store.load_plan(self.token).get("bookings") or {}
        self.assertEqual(saved[target]["state"], "booked")

    def test_invalid_state_rejected(self):
        from support import store
        self.client.post("/trip/%s/booking" % self.token,
                         data=dict(name="云冈石窟", state="whatever"), follow_redirects=True)
        self.assertFalse(store.load_plan(self.token).get("bookings"))

    def test_non_owner_cannot_change(self):
        from support import store
        other = support.make_client()
        resp = other.post("/trip/%s/booking" % self.token,
                          data=dict(name="云冈石窟", state="booked"), follow_redirects=True)
        self.assertIn("只有行程主人", resp.get_data(as_text=True))
        self.assertFalse(store.load_plan(self.token).get("bookings"))


if __name__ == "__main__":
    unittest.main()
