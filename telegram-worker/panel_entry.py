"""Panel entry routing helpers for FarvahrSelf.

The panel itself lives in the bot chat (@FarvahrSelfBot). When the owner
writes «پنل» somewhere the bot cannot post (a private chat with someone
else, a group the bot is not in, Saved Messages, a channel), the self
account must not stay silent: it rewrites its own command message into a
short notice that the panel opens through @FarvahrSelfBot, with a button
that deep-links straight to the panel.

The bot main menu and the panel are one and the same screen, so the
unified markup below is shared by /start, the home callback and «پنل».
"""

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
            [btn("› حساب کاربری", "panel_account", "account"),
             btn("› تنظیمات سلف", "panel_self", "self")],
            [btn("› اتوماسیون", "panel_automation", "automation"),
             btn("› محافظت", "panel_protection", "protection")],
            [btn("› ابزارها", "panel_tools", "tools"),
             btn("› سیستم", "panel_system", "system")],
            [btn("› مدیریت سلف", "manage"),
             btn("› الماس رایگان", "referral")],
            [btn("› شاپ جم", "shop"),
             btn("› پشتیبانی", "support")],
            [btn("› کانال رسمی", "channel")],
        ]
    }
