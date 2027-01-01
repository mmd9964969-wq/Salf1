"""«پنل» must open wherever the self account writes it.

Simulated coverage for every chat type Telegram permits, owner /
other activated self / ordinary member isolation, duplicate claims
between the Telethon worker and the bot webhook, command deletion,
thread addressing, and the no-duplicate fallback rules.
"""
import asyncio
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main
from panel_entry import (
    is_panel_command_text,
    panel_chat_type,
    panel_delivery_context,
    panel_sender_is_self,
)

OWNER = 111
FRIEND = 222
MEMBER = 333
BOT = 999


def _event(*, chat_id, sender_id, out=True, is_private=False,
           is_group=False, is_channel=False, megagroup=False,
           message_id=10, reply_to=None, fwd_from=None, via_bot_id=None,
           edit_date=None, raw_text="پنل"):
    message = SimpleNamespace(
        id=message_id, reply_to=reply_to, fwd_from=fwd_from,
        via_bot_id=via_bot_id, edit_date=edit_date, from_id=None,
    )
    chat = SimpleNamespace(id=chat_id, megagroup=megagroup, gigagroup=False)
    return SimpleNamespace(
        chat_id=chat_id, sender_id=sender_id, out=out,
        is_private=is_private, is_group=is_group, is_channel=is_channel,
        chat=chat, message=message, raw_text=raw_text,
    )


# ---------------------------------------------------------------- text

def test_panel_command_text_variants():
    for text in ("پنل", " پنل ", "پنل‌", "پنل!", "پنل.", "panel",
                 "PANEL", "/panel", "/panel@FarvahrSelfBot"):
        assert is_panel_command_text(text), text
    for text in ("پنل من", "panelx", "باز کردن پنل", "", None, "پن"):
        assert not is_panel_command_text(text), text


# -------------------------------------------------------------- sender

def test_sender_is_self_everywhere_owner_writes():
    # Private, Saved Messages, group: sender is the owner.
    assert panel_sender_is_self(True, OWNER, 555, OWNER)
    assert panel_sender_is_self(True, OWNER, OWNER, OWNER)
    # Broadcast channel post and anonymous admin: sender is the chat.
    assert panel_sender_is_self(True, -1001234, -1001234, OWNER)
    # Discussion comment written as the channel.
    assert panel_sender_is_self(True, -1001234, -1009876, OWNER)
    # Another activated self on their own client.
    assert panel_sender_is_self(True, FRIEND, 555, FRIEND)


def test_sender_is_self_rejects_other_people():
    # Ordinary member / friend writing in a group the owner watches:
    # incoming on the owner's client, never opens the owner's panel.
    assert not panel_sender_is_self(False, MEMBER, -1001, OWNER)
    assert not panel_sender_is_self(False, FRIEND, -1001, OWNER)
    assert not panel_sender_is_self(False, None, -1001, OWNER)


# ----------------------------------------------------------- chat type

def test_panel_chat_type_matrix():
    cases = [
        (_event(chat_id=555, sender_id=OWNER, is_private=True), "private"),
        (_event(chat_id=OWNER, sender_id=OWNER, is_private=True),
         "saved_messages"),
        (_event(chat_id=BOT, sender_id=OWNER, is_private=True), "bot_private"),
        (_event(chat_id=-1001, sender_id=OWNER, is_group=True), "group"),
        (_event(chat_id=-1002, sender_id=OWNER, is_group=True,
                is_channel=True, megagroup=True), "supergroup"),
        # Discussion group is a megagroup, not a broadcast channel.
        (_event(chat_id=-1003, sender_id=-1009, is_group=True,
                is_channel=True, megagroup=True), "supergroup"),
        (_event(chat_id=-1004, sender_id=-1004, is_channel=True), "channel"),
    ]
    for event, expected in cases:
        assert panel_chat_type(event, OWNER, BOT) == expected, expected


# ----------------------------------------------------- delivery context

def test_delivery_context_forum_topic():
    reply = SimpleNamespace(forum_topic=True, reply_to_msg_id=42,
                            reply_to_top_id=42)
    ctx = panel_delivery_context(
        SimpleNamespace(reply_to=reply, from_id=None), OWNER, -1002, OWNER)
    assert ctx["message_thread_id"] == 42
    assert ctx["top_msg_id"] == 42
    assert ctx["send_as"] is None


