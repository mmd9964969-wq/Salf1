"""Channel clock: the existing SALF1 clock in a broadcast channel title.

Pure logic plus one injected-client apply helper, so tests need no
Telethon. The time text itself is rendered by main.clock_format_time,
which applies the existing clock font via runtime_guards.apply_clock_font;
no new font list lives here.

Settings model (design: docs/channel-clock-design.md):
- Section settings live in the clock record under ``channel_clock``.
  ``None`` values inherit the clock centre (same font/format/timezone/
  digits/appearance as the profile clock).
- Each channel entry may carry ``custom_enabled`` + ``custom`` overrides;
  when custom is off the section/centre values are read again and the
  stored custom values are kept, not deleted.
"""
from __future__ import annotations

import copy
import re
from datetime import time as dt_time, timedelta

from runtime_guards import CLOCK_FONT_DIGITS

MODE_BESIDE = "beside"
MODE_ONLY = "only"
MODES = (MODE_BESIDE, MODE_ONLY)
POSITION_AFTER = "after"
POSITION_BEFORE = "before"
POSITIONS = (POSITION_AFTER, POSITION_BEFORE)
NAME_SEPARATORS = ("|", "-", "·", "—", " ")

# Telegram rate-limits channel title edits hard: never edit a title
# more often than this, and only when the rendered minute changed.
MIN_INTERVAL_SECONDS = 60
# A minute clock must be anchored to the start of the minute.  If an
# edit is allowed late in a minute (for example at :47), the 60-second
# cadence then keeps every later edit at :47, so the title shows the
# previous minute for most of each minute and looks 1-2 minutes late.
# Automatic edits therefore run only in this short boundary window;
# a late/flood-delayed edit waits for the next boundary and re-anchors.
BOUNDARY_WINDOW_SECONDS = 8
TITLE_LIMIT = 255
PAGE_SIZE = 10

_COMMANDS = {
    "ساعت کانال روشن": MODE_BESIDE,
    "ساعت کانال کنار اسم": MODE_BESIDE,
    "ساعت کانال فقط ساعت": MODE_ONLY,
    "ساعت کانال قبل از اسم": "before",
    "ساعت کانال بعد از اسم": "after",
    "ساعت کانال خاموش": "off",
    "ساعت کانال وضعیت": "status",
    "ساعت کانال پیش‌نمایش": "preview",
    "ساعت کانال پیش نمایش": "preview",
    "ساعت کانال اعمال فوری": "apply",
    "ساعت کانال حذف": "delete",
}

TEMPLATE_VARIABLES = (
    "{BASE_NAME}", "{TIME}", "{HH}", "{MM}",
    "{DATE}", "{DAY}", "{CITY}", "{TZ}", "{UTC}",
)
DEFAULT_TEMPLATE_BESIDE = "{BASE_NAME} | {TIME}"
DEFAULT_TEMPLATE_ONLY = "{TIME}"

# Keys that may be inherited from the clock centre (None = inherit).
INHERIT_KEYS = (
    "timezone", "city", "format", "digits", "separator", "font",
    "show_city", "show_timezone", "show_date", "show_day",
)
# Keys a section/profile/custom override may carry.
SETTING_KEYS = INHERIT_KEYS + (
    "mode", "position", "name_separator", "separator_spaces",
    "show_ampm", "template_beside", "template_only", "template_custom",
    "schedule_enabled", "schedule_start", "schedule_end", "schedule_days",
)
SECTION_KEYS = SETTING_KEYS + (
    "retry", "queue", "logging", "debug", "cache",
)
STATS_KEYS = ("success", "failed", "retry", "skipped", "flood")


def empty_stats() -> dict:
    stats = {key: 0 for key in STATS_KEYS}
    stats.update({"last_success": "", "last_error": "", "last_error_at": ""})
    return stats


def normalize_stats(value) -> dict:
    stats = empty_stats()
    if isinstance(value, dict):
        for key in STATS_KEYS:
            try:
                stats[key] = max(0, int(value.get(key) or 0))
            except (TypeError, ValueError):
                stats[key] = 0
        for key in ("last_success", "last_error", "last_error_at"):
            stats[key] = str(value.get(key) or "")[:200]
    return stats


