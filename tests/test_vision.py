# -*- coding: utf-8 -*-
"""截图识别的前置校验与结果清洗测试。

这里只测纯函数，不联网：识别质量本身依赖模型，
但「不让幻觉流进结果」这一层必须是确定性的、可测的。
"""

import io
import unittest

from PIL import Image

from tripcompass.vision import MIN_SIDE, sanitize, sanity_check


def make_image(w, h, color=(255, 255, 255), png=True):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG" if png else "JPEG")
    return buf.getvalue()


class TestSanityCheck(unittest.TestCase):
    def test_rejects_tiny_icon(self):
        msg = sanity_check(make_image(1, 1))
        self.assertIsNotNone(msg)
        self.assertIn("太小", msg)

    def test_rejects_below_min_side(self):
        msg = sanity_check(make_image(MIN_SIDE - 1, 400))
        self.assertIsNotNone(msg)

    def test_rejects_flat_color_image(self):
        """这是实测踩到的坑：纯色图模型也会编出一个完整行程。"""
        msg = sanity_check(make_image(400, 300, (200, 200, 200)))
        self.assertIsNotNone(msg)
        self.assertIn("纯色", msg)

    def test_accepts_image_with_contrast(self):
        """真实截图是密集文字。这里用粗条纹模拟，缩略后仍应保留足够对比度。"""
        from PIL import ImageDraw
        im = Image.new("RGB", (400, 300), (255, 255, 255))
        d = ImageDraw.Draw(im)
        for y in range(10, 300, 30):
            d.line([(0, y), (400, y)], fill=(0, 0, 0), width=8)
        buf = io.BytesIO()
        im.save(buf, "PNG")
        self.assertIsNone(sanity_check(buf.getvalue()))

    def test_rejects_garbage_bytes(self):
        self.assertIsNotNone(sanity_check(b"not an image at all"))


class TestSanitize(unittest.TestCase):
    def test_city_outside_shanxi_is_dropped(self):
        out = sanitize(dict(dest="青岛", places=["栈桥"], days=2, budget=800, prefs=["山水"]))
        self.assertEqual(out["dest"], "")
        # 城市被丢弃后，其余字段仍保留
        self.assertEqual(out["days"], 2)

    def test_unknown_pref_is_dropped(self):
        out = sanitize(dict(dest="大同", prefs=["人文", "蹦极", "山水"]))
        self.assertEqual(out["prefs"], ["人文", "山水"])

    def test_days_and_budget_clamped(self):
        out = sanitize(dict(dest="大同", days=99, budget=10 ** 9))
        self.assertEqual(out["days"], 7)
        self.assertEqual(out["budget"], 50000)

    def test_places_capped_at_five_and_deduped(self):
        out = sanitize(dict(dest="大同", places=["A", "A", "B", "C", "D", "E", "F", "G"]))
        self.assertEqual(out["places"], ["A", "B", "C", "D", "E"])

    def test_model_says_not_travel(self):
        out = sanitize(dict(travel=False, dest="大同", places=["云冈石窟"]))
        self.assertFalse(out["travel"])
        self.assertEqual(out["dest"], "")
        self.assertEqual(out["places"], [])

    def test_travel_flag_true_when_any_field_present(self):
        self.assertTrue(sanitize(dict(dest="大同"))["travel"])
        self.assertTrue(sanitize(dict(places=["云冈石窟"]))["travel"])
        self.assertFalse(sanitize(dict(days=3))["travel"])   # 只有天数不足以判定相关

    def test_empty_input_is_safe(self):
        out = sanitize(None)
        self.assertEqual(out["dest"], "")
        self.assertEqual(out["days"], 0)
        self.assertFalse(out["travel"])


if __name__ == "__main__":
    unittest.main()
