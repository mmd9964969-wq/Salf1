import unittest
from auto_replies import normalize_auto_reply_text, validate_auto_reply_rule


class AutoReplyNormalizationTests(unittest.TestCase):
    def test_persian_arabic_character_variants(self):
        self.assertEqual(normalize_auto_reply_text("سلام كَيْفَك"), "سلام کیفَک")

    def test_whitespace_and_zwnj(self):
        self.assertEqual(normalize_auto_reply_text("  سلام\u200c   خوبی؟  "), "سلام خوبی؟")

    def test_casefold(self):
        self.assertEqual(normalize_auto_reply_text("HELLO"), "hello")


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
