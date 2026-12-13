# -*- coding: utf-8 -*-
"""出发播报：阶段切片、提醒归属、日期边界、日历提醒结构、批量扫描。

这组用例守的是一条产品承诺：播报只读、不改行程，且在任何一天都能给出
「该做什么」，不会出现「今天没内容」这种空洞结果。
"""
import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from support import store  # noqa: E402

import notify  # noqa: E402
from tripcompass.digest import build_brief, pending_days  # noqa: E402
from tripcompass.ics import build_brief_ics  # noqa: E402

D0 = datetime.date(2026, 12, 5)      # 周六出发，行程两天


def make_result(start="2026-12-05", days=2):
    plan_days = [
        dict(spots=[dict(name="云冈石窟", duration_hours=2.5, ticket_price=120),
                    dict(name="华严寺", duration_hours=1.5, ticket_price=50)],
             rest=False, route_km=12),
        dict(spots=[dict(name="悬空寺", duration_hours=3, ticket_price=115)],
             rest=False, route_km=65),
    ][:days]
    return dict(
        meta=dict(origin="太原", dest="大同", start_date=start, days=days,
                  budget=1500, effective_budget=1500),
        owner="a" * 32,
        plans=[dict(key="A", name="经典全览",
                    days=plan_days,
                    estimate=dict(total=980, nights=max(days - 1, 0)),
                    alerts=[dict(id="booking", day=0, type="booking", level="info",
                                 title="3个景点需提前实名预约",
                                 detail="", impact="未预约可能无法入园", options=[]),
                            dict(id="w2", day=2, type="weather", level="warn",
                                 title="第2天有雨，1个户外景点受影响",
                                 detail="", impact="建议换室内替代",
                                 options=[dict(name="大同博物馆"), dict(name="", keep=True)])])],
        weather=[dict(icon="☀", text="晴", tmin=-6, tmax=4),
                 dict(icon="🌧", text="中雨", tmin=-2, tmax=6)],
        dates=["12月05日", "12月06日"],
        weeks=["周六", "周日"],
    )


class BriefTest(unittest.TestCase):
    def test_before_trip_shows_first_day_and_booking(self):
        b = build_brief(make_result(), on=datetime.date(2026, 12, 4))
        self.assertEqual(b["phase"], "before")
        self.assertTrue(b["ready"])
        self.assertIn("明天出发", b["text"])
        self.assertIn("云冈石窟", b["text"])            # 行前提醒也要说清第一天去哪
        self.assertIn("实名预约", b["text"])            # day=0 的全局提醒要带出来
        self.assertNotIn("悬空寺", b["text"])           # 第二天的景点不在行前提

    def test_during_trip_slices_the_right_day(self):
        b = build_brief(make_result(), on=D0 + datetime.timedelta(days=1))
        self.assertEqual(b["phase"], "during")
        self.assertEqual(b["day_no"], 2)
        self.assertIn("第 2 天", b["text"])
        self.assertIn("悬空寺", b["text"])
        self.assertIn("中雨", b["text"])
        self.assertIn("大同博物馆", b["text"])           # 备选要写进播报，用户才知道能换
        self.assertEqual(b["spots"], ["悬空寺"])

    def test_after_trip_is_not_pushed(self):
        b = build_brief(make_result(), on=D0 + datetime.timedelta(days=5))
        self.assertEqual(b["phase"], "after")
        self.assertFalse(b["ready"])

    def test_missing_date_degrades_instead_of_crashing(self):
        b = build_brief(make_result(start=""), on=D0)
        self.assertEqual(b["phase"], "unknown")
        self.assertFalse(b["ready"])

    def test_brief_never_mutates_result(self):
        result = make_result()
        before = repr(result)
        build_brief(result, on=D0)
        self.assertEqual(repr(result), before)

    def test_pending_days_window(self):
        result = make_result()
        # 默认向后看 1 天（今天 + 明天），所以站在 12-03 会看到 12-04 的行前提醒
        self.assertEqual(pending_days(result, on=datetime.date(2026, 12, 3)),
                         [datetime.date(2026, 12, 4)])
        # 只看当天时，出发前两天不发任何东西
        self.assertEqual(pending_days(result, on=datetime.date(2026, 12, 3), days_ahead=0), [])
        self.assertEqual(pending_days(result, on=datetime.date(2026, 12, 4), days_ahead=0),
                         [datetime.date(2026, 12, 4)])
        self.assertEqual(pending_days(result, on=D0), [D0, D0 + datetime.timedelta(days=1)])
        self.assertEqual(pending_days(result, on=D0 + datetime.timedelta(days=2)), [])  # 已结束