def test_delivery_context_discussion_comment():
    reply = SimpleNamespace(forum_topic=False, reply_to_msg_id=77,
                            reply_to_top_id=70)
    ctx = panel_delivery_context(
        SimpleNamespace(reply_to=reply, from_id=None), OWNER, -1003, OWNER)
    assert ctx["discussion_top_id"] == 70
    assert ctx["reply_to_msg_id"] == 77
    assert ctx["message_thread_id"] is None


def test_delivery_context_plain_reply_has_no_quote():
    reply = SimpleNamespace(forum_topic=False, reply_to_msg_id=77,
                            reply_to_top_id=None)
    ctx = panel_delivery_context(
        SimpleNamespace(reply_to=reply, from_id=None), OWNER, -1001, OWNER)
    assert ctx["top_msg_id"] is None
    assert ctx["send_as"] is None


def test_delivery_context_send_as_channel_and_anonymous():
    msg = SimpleNamespace(reply_to=None, from_id="peer")
    ctx = panel_delivery_context(msg, -1001234, -1001234, OWNER)
    assert ctx["send_as"] == "chat"
    ctx = panel_delivery_context(msg, -1001234, -1009876, OWNER)
    assert ctx["send_as"] == "sender"
    assert ctx["send_as_peer"] == "peer"
    ctx = panel_delivery_context(msg, OWNER, -1009876, OWNER)
    assert ctx["send_as"] is None


# ------------------------------------------------- send_owner_panel sim

class _FakeClient:
    def __init__(self):
        self.deleted = []

    async def delete_messages(self, entity, ids):
        self.deleted.append((entity, list(ids)))

    async def get_me(self):
        return SimpleNamespace(id=OWNER)


def _run_owner_panel(event, *, inline_status="sent", direct_ok=True,
                     customer_id=str(OWNER)):
    calls = {"inline": [], "direct": [], "redirect_edit": []}
    client = _FakeClient()

    async def fake_inline(cl, entity, username, owner_id=None, context=None, query="panel", result_prefix="panel"):
        calls["inline"].append((entity, owner_id, context, query, result_prefix))
        return inline_status

    async def fake_bot_send(chat_id, text, markup=None, **kwargs):
        calls["direct"].append((chat_id, markup, kwargs))
        return {"ok": direct_ok, "result": {"message_id": 500}}

    async def fake_lock(cid):
        return True

    async def fake_audit(*args, **kwargs):
        calls.setdefault("audit", []).append((args, kwargs))

    async def fake_session(*args, **kwargs):
        pass

    async def fake_prefetch(uid):
        pass

    async def fake_panel_text(uid):
        return "panel text"

    saved = {
        name: getattr(main, name) for name in (
            "send_inline_panel", "bot_send", "acquire_session_runtime_lock",
            "command_audit", "panel_session_upsert", "_prefetch_panel_pages",
            "salf_panel_text", "client_for",
        )
    }
    saved_token, saved_http = main.BOT_TOKEN, main.http_session
    saved_bot_id = main.bot_user_id
    main.send_inline_panel = fake_inline
    main.bot_send = fake_bot_send
    main.acquire_session_runtime_lock = fake_lock
    main.command_audit = fake_audit
    main.panel_session_upsert = fake_session
    main._prefetch_panel_pages = fake_prefetch
    main.salf_panel_text = fake_panel_text
    main.client_for = lambda cid: client
    main.BOT_TOKEN = "test-token"
    main.http_session = object()
    main.bot_user_id = BOT
    main.me_cache[customer_id] = int(customer_id)
    main.command_seen.clear()
    main.command_locks.clear()

    async def run():
        result = await main.send_owner_panel(event, customer_id, True)
        await asyncio.sleep(0.05)  # let spawned delete/audit tasks run
        return result

    try:
        result = asyncio.run(run())
    finally:
        for name, value in saved.items():
            setattr(main, name, value)
        main.BOT_TOKEN, main.http_session = saved_token, saved_http
        main.bot_user_id = saved_bot_id
    return result, calls, client


def test_panel_opens_in_every_chat_type_and_deletes_command():
    events = {
        "private": _event(chat_id=555, sender_id=OWNER, is_private=True),
        "saved": _event(chat_id=OWNER, sender_id=OWNER, is_private=True),
        "group": _event(chat_id=-1001, sender_id=OWNER, is_group=True),
        "supergroup": _event(chat_id=-1002, sender_id=OWNER, is_group=True,
                             is_channel=True, megagroup=True),
        "channel": _event(chat_id=-1004, sender_id=-1004, is_channel=True),
        "anonymous": _event(chat_id=-1002, sender_id=-1002, is_group=True,
                            is_channel=True, megagroup=True),
        "discussion": _event(
            chat_id=-1003, sender_id=OWNER, is_group=True, is_channel=True,
            megagroup=True,
            reply_to=SimpleNamespace(forum_topic=False, reply_to_msg_id=70,
                                     reply_to_top_id=70)),
    }
    for name, event in events.items():
        result, calls, client = _run_owner_panel(event)
        assert result is True, name
        assert len(calls["inline"]) == 1, name
        assert calls["inline"][0][1] == OWNER, name
        assert client.deleted and client.deleted[0][1] == [10], name


