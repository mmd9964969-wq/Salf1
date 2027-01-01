"""Panel entry routing helpers for FarvahrSelf.

The panel is the bot main menu. When the owner writes «پنل» anywhere
(a private chat with someone else, a group, Saved Messages, a channel),
the same menu opens right there through @FarvahrSelfBot as an inline
result of the bot, so the message carries the bot buttons and shows
«via @FarvahrSelfBot». It is never replaced by a notice telling the
owner to go open the panel somewhere else.

Inline panel buttons are bound to the panel owner: another person who
sees the panel in a shared chat cannot drive the owner self account
by pressing its buttons.
"""

import copy
import re

DEFAULT_PANEL_BOT_USERNAME = "FarvahrSelfBot"
PANEL_START_PAYLOAD = "panel"


def panel_bot_username(bot_username: str | None) -> str:
    """Live bot username when known, otherwise the official one."""
    username = str(bot_username or "").strip().lstrip("@")
    return username or DEFAULT_PANEL_BOT_USERNAME


def is_panel_start_payload(payload: str | None) -> bool:
    return str(payload or "").strip().lower() == PANEL_START_PAYLOAD


def unified_panel_markup(button_factory=None) -> dict:
    """One markup for the main menu and the panel.

    ``button_factory(text, callback_data, emoji_key)`` lets main.py attach
    custom-emoji icons; without it plain buttons are built.
    """

    def btn(text, callback_data, emoji_key=None):
        if button_factory is not None:
            return button_factory(text, callback_data, emoji_key)
        return {"text": text, "callback_data": callback_data}

    return {
        "inline_keyboard": [
            [btn("› حساب من", "panel_account", "account"),
             btn("› تنظیمات سلف", "panel_self", "self")],
            [btn("› پشتیبانی", "support"),
             btn("› مدیریت سلف", "manage")],
            [btn("› خرید جم", "shop"),
             btn("› کانال فروهر سلف", "channel")],
            [btn("› راهنما", "guide"),
             btn("› بستن پنل", "panel_close")],
        ]
    }


INLINE_PANEL_QUERY = "panel"
INLINE_GUIDE_QUERY = "guide"
INLINE_CALLBACK_PREFIX = "ip"

_PANEL_COMMANDS = {"پنل", "panel", "/panel"}


def is_panel_command_text(text: str | None) -> bool:
    """True when the whole message is the panel command.

    Accepts «پنل», ``panel`` and ``/panel`` (including the group form
    ``/panel@FarvahrSelfBot``), with surrounding spaces, a ZWNJ or one
    trailing punctuation mark. A sentence that merely contains the
    word is not the command.
    """
    normalized = " ".join(str(text or "").replace("‌", "").split()).casefold()
    normalized = normalized.rstrip(".!؟?。")
    if normalized.startswith("/panel@"):
        normalized = "/panel"
    return normalized in _PANEL_COMMANDS


def _bare_peer_id(value) -> int:
    """Bare id of a marked (-100…) or plain peer id, 0 when unknown."""
    try:
        number = abs(int(value))
    except (TypeError, ValueError):
        return 0
    text = str(number)
    if text.startswith("100") and len(text) > 3:
        return int(text[3:])
    return number


def panel_sender_is_self(outgoing, sender_id, chat_id, customer_id) -> bool:
    """True when this message was written by the connected self account.

    The handler runs on that account's own client, so an outgoing
    message is the account owner's wherever it was written: a private
    chat, Saved Messages, a group, a forum topic, a discussion
    comment, an anonymous-admin post (sender is the group) or a
    broadcast-channel post (sender is the channel). Checking
    ``sender_id == customer_id`` rejected exactly those channel and
    anonymous posts. An incoming message only counts when its sender
    is the account itself; another member writing «پنل» in the same
    group is incoming on this client and never opens this panel, and
    on their own activated client it opens theirs.
    """
    if outgoing:
        return True
    try:
        return sender_id is not None and int(sender_id) == int(customer_id)
    except (TypeError, ValueError):
        return False