def bump_stats(stats: dict, key: str, amount: int = 1) -> dict:
    result = normalize_stats(stats)
    if key in STATS_KEYS:
        result[key] += int(amount)
    return result


def default_section() -> dict:
    section = {key: None for key in INHERIT_KEYS}
    section.update({
        "mode": MODE_BESIDE,
        "position": POSITION_AFTER,
        "name_separator": "|",
        "separator_spaces": True,
        "show_ampm": True,
        "template_beside": DEFAULT_TEMPLATE_BESIDE,
        "template_only": DEFAULT_TEMPLATE_ONLY,
        "template_custom": False,
        "schedule_enabled": False,
        "schedule_start": "00:00",
        "schedule_end": "23:59",
        "schedule_days": [0, 1, 2, 3, 4, 5, 6],
        "retry": True,
        "queue": True,
        "logging": True,
        "debug": False,
        "cache": True,
        "profiles": [],
        "stats": empty_stats(),
    })
    return section


def _clean_days(value) -> list:
    days = []
    if isinstance(value, (list, tuple, set)):
        for item in value:
            try:
                day = int(item)
            except (TypeError, ValueError):
                continue
            if 0 <= day <= 6 and day not in days:
                days.append(day)
    return sorted(days)


def _clean_time(value, fallback):
    text = str(value or "")
    return text if re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text) else fallback


def clean_settings(value, *, section=False) -> dict:
    """Whitelisted, type-checked settings dict (unknown keys dropped)."""
    source = value if isinstance(value, dict) else {}
    keys = SECTION_KEYS if section else SETTING_KEYS
    result = {}
    for key in keys:
        if key not in source:
            continue
        item = source[key]
        if key in INHERIT_KEYS:
            if item is None:
                result[key] = None
            elif key.startswith("show_"):
                result[key] = bool(item)
            else:
                result[key] = str(item)[:80]
        elif key == "mode":
            result[key] = item if item in MODES else MODE_BESIDE
        elif key == "position":
            result[key] = item if item in POSITIONS else POSITION_AFTER
        elif key == "name_separator":
            result[key] = item if item in NAME_SEPARATORS else "|"
        elif key in ("separator_spaces", "show_ampm", "template_custom",
                     "schedule_enabled", "retry", "queue", "logging",
                     "debug", "cache"):
            result[key] = bool(item)
        elif key in ("template_beside", "template_only"):
            result[key] = str(item or "")[:TITLE_LIMIT]
        elif key == "schedule_start":
            result[key] = _clean_time(item, "00:00")
        elif key == "schedule_end":
            result[key] = _clean_time(item, "23:59")
        elif key == "schedule_days":
            result[key] = _clean_days(item)
    return result


def normalize_section(value) -> dict:
    section = default_section()
    if isinstance(value, dict):
        section.update(clean_settings(value, section=True))
        profiles = []
        for item in value.get("profiles") or []:
            if not isinstance(item, dict):
                continue
            profiles.append({
                "name": str(item.get("name") or "پروفایل")[:60],
                "config": clean_settings(item.get("config")),
            })
        section["profiles"] = profiles[-10:]
        section["stats"] = normalize_stats(value.get("stats"))
    return section


def generated_template(position=POSITION_AFTER, separator="|",
                       spaces=True) -> str:
    joiner = separator if separator == " " else (
        f" {separator} " if spaces else separator)
    if position == POSITION_BEFORE:
        return "{TIME}" + joiner + "{BASE_NAME}"
    return "{BASE_NAME}" + joiner + "{TIME}"


def is_generated_template(template) -> bool:
    return any(
        str(template or "") == generated_template(pos, sep, spaces)
        for pos in POSITIONS for sep in NAME_SEPARATORS
        for spaces in (True, False)
    )


def parse_command(text: str):
    """Return the action for an exact «ساعت کانال ...» command or None."""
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
_SUFFIX_RE = re.compile(
    r"\s*(?:\||-|·|—)?\s*" + _TIME_TOKEN + r"\s*$", re.IGNORECASE)