def test_signed_channel_post_panel_goes_as_channel():
    event = _event(chat_id=-1004, sender_id=OWNER, is_channel=True)
    result, calls, client = _run_owner_panel(event)
    assert result is True
    assert calls["inline"][0][2]["send_as"] == "chat"


def test_panel_in_bot_private_chat_uses_direct_route_and_deletes():
    event = _event(chat_id=BOT, sender_id=OWNER, is_private=True)
    result, calls, client = _run_owner_panel(event)
    assert result is True
    assert calls["inline"] == []
    assert calls["direct"][0][0] == OWNER  # routed to the owner, not the bot
    assert client.deleted and client.deleted[0][1] == [10]


def test_inline_failure_falls_back_direct_once_with_thread():
    event = _event(
        chat_id=-1002, sender_id=OWNER, is_group=True, is_channel=True,
        megagroup=True,
        reply_to=SimpleNamespace(forum_topic=True, reply_to_msg_id=42,
                                 reply_to_top_id=42))
    result, calls, client = _run_owner_panel(event, inline_status="failed")
    assert result is True
    assert len(calls["direct"]) == 1
    assert calls["direct"][0][2]["message_thread_id"] == 42
    # Buttons are bound to the owner on the direct route too.
    callbacks = [b["callback_data"] for row in
                 calls["direct"][0][1]["inline_keyboard"] for b in row]
    assert all(cb.startswith(f"ip:{OWNER}:") for cb in callbacks)
    assert client.deleted and client.deleted[0][1] == [10]


def test_inline_ambiguous_never_sends_a_second_panel():
    event = _event(chat_id=-1001, sender_id=OWNER, is_group=True)
    result, calls, client = _run_owner_panel(event, inline_status="ambiguous")
    assert result is True
    assert calls["direct"] == []
    assert client.deleted == []  # command kept, nothing lost


def test_duplicate_claim_opens_one_panel():
    event = _event(chat_id=-1001, sender_id=OWNER, is_group=True)
    result, calls, client = _run_owner_panel(event)
    assert result is True and len(calls["inline"]) == 1
    # Same message again (webhook twin): claimed already in this process.
    assert not main.claim_command("panel", str(OWNER), -1001, 10)


# ------------------------------------------------- handle_self_command

def _run_self_command(event, customer_id=str(OWNER), text="پنل"):
    opened = []

    async def fake_panel(ev, cid, is_owner, claim_suffix="", page="panel"):
        opened.append((cid, claim_suffix))
        return True

    saved = main.send_owner_panel
    main.send_owner_panel = fake_panel
    try:
        result = asyncio.run(
            main.handle_self_command(event, customer_id, text))
    finally:
        main.send_owner_panel = saved
    return result, opened


def test_self_command_channel_and_anonymous_open_panel():
    for event in (
        _event(chat_id=-1004, sender_id=-1004, is_channel=True),
        _event(chat_id=-1002, sender_id=-1002, is_group=True,
               is_channel=True, megagroup=True),
        _event(chat_id=-1003, sender_id=-1009, is_group=True,
               is_channel=True, megagroup=True),
    ):
        result, opened = _run_self_command(event)
        assert result is True and opened == [(str(OWNER), "")]


def test_self_command_slash_panel_opens():
    event = _event(chat_id=-1001, sender_id=OWNER, is_group=True)
    result, opened = _run_self_command(event, text="/panel")
    assert result is True and opened


def test_self_command_ordinary_member_never_opens_owner_panel():
    event = _event(chat_id=-1001, sender_id=MEMBER, out=False, is_group=True)
    result, opened = _run_self_command(event)
    assert result is False and opened == []


def test_self_command_other_activated_self_gets_own_panel():
    event = _event(chat_id=-1001, sender_id=FRIEND, is_group=True)
    result, opened = _run_self_command(event, customer_id=str(FRIEND))
    assert result is True and opened == [(str(FRIEND), "")]


