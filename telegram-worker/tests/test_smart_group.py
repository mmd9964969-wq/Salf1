import asyncio
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import smart_group as sg


class SmartGroupTests(unittest.TestCase):
    def test_only_one_account_allowed(self):
        self.assertTrue(sg.allowed(9286109307))
        for other in (8447498391, 8247710529, 7803287370, 7828188684, 0, None):
            self.assertFalse(sg.allowed(other))
            with self.assertRaises(PermissionError):
                sg.require_allowed(other)

    def test_exact_formal_command(self):
        self.assertEqual(sg.parse_command("مدیریت هوشمند گروه"), "open")
        self.assertEqual(sg.parse_command("مدیریت هوشمند گروه گزارش"), "report")
        self.assertEqual(sg.parse_command("مدیریت هوشمند گروه صندوق"), "inbox")
        self.assertEqual(sg.parse_command("مدیریت هوشمند گروه توقف"), "stop")
        self.assertIsNone(sg.parse_command("دستور مدیریت هوشمند گروه"))
        self.assertIsNone(sg.parse_command("مدیر رشد گروه"))

    def test_classification(self):
        self.assertEqual(sg.classify_message("قیمت این محصول چنده؟"), "sales")
        self.assertEqual(sg.classify_message("از خرید ناراضی هستم و شکایت دارم"), "complaint")
        self.assertEqual(sg.classify_message("چطور این کار را انجام دهم؟"), "question")
        self.assertEqual(sg.classify_message("خفه شو احمق"), "tension")
        self.assertIsNone(sg.classify_message("امروز هوا خوب است"))

    def test_topics_and_texts(self):
        self.assertIn("بازی", sg.topic_tokens("بازی گروهی بازی خوبی است"))
        self.assertIn("بازی", sg.conversation_text("گفت‌وگوی دوستانه", ["بازی"]))
        self.assertIn("علی", sg.newcomer_text("علی", ["بازی"]))
        self.assertNotIn("قیمت", sg.inbox_reply_text("sales").split("دقیق")[0])

    def test_quiet_hours(self):
        self.assertTrue(sg.in_quiet_hours(datetime(2026, 1, 1, 2), "00:00", "07:00"))
        self.assertFalse(sg.in_quiet_hours(datetime(2026, 1, 1, 12), "00:00", "07:00"))
        self.assertTrue(sg.in_quiet_hours(datetime(2026, 1, 1, 23), "22:00", "06:00"))

    def test_unauthorized_collection_never_touches_pool(self):
        class ExplodingPool:
            def __getattr__(self, name):
                raise AssertionError("pool must not be touched")
        result = asyncio.run(sg.record_message(
            ExplodingPool(), 8447498391, -1001, 1, 2, "x", "", "قیمت چنده"))
        self.assertIsNone(result)
        result = asyncio.run(sg.record_join(
            ExplodingPool(), 7803287370, -1001, 2, "x"))
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