_PREFIX_RE = re.compile(
    r"^\s*" + _TIME_TOKEN + r"\s*(?:\||-|·|—)\s*", re.IGNORECASE)
_ONLY_RE = re.compile(r"^\s*" + _TIME_TOKEN + r"\s*$", re.IGNORECASE)


def strip_clock_suffix(title: str) -> str:
    """Base title with an existing clock (suffix or prefix) removed.

    'My Channel | 𝟭𝟲:𝟮𝟮' -> 'My Channel'; '16:22 | My Channel' ->
    'My Channel'; a title that is only a clock becomes '' (original
    base unknown). Other titles pass through.
    """
    value = str(title or "").strip()
    if _ONLY_RE.match(value):
        return ""
    without_prefix = _PREFIX_RE.sub("", value).strip()
    if without_prefix and without_prefix != value:
        return without_prefix
    stripped = _SUFFIX_RE.sub("", value).strip()
    # Only accept the suffix strip when a separator/clock was really
    # there; _SUFFIX_RE also matches a trailing bare time token.
    return stripped


def is_own_clock_title(current, last_title, new_title, base_title,
                       mode=None, template_only=None) -> bool:
    """True when ``current`` is a clock title this feature may replace.

    A clock-only title such as ``- 𝟷𝟸:𝟸𝟿`` strips to ``""``, which
    never equals a stored base title like ``"O"``. Treating that as a
    manual/external rename permanently froze RedSpiralEye after the
    stored ``last_title`` fell behind the live title. In only mode, a
    title matching the configured fixed template parts around a time
    token is our own clock, even when it is not the last title we
    recorded. A genuinely different manual name stays external.
    """
    current_text = str(current or "").strip()
    if current_text in {
            str(last_title or "").strip(),
            str(new_title or "").strip(),
            str(base_title or "").strip()}:
        return True
    if strip_clock_suffix(current_text) == str(base_title or "").strip():
        return True
    if mode != MODE_ONLY:
        return False
    template = str(template_only or DEFAULT_TEMPLATE_ONLY).strip()
    if "{TIME}" not in template:
        template = DEFAULT_TEMPLATE_ONLY
    pattern = ""
    pos = 0
    for match in re.finditer(r"\{[^{}]+\}", template):
        pattern += re.escape(template[pos:match.start()])
        pattern += _TIME_TOKEN if match.group(0) == "{TIME}" else r".+?"
        pos = match.end()
    pattern += re.escape(template[pos:])
    return bool(re.fullmatch(pattern, current_text, re.IGNORECASE))


def render_channel_title(base_title: str, time_text: str, mode: str,
                         position: str = POSITION_AFTER,
                         separator: str = "|", spaces: bool = True) -> str:
    """Title for the mode; base is truncated so the clock stays whole."""
    template = (DEFAULT_TEMPLATE_ONLY if mode == MODE_ONLY
                else generated_template(position, separator, spaces))
    return render_template(template, {"{TIME}": str(time_text or "").strip()},
                           base_title)


def normalize_template(template: str, mode: str) -> str:
    """Canonical smart template for a mode.

    Beside-name users naturally type only the part that goes next to
    the name, e.g. ``- {TIME}``. That used to be rejected for missing
    {BASE_NAME}, so the variable never reached the channel title.
    Treat such a fragment as the suffix of the base name instead:
    ``- {TIME}`` -> ``{BASE_NAME} - {TIME}``.
    """
    value = str(template or "").strip()
    if mode == MODE_BESIDE and value and "{BASE_NAME}" not in value:
        return "{BASE_NAME} " + value
    return value


def validate_template(template: str, mode: str):
    """(ok, error_text) for a smart title template."""
    value = str(template or "").strip()
    if not value:
        return False, "قالب عنوان خالی است."
    for token in re.findall(r"\{[^{}]*\}", value):
        if token not in TEMPLATE_VARIABLES:
            return False, f"متغیر {token} مجاز نیست."
    if mode == MODE_ONLY and "{BASE_NAME}" in value:
        return False, "در حالت فقط ساعت، قالب نباید {BASE_NAME} داشته باشد."
    fixed = value
    for token in TEMPLATE_VARIABLES:
        fixed = fixed.replace(token, "")
    if len(fixed) > TITLE_LIMIT:
        return False, "بخش ثابت قالب از سقف عنوان کانال بلندتر است."
    return True, ""


