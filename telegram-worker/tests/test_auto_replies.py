import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auto_replies import (
    DEFAULT_COOLDOWN_SECONDS,
    is_auto_reply_excluded_sender,
    claim_auto_reply,
    matches_auto_reply,
    normalize_auto_reply_text,
    validate_auto_reply_rule,
)


class _AsyncContext:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeConnection:
    def __init__(self):
        self.now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        self.deliveries = set()
        self.daily_limits = {}
        self.rules = [{
            "id": 7,
            "trigger_text": "سلام",
            "trigger_normalized": "سلام",
            "response_text": "سلام، حالت خوبه؟",
            "match_mode": "contains",
            "cooldown_seconds": DEFAULT_COOLDOWN_SECONDS,
        }]

    def transaction(self):
        return _AsyncContext(self)

    async def fetch(self, query, *args):
        if "from salf1_auto_reply_rules" in query:
            _customer_id, _chat_id, normalized = args
            matches = []
            for rule in self.rules:
                trigger = rule["trigger_normalized"]
                if rule["match_mode"] == "exact":
                    matched = trigger == normalized
                else:
                    matched = trigger in normalized
                if matched:
                    matches.append(rule)
            return matches
        raise AssertionError(f"Unexpected query: {query}")

    async def fetchrow(self, query, *args):
        if "insert into salf1_auto_reply_deliveries" in query:
            customer_id, chat_id, message_id, _rule_id = args
            key = (customer_id, chat_id, message_id)
            if key in self.deliveries:
                return None
            self.deliveries.add(key)
            return {"message_id": message_id}

        if "insert into salf1_auto_reply_user_daily_limits" in query:
            customer_id, chat_id, sender_id = args
            key = (customer_id, chat_id, sender_id)
            previous = self.daily_limits.get(key)
            tehran_now = self.now.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Tehran"))
            window_start = tehran_now.replace(hour=6, minute=0, second=0, microsecond=0)
            if tehran_now < window_start:
                window_start -= timedelta(days=1)
            window_start_utc = window_start.astimezone(timezone.utc)
            if previous is not None and previous >= window_start_utc:
                return None
            self.daily_limits[key] = self.now
            return {"last_sent_at": self.now}

        raise AssertionError(f"Unexpected query: {query}")

    async def execute(self, *_args):
        return "DELETE 0"


class _FakePool:
    def __init__(self):
        self.connection = _FakeConnection()

    def acquire(self):
        return _AsyncContext(self.connection)


class AutoReplyExclusionTests(unittest.TestCase):
    def test_requested_sender_is_excluded(self):
        self.assertTrue(is_auto_reply_excluded_sender(8820154161))
        self.assertTrue(is_auto_reply_excluded_sender("8820154161"))

    def test_other_senders_are_not_excluded(self):
        self.assertFalse(is_auto_reply_excluded_sender(123456789))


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

    def test_contains_requires_a_complete_persian_word(self):
        self.assertTrue(matches_auto_reply("سلام", "سلام، حالت خوبه؟", "contains"))
        self.assertTrue(matches_auto_reply("سلام", "امروز سلام دوست من", "contains"))
        self.assertFalse(matches_auto_reply("سلام", "سلامتیت", "contains"))
        self.assertFalse(matches_auto_reply("سلام", "سلامی", "contains"))
        self.assertFalse(matches_auto_reply("سلام", "خوشسلام", "contains"))


class AutoReplyValidationTests(unittest.TestCase):
    def test_default_cooldown_is_one_day(self):
        self.assertEqual(DEFAULT_COOLDOWN_SECONDS, 24 * 60 * 60)
        self.assertEqual(
            validate_auto_reply_rule("سلام", "سلام، خوبی؟")[3],
            DEFAULT_COOLDOWN_SECONDS,
        )

    def test_legacy_rolling_value_is_upgraded_to_one_day(self):
        self.assertEqual(
            validate_auto_reply_rule("سلام", "پاسخ", cooldown_seconds=3600)[3],
            DEFAULT_COOLDOWN_SECONDS,
        )

    def test_reject_empty_trigger(self):
        with self.assertRaises(ValueError):
            validate_auto_reply_rule(" ", "پاسخ")

    def test_reject_empty_response(self):
        with self.assertRaises(ValueError):
            validate_auto_reply_rule("سلام", " ")

    def test_reject_invalid_mode(self):
        with self.assertRaises(ValueError):
            validate_auto_reply_rule("سلام", "پاسخ", "regex")


class AutoReplyCooldownTests(unittest.IsolatedAsyncioTestCase):
    async def test_auto_reply_matches_salutation_but_not_similar_words(self):
        pool = _FakePool()
        for message_id, text in enumerate(("سلامتیت", "سلامی", "خوشسلام"), start=1):
            result = await claim_auto_reply(pool, 1, -100, 101, message_id, text)
            self.assertIsNone(result, text)

        valid = await claim_auto_reply(pool, 1, -100, 101, 10, "سلام، حالت خوبه؟")
        self.assertEqual(valid["response_text"], "سلام، حالت خوبه؟")

    async def test_daily_limit_is_independent_for_each_group_member(self):
        pool = _FakePool()
        now = pool.connection.now

        first = await claim_auto_reply(pool, 1, -100, 101, 1, "سلام")
        self.assertEqual(first["response_text"], "سلام، حالت خوبه؟")

        pool.connection.now = now + timedelta(hours=4)
        same_user_early = await claim_auto_reply(pool, 1, -100, 101, 2, "سلام")
        self.assertIsNone(same_user_early)

        other_user = await claim_auto_reply(pool, 1, -100, 202, 3, "سلام")
        self.assertEqual(other_user["response_text"], "سلام، حالت خوبه؟")

        pool.connection.now = now + timedelta(hours=10)
        same_user_before_six_am = await claim_auto_reply(pool, 1, -100, 101, 4, "سلام")
        self.assertIsNone(same_user_before_six_am)

        # 06:00 Tehran is 02:30 UTC in winter.
        pool.connection.now = datetime(2026, 1, 2, 2, 30, tzinfo=timezone.utc)
        same_user_next_daily_window = await claim_auto_reply(pool, 1, -100, 101, 5, "سلام")
        self.assertEqual(same_user_next_daily_window["response_text"], "سلام، حالت خوبه؟")


    async def test_daily_limit_is_shared_across_rules_in_the_same_group(self):
        pool = _FakePool()
        pool.connection.rules.append({
            "id": 8,
            "trigger_text": "درود",
            "trigger_normalized": "درود",
            "response_text": "وقت بخیر",
            "match_mode": "contains",
            "cooldown_seconds": DEFAULT_COOLDOWN_SECONDS,
        })
        first = await claim_auto_reply(pool, 1, -100, 101, 1, "سلام")
        self.assertEqual(first["response_text"], "سلام، حالت خوبه؟")
        second_rule_same_user = await claim_auto_reply(pool, 1, -100, 101, 2, "درود")
        self.assertIsNone(second_rule_same_user)
        other_user = await claim_auto_reply(pool, 1, -100, 202, 3, "درود")
        self.assertEqual(other_user["response_text"], "وقت بخیر")

    async def test_duplicate_telegram_message_is_never_replied_to_twice(self):
        pool = _FakePool()
        first = await claim_auto_reply(pool, 1, -100, 101, 99, "سلام")
        self.assertIsNotNone(first)

        pool.connection.now += timedelta(hours=6)
        duplicate = await claim_auto_reply(pool, 1, -100, 101, 99, "سلام")
        self.assertIsNone(duplicate)


if __name__ == "__main__":
    unittest.main()
