"""Panel quality standard tests.

Covers period only menu punctuation, the FarvahrBot rich template,
glass button colors, formal names, dead main menu buttons and the
short panel caches.
"""

import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
from panel_entry import extract_rich_buttons, strip_rich_buttons, unified_panel_markup
from panel_text import clean_button_label, clean_panel_text

BAD_PUNCT = "،؛؟!«»"


def visible(html_text):
    text = re.sub(r"<[^>]+>", " ", html_text)
    return text


def test_clean_panel_text_period_only():
    source = (
        "<b>Sᴀʟғ1 · پنل</b>\n\n"
        "نام : جواد\n\n"
        "سلف روشن است؛ تنظیمات در حالت «خاموش» هم مدیریت می‌شوند، "
        "حتی وقتی روشن نیست! ادامه می‌دهید؟"
    )
    cleaned = clean_panel_text(source)
    for mark in BAD_PUNCT:
        assert mark not in cleaned
    assert "نام : جواد" in cleaned


def test_clean_panel_text_protects_technical():
    source = (
        "ساعت 12:30 و حجم 24.5 MB و {first_name} و @FarvahrSelfBot "
        "و <code>دانلود https://x.com/a/status/1</code>"
    )
    cleaned = clean_panel_text(source)
    assert "12:30" in cleaned
    assert "24.5 MB" in cleaned
    assert "{first_name}" in cleaned
    assert "@FarvahrSelfBot" in cleaned
    assert "https://x.com/a/status/1" in cleaned


def test_clean_button_label():
    assert clean_button_label("› شاپ جم: ویژه!") == "› شاپ جم ویژه"
    assert clean_button_label("‹ بازگشت") == "‹ بازگشت"


def test_rich_template_like_farvahrbot():
    page = (
        "<b>Sᴀʟғ1 · پنل سلف</b>\n\n"
        "نام : جواد\nسلف : روشن\n\n"
        "[[RICH_DIVIDER]]\n\n"
        "<blockquote>سلف روشن است.</blockquote>\n\n"
        + main.rich_button_row(
            main.rich_button("‹ بازگشت", "panel", "primary"),
            main.rich_button("› بستن پنل", "panel_close", "primary"),
        )
    )
    rich = main.rich_message_html(page)
    assert '<h2 align="center">Sᴀʟғ1 پنل سلف</h2>' in rich
    assert "&nbsp;" not in rich
    assert "<b>مشخصات</b>" in rich and "<b>مقدار</b>" in rich
    assert '<td align="right"><b>نام</b></td>' in rich
    assert '<td align="center"><b>جواد</b></td>' in rich
    assert "<hr/>" in rich
    assert "<blockquote>سلف روشن است.</blockquote>" in rich
    for mark in BAD_PUNCT:
        assert mark not in visible(rich)


def test_rich_render_cache():
    page = "<b>Sᴀʟғ1 · تست</b>\n\nمتن نمونه."
    first = main.rich_message_html(page)
    second = main.rich_message_html(page)
    assert first == second
    assert page in main._rich_render_cache


def test_glass_button_colors_and_formal_names():
    markup = {"inline_keyboard": [[
        {"text": "‹ بازگشت", "callback_data": "panel"},
        {"text": "› بستن پنل", "callback_data": "panel_close"},
        {"text": "› شاپ جم", "callback_data": "shop"},
        {"text": "› غیرفعال کردن", "callback_data": "off"},
        {"text": "› فعال کردن", "callback_data": "on"},
        {"text": "› حذف پیام", "callback_data": "delete_reply"},
    ]]}
    buttons = main.normalize_markup(markup)["inline_keyboard"][0]
    by_text = {b["text"]: b for b in buttons}
    # Close renders left and back right.
    assert buttons[0]["text"] == "› بستن پنل"
    assert buttons[-1]["text"] == "‹ بازگشت"
    assert by_text["‹ بازگشت"]["style"] == "primary"
    assert by_text["› بستن پنل"]["style"] == "primary"
    assert by_text["› خرید جم"]["callback_data"] == "shop"
    assert by_text["› غیرفعال کردن"]["style"] == "danger"
    assert by_text["› فعال کردن"]["style"] == "success"
    assert "style" not in by_text["› حذف پیام"]


def test_extract_rich_buttons_keeps_style():
    text = main.rich_button_row(
        main.rich_button("‹ بازگشت", "panel", "primary"),
        main.rich_button("› بستن پنل", "panel_close", "primary"),
    )
    markup = extract_rich_buttons(text)
    row = markup["inline_keyboard"][0]
    assert [b["callback_data"] for b in row] == ["panel", "panel_close"]
    assert all(b["style"] == "primary" for b in row)