def panel_chat_type(event, owner_id: int, bot_user_id: int = 0) -> str:
    """Stable chat type for a panel command event.

    A megagroup is both ``is_channel`` and ``is_group`` in Telethon;
    it is a supergroup here, never a broadcast channel. Discussion
    groups are megagroups too.
    """
    chat_id = getattr(event, "chat_id", None)
    if getattr(event, "is_private", False):
        if (
            getattr(event, "out", False)
            and chat_id is not None
            and int(chat_id) == int(owner_id)
        ):
            return "saved_messages"
        if bot_user_id and chat_id is not None and int(chat_id) == int(bot_user_id):
            return "bot_private"
        return "private"
    chat = getattr(event, "chat", None)
    if bool(getattr(chat, "megagroup", False)) or bool(
        getattr(chat, "gigagroup", False)
    ):
        return "supergroup"
    if getattr(event, "is_group", False) and not getattr(event, "is_channel", False):
        return "group"
    if getattr(event, "is_channel", False):
        # A channel-like peer that is also a group is a supergroup.
        return "supergroup" if getattr(event, "is_group", False) else "channel"
    if getattr(event, "is_group", False):
        return "group"
    return "other"


def panel_delivery_context(message, sender_id, chat_id, customer_id) -> dict:
    """Where exactly the panel must land, from the command message.

    Returns the reply/thread addressing that keeps the panel in the
    same forum topic or channel-discussion comment thread instead of
    the chat's main stream, plus whether the panel must be posted as
    the channel/group itself (broadcast channel, anonymous admin, or
    commenting as a channel), because the user account cannot post
    there as itself. A plain reply keeps no quote: the panel stands
    on its own in the same conversation.
    """
    reply = getattr(message, "reply_to", None)
    forum_topic = bool(getattr(reply, "forum_topic", False))
    reply_msg_id = int(getattr(reply, "reply_to_msg_id", 0) or 0) or None
    top_id = int(getattr(reply, "reply_to_top_id", 0) or 0) or None
    thread_id = top_id or (reply_msg_id if forum_topic else None)

    context = {
        "reply_to_msg_id": None,
        "top_msg_id": None,
        "message_thread_id": None,
        "discussion_top_id": None,
        "send_as": None,
        "send_as_peer": None,
    }
    if thread_id:
        context["reply_to_msg_id"] = reply_msg_id or thread_id
        context["top_msg_id"] = thread_id
        if forum_topic:
            context["message_thread_id"] = thread_id
        else:
            context["discussion_top_id"] = thread_id

    try:
        sender = int(sender_id) if sender_id is not None else None
    except (TypeError, ValueError):
        sender = None
    if sender is not None and sender < 0 and sender != int(customer_id):
        if _bare_peer_id(sender) == _bare_peer_id(chat_id):
            context["send_as"] = "chat"
        else:
            # Commenting/posting as another channel the account admins.
            context["send_as"] = "sender"
            context["send_as_peer"] = getattr(message, "from_id", None)
    return context
_RICH_BUTTON_RE = re.compile(
    r'<tg-button\b[^>]*\bdata="([^"]+)"[^>]*>(.*?)</tg-button>',
    re.DOTALL,
)
_RICH_BUTTON_ROW_RE = re.compile(
    r"<tg-button-row\b[^>]*>(.*?)</tg-button-row>", re.DOTALL
)


def is_inline_panel_query(query: str | None) -> bool:
    """«@FarvahrSelfBot», «@FarvahrSelfBot panel» and «@FarvahrSelfBot پنل»."""
    normalized = str(query or "").strip().lstrip("/").casefold()
    return normalized in {"", "panel", "پنل"}


def is_inline_guide_query(query: str | None) -> bool:
    normalized = str(query or "").strip().lstrip("/").casefold()
    return normalized in {"guide", "راهنما"} or normalized.startswith("guide:")


def inline_guide_section(query: str | None) -> str:
    normalized = str(query or "").strip().lstrip("/").casefold()
    if normalized.startswith("guide:"):
        section = normalized.split(":", 1)[1].strip()
        return section if section.startswith("guide_") else ""
    return ""


def is_guide_command_text(text: str | None) -> bool:
    normalized = " ".join(str(text or "").replace("‌", "").split()).casefold()
    normalized = normalized.rstrip(".!؟?。")
    if normalized.startswith("/guide@"):
        normalized = "/guide"
    return normalized in {"راهنما", "guide", "/guide"}


def bind_callback_data(data: str, owner_id: int) -> str:
    data = str(data or "")
    if parse_bound_callback(data) is not None:
        return data
    return f"{INLINE_CALLBACK_PREFIX}:{int(owner_id)}:{data}"


def parse_bound_callback(data: str | None):
    match = re.match(r"^ip:(\d+):(.+)$", str(data or ""), re.DOTALL)
    if not match:
        return None
    return int(match.group(1)), match.group(2)


