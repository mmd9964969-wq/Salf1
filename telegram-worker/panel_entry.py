"""Panel entry routing helpers for FarvahrSelf.

The panel is the bot main menu. When the owner writes «پنل» anywhere
(a private chat with someone else, a group, Saved Messages, a channel),
the same menu opens right there through @FarvahrSelfBot as an inline
result of the bot, so the message carries the bot buttons and shows
«via @FarvahrSelfBot». It is never replaced by a notice telling the
owner to go open the panel somewhere else; the redirect notice below
remains only as a last resort when inline mode is unavailable and the
bot cannot post to the destination either.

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


def panel_deep_link(bot_username: str | None) -> str:
    return f"https://t.me/{panel_bot_username(bot_username)}?start={PANEL_START_PAYLOAD}"


def panel_redirect_text(bot_username: str | None) -> str:
    username = panel_bot_username(bot_username)
    return (
        "<b>پنل سلف</b>\n\n"
        f"پنل از طریق @{username} باز می‌شود.\n"
        "برای باز کردن پنل دکمه زیر را بزنید."
    )


def panel_redirect_markup(bot_username: str | None) -> dict:
    """Bot API inline markup for the redirect notice."""
    return {
        "inline_keyboard": [
            [{"text": "› باز کردن پنل", "url": panel_deep_link(bot_username)}]
        ]
    }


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
            [btn("› تنظیمات سلف", "panel_self", "self"),
             btn("› حساب من", "panel_account", "account")],
            [btn("› مدیریت سلف", "manage"),
             btn("› پشتیبانی", "support")],
            [btn("› خرید جم", "shop"),
             btn("› کانال فروهر سلف", "channel")],
            [btn("› بستن پنل", "panel_close")],
        ]
    }


INLINE_PANEL_QUERY = "panel"
INLINE_CALLBACK_PREFIX = "ip"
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
                        plain_html: str | None = None) -> dict:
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
        "id": f"panel-{int(owner_id)}",
        "title": "پنل سلف",
        "description": "منوی اصلی سلف",
        "input_message_content": content,
        "reply_markup": bind_markup(markup, owner_id),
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