def test_main_menu_no_dead_buttons():
    markup = unified_panel_markup()
    callbacks = [
        b["callback_data"]
        for row in markup["inline_keyboard"] for b in row
    ]
    assert "panel_close" in callbacks
    assert "panel_automation" not in callbacks
    assert "panel_protection" not in callbacks
    assert "panel_tools" not in callbacks
    assert "panel_system" not in callbacks
    labels = [
        b["text"] for row in markup["inline_keyboard"] for b in row
    ]
    # Array order renders left to right. Visual RTL order is
    # تنظیمات سلف and حساب من, then مدیریت سلف and پشتیبانی,
    # then کانال فروهر سلف and خرید جم, then بستن پنل.
    assert labels == [
        "› حساب من", "› تنظیمات سلف", "› پشتیبانی", "› مدیریت سلف",
        "› خرید جم", "› کانال فروهر سلف", "› راهنما", "› بستن پنل",
    ]
    assert not any("پرشین" in label for label in labels)


def test_no_persian_brand_in_panel_sources():
    root = Path(__file__).resolve().parents[1]
    for name in ["main.py", "panel_entry.py", "panel_text.py"]:
        source = (root / name).read_text(encoding="utf-8")
        assert "پرشین" not in source, name


def test_panel_pages_period_only_and_parallel():
    class Row(dict):
        def __getitem__(self, key):
            return self.get(key)

    row = Row(first_name="جواد", salf_enabled=True, unlimited=True,
              tron_balance=0, account_connected=True,
              trial_expires_at=None)

    async def fake_row(cid):
        return row

    async def fake_health(cid, force=False):
        return {"account_connected": True, "bot_presence": "present",
                "state": "healthy", "username": "Jawati"}

    async def fake_clock(uid):
        return {"enabled": True}

    async def fake_presence(uid):
        return {"online_enabled": True, "activity_enabled": False}

    async def fake_par(cid):
        return {"enabled": False}

    async def fake_owner(cid, username=None):
        return True

    saved = (main.db_user_cached, main.account_health_snapshot,
             main.clock_get_settings, main.presence_get_settings,
             main._par_settings, main.is_owner_account)
    main.db_user_cached = fake_row
    main.account_health_snapshot = fake_health
    main.clock_get_settings = fake_clock
    main.presence_get_settings = fake_presence
    main._par_settings = fake_par
    main.is_owner_account = fake_owner
    try:
        async def run():
            return await asyncio.gather(
                main.salf_panel_text(1),
                main.salf_settings_text(1),
                main.self_features_text(1),
                main.mini_manage_text(1),
            )
        pages = asyncio.run(run())
    finally:
        (main.db_user_cached, main.account_health_snapshot,
         main.clock_get_settings, main.presence_get_settings,
         main._par_settings, main.is_owner_account) = saved
    for page in pages:
        rich = main.rich_message_html(page)
        for mark in BAD_PUNCT:
            assert mark not in visible(rich)
    assert "قابلیت‌های سلف" in pages[2]
    assert "‹ بازگشت" in pages[2]
    feature_rows = main.normalize_markup(
        extract_rich_buttons(pages[2]))["inline_keyboard"]
    assert all(len(row) >= 2 for row in feature_rows)
    feature_labels = [b["text"] for row in feature_rows for b in row]
    assert "› بازی‌های تلگرام" in feature_labels
    assert [b["text"] for b in feature_rows[-1]] == [
        "› بستن پنل", "‹ بازگشت"]


def test_rapid_callback_answers_immediate():
    answers = []

    async def fake_answer(callback_id, text=None, show_alert=False):
        answers.append(callback_id)
        return {"ok": True}

    async def fake_edit(chat_id, message_id, text, markup=None, **kw):
        await asyncio.sleep(0.05)
        return {"ok": True}

    saved = (main.bot_answer_callback, main.bot_edit,
             main.salf_panel_text, main._prefetch_panel_pages)
    main.bot_answer_callback = fake_answer
    main.bot_edit = fake_edit

    async def fake_panel(user_id):
        return "<b>Sᴀʟғ1 · پنل سلف</b>"

    async def fake_prefetch(user_id):
        return None

    main.salf_panel_text = fake_panel
    main._prefetch_panel_pages = fake_prefetch
    try:
        async def run():
            await asyncio.gather(*[
                main.process_callback({
                    "id": str(i),
                    "from": {"id": 1},
                    "message": {"chat": {"id": 1}, "message_id": 2},
                    "data": "panel",
                })
                for i in range(5)
            ])
            await asyncio.sleep(0.1)
        asyncio.run(run())
    finally:
        (main.bot_answer_callback, main.bot_edit,
         main.salf_panel_text, main._prefetch_panel_pages) = saved
    assert len(answers) == 5