def test_self_command_forwarded_or_via_bot_ignored():
    for kwargs in ({"fwd_from": object()}, {"via_bot_id": BOT}):
        event = _event(chat_id=-1001, sender_id=OWNER, is_group=True, **kwargs)
        result, opened = _run_self_command(event)
        assert result is False and opened == []


# ------------------------------------------------------------ edited

def test_edited_into_panel_opens_with_edit_claim():
    edit_date = datetime.now(timezone.utc)
    event = _event(chat_id=-1001, sender_id=OWNER, is_group=True,
                   edit_date=edit_date)
    opened = []

    async def fake_self(ev, cid, text, claim_suffix=""):
        opened.append(claim_suffix)
        return True

    saved = main.handle_self_command
    main.handle_self_command = fake_self
    try:
        result = asyncio.run(main.handle_edited_panel(event, str(OWNER)))
    finally:
        main.handle_self_command = saved
    assert result is True
    assert opened == [f"edit:{int(edit_date.timestamp())}"]


def test_stale_edit_does_not_open_panel():
    event = _event(
        chat_id=-1001, sender_id=OWNER, is_group=True,
        edit_date=datetime.now(timezone.utc) - timedelta(hours=2))
    result = asyncio.run(main.handle_edited_panel(event, str(OWNER)))
    assert result is False


# ------------------------------------------------------------- webhook

def _run_bot_message(message, *, activated=False, edited=False,
                     clear_claims=True):
    calls = {"send": [], "delete": []}

    async def fake_ensure(uid, username, first_name, referrer=None):
        return None

    async def fake_db_user(cid):
        return {"account_connected": activated}

    async def fake_bot_send(chat_id, text, markup=None, **kwargs):
        calls["send"].append((chat_id, markup, kwargs))
        return {"ok": True, "result": {"message_id": 500}}

    async def fake_bot_api(method, payload=None, timeout=35):
        calls["delete"].append((method, payload))
        return {"ok": True}

    async def fake_audit(*args, **kwargs):
        pass

    async def fake_panel_text(uid):
        return "panel text"

    saved = {name: getattr(main, name) for name in (
        "ensure_bot_user", "db_user", "bot_send", "bot_api",
        "command_audit", "salf_panel_text")}
    main.ensure_bot_user = fake_ensure
    main.db_user = fake_db_user
    main.bot_send = fake_bot_send
    main.bot_api = fake_bot_api
    main.command_audit = fake_audit
    main.salf_panel_text = fake_panel_text
    if clear_claims:
        main.command_seen.clear()
    main.clients.pop(str(MEMBER), None)
    main.clients.pop(str(FRIEND), None)

    async def run():
        await main.process_bot_message(message, edited=edited)
        await asyncio.sleep(0.05)

    try:
        asyncio.run(run())
    finally:
        for name, value in saved.items():
            setattr(main, name, value)
    return calls


def _bot_message(user_id, chat_id, chat_type, **extra):
    message = {
        "message_id": 10,
        "from": {"id": user_id, "username": "u", "first_name": "U"},
        "chat": {"id": chat_id, "type": chat_type},
        "text": "پنل",
    }
    message.update(extra)
    return message


def test_webhook_ordinary_member_in_group_gets_no_panel():
    calls = _run_bot_message(_bot_message(MEMBER, -1001, "supergroup"))
    assert calls["send"] == []


def test_webhook_activated_self_fallback_bound_and_cleaned():
    calls = _run_bot_message(
        _bot_message(FRIEND, -1001, "supergroup"), activated=True)
    assert len(calls["send"]) == 1
    callbacks = [b["callback_data"] for row in
                 calls["send"][0][1]["inline_keyboard"] for b in row]
    assert all(cb.startswith(f"ip:{FRIEND}:") for cb in callbacks)
    assert calls["delete"] and calls["delete"][0][0] == "deleteMessage"


def test_webhook_private_panel_still_opens():
    calls = _run_bot_message(_bot_message(MEMBER, MEMBER, "private"))
    assert len(calls["send"]) == 1
    assert calls["send"][0][0] == MEMBER


def test_webhook_edited_claim_matches_telethon_claim():
    edit_epoch = int(time.time())
    # Telethon side claims first with the same edit timestamp...
    assert main.claim_command(
        "panel", str(FRIEND), -1001, 10, suffix=f"edit:{edit_epoch}")
    # ...so the webhook twin of the same edit is a duplicate.
    calls = _run_bot_message(
        _bot_message(FRIEND, -1001, "supergroup", edit_date=edit_epoch),
        activated=True, edited=True, clear_claims=False)
    assert calls["send"] == []


