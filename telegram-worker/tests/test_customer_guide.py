import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SALF1_ROLE", "standby")

import main
from customer_guide import GUIDE_CALLBACKS, GUIDE_SECTIONS, SECTIONS
from music_search import parse_music_search_command
from panel_entry import is_guide_command_text, is_inline_guide_query, unified_panel_markup
from timed_media import parse_command as parse_timed_command


def callbacks(markup):
    return [b["callback_data"] for row in markup["inline_keyboard"] for b in row]


def test_guide_button_and_commands():
    assert "guide" not in callbacks(unified_panel_markup())
    for text in ("راهنما", " راهنما ", "guide", "/guide", "/guide@FarvahrSelfBot"):
        assert is_guide_command_text(text), text
    assert is_inline_guide_query("guide")
    assert is_inline_guide_query("guide:guide_music")
    assert parse_music_search_command("آهنگ Adele Hello") == "Adele Hello"
    assert parse_timed_command("رسانه زمان‌دار روشن") == "enable"
    assert parse_timed_command("رسانه زمان‌دار خاموش") == "disable"


def test_guide_table_poster_buttons_cover_capabilities():
    pages = [main.customer_guide_text(123)]
    pages += [main.customer_guide_section_text(cb, 123) for cb, _ in GUIDE_SECTIONS]
    joined = "\n".join(pages)
    for phrase in (
        "پنل", "سلف روشن", "اتصال حساب", "آهنگ نام آهنگ", "متن آهنگ",
        "ادامه آهنگ", "دانلود لینک", "کپی", "تأیید", "ویدیوی گرد",
        "حذف دوطرفه", "رسانه زمان‌دار روشن", "خوشامدگویی", "پاسخ گروه",
        "پاسخ خصوصی", "تگ همه", "ساعت پروفایل", "ساعت کانال فقط ساعت",
        "وضعیت حضور", "فونت", "ترجمه متن شما", "انیمیشن عشق",
        "ساخت استیکر", "گل", "بسکتبال", "تماس صوتی", "آمار تماس",
        "موجودی", "خرید جم", "دعوت دوستان", "پشتیبانی",
    ):
        assert phrase in joined, phrase
    assert len(SECTIONS) == 8
    for page in pages:
        assert "<figure><img src=\"https://" in page
        assert "/guide-posters/" in page and ".jpg?v=horizontal2" in page
        assert "<table bordered striped>" in page
        assert "<td" in page and "<tg-button" in page
        assert 'data="gbtn:123:' in page
        assert "<code>" in page
        assert "؛" not in page and "،" not in page
        rendered = main.rich_message_html(page)
        assert "<figure><img" in rendered
        assert "<table bordered striped>" in rendered
        assert "<tg-button" in rendered
        assert "[[RICH_DIVIDER]]" not in rendered
    assert GUIDE_CALLBACKS <= main.PANEL_CALLBACKS
    assert GUIDE_CALLBACKS <= main._NAVIGATION_CALLBACKS


def test_guide_callback_edits_in_place_with_table_buttons():
    calls = []

    async def fake_edit(chat_id, message_id, text, markup=None, **kwargs):
        calls.append((chat_id, message_id, text, kwargs))
        return {"ok": True}

    saved = main.bot_edit
    main.bot_edit = fake_edit
    try:
        for callback in sorted(GUIDE_CALLBACKS):
            asyncio.run(main.process_callback({
                "id": "cb-" + callback,
                "from": {"id": 123},
                "message": {"chat": {"id": 123}, "message_id": 9},
                "data": callback,
            }, answered=True))
        asyncio.run(main.process_callback({
            "id": "cb-gbtn",
            "from": {"id": 123},
            "inline_message_id": "inline-1",
            "data": "gbtn:123:guide_music",
        }, answered=True))
    finally:
        main.bot_edit = saved
    assert len(calls) == len(GUIDE_CALLBACKS) + 1
    assert all(kwargs.get("external_buttons") is False for _, _, _, kwargs in calls)
    assert all("<table" in text and "<tg-button" in text for _, _, text, _ in calls if "بسته شد" not in text)
