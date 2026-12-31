"""Telegram animated games (بازی‌های تلگرام).

The owner writes one short command anywhere and the self sends exactly
one official Telegram animated emoji in the same conversation. Telegram
itself decides the result. The self never retries, deletes a bad
result or tries to force a win.
"""
from __future__ import annotations

# Formal name, written commands, official animated emoji.
GAMES = (
    ("فوتبال", ("گل", "فوتبال"), "⚽"),
    ("بسکتبال", ("بسکتبال",), "🏀"),
    ("تاس", ("تاس",), "🎲"),
    ("دارت", ("دارت",), "🎯"),
    ("بولینگ", ("بولینگ",), "🎳"),
    ("اسلات", ("اسلات",), "🎰"),
)

_COMMANDS = {}
for _name, _words, _emoticon in GAMES:
    for _word in _words:
        _COMMANDS[_word] = (_name, _emoticon)


def _normalize(text: str) -> str:
    return (
        str(text or "")
        .strip()
        .replace("ي", "ی")
        .replace("ك", "ک")
        .replace("\u200c", "")
        .replace("ـ", "")
    )


def parse_game_command(text: str):
    """Return (formal name, emoticon) for an exact game command."""
    return _COMMANDS.get(_normalize(text))


def is_game_command(text: str) -> bool:
    return parse_game_command(text) is not None


async def send_game(client, entity, emoticon: str, *, context=None) -> None:
    """Send one official animated emoji, addressed like the command.

    Forum topics and channel discussion threads keep their thread
    through the same delivery context the panel uses. A broadcast
    channel, anonymous admin or comment-as-channel post is sent as
    that channel or group itself. Exactly one send attempt is made.
    """
    from telethon.tl import functions, types

    context = context or {}
    reply_to = None
    if context.get("top_msg_id"):
        reply_to = types.InputReplyToMessage(
            reply_to_msg_id=int(
                context.get("reply_to_msg_id") or context["top_msg_id"]
            ),
            top_msg_id=int(context["top_msg_id"]),
        )
    send_as = None
    if context.get("send_as") == "chat":
        send_as = await client.get_input_entity(entity)
    elif context.get("send_as") == "sender" \
            and context.get("send_as_peer") is not None:
        send_as = await client.get_input_entity(context["send_as_peer"])
    request = functions.messages.SendMediaRequest(
        peer=await client.get_input_entity(entity),
        media=types.InputMediaDice(str(emoticon)),
        message="",
        reply_to=reply_to,
        send_as=send_as,
    )
    await client(request)
