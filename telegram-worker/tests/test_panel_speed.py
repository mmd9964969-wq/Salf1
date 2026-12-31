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


def test_inline_panels_have_isolated_callback_sequences():
    first = {"from": {"id": 9}, "inline_message_id": "panel-a"}
    second = {"from": {"id": 9}, "inline_message_id": "panel-b"}
    assert main._callback_panel_key(first) != main._callback_panel_key(second)
    seq_first = main._claim_callback_sequence(first)
    seq_second = main._claim_callback_sequence(second)
    assert seq_first[1] == 1
    assert seq_second[1] == 1
    main._callback_sequence.pop(seq_first[0], None)
    main._callback_sequence.pop(seq_second[0], None)


def test_rapid_serialized_callbacks_latest_press_wins():
    async def run():
        edits = []
        saved_edit = main.bot_edit
        saved_settings = main.salf_settings_text
        saved_features = main.self_features_text

        async def fake_edit(chat_id, message_id, text, markup=None, **kw):
            edits.append(text)
            return {"ok": True}

        async def slow_settings(user_id):
            await asyncio.sleep(0.05)
            return "settings"

        async def fast_features(user_id):
            return "features"

        main.bot_edit = fake_edit
        main.salf_settings_text = slow_settings
        main.self_features_text = fast_features
        try:
            first = {
                "id": "1", "from": {"id": 9},
                "inline_message_id": "same-panel",
                "data": "ip:9:panel_self",
            }
            second = {
                "id": "2", "from": {"id": 9},
                "inline_message_id": "same-panel",
                "data": "ip:9:self_features",
            }
            seq_first = main._claim_callback_sequence(first)
            seq_second = main._claim_callback_sequence(second)
            await asyncio.gather(
                main._run_callback_serialized(first, seq_first),
                main._run_callback_serialized(second, seq_second),
            )
        finally:
            main.bot_edit = saved_edit
            main.salf_settings_text = saved_settings
            main.self_features_text = saved_features
            main._callback_sequence.pop(seq_first[0], None)
            main._callback_locks.pop(seq_first[0], None)
        # The older queued press is skipped, newest page edits once.
        assert edits == ["features"]

    asyncio.run(run())


def test_bot_edit_rich_failure_falls_back_with_bound_buttons():
    async def run():
        calls = []
        saved_api = main.bot_api

        async def fake_api(method, payload=None, timeout=35):
            calls.append((method, payload))
            if "rich_message" in (payload or {}):
                return {"ok": False, "description": "rich rejected"}
            return {"ok": True, "result": True}

        main.bot_api = fake_api
        main._callback_sequence_context.set(None)
        main._inline_panel_context.set(None)
        main._callback_owner_context.set(9)
        try:
            result = await main.bot_edit(
                9, 3, "<b>پنل سلف</b>",
                {"inline_keyboard": [[
                    {"text": "‹ بازگشت", "callback_data": "panel"}]]},
            )
        finally:
            main.bot_api = saved_api
            main._callback_owner_context.set(None)
        assert result["ok"] is True
        assert len(calls) == 3
        fallback = calls[-1][1]
        assert "rich_message" not in fallback
        buttons = fallback["reply_markup"]["inline_keyboard"][0]
        assert [b["callback_data"] for b in buttons] == [
            "ip:9:panel_close", "ip:9:panel"]

    asyncio.run(run())
