"""Pure runtime guards shared by SALF1 event handling and clock setup."""
from __future__ import annotations

# Roles that must never touch Telegram while another instance is live.
# A standby/dry-run instance (for example an Altare image test next to the
# Railway primary) serves only its HTTP health/panel surface: it must not
# connect customer sessions, supervise/reconnect them, or call setWebhook.
STANDBY_ROLES = frozenset({"standby", "dry-run", "dry_run", "dryrun", "off", "none"})


def is_standby_role(role: str | None) -> bool:
    """Return True when SALF1_ROLE selects the no-Telegram standby mode."""
    return str(role or "").strip().lower() in STANDBY_ROLES


# Railway injects these into every deployment. The live primary runs on
# Altare; a Railway copy (for example an auto-redeploy after a merge, with
# its own stale Postgres holding copied session rows) must never connect
# the same Telegram sessions from a second IP: Telegram answers with
# AUTH_KEY_DUPLICATED and invalidates the sessions. Per-session advisory
# locks cannot help there because the two hosts use different databases,
# so any Railway deployment is forced into standby unless a human
# explicitly opts in with SALF1_ALLOW_RAILWAY=1 (only after the Altare
# primary is stopped).
RAILWAY_MARKER_KEYS = (
    "RAILWAY_ENVIRONMENT_ID",
    "RAILWAY_SERVICE_ID",
    "RAILWAY_PROJECT_ID",
    "RAILWAY_DEPLOYMENT_ID",
)


def railway_standby_reason(environ) -> str | None:
    """Return a reason when this process must stay standby on Railway."""
    environ = environ or {}
    if str(environ.get("SALF1_ALLOW_RAILWAY") or "").strip().lower() in {
        "1",
        "true",
        "yes",
    }:
        return None
    if any(str(environ.get(key) or "").strip() for key in RAILWAY_MARKER_KEYS):
        return "railway_blocked"
    return None


CLOCK_DESTINATION_KEYS = (
    "destination_name",
    "destination_bio",
    "destination_last_name",
)

CLOCK_FONT_DIGITS = {
    "bold": "𝟎𝟏𝟐𝟑𝟒𝟓𝟔𝟕𝟖𝟗",
    "monospace": "𝟶𝟷𝟸𝟹𝟺𝟻𝟼𝟽𝟾𝟿",
    "digital": "０１２３４５６７８９",
    "elegant": "𝟘𝟙𝟚𝟛𝟜𝟝𝟞𝟟𝟠𝟡",
    "sans_bold": "𝟬𝟭𝟮𝟯𝟰𝟱𝟲𝟳𝟴𝟵",
}


def apply_clock_font(value: str, font: str) -> str:
    """Apply a Unicode clock digit style, preserving separators and text."""
    target = CLOCK_FONT_DIGITS.get(str(font or ""))
    if not target:
        return str(value)
    return str(value).translate(str.maketrans("0123456789", target))


def classify_chat_type(event) -> str:
    """Return a stable Telegram chat type, treating megagroups as groups.

    Telethon may expose a megagroup as both is_channel and is_group. Some
    event/entity combinations only expose chat.megagroup or chat.gigagroup;
    those are groups too. Broadcast channels stay channels.
    """
    if bool(getattr(event, "is_private", False)):
        return "pm"

    chat = getattr(event, "chat", None)
    if (
        bool(getattr(event, "is_group", False))
        or bool(getattr(chat, "megagroup", False))
        or bool(getattr(chat, "gigagroup", False))
    ):
        return "group"

    if bool(getattr(event, "is_channel", False)):
        return "channel"
    return "other"


def clock_destination_keys(config: dict) -> tuple[str, ...]:
    """Only destinations currently supported by the live clock engine."""
    return tuple(key for key in CLOCK_DESTINATION_KEYS if bool((config or {}).get(key)))


def is_message_not_modified(result: dict) -> bool:
    """Telegram returns this 400 response when an edit is already up to date."""
    if not isinstance(result, dict) or int(result.get("error_code") or 0) != 400:
        return False
    return "message is not modified" in str(result.get("description") or "").casefold()


def clock_runtime_blocker(
    config: dict,
    *,
    account_connected: bool,
    salf_enabled: bool,
    client_connected: bool,
) -> str | None:
    """Explain why an enabled clock cannot make profile updates."""
    if not account_connected or not client_connected:
        return "account_disconnected"
    if not salf_enabled:
        return "salf_disabled"
    if not clock_destination_keys(config):
        return "destination_missing"
    return None
