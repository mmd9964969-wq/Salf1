import unittest

from reaction_manager import (
    is_manager_command,
    normalize_command,
    parse_manual_command,
    validate_emojis,
)


class ReactionCommandTests(unittest.TestCase):
    def test_manager_command_aliases(self):
        for value in ("ری‌اکشن", "ری اکشن", "ریاکشن"):
            with self.subTest(value=value):
                self.assertTrue(is_manager_command(value))

    def test_manual_set_aliases_with_emoji(self):
        for value in (
            "تنظیم ری‌اکشن 🫀",
            "تنظیم ری اکشن 🫀",
            "تنظیم ریاکشن 🫀",
        ):
            with self.subTest(value=value):
                self.assertEqual(parse_manual_command(value), ("set", "🫀"))

    def test_manual_set_aliases_without_emoji(self):
        for value in (
            "تنظیم ری‌اکشن",
            "تنظیم ری اکشن",
            "تنظیم ریاکشن",
        ):
            with self.subTest(value=value):
                self.assertEqual(parse_manual_command(value), ("set", None))

    def test_manual_delete_aliases(self):
        for value in (
            "حذف ری‌اکشن",
            "حذف ری اکشن",
            "حذف ریاکشن",
        ):
            with self.subTest(value=value):
                self.assertEqual(parse_manual_command(value), ("delete", None))

    def test_normalization_preserves_emoji_and_unifies_spacing(self):
        self.assertEqual(
            normalize_command("تنظیم ری‌اکشن 🫀"),
            normalize_command("تنظیم ریاکشن🫀"),
        )

    def test_reaction_count_and_deduplication(self):
        self.assertEqual(validate_emojis(["🫀", "❤️", "🫀"]), ["🫀", "❤️"])
        with self.assertRaises(ValueError):
            validate_emojis(["🫀", "❤️", "🔥", "😂"])

    def test_unsupported_emoji_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_emojis(["🧪"])


if __name__ == "__main__":
    unittest.main()
