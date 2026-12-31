import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import main
from panel_entry import extract_rich_buttons, strip_rich_buttons
from telegram_games import GAMES, parse_game_command, send_game


def test_all_game_commands():
    assert parse_game_command("گل") == ("فوتبال", "⚽")
    assert parse_game_command(" فوتبال ") == ("فوتبال", "⚽")
    assert parse_game_command("بسکتبال") == ("بسکتبال", "🏀")
    assert parse_game_command("تاس") == ("تاس", "🎲")
    assert parse_game_command("دارت") == ("دارت", "🎯")
    assert parse_game_command("بولینگ") == ("بولینگ", "🎳")
    assert parse_game_command("اسلات") == ("اسلات", "🎰")
    assert len(GAMES) == 6
    assert parse_game_command("گل بزن") is None
    assert parse_game_command("توپ") is None
    assert parse_game_command("") is None


class FakeClient:
    def __init__(self):
        self.requests = []
        self.deleted = []
        self.saved = []

    async def get_input_entity(self, entity):
        return ("input", entity)

    async def __call__(self, request):
        self.requests.append(request)
        return SimpleNamespace()

    async def delete_messages(self, entity, ids, revoke=True):
        self.deleted.append((entity, ids, revoke))

    async def send_message(self, entity, text, **kwargs):
        self.saved.append((entity, text))


def test_send_game_one_official_emoji_in_topic():
    client = FakeClient()
    asyncio.run(send_game(
        client, "chat", "⚽",
        context={"reply_to_msg_id": 50, "top_msg_id": 40,
                 "send_as": "chat"}))
    assert len(client.requests) == 1
    request = client.requests[0]
    assert request.media.emoticon == "⚽"
    assert request.reply_to.reply_to_msg_id == 50
    assert request.reply_to.top_msg_id == 40
    assert request.send_as == ("input", "chat")
    assert request.message == ""


def _event(client, text, *, out=True, sender_id=111):
    async def get_input_chat():
        return "chat-entity"

    return SimpleNamespace(
        out=out, sender_id=sender_id, chat_id=-100123, client=client,
        chat="chat-entity", is_channel=False, is_group=True,
        get_input_chat=get_input_chat,
        message=SimpleNamespace(id=77, reply_to=None))


def test_owner_command_deletes_and_sends_once():
    client = FakeClient()

    async def run():
        assert await main.handle_telegram_game_command(
            _event(client, "بسکتبال"), "111", "بسکتبال")
        await asyncio.sleep(0.05)

    asyncio.run(run())
    assert len(client.requests) == 1
    assert client.requests[0].media.emoticon == "🏀"
    assert client.deleted and client.deleted[0][1] == [77]


def test_ordinary_member_does_not_trigger():
    client = FakeClient()
    event = _event(client, "گل", out=False, sender_id=222)
    handled = asyncio.run(
        main.handle_telegram_game_command(event, "111", "گل"))
    assert handled is False
    assert client.requests == []
    assert client.deleted == []


def test_games_page_aligned_period_only():
    page = main.telegram_games_view()
    assert "بازی‌های تلگرام" in page
    for name, words, _emoji in GAMES:
        assert name in page
        for word in words:
            assert word in page
    assert "تصادفی" in page
    for mark in "،؛؟!":
        assert mark not in page
    markup = main.normalize_markup(extract_rich_buttons(page))
    rows = markup["inline_keyboard"]
    labels = [b["text"] for row in rows for b in row]
    assert any("بازگشت" in label for label in labels)
    assert any("بستن پنل" in label for label in labels)
    last = rows[-1]
    assert "بستن پنل" in last[0]["text"]
    assert "بازگشت" in last[-1]["text"]
    assert "tg-button" not in strip_rich_buttons(page)


if __name__ == "__main__":
    test_all_game_commands()
    test_send_game_one_official_emoji_in_topic()
    test_owner_command_deletes_and_sends_once()
    test_ordinary_member_does_not_trigger()
    test_games_page_aligned_period_only()
    print("telegram_games tests passed")
