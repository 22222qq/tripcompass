# -*- coding: utf-8 -*-
"""持久化与日历导出：原子写、token 校验、偏好同意、.ics 结构。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from support import agent, store  # noqa: E402


def sample_result():
    return dict(
        meta=dict(dest="晋中", days=2, start_date="2026-12-05"),
        owner="a" * 32,
        plans=[dict(name="方案A", estimate=dict(total=900), days=[
            dict(day=1, spots=[dict(name="平遥古城", ticket_desc="¥125", duration_hours=3,
                                    transport="步行", food="平遥牛肉", hotel="¥300",
                                    history="", spot_type="古镇")]),
            dict(day=2, spots=[]),
        ])],
    )


class StoreTest(support.TempStoreCase, unittest.TestCase):
    def test_roundtrip(self):
        token = store.new_token()
        store.save_plan(token, sample_result())
        loaded = store.load_plan(token)
        self.assertEqual(loaded["meta"]["dest"], "晋中")
        self.assertEqual(loaded["owner"], "a" * 32)

    def test_overwrite_keeps_token_and_has_no_temp_file(self):
        token = store.new_token()
        store.save_plan(token, sample_result())
        data = sample_result()
        data["meta"]["dest"] = "大同"
        store.save_plan(token, data)          # 同一 token 覆盖（采纳变更后分享链接不变）
        self.assertEqual(store.load_plan(token)["meta"]["dest"], "大同")
        leftovers = [f for f in os.listdir(store.PLAN_DIR) if not f.endswith(".json")]
        self.assertEqual(leftovers, [], "原子写不应残留 .tmp")

    def test_bad_token_rejected(self):
        for bad in ("", "../etc/passwd", "a/b", "trip.json"):
            with self.subTest(token=bad):
                self.assertIsNone(store.load_plan(bad))

    def test_missing_token(self):
        self.assertIsNone(store.load_plan(store.new_token()))

    def test_broken_json_returns_none(self):
        token = store.new_token()
        store.save_plan(token, sample_result())
        with open(os.path.join(store.PLAN_DIR, token + ".json"), "w", encoding="utf-8") as f:
            f.write("{broken")
        self.assertIsNone(store.load_plan(token))


class PrefsTest(support.TempStoreCase, unittest.TestCase):
    def test_requires_consent(self):
        self.assertIsNone(store.get_prefs("b" * 32))

    def test_save_and_read(self):
        uid = "b" * 32
        store.save_prefs(uid, dict(prefs=["古镇", "人文", "山水", "多余"], pace="轻松",
                                   companions=["父母"]))
        got = store.get_prefs(uid)
        self.assertEqual(got["prefs"], ["古镇", "人文", "山水"][:3])
        self.assertEqual(len(got["prefs"]), 3, "偏好最多保存 3 项")
        self.assertTrue(got["consent"])
        self.assertEqual(got["companions"], ["父母"])

    def test_delete(self):
        uid = "c" * 32
        store.save_prefs(uid, dict(prefs=["人文"]))
        store.delete_prefs(uid)
        self.assertIsNone(store.get_prefs(uid))

    def test_unknown_uid(self):
        self.assertIsNone(store.get_prefs("d" * 32))
        self.assertIsNone(store.get_prefs(""))


class IcsTest(unittest.TestCase):
    def setUp(self):
        self.ics = agent.build_ics(sample_result(), 0, "tok123")

    def test_structure(self):
        self.assertTrue(self.ics.startswith("BEGIN:VCALENDAR"))
        self.assertTrue(self.ics.rstrip().endswith("END:VCALENDAR"))
        self.assertIn("\r\n", self.ics, "日历规范要求 CRLF 换行")
        self.assertEqual(self.ics.count("BEGIN:VEVENT"), 2)   # 1 个景点 + 1 个休整日
        self.assertIn("tok123-0-0@travel-compass", self.ics)

    def test_rest_day(self):
        self.assertIn("自由休整", self.ics)

    def test_alarm(self):
        self.assertIn("TRIGGER:-PT30M", self.ics)

    def test_escape(self):
        result = sample_result()
        result["plans"][0]["days"][0]["spots"][0]["name"] = "平遥古城, 日昇昌; 票号"
        ics = agent.build_ics(result, 0, "tok")
        self.assertIn("平遥古城\\, 日昇昌\\; 票号", ics)

    def test_missing_spot_fields_use_defaults(self):
        result = sample_result()
        result["plans"][0]["days"][0]["spots"] = [dict(name="只有名字")]
        ics = agent.build_ics(result, 0, "tok")
        self.assertIn("只有名字", ics)
        self.assertIn("DTEND:", ics)


if __name__ == "__main__":
    unittest.main(verbosity=2)
