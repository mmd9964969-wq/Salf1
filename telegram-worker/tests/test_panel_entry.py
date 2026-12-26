import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from panel_entry import (
    is_panel_start_payload,
    panel_bot_username,
    panel_deep_link,
    panel_redirect_markup,
    panel_redirect_text,
    unified_panel_markup,
)


class PanelEntryTest(unittest.TestCase):
    def test_redirect_names_official_bot_by_default(self):
        self.assertEqual(panel_bot_username(""), "FarvahrSelfBot")
        self.assertEqual(panel_bot_username(None), "FarvahrSelfBot")
        self.assertIn("@FarvahrSelfBot", panel_redirect_text(""))
        self.assertIn("از طریق @FarvahrSelfBot", panel_redirect_text(""))

    def test_redirect_uses_live_bot_username(self):
        self.assertEqual(panel_bot_username("@FarvahrSelfBot"), "FarvahrSelfBot")
        self.assertIn("@FarvahrSelfBot", panel_redirect_text("FarvahrSelfBot"))

    def test_deep_link_opens_panel(self):
        self.assertEqual(
            panel_deep_link(""),
            "https://t.me/FarvahrSelfBot?start=panel",
        )
        markup = panel_redirect_markup("")
        button = markup["inline_keyboard"][0][0]
        self.assertEqual(button["url"], "https://t.me/FarvahrSelfBot?start=panel")
        self.assertTrue(is_panel_start_payload("panel"))
        self.assertFalse(is_panel_start_payload("ref_123"))

    def test_main_menu_is_the_panel(self):
        markup = unified_panel_markup()
        callbacks = [
            button["callback_data"]
            for row in markup["inline_keyboard"]
            for button in row
        ]
        # Panel sections and main-menu entries on one screen.
        for expected in (
            "panel_account", "panel_self", "panel_automation",
            "panel_protection", "panel_tools", "panel_system",
            "manage", "referral", "shop", "support", "channel",
        ):
            self.assertIn(expected, callbacks)
        # It is the main menu itself: no back/home loop button.
        self.assertNotIn("home", callbacks)

    def test_unified_markup_uses_button_factory(self):
        def factory(text, callback_data, emoji_key=None):
            return {"text": text, "callback_data": callback_data, "emoji": emoji_key}

        markup = unified_panel_markup(factory)
        first = markup["inline_keyboard"][0][0]
        self.assertEqual(first["callback_data"], "panel_account")
        self.assertEqual(first["emoji"], "account")


if __name__ == "__main__":
    unittest.main()
