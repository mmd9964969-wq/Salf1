import unittest
from types import SimpleNamespace

from runtime_guards import (
    classify_chat_type,
    clock_destination_keys,
    clock_runtime_blocker,
    apply_clock_font,
    is_message_not_modified,
    is_standby_role,
    railway_standby_reason,
)


class ChatTypeTests(unittest.TestCase):
    def event(self, *, private=False, group=False, channel=False, megagroup=False, gigagroup=False, broadcast=False):
        return SimpleNamespace(
            is_private=private,
            is_group=group,
            is_channel=channel,
            chat=SimpleNamespace(
                megagroup=megagroup,
                gigagroup=gigagroup,
                broadcast=broadcast,
            ),
        )

    def test_private_chat_is_private(self):
        self.assertEqual(classify_chat_type(self.event(private=True)), "pm")

    def test_megagroup_marked_as_both_channel_and_group_is_group(self):
        self.assertEqual(classify_chat_type(self.event(group=True, channel=True, megagroup=True)), "group")

    def test_megagroup_entity_fallback_is_group(self):
        self.assertEqual(classify_chat_type(self.event(channel=True, megagroup=True)), "group")

    def test_gigagroup_entity_fallback_is_group(self):
        self.assertEqual(classify_chat_type(self.event(channel=True, gigagroup=True)), "group")

    def test_broadcast_channel_is_not_group(self):
        self.assertEqual(classify_chat_type(self.event(channel=True, broadcast=True)), "channel")

    def test_unknown_chat_is_other(self):
        self.assertEqual(classify_chat_type(self.event()), "other")


class ClockFontTests(unittest.TestCase):
    def test_sans_serif_bold_matches_requested_sample(self):
        self.assertEqual(apply_clock_font("16:22", "sans_bold"), "𝟭𝟲:𝟮𝟮")

    def test_existing_font_styles_remain_available(self):
        self.assertEqual(apply_clock_font("16:22", "bold"), "𝟏𝟔:𝟐𝟐")
        self.assertEqual(apply_clock_font("16:22", "simple"), "16:22")

    def test_font_mapping_preserves_non_digit_characters(self):
        self.assertEqual(apply_clock_font("16·22 PM", "sans_bold"), "𝟭𝟲·𝟮𝟮 PM")


class TelegramEditResponseTests(unittest.TestCase):
    def test_message_not_modified_is_a_successful_noop(self):
        self.assertTrue(is_message_not_modified({
            "ok": False,
            "error_code": 400,
            "description": "Bad Request: message is not modified",
        }))

    def test_other_edit_errors_are_not_suppressed(self):
        self.assertFalse(is_message_not_modified({
            "ok": False,
            "error_code": 400,
            "description": "Bad Request: message to edit not found",
        }))
        self.assertFalse(is_message_not_modified({
            "ok": False,
            "error_code": 403,
            "description": "Forbidden",
        }))


class ClockRuntimeGuardTests(unittest.TestCase):
    def test_destination_keys_exclude_unimplemented_profile_photo(self):
        self.assertEqual(
            clock_destination_keys({
                "destination_name": True,
                "destination_bio": False,
                "destination_last_name": True,
                "destination_profile": True,
            }),
            ("destination_name", "destination_last_name"),
        )

    def test_clock_requires_connected_account_and_client(self):
        config = {"destination_name": True}
        self.assertEqual(
            clock_runtime_blocker(
                config,
                account_connected=False,
                salf_enabled=True,
                client_connected=True,
            ),
            "account_disconnected",
        )
        self.assertEqual(
            clock_runtime_blocker(
                config,
                account_connected=True,
                salf_enabled=True,
                client_connected=False,
            ),
            "account_disconnected",
        )

    def test_clock_requires_salf_enabled(self):
        self.assertEqual(
            clock_runtime_blocker(
                {"destination_name": True},
                account_connected=True,
                salf_enabled=False,
                client_connected=True,
            ),
            "salf_disabled",
        )

    def test_clock_requires_a_live_destination(self):
        self.assertEqual(
            clock_runtime_blocker(
                {"destination_profile": True},
                account_connected=True,
                salf_enabled=True,
                client_connected=True,
            ),
            "destination_missing",
        )

    def test_clock_is_ready_with_one_live_destination(self):
        self.assertIsNone(
            clock_runtime_blocker(
                {"destination_bio": True},
                account_connected=True,
                salf_enabled=True,
                client_connected=True,
            )
        )


class StandbyRoleTests(unittest.TestCase):
    def test_standby_roles_never_touch_telegram(self):
        for role in ("standby", "STANDBY", " dry-run ", "dry_run", "off", "none"):
            self.assertTrue(is_standby_role(role), role)

    def test_live_roles_are_not_standby(self):
        for role in ("all", "bot", "billing", "", None, "primary"):
            self.assertFalse(is_standby_role(role), role)


class RailwayStandbyTests(unittest.TestCase):
    def test_railway_deployment_is_forced_standby(self):
        for key in (
            "RAILWAY_ENVIRONMENT_ID",
            "RAILWAY_SERVICE_ID",
            "RAILWAY_PROJECT_ID",
            "RAILWAY_DEPLOYMENT_ID",
        ):
            self.assertEqual(
                railway_standby_reason({key: "abc"}), "railway_blocked", key
            )

    def test_non_railway_host_is_not_blocked(self):
        self.assertIsNone(railway_standby_reason({}))
        self.assertIsNone(railway_standby_reason({"RAILWAY_SERVICE_ID": "  "}))
        self.assertIsNone(railway_standby_reason(None))

    def test_explicit_opt_in_allows_railway_primary(self):
        env = {"RAILWAY_SERVICE_ID": "abc", "SALF1_ALLOW_RAILWAY": "1"}
        self.assertIsNone(railway_standby_reason(env))


if __name__ == "__main__":
    unittest.main()
