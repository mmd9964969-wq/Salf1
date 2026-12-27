"""Channel clock: put the existing SALF1 clock into a channel title.

Pure logic plus one injected-client apply helper, so tests need no
Telethon. The time text itself is rendered by main.clock_format_time,
which applies the existing clock font via runtime_guards.apply_clock_font;
no new font list lives here.
"""
from __future__ import annotations

import re

from runtime_guards import CLOCK_FONT_DIGITS

MODE_BESIDE = "beside"
MODE_ONLY = "only"
MODES = (MODE_BESIDE, MODE_ONLY)

# Telegram rate-limits channel title edits hard: never edit a title
# more often than this, and only when the rendered minute changed.
MIN_INTERVAL_SECONDS = 60
TITLE_LIMIT = 255

_COMMANDS = {
    "ساعت کانال روشن": MODE_BESIDE,
    "ساعت کانال کنار اسم": MODE_BESIDE,
    "ساعت کانال فقط ساعت": MODE_ONLY,
    "ساعت کانال خاموش": "off",
    "ساعت کانال وضعیت": "status",
}


def parse_command(text: str):
    """Return 'beside'/'only'/'off'/'status' or None for other text."""
    normalized = " ".join(str(text or "").strip().split())
    return _COMMANDS.get(normalized)


def minute_config(config: dict) -> dict:
    """Copy of the clock config with seconds forced off for titles."""
    cfg = dict(config or {})
    fmt = str(cfg.get("format") or "24_seconds")
    cfg["format"] = {"24_seconds": "24", "12_seconds": "12"}.get(fmt, fmt)
    cfg["show_seconds"] = False
    return cfg


_DIGIT_CHARS = "0123456789۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩" + "".join(
    CLOCK_FONT_DIGITS.values()
)
_TIME_TOKEN = (
    r"[" + re.escape(_DIGIT_CHARS) + r"]{1,2}[:·\-|]"
    r"[" + re.escape(_DIGIT_CHARS) + r"]{2}"
    r"(?:[:·\-|][" + re.escape(_DIGIT_CHARS) + r"]{2})?"
    r"(?:\s*(?:AM|PM))?"
)
_SUFFIX_RE = re.compile(r"\s*\|\s*" + _TIME_TOKEN + r"\s*$", re.IGNORECASE)
_ONLY_RE = re.compile(r"^\s*" + _TIME_TOKEN + r"\s*$", re.IGNORECASE)


def strip_clock_suffix(title: str) -> str:
    """Base title with an existing clock suffix removed.

    'My Channel | 𝟭𝟲:𝟮𝟮' -> 'My Channel'; a title that is only a clock
    becomes '' (original base unknown). Other titles pass through.
    """
    value = str(title or "").strip()
    if _ONLY_RE.match(value):
        return ""
    return _SUFFIX_RE.sub("", value).strip()


def render_channel_title(base_title: str, time_text: str, mode: str) -> str:
    """Title for the mode; base is truncated so the clock stays whole."""
    clock = str(time_text or "").strip()
    if mode == MODE_ONLY or not str(base_title or "").strip():
        return clock[:TITLE_LIMIT]
    suffix = f" | {clock}"
    base = str(base_title).strip()
    room = TITLE_LIMIT - len(suffix)
    if len(base) > room:
        base = base[: max(0, room)].rstrip()
    return f"{base}{suffix}" if base else clock[:TITLE_LIMIT]


def is_broadcast_channel(entity) -> bool:
    """True for broadcast channels, not megagroups/gigagroups."""
    if entity is None:
        return False
    if bool(getattr(entity, "megagroup", False)) or bool(
        getattr(entity, "gigagroup", False)
    ):
        return False
    return bool(getattr(entity, "broadcast", False))


def can_edit_channel(entity) -> bool:
    """Creator, or admin holding the change-info right."""
    if entity is None:
        return False
    if bool(getattr(entity, "creator", False)):
        return True
    rights = getattr(entity, "admin_rights", None)
    return bool(rights is not None and getattr(rights, "change_info", False))


def normalize_channels(value) -> list[dict]:
    """Clean stored channel entries; unknown/duplicate ids dropped."""
    entries: list[dict] = []
    seen: set[int] = set()
    if not isinstance(value, list):
        return entries
    for item in value:
        if not isinstance(item, dict):
            continue
        try:
            channel_id = int(item.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if not channel_id or channel_id in seen:
            continue
        seen.add(channel_id)
        mode = str(item.get("mode") or MODE_BESIDE)
        entry = {
            "id": channel_id,
            "base_title": str(item.get("base_title") or "")[:TITLE_LIMIT],
            "mode": mode if mode in MODES else MODE_BESIDE,
            "enabled": bool(item.get("enabled")),
            "pending_restore": bool(item.get("pending_restore")),
            "last_error": str(item.get("last_error") or ""),
        }
        access_hash = item.get("access_hash")
        if access_hash not in (None, ""):
            try:
                entry["access_hash"] = int(access_hash)
            except (TypeError, ValueError):
                pass
        entries.append(entry)
    return entries


def find_channel(channels: list[dict], channel_id: int):
    for entry in channels:
        if int(entry.get("id") or 0) == int(channel_id):
            return entry
    return None


def upsert_channel(channels: list[dict], entry: dict) -> list[dict]:
    result = [c for c in channels if int(c.get("id") or 0) != int(entry["id"])]
    result.append(entry)
    return result


def due(last_title, last_at, next_allowed, title, now_mono, force=False) -> str:
    """'apply', 'unchanged', 'cadence' or 'flood' for a title edit."""
    if last_title == title:
        return "unchanged"
    if now_mono < float(next_allowed or 0):
        return "flood"
    if not force and last_at is not None:
        if now_mono - float(last_at) < MIN_INTERVAL_SECONDS:
            return "cadence"
    return "apply"


async def apply_title(edit_title, title: str) -> dict:
    """Run one injected title edit; FloodWait-like errors stay honest.

    edit_title is an async callable taking the new title (main wraps
    channels.EditTitleRequest). Returns ok / flood_wait+seconds / error.
    """
    try:
        await edit_title(title)
    except Exception as exc:  # noqa: BLE001 - reported, never hidden
        seconds = getattr(exc, "seconds", None)
        if type(exc).__name__ == "FloodWaitError" and seconds is not None:
            return {"ok": False, "reason": "flood_wait",
                    "seconds": max(1, int(seconds))}
        return {"ok": False, "reason": "edit_failed",
                "error": f"{type(exc).__name__}: {exc}"}
    return {"ok": True, "changed": True}