def test_no_in_text_buttons_on_panel_pages():
    page = (
        "<b>Sᴀʟғ1 · قابلیت‌های سلف</b>\n\n"
        "ساعت پروفایل : روشن\n\n"
        + main.rich_button_row(
            main.rich_button("‹ بازگشت", "panel", "primary"),
            main.rich_button("› بستن پنل", "panel_close", "primary"),
        )
    )
    stripped = strip_rich_buttons(page)
    assert "tg-button" not in stripped
    assert "ساعت پروفایل : روشن" in stripped
    markup = extract_rich_buttons(page)
    assert markup["inline_keyboard"][0][0]["callback_data"] == "panel"


def test_back_right_close_left_everywhere():
    markup = main.normalize_markup({"inline_keyboard": [[
        {"text": "‹ بازگشت", "callback_data": "panel"},
        {"text": "› بستن پنل", "callback_data": "panel_close"},
    ]]})
    row = markup["inline_keyboard"][0]
    # First array item renders on the left.
    assert "بستن پنل" in row[0]["text"]
    assert "بازگشت" in row[1]["text"]


def test_capability_pages_farvahrbot_template():
    titles = ["وضعیت حضور", "ساعت پروفایل", "پاسخ خودکار پیام خصوصی",
              "دانلود رسانه", "جستجوی آهنگ", "خوشامدگویی گروه"]
    for title in titles:
        page = main.capability_page(
            title, "توضیح کوتاه این قابلیت اینجاست.",
            [("وضعیت", "روشن"), ("مصرف", "1 جم در دقیقه")],
            "از دکمه‌های زیر تنظیم کنید.",
            buttons=[main.rich_button_row(
                main.rich_button("‹ بازگشت", "self_features", "primary"),
                main.rich_button("› بستن پنل", "panel_close", "primary"))])
        markup = extract_rich_buttons(page)
        stripped = strip_rich_buttons(page)
        assert "tg-button" not in stripped
        rich = main.rich_message_html(stripped)
        assert '<h2 align="center">Sᴀʟғ1 ' + title + '</h2>' in rich
        assert "&nbsp;" not in rich
        assert "توضیح کوتاه این قابلیت اینجاست." in rich
        assert "<b>مشخصات</b>" in rich and "<b>مقدار</b>" in rich
        assert rich.count("<hr/>") >= 2
        assert "<blockquote>از دکمه‌های زیر تنظیم کنید.</blockquote>" in rich
        for mark in BAD_PUNCT + "۰۱۲۳۴۵۶۷۸۹":
            assert mark not in visible(rich)
        row = main.normalize_markup(markup)["inline_keyboard"][0]
        # Array order is left to right. Close stays left and back right.
        assert [b["text"] for b in row] == ["› بستن پنل", "‹ بازگشت"]


def test_normalize_adds_close_left_of_back():
    markup = {"inline_keyboard": [[
        {"text": "‹ بازگشت", "callback_data": "account_status"}]]}
    row = main.normalize_markup(markup)["inline_keyboard"][0]
    assert [b["text"] for b in row] == ["› بستن پنل", "‹ بازگشت"]
    assert row[0]["callback_data"] == "panel_close"


def test_normalize_close_joins_back_row_balanced():
    markup = {"inline_keyboard": [
        [{"text": "› خاموش کردن همه", "callback_data": "a"},
         {"text": "› تگ پیام پین‌شده", "callback_data": "b"}],
        [{"text": "‹ بازگشت به گروه‌ها", "callback_data": "ma_groups:0"},
         {"text": "‹ بازگشت", "callback_data": "self_features"}],
    ]}
    rows = main.normalize_markup(markup)["inline_keyboard"]
    assert [b["text"] for b in rows[-1]] == [
        "› بستن پنل", "‹ بازگشت به گروه‌ها", "‹ بازگشت"]
    assert rows[-1][0]["callback_data"] == "panel_close"
    assert all(len(row) >= 2 for row in rows)