# ------------------------------------------------------ inline sending

class _InlineResult:
    def __init__(self, result_id=f"panel-{OWNER}", click_error=None):
        self._query_id = 4242
        self.result = SimpleNamespace(id=result_id)
        self.clicked = []
        self.click_error = click_error

    async def click(self, entity):
        if self.click_error:
            raise self.click_error
        self.clicked.append(entity)


class _InlineClient:
    def __init__(self, result, request_error=None):
        self._result = result
        self.requests = []
        self.request_error = request_error

    async def get_entity(self, name):
        return "bot-entity"

    async def get_input_entity(self, entity):
        return ("input", entity)

    async def inline_query(self, bot_entity, query):
        return [self._result]

    async def __call__(self, request):
        if self.request_error:
            raise self.request_error
        self.requests.append(request)
        return object()


def test_inline_addressed_post_carries_thread_and_send_as():
    result = _InlineResult()
    client = _InlineClient(result)
    context = {"reply_to_msg_id": 70, "top_msg_id": 70,
               "send_as": "chat", "send_as_peer": None}
    status = asyncio.run(main.send_inline_panel(
        client, -1004, "FarvahrSelfBot", owner_id=OWNER, context=context))
    assert status == "sent"
    assert result.clicked == []  # raw addressed request, not plain click
    request = client.requests[0]
    assert request.reply_to.top_msg_id == 70
    assert request.send_as == ("input", -1004)
    assert request.id == f"panel-{OWNER}"


def test_inline_addressed_rejection_retries_plain_once():
    result = _InlineResult()
    client = _InlineClient(result, request_error=ValueError("rejected"))
    context = {"reply_to_msg_id": 70, "top_msg_id": 70,
               "send_as": None, "send_as_peer": None}
    status = asyncio.run(main.send_inline_panel(
        client, -1001, "FarvahrSelfBot", owner_id=OWNER, context=context))
    assert status == "sent"
    assert result.clicked == [-1001]


def test_inline_timeout_is_ambiguous_not_failed():
    result = _InlineResult(click_error=TimeoutError("lost"))
    client = _InlineClient(result)
    status = asyncio.run(main.send_inline_panel(
        client, -1001, "FarvahrSelfBot", owner_id=OWNER, context={}))
    assert status == "ambiguous"


# ------------------------------------------- exact live failure path

class BotResponseTimeoutError(Exception):
    pass


class _TimeoutThenOkClient(_InlineClient):
    def __init__(self, result, timeouts=1):
        super().__init__(result)
        self.timeouts = timeouts
        self.queries = 0

    async def inline_query(self, bot_entity, query):
        self.queries += 1
        if self.queries <= self.timeouts:
            raise BotResponseTimeoutError("bot did not answer in time")
        return [self._result]


def test_saved_messages_inline_timeout_retries_and_opens_panel():
    # Jawati live failure: «پنل» in Saved Messages, inline answer
    # timed out once and a link notice appeared instead of the panel.
    result = _InlineResult()
    client = _TimeoutThenOkClient(result, timeouts=1)
    status = asyncio.run(main.send_inline_panel(
        client, OWNER, "FarvahrSelfBot", owner_id=OWNER, context={}))
    assert status == "sent"
    assert client.queries == 2
    assert result.clicked == [OWNER]


def test_inline_answer_never_waits_on_slow_database():
    async def slow_panel_text(uid):
        await asyncio.sleep(30)
        return "late"

    saved = main.salf_panel_text
    main.salf_panel_text = slow_panel_text
    main._panel_text_cache.pop(OWNER, None)
    try:
        started = time.monotonic()
        text = asyncio.run(main._instant_inline_panel_text(
            OWNER, {"first_name": "جواد"}))
        elapsed = time.monotonic() - started
    finally:
        main.salf_panel_text = saved
    assert elapsed < 3
    assert "پنل سلف" in text


def test_panel_failure_never_posts_link_notice():
    event = _event(chat_id=OWNER, sender_id=OWNER, is_private=True)
    result, calls, client = _run_owner_panel(event, inline_status="failed")
    assert result is False
    assert calls["direct"] == []  # bot cannot post to Saved Messages
    assert client.deleted == []  # command kept for a retry, no notice


def test_private_chat_direct_fallback_never_posts_to_other_person():
    event = _event(chat_id=555, sender_id=OWNER, is_private=True)
    result, calls, client = _run_owner_panel(event, inline_status="failed")
    assert result is False
    assert calls["direct"] == []
    assert client.deleted == []
