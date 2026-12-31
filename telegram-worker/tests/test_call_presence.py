import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from call_presence import CallPresenceController, format_duration


class CallPresenceControllerTests(unittest.TestCase):

    def test_format_duration_uses_persian_units(self):
        self.assertEqual(format_duration(0), "کمتر از یک دقیقه")
        self.assertEqual(format_duration(125), "۲ دقیقه و ۵ ثانیه")
        self.assertEqual(format_duration(3661), "۱ ساعت و ۱ دقیقه")
        self.assertEqual(format_duration(90061), "۱ روز و ۱ ساعت و ۱ دقیقه")
        self.assertEqual(format_duration(48 * 3600), "۲ روز")
        self.assertEqual(format_duration(60 * 3600), "۲ روز و ۱۲ ساعت")
        self.assertEqual(format_duration(5 * 86400), "۵ روز")
        self.assertEqual(format_duration(7 * 86400), "۷ روز")

    def test_waiting_status_has_persian_label(self):
        self.assertIn("تماس صوتی", CallPresenceController.status_label("waiting"))

    def test_unknown_status_uses_safe_fallback(self):
        self.assertEqual(
            CallPresenceController.status_label("unexpected"),
            "در حال بررسی",
        )

    def test_call_discovery_retry_is_aligned_with_poll_cycle(self):
        self.assertLess(
            CallPresenceController.NO_CALL_RETRY_SECONDS,
            CallPresenceController.POLL_SECONDS,
        )

    def test_retry_backoff_is_bounded_and_exponential(self):
        self.assertEqual(CallPresenceController.next_backoff(0), 2.0)
        self.assertEqual(CallPresenceController.next_backoff(1), 4.0)
        self.assertEqual(CallPresenceController.next_backoff(2), 8.0)
        self.assertEqual(CallPresenceController.next_backoff(99), 60.0)


if __name__ == "__main__":
    unittest.main()
