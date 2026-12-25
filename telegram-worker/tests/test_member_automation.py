import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from member_automation import (
    DEFAULT_PIN_TEXT,
    DEFAULT_WELCOME_TEXT,
    MAX_TEMPLATE_LENGTH,
    default_member_automation_settings,
    render_member_automation_message,
    validate_member_template,
)


class MemberAutomationDefaultsTests(unittest.TestCase):
    def test_default_settings_are_safe_and_disabled(self):
        settings = default_member_automation_settings()
        self.assertFalse(settings["enabled"])
        self.assertTrue(settings["welcome_enabled"])
        self.assertFalse(settings["pin_enabled"])
        self.assertEqual(settings["welcome_text"], DEFAULT_WELCOME_TEXT)
        self.assertEqual(settings["pin_text"], DEFAULT_PIN_TEXT)


class MemberAutomationTemplateTests(unittest.TestCase):
    def setUp(self):
        self.user = SimpleNamespace(
            id=123456789,
            username="javad_test",
            first_name="Javad",
            last_name="Builder",
        )

    def test_username_mention_is_clickable_and_variables_expand(self):
        rendered = render_member_automation_message(
            "سلام {first_name} · {group_name} · {mention} · {user_id}",
            self.user,
            "گروه آزمایشی",
        )
        self.assertIn('<a href="tg://user?id=123456789">@javad_test</a>', rendered)
        self.assertIn("Javad", rendered)
        self.assertIn("گروه آزمایشی", rendered)
        self.assertIn("123456789", rendered)

    def test_missing_username_uses_user_id_mention(self):
        user = SimpleNamespace(id=987654321, username=None, first_name="کاربر")
        rendered = render_member_automation_message("خوش آمدی", user, "گروه")
        self.assertIn('<a href="tg://user?id=987654321">کاربر</a>', rendered)
        self.assertTrue(rendered.endswith("</a>"))
        self.assertIn("\n", rendered)

    def test_user_supplied_html_is_escaped(self):
        rendered = render_member_automation_message(
            "<b>متن</b> {group_name} {mention}",
            self.user,
            "<گروه>",
        )
        self.assertIn("&lt;b&gt;متن&lt;/b&gt;", rendered)
        self.assertIn("&lt;گروه&gt;", rendered)
        self.assertNotIn("<b>", rendered)

    def test_empty_and_oversized_templates_are_rejected(self):
        with self.assertRaises(ValueError):
            validate_member_template("   ")
        with self.assertRaises(ValueError):
            validate_member_template("x" * (MAX_TEMPLATE_LENGTH + 1))

    def test_invalid_user_id_is_rejected(self):
        with self.assertRaises(ValueError):
            render_member_automation_message(
                "سلام {mention}",
                SimpleNamespace(id=0, username=None, first_name="کاربر"),
                "گروه",
            )


if __name__ == "__main__":
    unittest.main()
