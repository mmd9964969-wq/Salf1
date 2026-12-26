import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import animations as anim


class CatalogTests(unittest.TestCase):
    def test_catalog_complete(self):
        self.assertEqual(len(anim.CATEGORIES), 20)
        self.assertEqual(len(anim.ITEMS), 191)
        static = [i for i in anim.ITEMS if not i["kind"]]
        self.assertTrue(all(i["frames"] for i in static))
        self.assertTrue(all(f.strip() for i in static for f in i["frames"]))
        commands = [anim.normalize_command(i["command"]) for i in static]
        self.assertEqual(len(commands), len(set(commands)))

    def test_default_speed_slightly_slow(self):
        self.assertEqual(anim.DEFAULT_SPEED_MS, 800)
        self.assertEqual(anim.default_settings()["speed_ms"], 800)

    def test_ready_animations(self):
        for command, first, last in [
            ("انیمیشن عشق", "🤍", "❤️ LOVE ❤️"),
            ("انیمیشن حیوانات", "🐱", "🐼"),
            ("انیمیشن Love", "L", "❤️ LOVE ❤️"),
            ("انیمیشن خشم", "🙂", "🤬"),
            ("انیمیشن شلیک", "🔫", "🎯"),
            ("انیمیشن دوستت دارم", "دوست", "❤️ دوستت دارم ❤️"),
        ]:
            action, payload = anim.parse_command(command)
            self.assertEqual(action, "run", command)
            self.assertEqual(payload["frames"][0], first, command)
            self.assertEqual(payload["frames"][-1], last, command)

    def test_builders(self):
        cases = {
            "انیمیشن متن سلام": "سلام",
            "انیمیشن نام ستایش": "✨ ستایش ✨",
            "انیمیشن شمارش معکوس 3": "🎉",
            "انیمیشن شمارش 3": "3",
            "انیمیشن درصد 100": "100%",
            "انیمیشن ایموجی 🔥": "🔥🔥🔥",
            "انیمیشن باران 🔥": "🔥 🔥 🔥\n🔥 🔥 🔥\n🔥 🔥 🔥",
            "انیمیشن قلب سلام": "❤️ سلام ❤️",
            "انیمیشن تایمر 3 ثانیه": "⏰ پایان",
        }
        for command, last in cases.items():
            action, payload = anim.parse_command(command)
            self.assertEqual(action, "run", command)
            self.assertEqual(payload["frames"][-1], last, command)

    def test_bare_catalog_names_not_builders(self):
        for command in ("انیمیشن باران", "انیمیشن آتش", "انیمیشن چرخش"):
            action, payload = anim.parse_command(command)
            self.assertEqual(action, "run")
            self.assertEqual(payload["kind"], "")

    def test_fixed_and_unknown(self):
        self.assertEqual(anim.parse_command("توقف انیمیشن")[0], "stop")
        self.assertEqual(anim.parse_command("فهرست انیمیشن")[0], "list")
        self.assertEqual(anim.parse_command("ساخت انیمیشن")[0], "create")
        self.assertEqual(anim.parse_command("انیمیشن ناشناخته")[0], "unknown")
        self.assertIsNone(anim.parse_command("سلام"))
        self.assertEqual(anim.parse_command("سرعت انیمیشن آرام"),
                         ("speed", 1000))
        self.assertEqual(anim.parse_command("تکرار انیمیشن 2"),
                         ("repeat", 2))

    def test_builder_validation(self):
        with self.assertRaises(ValueError):
            anim.build_frames("countdown", "99")
        with self.assertRaises(ValueError):
            anim.build_frames("text", "x" * 101)
        with self.assertRaises(ValueError):
            anim.validate_custom("عشق", ["a", "b"])
        name, frames = anim.validate_custom("رقص من", ["💃", "🕺"])
        self.assertEqual((name, frames), ("رقص من", ["💃", "🕺"]))


if __name__ == "__main__":
    unittest.main()