class BriefIcsTest(unittest.TestCase):
    def test_ics_has_one_alarm_event_per_remaining_day(self):
        ics = build_brief_ics(make_result(), "abc123", on=D0)
        self.assertEqual(ics.count("BEGIN:VEVENT"), 2)
        self.assertEqual(ics.count("BEGIN:VALARM"), 2)
        self.assertIn("DTSTART:20261205T073000", ics)
        self.assertIn("TRIGGER:-PT5M", ics)
        self.assertTrue(ics.startswith("BEGIN:VCALENDAR"))
        self.assertTrue(ics.rstrip().endswith("END:VCALENDAR"))

    def test_ics_skips_finished_trip(self):
        ics = build_brief_ics(make_result(), "abc123", on=D0 + datetime.timedelta(days=9))
        self.assertEqual(ics.count("BEGIN:VEVENT"), 0)


class NotifyScanTest(support.TempStoreCase, unittest.TestCase):
    def test_scan_and_write_out(self):
        token = store.new_token()
        store.save_plan(token, make_result())
        items = notify.collect(D0, days_ahead=0)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0][0], token)

        out = os.path.join(self._tmp, "outbox")
        paths = notify.write_out(items, out)
        self.assertTrue(any(p.endswith(".txt") for p in paths))
        self.assertTrue(any(p.endswith(".ics") for p in paths))
        with open([p for p in paths if p.endswith(".txt")][0], encoding="utf-8") as f:
            self.assertIn("当日播报", f.read())

    def test_scan_ignores_broken_archive(self):
        store.save_plan(store.new_token(), make_result())
        with open(os.path.join(store.PLAN_DIR, "broken.json"), "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(len(notify.collect(D0, days_ahead=0)), 1)

    def test_cli_dry_run_exit_code(self):
        store.save_plan(store.new_token(), make_result())
        self.assertEqual(notify.main(["--date", "2026-12-05"]), 0)
        self.assertEqual(notify.main(["--date", "not-a-date"]), 2)


class BriefRouteTest(support.TempStoreCase, unittest.TestCase):
    """页面级冒烟：播报页与播报日历必须能打开，且不依赖大模型/天气。"""

    def setUp(self):
        super().setUp()
        self.client = support.make_client()
        # 相对日期：固定写死 2026-12-05 会让这组用例在 12-06 之后全部变成
        # 「已结束」，断言就依赖了运行当天。改成明天，任何一天跑都是行前阶段。
        start = datetime.date.today() + datetime.timedelta(days=1)
        self.token, _ = support.build_plan(self.client, start_date=start.isoformat())

    def test_brief_page_renders(self):
        resp = self.client.get("/trip/%s/brief" % self.token)
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("briefText", html)
        self.assertIn("不会改动你的行程", html)

    def test_brief_ics_downloads(self):
        resp = self.client.get("/trip/%s/brief.ics" % self.token)
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("BEGIN:VCALENDAR", body)
        self.assertIn("text/calendar", resp.headers["Content-Type"])

    def test_unknown_token_redirects_home(self):
        resp = self.client.get("/trip/deadbeef/brief", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)


class BriefBookingTest(unittest.TestCase):
    """播报要能读到预约回填状态：约完了就别再天天催，没约就点名催。"""

    def _result(self, bookings=None):
        r = make_result()
        r["plans"][0]["days"][0]["spots"][0]["ticket_desc"] = "¥120（需提前实名预约）"
        if bookings is not None:
            r["bookings"] = bookings
        return r

    def test_before_lists_pending_bookings(self):
        b = build_brief(self._result(), on=datetime.date(2026, 12, 4))
        self.assertIn("待预约 1 个", b["text"])
        self.assertIn("云冈石窟", b["text"])

    def test_before_stops_nagging_when_done(self):
        b = build_brief(self._result({"云冈石窟": dict(state="booked")}),
                        on=datetime.date(2026, 12, 4))
        self.assertIn("预约已全部处理", b["text"])
        self.assertNotIn("待预约", b["text"])

    def test_during_mentions_today_pending(self):
        b = build_brief(self._result(), on=D0)
        self.assertIn("还没标记「已预约」", b["text"])

    def test_during_silent_when_booked(self):
        b = build_brief(self._result({"云冈石窟": dict(state="booked")}), on=D0)
        self.assertNotIn("还没标记", b["text"])

    def test_no_booking_spots_no_extra_line(self):
        b = build_brief(make_result(), on=datetime.date(2026, 12, 4))
        self.assertNotIn("待预约", b["text"])
        self.assertNotIn("预约已全部处理", b["text"])


if __name__ == "__main__":
    unittest.main()
