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
            calls.append((method, payload, timeout))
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
        # Explicit rich rejection goes straight to HTML. Repeating
        # the same rejected rich edit only froze the button.
        assert len(calls) == 2
        assert all(call[2] <= 7 for call in calls)
        fallback = calls[-1][1]
        assert "rich_message" not in fallback
        buttons = fallback["reply_markup"]["inline_keyboard"][0]
        assert [b["callback_data"] for b in buttons] == [
            "ip:9:panel_close", "ip:9:panel"]

    asyncio.run(run())


def test_selection_rows_pair_short_and_keep_long_full_width():
    rows = main.selection_button_rows([
        ("› Glory", "a"),
        ("› Test", "b"),
        ("› " + "x" * 40, "c"),
        ("› Short", "d"),
    ])
    from panel_entry import extract_rich_buttons
    markup = extract_rich_buttons("\n".join(rows))
    assert [[b["callback_data"] for b in row]
            for row in markup["inline_keyboard"]] == [
                ["a", "b"], ["c"], ["d"]]


def test_group_selection_page_fuller_text_and_balanced_buttons():
    class Entity:
        broadcast = False
        megagroup = True
        gigagroup = False
        title = "Group"

    class Dialog:
        is_group = True
        entity = Entity()

        def __init__(self, dialog_id, name):
            self.id = dialog_id
            self.name = name

    class Client:
        def is_connected(self):
            return True

    names = ["Glory", "Test", "x" * 44, "Alpha", "Beta", "Gamma",
             "Delta", "Omega", "Sigma", "Theta"]
    dialogs = [Dialog(-1000 - i, name) for i, name in enumerate(names)]
    saved_client = main.clients.get("42")
    main.clients["42"] = Client()
    main._dialog_list_cache[(42, 300)] = (time.monotonic(), dialogs)
    try:
        page = asyncio.run(main.member_automation_groups_view(42, 0))
    finally:
        main._dialog_list_cache.pop((42, 300), None)
        if saved_client is None:
            main.clients.pop("42", None)
        else:
            main.clients["42"] = saved_client
    assert "تنظیمات خوشامدگویی هر گروه جدا ذخیره می‌شود" in page
    assert "صفحه : 1 از 2" in page
    assert "تعداد گروه : 10" in page
    assert "نمایش این صفحه : 1 تا 7 از 10" in page
    from panel_entry import extract_rich_buttons, strip_rich_buttons
    markup = main.normalize_markup(extract_rich_buttons(page))
    rows = markup["inline_keyboard"]
    assert [b["callback_data"] for b in rows[0]] == [
        "ma_group:-1000", "ma_group:-1001"]
    assert len(rows[1]) == 1  # long name keeps the full row
    assert rows[-2][0]["callback_data"] == "ma_groups:1"
    assert [b["text"] for b in rows[-1]] == ["› بستن پنل", "‹ بازگشت"]
    rich = main.rich_message_html(strip_rich_buttons(page))
    assert '<h2 align="center">Sᴀʟғ1 انتخاب گروه</h2>' in rich
    assert "نمایش این صفحه" in rich


def test_cached_dialogs_stale_returns_without_waiting():
    async def run():
        class SlowClient:
            async def iter_dialogs(self, limit=None):
                await asyncio.sleep(0.25)
                yield object()

        key = (77, 300)
        main._dialog_list_cache[key] = (
            time.monotonic() - 120, ["stale-dialog"])
        try:
            started = time.perf_counter()
            result = await main.cached_dialogs(77, SlowClient(), 300)
            elapsed = time.perf_counter() - started
            task = main._dialog_refresh_tasks.get(key)
            assert result == ["stale-dialog"]
            assert elapsed < 0.05
            assert task is not None and not task.done()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        finally:
            main._dialog_list_cache.pop(key, None)
            main._dialog_refresh_tasks.pop(key, None)

    asyncio.run(run())


def test_group_settings_cache_and_invalidation():
    async def run():
        calls = {"member": 0, "pinned": 0}

        async def fake_member(pool, user_id, chat_id):
            calls["member"] += 1
            return {"chat_title": "Glory", "enabled": True}

        async def fake_pinned(pool, user_id, chat_id):
            calls["pinned"] += 1
            return {"link": "x"}

        saved = (main.get_member_automation_settings,
                 main.get_pinned_tag_settings)
        main.get_member_automation_settings = fake_member
        main.get_pinned_tag_settings = fake_pinned
        main.invalidate_group_settings_cache(5, -9)
        try:
            await main.cached_member_settings(5, -9)
            await main.cached_member_settings(5, -9)
            await main.cached_pinned_settings(5, -9)
            await main.cached_pinned_settings(5, -9)
            assert calls == {"member": 1, "pinned": 1}
            main.invalidate_group_settings_cache(5, -9)
            await main.cached_member_settings(5, -9)
            assert calls["member"] == 2
        finally:
            (main.get_member_automation_settings,
             main.get_pinned_tag_settings) = saved
            main.invalidate_group_settings_cache(5, -9)

    asyncio.run(run())


