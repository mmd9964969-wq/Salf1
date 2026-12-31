import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main


class _Message:
    id = 1


class _Event:
    raw_text = "پنل"
    out = True
    sender_id = 123
    chat_id = 999
    message = _Message()
    is_private = False


def test_panel_fast_lane_skips_slow_background_work():
    async def run():
        calls = []

        async def slow_auto(event, customer_id):
            await asyncio.sleep(0.25)
            calls.append("auto")

        async def slow_timed(event, customer_id):
            await asyncio.sleep(0.25)
            calls.append("timed")
            return False

        async def panel(event, customer_id, text):
            calls.append("panel")
            return True

        saved = (main.handle_private_auto_reply_outgoing,
                 main.handle_timed_media_event, main.handle_self_command)
        main.handle_private_auto_reply_outgoing = slow_auto
        main.handle_timed_media_event = slow_timed
        main.handle_self_command = panel
        try:
            started = time.perf_counter()
            await main.message_event(_Event(), "123")
            elapsed = time.perf_counter() - started
        finally:
            (main.handle_private_auto_reply_outgoing,
             main.handle_timed_media_event,
             main.handle_self_command) = saved
        assert elapsed < 0.05
        assert calls == ["panel"]

    asyncio.run(run())


def test_settings_page_cached():
    async def run():
        calls = 0

        async def fresh(user_id):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.02)
            return "page"

        saved = main._salf_settings_text_fresh
        main._salf_settings_text_fresh = fresh
        main._panel_page_cache.pop((7, "settings"), None)
        try:
            assert await main.salf_settings_text(7) == "page"
            started = time.perf_counter()
            assert await main.salf_settings_text(7) == "page"
            assert time.perf_counter() - started < 0.01
        finally:
            main._salf_settings_text_fresh = saved
            main._panel_page_cache.pop((7, "settings"), None)
        assert calls == 1

    asyncio.run(run())


def test_stale_callback_edit_is_skipped():
    async def run():
        key = (1, 2)
        main._callback_sequence[key] = 5
        main._callback_sequence_context.set((key, 4))
        try:
            result = await main.bot_edit(1, 2, "old")
        finally:
            main._callback_sequence_context.set(None)
            main._callback_sequence.pop(key, None)
        assert result == {"ok": True, "stale": True}

    asyncio.run(run())


def test_markup_cache_preserves_back_close_order():
    markup = {"inline_keyboard": [[
        {"text": "‹ بازگشت", "callback_data": "panel"},
        {"text": "› بستن پنل", "callback_data": "panel_close"},
    ]]}
    first = main.normalize_markup(markup)
    second = main.normalize_markup(markup)
    assert first == second
    labels = [b["text"] for b in second["inline_keyboard"][0]]
    assert labels == ["› بستن پنل", "‹ بازگشت"]
