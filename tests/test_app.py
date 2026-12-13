# -*- coding: utf-8 -*-
"""Web 层：路由可访问、只有行程主人能改、分享链接只读、接口校验。

权限这块曾经出过问题（分享链接的人也能替换景点），所以单独钉死。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402


class PublicPagesTest(support.TempStoreCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.client = support.make_client()

    def test_pages_render(self):
        for path in ("/", "/planner", "/food", "/products", "/routes", "/spots"):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 200, path)
                self.assertGreater(len(resp.data), 1000, path)

    def test_security_headers(self):
        resp = self.client.get("/")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "SAMEORIGIN")

    def test_anonymous_uid_cookie(self):
        resp = self.client.get("/")
        cookie = resp.headers.get("Set-Cookie", "")
        self.assertIn("tc_uid=", cookie)
        self.assertIn("HttpOnly", cookie)


class IntentApiTest(support.TempStoreCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.client = support.make_client()

    def test_parse_ok(self):
        resp = self.client.post("/api/intent", json=dict(text="周末从太原去平遥玩两天，预算1500"))
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["intent"]["dest"], "晋中")
        self.assertEqual(data["intent"]["days"], 2)

    def test_too_short(self):
        resp = self.client.post("/api/intent", json=dict(text="大同"))
        self.assertFalse(resp.get_json()["ok"])

    def test_fairy_endpoint(self):
        resp = self.client.post("/api/fairy", json=dict(message="平遥古城门票多少"))
        data = resp.get_json()
        self.assertIn("reply", data)
        self.assertTrue(data["reply"])


class OwnerPermissionTest(support.TempStoreCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.client = support.make_client()

    def test_plan_then_owner_can_edit(self):
        token, resp = support.build_plan(self.client)
        self.assertTrue(token, "生成行程后应重定向到 /trip/<token>")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("edit=1", resp.headers["Location"])

        html = self.client.get("/trip/%s?edit=1" % token).get_data(as_text=True)
        self.assertIn("可编辑", html)
        self.assertIn(token, html)

    def test_other_visitor_is_readonly(self):
        token, _ = support.build_plan(self.client)
        other = support.make_client()
        html = other.get("/trip/%s?edit=1" % token).get_data(as_text=True)
        self.assertIn("只读分享", html)
        self.assertNotIn("可编辑 · 任何替换都需你确认", html)

    def test_other_visitor_cannot_apply(self):
        token, _ = support.build_plan(self.client)
        other = support.make_client()
        resp = other.post("/trip/%s/apply" % token,
                          data=dict(plan_index="0", action="keep", alert_id="w1"),
                          follow_redirects=True)
        body = resp.get_data(as_text=True)
        self.assertIn("只有行程主人可以修改", body)

    def test_owner_can_dismiss_alert(self):
        """主人处理提醒后，该条提醒应从方案里消失并记入变更日志。"""
        import store
        token, _ = support.build_plan(self.client)
        result = store.load_plan(token)
        plan = result["plans"][0]
        plan.setdefault("alerts", []).append(dict(
            id="w1", title="第1天有雨", day=1, affected=[], options=[],
            level="warn", text="测试提醒"))
        store.save_plan(token, result)

        self.client.post("/trip/%s/apply" % token,
                         data=dict(plan_index="0", action="keep", alert_id="w1"))
        after = store.load_plan(token)
        self.assertNotIn("w1", [a["id"] for a in after["plans"][0].get("alerts", [])])
        self.assertIn("w1", after.get("dismissed", []))
        self.assertTrue(after.get("changes"))

    def test_missing_plan_redirects(self):
        resp = self.client.get("/trip/notexisttoken")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/", resp.headers["Location"])

    def test_calendar_download(self):
        token, _ = support.build_plan(self.client)
        resp = self.client.get("/trip/%s/calendar.ics" % token)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/calendar", resp.headers["Content-Type"])
        self.assertIn("attachment", resp.headers["Content-Disposition"])
        self.assertIn(b"BEGIN:VCALENDAR", resp.data)


class FormValidationTest(support.TempStoreCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.client = support.make_client()

    def _post(self, **over):
        data = dict(origin="太原", dest="晋中", start_date="2026-12-05",
                    days="2", budget="1500")
        data.update(over)
        return self.client.post("/plan", data=data)

    def test_missing_dest(self):
        resp = self._post(dest="")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/planner", resp.headers["Location"])

    def test_bad_date(self):
        self.assertEqual(self._post(start_date="2026-13-40").status_code, 302)

    def test_days_out_of_range(self):
        self.assertEqual(self._post(days="9").status_code, 302)
        self.assertEqual(self._post(days="0").status_code, 302)

    def test_zero_budget(self):
        self.assertEqual(self._post(budget="0").status_code, 302)

    def test_non_shanxi_dest_returns_to_planner(self):
        resp = self._post(dest="杭州")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/planner", resp.headers["Location"])


class AskAndPrefsTest(support.TempStoreCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.client = support.make_client()

    def test_ask_without_plan(self):
        resp = self.client.post("/ask", json=dict(question="第三天累不累"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("过期", resp.get_json()["answer"])

    def test_ask_after_plan(self):
        support.build_plan(self.client)
        resp = self.client.post("/ask", json=dict(question="第二天几点出发合适"))
        data = resp.get_json()
        self.assertTrue(data["answer"])
        self.assertIn(data["source"], ("规则兜底", "提示"))

    def test_prefs_requires_consent(self):
        resp = self.client.post("/api/prefs", json=dict(prefs=["人文"]))
        self.assertEqual(resp.status_code, 400)

    def test_prefs_saved(self):
        resp = self.client.post("/api/prefs",
                                json=dict(prefs=["人文", "古镇", "乱填"], pace="轻松",
                                          companions=["父母"], consent=True))
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["saved"]["prefs"], ["人文", "古镇"])

    def test_memory_clear(self):
        self.client.post("/api/prefs", json=dict(prefs=["人文"], consent=True))
        resp = self.client.post("/memory/clear")
        self.assertEqual(resp.status_code, 302)


if __name__ == "__main__":
    unittest.main(verbosity=2)
