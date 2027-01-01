import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SALF1_ROLE", "standby")

import main
from customer_guide import GUIDE_CALLBACKS, GUIDE_SECTIONS
from panel_entry import (
    extract_rich_buttons,
    is_guide_command_text,
    is_inline_guide_query,
    strip_rich_buttons,
    unified_panel_markup,
)


def callbacks(markup):
    return [b["callback_data"] for row in markup["inline_keyboard"] for b in row]


def test_guide_button_in_main_panel():
    assert "guide" in callbacks(unified_panel_markup())
    assert "panel_close" in callbacks(unified_panel_markup())


def test_guide_command_and_inline_query():
    for text in ("راهنما", " راهنما ", "guide", "/guide", "/guide@FarvahrSelfBot"):
        assert is_guide_command_text(text), text
    assert not is_guide_command_text("راهنما بده")
    assert is_inline_guide_query("guide")
    assert is_inline_guide_query("راهنما")
    assert not is_inline_guide_query("panel")


def test_guide_pages_complete_and_buttons_live():
    pages = [main.customer_guide_text()]
    pages += [main.customer_guide_section_text(cb) for cb, _ in GUIDE_SECTIONS]
    joined = "\n".join(pages)
    for phrase in (
        "مدیریت سلف", "اتصال حساب", "بنویسید پنل", "تنظیمات سلف",
        "جستجوی آهنگ Adele Hello", "متن آهنگ hello from the other side",
        "ادامه آهنگ", "دانلود", "کپی", "خوشامدگویی گروه", "ساعت پروفایل",
        "ساعت کانال", "وضعیت حضور", "گل", "بسکتبال", "1 جم در دقیقه",
        "تنظیمات و موجودی و جم شما را پاک نمی‌کند", "پشتیبانی",
    ):
        assert phrase in joined, phrase
    for page in pages:
        assert "[[RICH_DIVIDER]]" in page
        assert "؛" not in page and "،" not in page
        markup = extract_rich_buttons(page)
        assert markup
        # Buttons are extracted below the message, never left in text.
        assert "<tg-button" not in strip_rich_buttons(page)
        last = main.normalize_markup(markup)["inline_keyboard"][-1]
        # Normalized array order renders close left and back right.
        assert [b["callback_data"] for b in last] == ["panel_close", last[1]["callback_data"]]
        assert last[1]["text"] == "‹ بازگشت"
    guide_callbacks = callbacks(extract_rich_buttons(pages[0]))
    assert GUIDE_CALLBACKS - {"guide"} <= set(guide_callbacks)
    assert "support" in guide_callbacks
    assert GUIDE_CALLBACKS <= main.PANEL_CALLBACKS
    assert GUIDE_CALLBACKS <= main._NAVIGATION_CALLBACKS


def test_guide_callback_edits_in_place(monkeypatch=None):
    calls = []

    async def fake_edit(chat_id, message_id, text, markup=None, **kwargs):
        calls.append((chat_id, message_id, text))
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
    finally:
        main.bot_edit = saved
    assert len(calls) == len(GUIDE_CALLBACKS)
    assert all("Sᴀʟғ1 ·" in text for _, _, text in calls)
