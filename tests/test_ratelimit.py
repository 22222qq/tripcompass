# -*- coding: utf-8 -*-
"""接口限流：桶算法本身的行为 + Web 层的 429 响应。

为什么要单独钉死：
/api/fairy 与 /ask 每调一次就消耗一次大模型额度，且这个项目没有任何账号体系，
一旦上线就是"谁都能拿你的 Key 烧钱"。限流是这个风险唯一的止损手段，
所以既要测"能不能拦住"，也要测"会不会误伤正常用户"。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402

from tripcompass import ratelimit  # noqa: E402


class FakeClock(object):
    """可控时钟：不用 sleep 就能验证"等一会儿就恢复"。"""

    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class BucketTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self._orig = ratelimit.CLOCK
        ratelimit.CLOCK = self.clock
        ratelimit.reset()

    def tearDown(self):
        ratelimit.CLOCK = self._orig
        ratelimit.reset()

    def test_burst_up_to_limit_then_blocked(self):
        limit = ratelimit.RULES["fairy"]["user"][0][1]
        for i in range(limit):
            self.assertTrue(ratelimit.hit("fairy", "1.1.1.1", "u" * 32).ok, i)
        v = ratelimit.hit("fairy", "1.1.1.1", "u" * 32)
        self.assertFalse(v.ok)
        self.assertGreaterEqual(v.retry_after, 1)

    def test_refill_after_window(self):
        limit = ratelimit.RULES["fairy"]["user"][0][1]
        for _ in range(limit):
            ratelimit.hit("fairy", "1.1.1.1", "u" * 32)
        self.assertFalse(ratelimit.hit("fairy", "1.1.1.1", "u" * 32).ok)
        # 每分钟 20 次 → 3 秒补 1 个令牌
        self.clock.advance(3.1)
        self.assertTrue(ratelimit.hit("fairy", "1.1.1.1", "u" * 32).ok)

    def test_retry_after_matches_deficit(self):
        window, limit = ratelimit.RULES["plan"]["user"][0]
        for _ in range(limit):
            ratelimit.hit("plan", "2.2.2.2", "a" * 32)
        v = ratelimit.hit("plan", "2.2.2.2", "a" * 32)
        self.assertFalse(v.ok)
        # 令牌耗尽后再请求，需要补 1 个令牌 = window/limit 秒
        self.assertLessEqual(v.retry_after, window // limit + 1)
        self.assertGreaterEqual(v.retry_after, 1)

    def test_users_are_isolated(self):
        limit = ratelimit.RULES["ask"]["user"][0][1]
        for _ in range(limit):
            ratelimit.hit("ask", "3.3.3.3", "a" * 32)
        self.assertFalse(ratelimit.hit("ask", "3.3.3.3", "a" * 32).ok)
        # 同 IP 换一个浏览器（新 cookie）在个人额度内仍可用
        self.assertTrue(ratelimit.hit("ask", "3.3.3.3", "b" * 32).ok)

    def test_ip_budget_caps_cookie_rotation(self):
        """换 cookie 绕过单用户额度时，靠 IP 总额度兜底。

        这不是假想攻击：`requests.post` 不带 Session 就不保存 cookie，
        实测每次请求都会拿到新身份，用户维度直接失效。
        """
        ip_cap = ratelimit.RULES["fairy"]["ip"][0][1]
        blocked = 0
        for i in range(ip_cap + 5):
            if not ratelimit.hit("fairy", "4.4.4.4", ("%032d" % i)).ok:
                blocked += 1
        self.assertGreater(blocked, 0, "轮换 cookie 不应无限可用")
        # 换 IP 就恢复（说明是按 IP 而非全局计数）
        self.assertTrue(ratelimit.hit("fairy", "5.5.5.5", "c" * 32).ok)

    def test_hour_window_is_stricter_than_minute_budget(self):
        """每分钟卡线刷 60 次/分，一分钟后就该撞上小时额度。"""
        limit_m, window_m = ratelimit.RULES["ask"]["user"][0]
        limit_h = ratelimit.RULES["ask"]["user"][1][1]
        sent = 0
        for _ in range(10):                       # 10 分钟，每分钟打满
            for _ in range(limit_m):
                if ratelimit.hit("ask", "6.6.6.6", "d" * 32).ok:
                    sent += 1
            self.clock.advance(window_m)
        self.assertLessEqual(sent, limit_h, "小时额度没有被执行")

    def test_unknown_kind_passes(self):
        self.assertTrue(ratelimit.hit("not-a-route", "7.7.7.7", "e" * 32).ok)

    def test_bucket_table_does_not_grow_unbounded(self):
        for i in range(300):
            ratelimit.hit("intent", "10.0.%d.%d" % (i // 250, i % 250), ("%032d" % i))
        self.assertLess(ratelimit.snapshot(), 5000)


class WebLimitTest(support.TempStoreCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.client = support.make_client()

    def test_fairy_returns_429_with_retry_after(self):
        limit = ratelimit.RULES["fairy"]["user"][0][1]
        payload = {"message": "平遥古城门票多少"}
        for i in range(limit):
            resp = self.client.post("/api/fairy", json=payload)
            self.assertEqual(resp.status_code, 200, i)
        resp = self.client.post("/api/fairy", json=payload)
        self.assertEqual(resp.status_code, 429)
        body = resp.get_json()
        self.assertFalse(body["ok"])
        self.assertIn("频繁", body["error"])
        self.assertGreaterEqual(int(resp.headers.get("Retry-After", "0")), 1)

    def test_ask_returns_429(self):
        limit = ratelimit.RULES["ask"]["user"][0][1]
        for i in range(limit):
            self.assertEqual(self.client.post("/ask", json={"question": "怎么安排"}).status_code, 200, i)
        self.assertEqual(self.client.post("/ask", json={"question": "怎么安排"}).status_code, 429)

    def test_plan_form_redirects_with_flash(self):
        limit = ratelimit.RULES["plan"]["user"][0][1]
        form = dict(origin="太原", dest="晋中", start_date="2026-12-05",
                    days="2", budget="1500")
        for i in range(limit):
            resp = self.client.post("/plan", data=form)
            self.assertEqual(resp.status_code, 302, i)
            self.assertIn("/trip/", resp.headers["Location"], i)
        resp = self.client.post("/plan", data=form)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/planner"),
                        "超限后应退回规划页而不是生成行程")
        page = self.client.get("/planner")
        self.assertIn("频繁", page.get_data(as_text=True))

    def test_can_disable_by_config(self):
        import config
        limit = ratelimit.RULES["fairy"]["user"][0][1]
        config.RATE_LIMIT_ENABLED = False
        try:
            for i in range(limit + 3):
                self.assertEqual(self.client.post("/api/fairy", json={"message": "hi"}).status_code, 200, i)
        finally:
            config.RATE_LIMIT_ENABLED = True

    def test_cookie_hopping_still_capped_by_ip(self):
        """每次换一个新浏览器（新 cookie）也刷不出 IP 额度之外——
        这是没有账号体系时唯一兜得住的维度。"""
        import app as app_module
        ip_cap = ratelimit.RULES["fairy"]["ip"][0][1]
        codes = []
        for _ in range(ip_cap + 3):
            fresh = app_module.app.test_client()      # 新 client = 没有旧 cookie
            codes.append(fresh.post("/api/fairy", json={"message": "hi"}).status_code)
        self.assertEqual(codes.count(200), ip_cap)
        self.assertIn(429, codes)

    def test_xff_ignored_unless_trust_proxy(self):
        """直接暴露公网时，客户端伪造 X-Forwarded-For 不能绕过限流。"""
        import config
        limit = ratelimit.RULES["fairy"]["user"][0][1]
        self.assertFalse(config.TRUST_PROXY)
        for i in range(limit):
            self.client.post("/api/fairy", json={"message": "hi"},
                             headers={"X-Forwarded-For": "9.9.9.%d" % i})
        resp = self.client.post("/api/fairy", json={"message": "hi"},
                                headers={"X-Forwarded-For": "9.9.9.250"})
        self.assertEqual(resp.status_code, 429)


if __name__ == "__main__":
    unittest.main()