def test_navigation_press_does_not_wait_behind_slow_press():
    async def run():
        edits = []
        saved = (main.bot_edit, main.salf_settings_text,
                 main.self_features_text)

        async def fake_edit(chat_id, message_id, text, markup=None, **kw):
            if main._callback_is_stale():
                return {"ok": True, "stale": True}
            edits.append(text)
            return {"ok": True}

        async def slow_settings(user_id):
            await asyncio.sleep(0.2)
            return "settings"

        async def fast_features(user_id):
            return "features"

        main.bot_edit = fake_edit
        main.salf_settings_text = slow_settings
        main.self_features_text = fast_features
        first = {"id": "1", "from": {"id": 9},
                 "inline_message_id": "race-panel",
                 "data": "ip:9:panel_self"}
        second = {"id": "2", "from": {"id": 9},
                  "inline_message_id": "race-panel",
                  "data": "ip:9:self_features"}
        seq_first = main._claim_callback_sequence(first)
        try:
            task_first = asyncio.create_task(
                main._run_callback_serialized(first, seq_first))
            await asyncio.sleep(0.02)
            seq_second = main._claim_callback_sequence(second)
            started = time.perf_counter()
            await main._run_callback_serialized(second, seq_second)
            elapsed = time.perf_counter() - started
            await task_first
        finally:
            (main.bot_edit, main.salf_settings_text,
             main.self_features_text) = saved
            main._callback_sequence.pop(seq_first[0], None)
            main._callback_locks.pop(seq_first[0], None)
        assert elapsed < 0.1
        assert edits == ["features"]

    asyncio.run(run())


def test_action_presses_stay_serialized():
    async def run():
        order = []
        saved = main.process_callback

        async def fake_process(callback_query, sequence=None,
                               answered=False):
            data = callback_query["data"].split(":")[2]
            order.append(("start", data))
            await asyncio.sleep(0.05 if data == "ma_toggle" else 0.01)
            order.append(("end", data))

        main.process_callback = fake_process
        first = {"id": "1", "from": {"id": 9},
                 "inline_message_id": "action-panel",
                 "data": "ip:9:ma_toggle:-1"}
        second = {"id": "2", "from": {"id": 9},
                  "inline_message_id": "action-panel",
                  "data": "ip:9:ma_welcome_toggle:-1"}
        seq_first = main._claim_callback_sequence(first)
        seq_second = main._claim_callback_sequence(second)
        try:
            await asyncio.gather(
                main._run_callback_serialized(first, seq_first),
                main._run_callback_serialized(second, seq_second),
            )
        finally:
            main.process_callback = saved
            main._callback_sequence.pop(seq_first[0], None)
            main._callback_locks.pop(seq_first[0], None)
        assert order == [
            ("start", "ma_toggle"), ("end", "ma_toggle"),
            ("start", "ma_welcome_toggle"), ("end", "ma_welcome_toggle"),
        ]

    asyncio.run(run())


def test_permanent_edit_error_is_not_retried():
    async def run():
        calls = []
        saved = main.bot_api

        async def fake_api(method, payload=None, timeout=35):
            calls.append(payload)
            return {"ok": False,
                    "description": "Bad Request: MESSAGE_ID_INVALID"}

        main.bot_api = fake_api
        main._callback_sequence_context.set(None)
        main._inline_panel_context.set(None)
        main._callback_owner_context.set(None)
        try:
            result = await main.bot_edit(9, 44, "<b>پنل سلف</b>")
        finally:
            main.bot_api = saved
        assert result["ok"] is False
        assert len(calls) == 1

    asyncio.run(run())


def test_animation_list_count_is_items_not_rows():
    async def fake_custom(pool, user_id):
        return [{"id": 1, "name": "a"}, {"id": 2, "name": "b"},
                {"id": 3, "name": "c"}]

    saved = main.anim_list_custom
    main.anim_list_custom = fake_custom
    try:
        page = asyncio.run(main.animation_list_view(1, "mine"))
    finally:
        main.anim_list_custom = saved
    assert "تعداد انیمیشن : 3" in page


def test_presence_timezone_rows_balanced():
    async def fake_settings(user_id):
        return {"timezone": "Asia/Tehran"}

    saved = main.presence_get_settings
    main.presence_get_settings = fake_settings
    try:
        page = asyncio.run(main.presence_timezone_page(1))
    finally:
        main.presence_get_settings = saved
    from panel_entry import extract_rich_buttons
    rows = extract_rich_buttons(page)["inline_keyboard"]
    assert all(len(row) <= 2 for row in rows)
    assert len(rows) > 2


def test_channel_clock_list_balanced_and_close_left():
    config = {
        "channels": [
            {"id": i, "base_title": f"Channel {i}", "enabled": False}
            for i in range(1, 9)
        ],
        "channel_clock": {},
    }
    markup = main.normalize_markup(main.cch_page_markup("list", 0, config))
    rows = markup["inline_keyboard"]
    assert all(len(row) == 2 for row in rows[:3])
    assert rows[-2][0]["callback_data"] == "cch:page:list:1"
    assert [b["text"] for b in rows[-1]] == ["› بستن پنل", "‹ بازگشت"]


def test_panel_page_render_budget_returns_stale_cache():
    async def run():
        async def hung(user_id):
            await asyncio.sleep(30)
            return "fresh"

        main._panel_page_cache[(11, "settings")] = (
            main.time.monotonic() - 9999, "stale-page")
        try:
            started = time.perf_counter()
            # Shorten the budget path by monkeypatching wait_for timeout
            # through a hung render: the real budget is 4s, so assert
            # it returns the stale page well under the hung duration.
            text = await main._panel_page_with_budget(
                11, "settings", hung, "fallback")
            elapsed = time.perf_counter() - started
        finally:
            main._panel_page_cache.pop((11, "settings"), None)
        assert text == "stale-page"
        assert elapsed < 10

    asyncio.run(run())


def test_session_lock_uses_dedicated_connection_not_pool():
    import inspect
    source = inspect.getsource(main.acquire_session_runtime_lock)
    assert "asyncpg.connect" in source
    assert "db_pool.acquire" not in source
    assert main.DB_POOL_MAX >= main.DB_POOL_MIN