def bind_markup(markup: dict | None, owner_id: int) -> dict | None:
    """Copy of the markup with every callback bound to the panel owner."""
    if not markup:
        return markup
    bound = copy.deepcopy(markup)
    for row in bound.get("inline_keyboard", []):
        for button in row:
            if button.get("callback_data"):
                button["callback_data"] = bind_callback_data(
                    button["callback_data"], owner_id
                )
    return bound


def bind_rich_button_data(text: str, owner_id: int) -> str:
    """Bind callback data embedded in Rich Message <tg-button> rows."""

    def replace(match):
        return (
            match.group(1)
            + bind_callback_data(match.group(2), owner_id)
            + match.group(3)
        )

    return re.sub(
        r'(<tg-button\b[^>]*\bdata=")([^"]+)(")', replace, str(text or "")
    )


def _rich_button_dict(match) -> dict:
    attrs = match.group(0).split(">", 1)[0]
    data_match = re.search(r'\bdata="([^"]+)"', attrs)
    style_match = re.search(r'\bstyle="(primary|success|danger)"', attrs)
    button = {
        "text": re.sub(r"<[^>]+>", "", match.group(2)).strip(),
        "callback_data": data_match.group(1) if data_match else match.group(1),
    }
    if style_match:
        button["style"] = style_match.group(1)
    return button


def extract_rich_buttons(text: str) -> dict | None:
    """Inline keyboard equivalent of Rich Message button rows, if any.

    The glass style of each in text button is carried over so the
    outside keyboard and the rich card show the same colors.
    """
    source = str(text or "")
    rows = []
    row_spans = []
    for row_match in _RICH_BUTTON_ROW_RE.finditer(source):
        row_spans.append(row_match.span())
        row = [
            _rich_button_dict(match)
            for match in _RICH_BUTTON_RE.finditer(row_match.group(1))
        ]
        if row:
            rows.append(row)
    loose = [
        _rich_button_dict(match)
        for match in _RICH_BUTTON_RE.finditer(source)
        if not any(start <= match.start() < end for start, end in row_spans)
    ]
    rows.extend([button] for button in loose)
    return {"inline_keyboard": rows} if rows else None


def plain_html_text(source: str) -> str:
    """Bot API HTML version of a panel page, for non-rich inline edits."""
    text = str(source or "").replace("\\n", "\n")
    text = text.replace("[[RICH_DIVIDER]]", "\n")
    text = _RICH_BUTTON_ROW_RE.sub("", text)
    text = _RICH_BUTTON_RE.sub("", text)
    text = re.sub(r"<figure>.*?</figure>", "", text, flags=re.S)
    text = re.sub(r"<img\b[^>]*>", "", text)
    text = re.sub(r"</?(?:p|h[1-6]|li|tr|ul|ol|table|thead|tbody)[^>]*>", "\n", text)
    text = re.sub(r"</?(?:td|th)[^>]*>", " | ", text)
    text = re.sub(r"<hr\s*/?>", "\n", text)
    text = re.sub(
        r"</?(?!(?:b|strong|i|em|u|s|strike|del|code|pre|blockquote|a|tg-emoji|tg-spoiler)\b)[a-zA-Z][^>]*>",
        "",
        text,
    )
    text = re.sub(r"[◈⛂★]\s*", "", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() or "<b>پنل سلف</b>"


def inline_panel_result(owner_id: int, rich_html: str, markup: dict,
                        plain_html: str | None = None,
                        result_id: str | None = None,
                        title: str = "پنل سلف",
                        description: str = "منوی اصلی سلف") -> dict:
    """The panel itself as an inline result of @FarvahrSelfBot."""
    if plain_html is not None:
        content = {
            "message_text": plain_html,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
    else:
        content = {"rich_message": {"html": rich_html, "is_rtl": True}}
    return {
        "type": "article",
        "id": result_id or f"panel-{int(owner_id)}",
        "title": title,
        "description": description,
        "input_message_content": content,
        **({"reply_markup": bind_markup(markup, owner_id)} if markup else {}),
    }


def strip_rich_buttons(text: str) -> str:
    """Remove in text button rows from a rich panel page.

    Panel pages show title and status and explanation in the rich
    text only. The glass buttons live below the message.
    """
    source = str(text or "")
    source = _RICH_BUTTON_ROW_RE.sub("", source)
    source = _RICH_BUTTON_RE.sub("", source)
    source = re.sub(r"\n{3,}", "\n\n", source)
    return source.strip()