def render_template(template: str, values: dict, base_title: str = "") -> str:
    """Render a title template; the base name shrinks, the clock stays."""
    value = str(template or DEFAULT_TEMPLATE_ONLY)
    base = str(base_title or "").strip()
    rendered = value
    for token, replacement in (values or {}).items():
        if token != "{BASE_NAME}":
            rendered = rendered.replace(token, str(replacement))
    if "{BASE_NAME}" in rendered:
        room = TITLE_LIMIT - (len(rendered) - len("{BASE_NAME}"))
        trimmed = base[:max(0, room)].rstrip() if room >= 0 else ""
        rendered = rendered.replace("{BASE_NAME}", trimmed)
    rendered = rendered.strip(" |·—-") if not base else rendered.strip()
    return rendered[:TITLE_LIMIT].strip()


def schedule_active(settings: dict, local) -> bool:
    """True when the channel clock may show at local datetime ``local``."""
    if not bool((settings or {}).get("schedule_enabled")):
        return True
    days = set(_clean_days((settings or {}).get("schedule_days")))
    start_text = _clean_time((settings or {}).get("schedule_start"), "00:00")
    end_text = _clean_time((settings or {}).get("schedule_end"), "23:59")
    start = dt_time(int(start_text[:2]), int(start_text[3:]))
    end = dt_time(int(end_text[:2]), int(end_text[3:]))
    current = local.time().replace(second=0, microsecond=0)
    if start <= end:
        return local.weekday() in days and start <= current <= end
    # Overnight window: the after-midnight part belongs to the day the
    # window started.
    if current >= start:
        return local.weekday() in days
    if current <= end:
        return (local - timedelta(days=1)).weekday() in days
    return False


def validate_schedule(start: str, end: str):
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(start or "")):
        return False, "زمان شروع را با فرمت HH:MM ارسال کنید."
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(end or "")):
        return False, "زمان پایان را با فرمت HH:MM ارسال کنید."
    if start == end:
        return False, "زمان شروع و پایان نمی‌تواند یکسان باشد."
    return True, ""


def resolve_settings(clock_config: dict, entry: dict | None = None) -> dict:
    """Effective channel-clock settings for one channel (or the section).

    Centre clock values are the base; section overrides win over the
    centre; a channel's own mode/position/separator win over the
    section; ``custom`` overrides win over everything when enabled.
    """
    clock = clock_config or {}
    section = normalize_section(clock.get("channel_clock"))
    effective = {}
    for key in INHERIT_KEYS:
        effective[key] = clock.get(key)
    for key in SETTING_KEYS:
        if section.get(key) is not None:
            effective[key] = section[key]
    if entry:
        for key in ("mode", "position", "name_separator",
                    "separator_spaces"):
            if entry.get(key) is not None:
                effective[key] = entry[key]
        if entry.get("custom_enabled"):
            for key, item in clean_settings(entry.get("custom")).items():
                if item is not None:
                    effective[key] = item
    # Keep a generated beside-template in sync with position/separator
    # unless the user wrote a custom template.
    if not effective.get("template_custom"):
        effective["template_beside"] = generated_template(
            effective.get("position") or POSITION_AFTER,
            effective.get("name_separator") or "|",
            bool(effective.get("separator_spaces", True)),
        )
    else:
        # A stored fragment such as "- {TIME}" means "base name, then
        # this"; expand it so {TIME} really renders beside the name.
        effective["template_beside"] = normalize_template(
            effective.get("template_beside") or "", MODE_BESIDE)
    return effective


def profile_snapshot(section: dict) -> dict:
    """Section settings worth saving as a profile (never channels)."""
    normalized = normalize_section(section)
    return {key: copy.deepcopy(normalized[key]) for key in SETTING_KEYS}


