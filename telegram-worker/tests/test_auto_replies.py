import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auto_replies import (
    USER_COOLDOWN_SECONDS,
    normalize_auto_reply_text,
    validate_auto_reply_rule,
    matches_auto_reply,
)


class AutoReplyNormalizationTests(unittest.TestCase):
    def test_persian_arabic_character_variants(self):
        self.assertEqual(normalize_auto_reply_text("سلام كَيْفَك"), "سلام کیفک")

    def test_whitespace_and_zwnj(self):
        self.assertEqual(normalize_auto_reply_text("  سلام\u200c   خوبی؟  "), "سلام خوبی؟")

    def test_casefold(self):
        self.assertEqual(normalize_auto_reply_text("HELLO"), "hello")


class AutoReplyMatchingTests(unittest.TestCase):
    def test_contains_matches_sentence(self):
        self.assertTrue(matches_auto_reply("سلام", "سلام، حالت خوبه؟", "contains"))

    def test_exact_rejects_longer_sentence(self):
        self.assertFalse(matches_auto_reply("سلام", "سلام، حالت خوبه؟", "exact"))

    def test_exact_matches_after_normalization(self):
        self.assertTrue(matches_auto_reply("سلام كَيْفَك", "سلام کیفک", "exact"))

    def test_contains_matches_standalone_word_after_punctuation(self):
        self.assertTrue(matches_auto_reply("سلام", "خب، سلام! خوبی؟", "contains"))

    def test_contains_does_not_match_inside_persian_word(self):
        self.assertFalse(matches_auto_reply("سلام", "سلامتیت داری گل", "contains"))

    def test_contains_does_not_match_persian_suffix(self):
        self.assertFalse(matches_auto_reply("سلام", "سلامی", "contains"))

    def test_contains_does_not_match_when_attached_to_digits(self):
        self.assertFalse(matches_auto_reply("سلام", "سلام123", "contains"))

    def test_contains_matches_whole_multiword_phrase(self):
        self.assertTrue(matches_auto_reply("حال خوبی", "سلام، حال خوبی داری؟", "contains"))
        self.assertFalse(matches_auto_reply("حال خوبی", "این حال خوبیه", "contains"))


class AutoReplyUserCooldownTests(unittest.TestCase):
    def test_user_cooldown_is_five_hours(self):
        self.assertEqual(USER_COOLDOWN_SECONDS, 5 * 60 * 60)


class AutoReplyValidationTests(unittest.TestCase):
    def test_default_mode_and_cooldown(self):
        trigger, response, mode, cooldown = validate_auto_reply_rule("سلام", "سلام، خوبی؟")
        self.assertEqual((trigger, response, mode, cooldown), ("سلام", "سلام، خوبی؟", "contains", 30))

    def test_reject_empty_trigger(self):
        with self.assertRaises(ValueError):
            validate_auto_reply_rule(" ", "پاسخ")

    def test_reject_empty_response(self):
        with self.assertRaises(ValueError):
            validate_auto_reply_rule("سلام", " ")

    def test_reject_invalid_mode(self):
        with self.assertRaises(ValueError):
            validate_auto_reply_rule("سلام", "پاسخ", "regex")

    def test_cooldown_is_clamped(self):
        self.assertEqual(validate_auto_reply_rule("سلام", "پاسخ", cooldown_seconds=1)[3], 5)


if __name__ == "__main__":
    unittest.main()
