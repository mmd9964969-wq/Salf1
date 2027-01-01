import asyncio
import unittest
from types import SimpleNamespace

from channel_clock import (
    BOUNDARY_WINDOW_SECONDS,
    MIN_INTERVAL_SECONDS,
    boundary_wait_seconds,
    apply_title,
    can_edit_channel,
    due,
    is_broadcast_channel,
    is_own_clock_title,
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

    def test_stale_clock_only_title_is_not_external(self):
        # RedSpiralEye regression: live title advanced past the stored
        # last_title, then the external guard froze it forever because
        # "- 𝟷𝟸:𝟸𝟿" strips to "" instead of the stored base "O".
        self.assertTrue(is_own_clock_title(
            "- 𝟷𝟸:𝟸𝟿", "- 𝟷𝟸:𝟸𝟸", "- 𝟷𝟾:𝟸𝟾", "O",
            mode="only", template_only="- {TIME}"))
        self.assertFalse(is_own_clock_title(
            "اسم دستی تازه", "- 𝟷𝟸:𝟸𝟸", "- 𝟷𝟾:𝟸𝟾", "O",
            mode="only", template_only="- {TIME}"))
        self.assertFalse(is_own_clock_title(
            "- 𝟷𝟸:𝟸𝟿", "- 𝟷𝟸:𝟸𝟸", "- 𝟷𝟾:𝟸𝟾", "O",
            mode="beside", template_only="- {TIME}"))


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

    def test_late_phase_reanchors_to_minute_boundary(self):
        # An edit at :47 must not repeat at :47 every minute (title a
        # minute behind most of the time); it waits for :00.
        self.assertEqual(boundary_wait_seconds(47.0), 13.0)
        self.assertEqual(boundary_wait_seconds(0.5), 0.0)
        self.assertEqual(
            boundary_wait_seconds(float(BOUNDARY_WINDOW_SECONDS)), 0.0)
        self.assertEqual(
            due("A | 16:22", 0, 0, "A | 16:23", 3600,
                now_epoch=47.0), "boundary")
        self.assertEqual(
            due("A | 16:22", 0, 0, "A | 16:23", 3600,
                now_epoch=60.5), "apply")

    def test_boundary_edit_reanchors_after_late_window_edit(self):
        # Previous edit landed at :08 (window end); the next minute
        # boundary is only 52s later and must still edit on time.
        self.assertEqual(
            due("A | 16:22", 1148, 0, "A | 16:23", 1200,
                now_epoch=1200.0), "apply")
        # But a much shorter gap inside the window stays blocked.
        self.assertEqual(
            due("A | 16:22", 1170, 0, "A | 16:23", 1200,
                now_epoch=1200.0), "cadence")

    def test_force_bypasses_boundary_window(self):
        self.assertEqual(
            due("A | 16:22", 0, 0, "A | 16:23", 3600,
                force=True, now_epoch=47.0), "apply")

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


class FullSettingsTests(unittest.TestCase):
    def test_new_commands(self):
        from channel_clock import parse_command as pc
        self.assertEqual(pc("ساعت کانال قبل از اسم"), "before")
        self.assertEqual(pc("ساعت کانال بعد از اسم"), "after")
        self.assertEqual(pc("ساعت کانال پیش‌نمایش"), "preview")
        self.assertEqual(pc("ساعت کانال اعمال فوری"), "apply")
        self.assertEqual(pc("ساعت کانال حذف"), "delete")

    def test_position_and_separator_render(self):
        self.assertEqual(
            render_channel_title("فروهر", "23:59", "beside",
                                 position="before"),
            "23:59 | فروهر")
        self.assertEqual(
            render_channel_title("فروهر", "23:59", "beside",
                                 separator="·", spaces=False),
            "فروهر·23:59")
        self.assertEqual(strip_clock_suffix("23:59 | فروهر"), "فروهر")

    def test_inherit_section_and_custom(self):
        from channel_clock import resolve_settings
        clock = {"timezone": "Asia/Tehran", "city": "Tehran",
                 "format": "24_seconds", "digits": "latin",
                 "separator": ":", "font": "bold",
                 "channel_clock": {"font": "digital"}}
        eff = resolve_settings(clock, {"mode": "only"})
        self.assertEqual(eff["timezone"], "Asia/Tehran")
        self.assertEqual(eff["font"], "digital")
        self.assertEqual(eff["mode"], "only")
        entry = {"mode": "beside", "custom_enabled": True,
                 "custom": {"font": "minimal", "timezone": "Europe/London"}}
        eff = resolve_settings(clock, entry)
        self.assertEqual(eff["font"], "minimal")
        self.assertEqual(eff["timezone"], "Europe/London")
        entry["custom_enabled"] = False
        eff = resolve_settings(clock, entry)
        self.assertEqual(eff["font"], "digital")
        self.assertEqual(entry["custom"]["font"], "minimal")

    def test_template_validation_and_render(self):
        from channel_clock import (normalize_template, render_template,
                                   resolve_settings, validate_template)
        self.assertFalse(validate_template("", "beside")[0])
        self.assertFalse(validate_template("{TIME} {NOPE}", "only")[0])
        # "- {TIME}" beside the name is a valid fragment: the base
        # name is prepended instead of rejecting the variable.
        self.assertTrue(validate_template("- {TIME}", "beside")[0])
        self.assertEqual(normalize_template("- {TIME}", "beside"),
                         "{BASE_NAME} - {TIME}")
        self.assertEqual(
            render_template(normalize_template("- {TIME}", "beside"),
                            {"{TIME}": "00:23"}, "فروهر"),
            "فروهر - 00:23")
        # A stored fragment expands through resolve_settings too.
        clock = {"channel_clock": {
            "template_custom": True, "template_beside": "- {TIME}"}}
        self.assertEqual(resolve_settings(clock)["template_beside"],
                         "{BASE_NAME} - {TIME}")
        self.assertFalse(validate_template("{BASE_NAME} {TIME}", "only")[0])
        self.assertTrue(validate_template("{BASE_NAME} | {TIME}", "beside")[0])
        title = render_template(
            "{BASE_NAME} | {TIME} {CITY}",
            {"{TIME}": "23:59", "{CITY}": "Tehran"}, "ا" * 300)
        self.assertLessEqual(len(title), 255)
        self.assertTrue(title.endswith("| 23:59 Tehran"))

    def test_schedule_overnight_and_days(self):
        from datetime import datetime
        from channel_clock import schedule_active, validate_schedule
        cfg = {"schedule_enabled": True, "schedule_start": "18:00",
               "schedule_end": "00:00", "schedule_days": [0]}
        # 2026-12-28 is a Monday.
        self.assertTrue(schedule_active(cfg, datetime(2026, 12, 28, 23, 0)))
        self.assertTrue(schedule_active(cfg, datetime(2026, 12, 29, 0, 0)))
        self.assertFalse(schedule_active(cfg, datetime(2026, 12, 28, 12, 0)))
        self.assertFalse(schedule_active(cfg, datetime(2026, 12, 29, 23, 0)))
        self.assertFalse(validate_schedule("08:00", "08:00")[0])
        self.assertTrue(validate_schedule("18:00", "00:00")[0])

    def test_normalize_preserves_custom_stats_and_flags(self):
        entries = normalize_channels([{
            "id": 7, "base_title": "الف", "enabled": True,
            "position": "before", "custom_enabled": True,
            "custom": {"font": "bold", "junk": 1},
            "stats": {"success": 3}, "pending_delete": True,
            "last_title": "23:59 | الف"}])
        self.assertEqual(entries[0]["position"], "before")
        self.assertEqual(entries[0]["custom"], {"font": "bold"})
        self.assertEqual(entries[0]["stats"]["success"], 3)
        self.assertTrue(entries[0]["pending_delete"])

    def test_profile_export_import_no_channels_in_profile(self):
        from channel_clock import (export_settings, import_settings,
                                   profile_snapshot)
        snap = profile_snapshot({"font": "bold", "profiles": [{"name": "x"}]})
        self.assertNotIn("profiles", snap)
        self.assertNotIn("channels", snap)
        data = export_settings({"font": "bold"},
                               [{"id": 5, "base_title": "الف"}])
        self.assertEqual(data["channels"][0]["id"], 5)
        imported = import_settings(data)
        self.assertEqual(imported["font"], "bold")
        self.assertIsNone(import_settings("junk"))


class DetectionTests(unittest.TestCase):
    """Regression: channels were never detected.

    In a broadcast channel the outgoing post sender is the channel
    (-100<id>), and the panel only listed channels registered by an
    in-channel command, so the list stayed empty.
    """

    def channel(self, **kw):
        base = dict(id=1234567890, title="فروهر", broadcast=True,
                    megagroup=False, gigagroup=False, creator=True,
                    admin_rights=None, access_hash=42)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_in_channel_sender_is_the_channel_not_the_user(self):
        from channel_clock import own_command_sender_ok
        # Outgoing channel post: sender = marked channel id.
        self.assertTrue(own_command_sender_ok(
            -1001234567890, -1001234567890, 9286109307))
        self.assertTrue(own_command_sender_ok(
            -1001234567890, 1234567890, 9286109307))
        self.assertTrue(own_command_sender_ok(9286109307, -1001, 9286109307))
        self.assertTrue(own_command_sender_ok(None, -1001, 9286109307))
        # Somebody else in another chat is not the owner command.
        self.assertFalse(own_command_sender_ok(555, -1001234567890, 9286109307))
        self.assertFalse(own_command_sender_ok(
            -100999, -1001234567890, 9286109307))

    def test_rename_service_message_ids_only_our_title(self):
        from channel_clock import rename_service_message_ids

        class MessageActionChatEditTitle:
            def __init__(self, title):
                self.title = title

        def service(msg_id, title):
            return SimpleNamespace(
                id=msg_id, action=MessageActionChatEditTitle(title))

        updates = SimpleNamespace(updates=[
            SimpleNamespace(message=service(10, "فروهر | 00:18")),
            SimpleNamespace(message=service(11, "اسم دستی")),
            SimpleNamespace(message=SimpleNamespace(id=12, action=None)),
        ])
        # Only the clock rename we just made is deleted.
        self.assertEqual(
            rename_service_message_ids(updates, "فروهر | 00:18"), [10])
        self.assertEqual(rename_service_message_ids(updates), [10, 11])
        self.assertEqual(rename_service_message_ids(None, "x"), [])
        # Fallback scan shape: plain list of recent messages.
        self.assertEqual(
            rename_service_message_ids(
                [service(20, "فروهر | 00:19")], "فروهر | 00:19"), [20])

    def test_discovery_only_editable_broadcast_disabled(self):
        from channel_clock import discovered_channel_entry
        entry = discovered_channel_entry(self.channel(title="فروهر | 16:22"))
        self.assertEqual(entry["id"], 1234567890)
        self.assertEqual(entry["base_title"], "فروهر")
        self.assertFalse(entry["enabled"])
        self.assertEqual(entry["access_hash"], 42)
        # Admin with change-info counts; plain member / megagroup not.
        self.assertIsNotNone(discovered_channel_entry(self.channel(
            creator=False,
            admin_rights=SimpleNamespace(change_info=True))))
        self.assertIsNone(discovered_channel_entry(self.channel(
            creator=False, admin_rights=None)))
        self.assertIsNone(discovered_channel_entry(
            self.channel(megagroup=True, broadcast=True)))

    def test_merge_keeps_existing_settings(self):
        from channel_clock import merge_discovered_channels
        existing = [{"id": 1, "base_title": "الف", "enabled": True,
                     "mode": "only"}]
        merged = merge_discovered_channels(existing, [
            {"id": 1, "base_title": "دیگر", "access_hash": 7},
            {"id": 2, "base_title": "ب", "enabled": False},
        ])
        self.assertEqual([e["id"] for e in merged], [1, 2])
        self.assertTrue(merged[0]["enabled"])
        self.assertEqual(merged[0]["mode"], "only")
        self.assertEqual(merged[0]["base_title"], "الف")
        self.assertEqual(merged[0]["access_hash"], 7)
        self.assertFalse(merged[1]["enabled"])