def export_settings(section: dict, channels: list) -> dict:
    normalized = normalize_section(section)
    data = {key: copy.deepcopy(normalized[key]) for key in SECTION_KEYS}
    data["profiles"] = copy.deepcopy(normalized["profiles"])
    data["channels"] = [
        {"id": int(c["id"]), "base_title": c.get("base_title") or ""}
        for c in normalize_channels(channels)
    ]
    return data


def import_settings(data) -> dict | None:
    if not isinstance(data, dict):
        return None
    section = normalize_section(data)
    return section


def is_broadcast_channel(entity) -> bool:
    """True for broadcast channels, not megagroups/gigagroups."""
    if entity is None:
        return False
    if bool(getattr(entity, "megagroup", False)) or bool(
        getattr(entity, "gigagroup", False)
    ):
        return False
    return bool(getattr(entity, "broadcast", False))


def own_command_sender_ok(sender_id, chat_id, customer_id) -> bool:
    """True for the account owner's own «ساعت کانال» command.

    Inside a broadcast channel Telethon reports the *channel* as the
    sender of an outgoing post (sender_id == -100<channel_id>), not
    the user account. Checking sender_id == customer_id therefore
    rejected every in-channel command and no channel was ever
    detected/registered. The caller already requires event.out, so
    accept the user id, the chat id, and the marked channel id.
    """
    if sender_id is None:
        return True
    try:
        sender = int(sender_id)
        chat = int(chat_id or 0)
        customer = int(customer_id)
    except (TypeError, ValueError):
        return False
    if sender == customer or sender == chat:
        return True
    # Marked channel id: -100<channel_id>; chat may be either form.
    def _bare(value):
        text = str(abs(value))
        return int(text[3:]) if text.startswith("100") and len(text) > 3 else abs(value)
    return bool(chat) and _bare(sender) == _bare(chat) and sender < 0


def discovered_channel_entry(entity):
    """Disabled entry for an editable broadcast channel, else None.

    Discovery only *detects* channels the account can rename
    (creator or change-info admin); it never enables the clock.
    """
    if not is_broadcast_channel(entity) or not can_edit_channel(entity):
        return None
    try:
        channel_id = int(getattr(entity, "id", 0) or 0)
    except (TypeError, ValueError):
        return None
    if not channel_id:
        return None
    entry = {
        "id": channel_id,
        "base_title": strip_clock_suffix(
            str(getattr(entity, "title", "") or "")),
        "mode": MODE_BESIDE,
        "enabled": False,
    }
    access_hash = getattr(entity, "access_hash", None)
    if access_hash is not None:
        try:
            entry["access_hash"] = int(access_hash)
        except (TypeError, ValueError):
            pass
    return entry


