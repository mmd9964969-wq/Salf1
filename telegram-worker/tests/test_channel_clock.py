import asyncio
import unittest
from types import SimpleNamespace

from channel_clock import (
    MIN_INTERVAL_SECONDS,
    apply_title,
    can_edit_channel,
    due,
    is_broadcast_channel,
    minute_config,
    normalize_channels,
    parse_command,
    render_channel_title,
    strip_clock_suffix,
)
from runtime_guards import apply_clock_font


class CommandTests(unittest.TestCase):
    def test_commands(self):
        self.assertEqual(parse_command("ساعت کانال روشن"), "beside")
        self.assertEqual(parse_command("ساعت کانال کنار اسم"), "beside")
        self.assertEqual(parse_command("ساعت کانال فقط ساعت"), "only")
        self.assertEqual(parse_command("ساعت کانال خاموش"), "off")
        self.assertEqual(parse_command("ساعت کانال وضعیت"), "status")
        self.assertIsNone(parse_command("ساعت"))
        self.assertIsNone(parse_command("سلام ساعت کانال روشن"))


class RenderTests(unittest.TestCase):
    def test_beside_uses_existing_font(self):
        # Same font code as the profile clock: runtime_guards.apply_clock_font.
        time_text = apply_clock_font("16:22", "sans_bold")
        self.assertEqual(
            render_channel_title("فروهر", time_text, "beside"),
            "فروهر | 𝟭𝟲:𝟮𝟮",
        )

    def test_only_mode_is_just_the_clock(self):
        self.assertEqual(
            render_channel_title("فروهر", "16:22", "only"), "16:22")

    def test_long_base_truncated_clock_kept_whole(self):
        title = render_channel_title("ا" * 300, "16:22", "beside")
        self.assertLessEqual(len(title), 255)
        self.assertTrue(title.endswith(" | 16:22"))

    def test_minute_config_drops_seconds_keeps_font(self):
        cfg = minute_config({"format": "24_seconds", "font": "bold",
                             "show_seconds": True})
        self.assertEqual(cfg["format"], "24")
        self.assertFalse(cfg["show_seconds"])
        self.assertEqual(cfg["font"], "bold")


class BaseTitleTests(unittest.TestCase):
    def test_strip_existing_clock_suffix(self):
        self.assertEqual(strip_clock_suffix("فروهر | 16:22"), "فروهر")
        self.assertEqual(
            strip_clock_suffix("فروهر | " + apply_clock_font("16:22", "bold")),
            "فروهر")
        self.assertEqual(strip_clock_suffix("فروهر | ۱۶:۲۲"), "فروهر")

    def test_only_clock_title_has_unknown_base(self):
        self.assertEqual(strip_clock_suffix("16:22"), "")

    def test_plain_title_unchanged(self):
        self.assertEqual(strip_clock_suffix("فروهر بات"), "فروهر بات")


class AccessTests(unittest.TestCase):
    def channel(self, **kw):
        base = dict(broadcast=True, megagroup=False, gigagroup=False,
                    creator=False, admin_rights=None)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_broadcast_only(self):
        self.assertTrue(is_broadcast_channel(self.channel()))
        self.assertFalse(is_broadcast_channel(self.channel(megagroup=True)))
        self.assertFalse(is_broadcast_channel(self.channel(broadcast=False)))

    def test_creator_can_edit(self):
        self.assertTrue(can_edit_channel(self.channel(creator=True)))

    def test_admin_needs_change_info(self):
        self.assertTrue(can_edit_channel(self.channel(
            admin_rights=SimpleNamespace(change_info=True))))
        self.assertFalse(can_edit_channel(self.channel(
            admin_rights=SimpleNamespace(change_info=False))))
        self.assertFalse(can_edit_channel(self.channel()))


class CadenceTests(unittest.TestCase):
    def test_unchanged_title_skipped(self):
        self.assertEqual(due("A | 16:22", 0, 0, "A | 16:22", 3600),
                         "unchanged")

    def test_minimum_sixty_seconds_between_edits(self):
        self.assertEqual(MIN_INTERVAL_SECONDS, 60)
        self.assertEqual(due("A | 16:22", 100, 0, "A | 16:23", 130),
                         "cadence")
        self.assertEqual(due("A | 16:22", 100, 0, "A | 16:23", 161),
                         "apply")

    def test_flood_wait_blocks_even_forced(self):
        self.assertEqual(due("A", 0, 500, "B", 100, force=True), "flood")

    def test_force_bypasses_cadence_for_user_action(self):
        self.assertEqual(due("A | 16:22", 100, 0, "16:22", 101, force=True),
                         "apply")


class ApplyTitleTests(unittest.TestCase):
    def test_success(self):
        seen = []

        async def edit(title):
            seen.append(title)

        result = asyncio.run(apply_title(edit, "فروهر | 16:22"))
        self.assertTrue(result["ok"])
        self.assertEqual(seen, ["فروهر | 16:22"])

    def test_flood_wait_reported_with_seconds(self):
        class FloodWaitError(Exception):
            seconds = 120

        async def edit(title):
            raise FloodWaitError()

        result = asyncio.run(apply_title(edit, "x"))
        self.assertEqual(result["reason"], "flood_wait")
        self.assertEqual(result["seconds"], 120)

    def test_other_error_reported_not_hidden(self):
        async def edit(title):
            raise RuntimeError("CHAT_ADMIN_REQUIRED")

        result = asyncio.run(apply_title(edit, "x"))
        self.assertFalse(result["ok"])
        self.assertIn("CHAT_ADMIN_REQUIRED", result["error"])


class StoreTests(unittest.TestCase):
    def test_normalize_dedupes_and_defaults_off(self):
        entries = normalize_channels([
            {"id": 5, "base_title": "الف", "mode": "only", "enabled": True},
            {"id": 5, "base_title": "تکراری"},
            {"id": "bad"},
            {"id": 6},
            "junk",
        ])
        self.assertEqual([e["id"] for e in entries], [5, 6])
        self.assertFalse(entries[1]["enabled"])
        self.assertEqual(entries[1]["mode"], "beside")


if __name__ == "__main__":
    unittest.main()
