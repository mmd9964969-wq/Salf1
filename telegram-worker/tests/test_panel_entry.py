import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from panel_entry import (
    bind_markup,
    bind_rich_button_data,
    extract_rich_buttons,
    inline_panel_result,
    is_inline_panel_query,
    is_panel_start_payload,
    parse_bound_callback,
    plain_html_text,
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
            "panel_account", "panel_self", "self_features",
            "download_media", "music_search", "clock",
            "manage", "referral", "shop", "support", "channel",
            "panel_close",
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


    def test_inline_query_opens_panel(self):
        for query in ("", "panel", "پنل", "/panel", " Panel "):
            self.assertTrue(is_inline_panel_query(query), query)
        self.assertFalse(is_inline_panel_query("shop"))

    def test_inline_result_is_the_menu_bound_to_owner(self):
        result = inline_panel_result(123, "<h2>پنل</h2>", unified_panel_markup())
        self.assertEqual(result["type"], "article")
        self.assertEqual(
            result["input_message_content"]["rich_message"]["html"],
            "<h2>پنل</h2>",
        )
        callbacks = [
            button["callback_data"]
            for row in result["reply_markup"]["inline_keyboard"]
            for button in row
        ]
        self.assertIn("ip:123:panel_account", callbacks)
        self.assertIn("ip:123:manage", callbacks)
        for callback in callbacks:
            self.assertLessEqual(len(callback.encode()), 64)
            owner, inner = parse_bound_callback(callback)
            self.assertEqual(owner, 123)
            self.assertNotIn("ip:", inner)
        # Original markup is not mutated.
        plain = unified_panel_markup()
        bind_markup(plain, 123)
        self.assertEqual(
            plain["inline_keyboard"][0][0]["callback_data"], "panel_account"
        )

    def test_inline_result_plain_fallback_is_same_menu(self):
        result = inline_panel_result(
            123, "<h2>پنل</h2>", unified_panel_markup(),
            plain_html="<b>پنل سلف</b>",
        )
        content = result["input_message_content"]
        self.assertEqual(content["message_text"], "<b>پنل سلف</b>")
        self.assertEqual(content["parse_mode"], "HTML")

    def test_rich_buttons_bind_and_extract(self):
        text = (
            '<tg-button-row align="center">'
            '<tg-button type="callback_data" data="panel_self">› تنظیمات</tg-button>'
            '<tg-button type="callback_data" data="home">‹ بازگشت</tg-button>'
            "</tg-button-row>"
        )
        bound = bind_rich_button_data(text, 123)
        self.assertIn('data="ip:123:panel_self"', bound)
        self.assertIn('data="ip:123:home"', bound)
        markup = extract_rich_buttons(text)
        self.assertEqual(
            [b["callback_data"] for b in markup["inline_keyboard"][0]],
            ["panel_self", "home"],
        )
        self.assertNotIn("tg-button", plain_html_text(text))

    def test_plain_html_text_keeps_panel_content(self):
        text = plain_html_text(
            "<b>Sᴀʟғ1</b>\n\nنام : جواد\n[[RICH_DIVIDER]]\n◈ دسترسی"
        )
        self.assertIn("<b>Sᴀʟғ1</b>", text)
        self.assertIn("نام : جواد", text)
        self.assertNotIn("RICH_DIVIDER", text)


if __name__ == "__main__":
    unittest.main()