def merge_discovered_channels(existing, discovered) -> list[dict]:
    """Add newly detected channels; keep every existing setting.

    Existing entries keep enabled/mode/custom/stats exactly; only a
    missing base title or access hash is filled from discovery.
    """
    result = normalize_channels(existing)
    by_id = {int(e["id"]): e for e in result}
    for item in discovered or []:
        if not isinstance(item, dict):
            continue
        try:
            channel_id = int(item.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if not channel_id:
            continue
        current = by_id.get(channel_id)
        if current is None:
            fresh = normalize_channels([item])
            if fresh:
                result.append(fresh[0])
                by_id[channel_id] = fresh[0]
            continue
        if not current.get("base_title") and item.get("base_title"):
            current["base_title"] = str(item["base_title"])[:TITLE_LIMIT]
        if current.get("access_hash") is None and item.get("access_hash") is not None:
            try:
                current["access_hash"] = int(item["access_hash"])
            except (TypeError, ValueError):
                pass
    return normalize_channels(result)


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
        position = str(item.get("position") or POSITION_AFTER)
        separator = item.get("name_separator")
        entry = {
            "id": channel_id,
            "base_title": str(item.get("base_title") or "")[:TITLE_LIMIT],
            "mode": mode if mode in MODES else MODE_BESIDE,
            "position": position if position in POSITIONS else POSITION_AFTER,
            "name_separator": separator if separator in NAME_SEPARATORS else "|",
            "separator_spaces": bool(item.get("separator_spaces", True)),
            "enabled": bool(item.get("enabled")),
            "pending_restore": bool(item.get("pending_restore")),
            "pending_delete": bool(item.get("pending_delete")),
            "delete_requested": bool(item.get("delete_requested")),
            "custom_enabled": bool(item.get("custom_enabled")),
            "custom": clean_settings(item.get("custom")),
            "last_title": str(item.get("last_title") or "")[:TITLE_LIMIT],
            "external_title": str(item.get("external_title") or "")[:TITLE_LIMIT],
            "stats": normalize_stats(item.get("stats")),
            "last_error": str(item.get("last_error") or "")[:200],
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


def boundary_wait_seconds(now_epoch: float) -> float:
    """Seconds until an automatic minute-title edit may run.

    Zero inside the first BOUNDARY_WINDOW_SECONDS of a minute;
    otherwise the delay to the next minute boundary.  Minute
    boundaries are the same epoch instants for every current UTC
    offset (including Tehran's +03:30), so no timezone math is needed.
    """
    second = float(now_epoch) % 60.0
    if second <= BOUNDARY_WINDOW_SECONDS:
        return 0.0
    return 60.0 - second


def due(last_title, last_at, next_allowed, title, now_mono, force=False,
        now_epoch=None) -> str:
    """'apply', 'unchanged', 'cadence', 'flood' or 'boundary'.

    ``last_at`` is the monotonic start time of the previous edit
    request, not its completion time: counting from completion
    (entity lookup + edit + rename-message cleanup) pushed the phase
    later every minute.  Automatic edits outside the boundary window
    return 'boundary' so the phase re-anchors to :00 instead of
    staying late forever; a user's forced apply bypasses the window
    but never a FloodWait horizon.
    """
    if last_title == title:
        return "unchanged"
    if now_mono < float(next_allowed or 0):
        return "flood"
    if not force and last_at is not None:
        # Inside the boundary window a slightly shorter gap is allowed
        # once, so an edit that landed late in the window (or the first
        # edit after a FloodWait) re-anchors to :00 instead of staying
        # several seconds late every following minute.
        in_window = (now_epoch is not None
                     and boundary_wait_seconds(now_epoch) == 0)
        minimum = 50 if in_window else MIN_INTERVAL_SECONDS
        if now_mono - float(last_at) < minimum:
            return "cadence"
    if not force and now_epoch is not None:
        if boundary_wait_seconds(now_epoch) > 0:
            return "boundary"
    return "apply"


def rename_service_message_ids(updates, new_title: str | None = None) -> list[int]:
    """Ids of «channel name changed» service messages in an Updates blob.

    Every clock title edit makes Telegram post a service message
    («نام کانال به ... تغییر کرد») in the channel; Jawati wants that
    text gone. The EditTitleRequest result carries it as an
    UpdateNewChannelMessage whose message action is
    MessageActionChatEditTitle. Duck-typed so tests need no Telethon.
    Only messages whose action title matches the title we just set
    (when given) are returned, so a manual rename is never deleted.
    """
    ids: list[int] = []
    seen = set()

    def visit(node, depth=0):
        if node is None or depth > 6:
            return
        if isinstance(node, (list, tuple)):
            for item in node:
                visit(item, depth + 1)
            return
        action = getattr(node, "action", None)
        if action is not None and type(action).__name__ == \
                "MessageActionChatEditTitle":
            if new_title is None or \
                    str(getattr(action, "title", "") or "") == new_title:
                msg_id = getattr(node, "id", None)
                if isinstance(msg_id, int) and msg_id not in seen:
                    seen.add(msg_id)
                    ids.append(msg_id)
            return
        for attr in ("updates", "message"):
            child = getattr(node, attr, None)
            if child is not None and child is not node:
                visit(child, depth + 1)

    visit(updates)
    return ids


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
        if isinstance(exc, PermissionError):
            return {"ok": False, "reason": "no_access",
                    "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": False, "reason": "edit_failed",
                "error": f"{type(exc).__name__}: {exc}"}
    return {"ok": True, "changed": True}