def test_welcome_page_alignment_and_balanced_buttons():
    async def fake_resolve(user_id, chat_id):
        return None, None, "Glory"

    async def fake_settings(pool, user_id, chat_id):
        return {"enabled": True, "welcome_enabled": True,
                "pin_enabled": False,
                "welcome_text": "{mention} سلام خوش اومدی رفیق",
                "pin_text": "یادت نره جواب بدی و لایک کنی."}

    async def fake_pinned(pool, user_id, chat_id):
        return {"link": "https://t.me/c/1/2", "tag_text": "سلام"}

    class FakeClient:
        def is_connected(self):
            return True

        async def get_entity(self, chat_id):
            raise AssertionError("group page must not look up the entity")

    saved = (main.member_automation_resolve_group,
             main.get_member_automation_settings,
             main.get_pinned_tag_settings,
             main.clients.get("1"))
    main.member_automation_resolve_group = fake_resolve
    main.get_member_automation_settings = fake_settings
    main.get_pinned_tag_settings = fake_pinned
    main.clients["1"] = FakeClient()
    main.remember_group_title(1, -1001, "Glory")
    main._member_settings_cache.pop((1, -1001), None)
    main._pinned_settings_cache.pop((1, -1001), None)
    try:
        page = asyncio.run(main.member_automation_group_view(1, -1001))
    finally:
        (main.member_automation_resolve_group,
         main.get_member_automation_settings,
         main.get_pinned_tag_settings) = saved[:3]
        if saved[3] is None:
            main.clients.pop("1", None)
        else:
            main.clients["1"] = saved[3]
        main._member_settings_cache.pop((1, -1001), None)
        main._pinned_settings_cache.pop((1, -1001), None)
    markup = main.normalize_markup(extract_rich_buttons(page))
    rows = markup["inline_keyboard"]
    # No button balloons alone. Close left and back right on last row.
    assert all(len(row) >= 2 for row in rows)
    assert [b["text"] for b in rows[-1]] == [
        "› بستن پنل", "‹ بازگشت به گروه‌ها", "‹ بازگشت"]
    stripped = strip_rich_buttons(page)
    assert "tg-button" not in stripped
    rich = main.rich_message_html(stripped)
    assert '<h2 align="center">Sᴀʟғ1 خوشامدگویی گروه</h2>' in rich
    assert "&nbsp;" not in rich
    assert "متن خوشامدگویی" in rich and "متن یادآوری پیام پین‌شده" in rich
    assert "روی گروه‌های دیگر اثر ندارد" in rich
    for mark in BAD_PUNCT:
        assert mark not in visible(rich)


def test_pin_tag_input_confirms_in_main_panel():
    calls = []

    async def fake_apply(user_id, state, text):
        calls.append(("apply", text))
        return "متن منشن ذخیره شد."

    async def fake_view(user_id, chat_id, note=""):
        return f"view:{note}"

    async def fake_edit_inline(inline_id, owner_id, view):
        calls.append(("edit_inline", inline_id, view))
        return {"ok": True}

    async def fake_send(chat_id, text):
        calls.append(("send", chat_id))
        return {"ok": True}

    saved = (main.apply_pin_tag_input, main.pinned_tag_view,
             main.bot_edit_inline, main.bot_send)
    main.apply_pin_tag_input = fake_apply
    main.pinned_tag_view = fake_view
    main.bot_edit_inline = fake_edit_inline
    main.bot_send = fake_send
    state = {"state": "member_auto_pin_tag_text", "chat_id": -1001,
             "panel_inline_message_id": "inline-1"}
    main.bot_states[7] = state
    try:
        ok = asyncio.run(main.handle_pin_tag_input(7, state, "سلام {mention}"))
    finally:
        (main.apply_pin_tag_input, main.pinned_tag_view,
         main.bot_edit_inline, main.bot_send) = saved
        main.bot_states.pop(7, None)
    assert ok
    assert ("edit_inline", "inline-1", "view:متن منشن ذخیره شد.") in calls
    assert not any(call[0] == "send" for call in calls)


def test_infinite_gems_non_owner_panel_remaining_unlimited():
    class Row(dict):
        def __getitem__(self, key):
            return self.get(key)
    from datetime import datetime, timedelta, timezone
    row = Row(first_name="hesam", salf_enabled=False, unlimited=False,
              tron_balance=9223372036854775807, account_connected=False,
              trial_expires_at=datetime.now(timezone.utc) + timedelta(minutes=18))
    async def fake_row(cid):
        return row
    async def fake_health(cid, force=False):
        return {"account_connected": False, "bot_presence": "absent",
                "state": "disconnected", "username": "Isohesam"}
    async def fake_owner(cid, username=None):
        return False
    saved = (main.db_user_cached, main.account_health_snapshot, main.is_owner_account)
    main.db_user_cached = fake_row
    main.account_health_snapshot = fake_health
    main.is_owner_account = fake_owner
    main._panel_text_cache.pop(7828188684, None)
    main.account_health_cache.pop("7828188684", None)
    try:
        page = asyncio.run(main.salf_panel_text(7828188684))
    finally:
        (main.db_user_cached, main.account_health_snapshot, main.is_owner_account) = saved
    assert "رایگان" in page
    assert "18 دقیقه" not in page
    assert page.count("∞") >= 2
    assert "تنظیمات و موجودی شما حفظ شده است" in page
