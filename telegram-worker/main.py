import asyncio
import contextvars
from urllib.parse import urlparse
import base64
import hashlib
import hmac
import html
import json
import os
import random
import secrets
from datetime import datetime, timedelta, timezone, time as dt_time
from zoneinfo import ZoneInfo
import time

import asyncpg
from aiohttp import ClientSession, ClientTimeout, TCPConnector, web
from telethon import Button, TelegramClient, events, functions
from telethon.tl import types as tl_types
from telethon.sessions import MemorySession, StringSession
from telethon.tl.types import MessageEntityCustomEmoji, SendMessageTypingAction, SendMessageCancelAction
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sticker_renderer import StickerRenderError, render_static_sticker, render_video_sticker, static_sticker_dimensions
from auto_replies import (
    DEFAULT_COOLDOWN_SECONDS, init_auto_reply_tables, list_auto_reply_rules,
    create_auto_reply_rule, set_auto_reply_enabled, delete_auto_reply_rule,
    update_auto_reply_rule, claim_auto_reply,
)
from login_phone import normalize_login_phone
from panel_text import FORMAL_NAMES, clean_button_label, clean_panel_text
from member_automation import (
    get_member_automation_settings,
    init_member_automation_tables,
    enqueue_member_automation_delivery,
    claim_due_member_automation_deliveries,
    mark_member_automation_sent,
    mark_member_automation_retry,
    render_member_automation_message,
    save_member_automation_settings,
    JOIN_ACTION_NAMES,
    extract_join_user_ids,
    participant_update_is_join,
    join_message_is_recent,
    list_enabled_member_automation_settings,
    existing_member_automation_deliveries,
    admin_log_join_user_id,
    recent_member_automation_delivery,
    ADMIN_LOG_ACTION_OFFSET,
    PARTICIPANT_ACTION_OFFSET,
    MEMBER_RECONCILE_WINDOW_SECONDS,
)
from call_presence import CallPresenceController, format_duration
from customer_guide import GUIDE_CALLBACKS, customer_guide_section_text as _guide_section, customer_guide_text as _guide_home
from text_font import (GUIDE as TEXT_FONT_GUIDE, STYLES as TEXT_FONT_STYLES,
    STYLE_NAMES as TEXT_FONT_STYLE_NAMES,
    build_entities as text_font_entities,
    get_auto_style as text_font_get_auto_style,
    init_text_font_tables,
    parse_command as parse_text_font_command,
    save_auto_style as text_font_save_auto_style,
    showcase_entities as text_font_showcase)
from panel_entry import (
    INLINE_GUIDE_QUERY,
    INLINE_PANEL_QUERY,
    bind_markup,
    bind_rich_button_data,
    extract_rich_buttons,
    inline_panel_result,
    is_guide_command_text,
    is_inline_guide_query, inline_guide_section,
    is_inline_panel_query,
    is_panel_command_text,
    panel_bot_username,
    panel_chat_type,
    panel_delivery_context,
    panel_sender_is_self,
    parse_bound_callback,
    plain_html_text,
    strip_rich_buttons,
    unified_panel_markup,
)
from timed_media import (
    build_caption as timed_media_caption,
    claim_due_timed_media_jobs,
    claim_timed_media_job,
    delete_timed_media_data,
    detect_timed_media,
    enqueue_timed_media_job,
    get_timed_media_settings,
    log_event as timed_media_log_event,
    init_timed_media_tables,
    mark_timed_media_retry,
    mark_timed_media_sent,
    parse_command as parse_timed_media_command,
    save_timed_media_settings,
    scope_allows as timed_media_scope_allows,
    settings_text as timed_media_settings_text,
    status_text as timed_media_status_text,
    timed_media_stats,
)
from private_auto_reply import (
    COOLDOWN_CHOICES as PAR_COOLDOWN_CHOICES,
    add_exception as par_add_exception,
    claim_reply as par_claim_reply,
    classify_owner_status as par_classify_owner_status,
    cooldown_text as par_cooldown_text,
    decide_reply as par_decide_reply,
    delete_data as par_delete_data,
    exception_key as par_exception_key,
    get_settings as par_get_settings,
    has_recent_manual as par_has_recent_manual,
    init_private_auto_reply_tables,
    is_exception as par_is_exception,
    list_exceptions as par_list_exceptions,
    log_event as par_log_event,
    mark_failed as par_mark_failed,
    mark_sent as par_mark_sent,
    parse_command as parse_par_command,
    record_manual as par_record_manual,
    record_skipped as par_record_skipped,
    remove_exception as par_remove_exception,
    render_reply_text as par_render_reply_text,
    save_settings as par_save_settings,
    settings_text as par_settings_text,
    stats as par_stats,
    status_text as par_status_text,
    validate_reply_text as par_validate_reply_text,
)
from animations import (
    BY_ID as ANIM_BY_ID,
    CATEGORIES as ANIM_CATEGORIES,
    ITEMS as ANIM_ITEMS,
    MAX_CUSTOM_FRAMES as ANIM_MAX_CUSTOM_FRAMES,
    build_frames as anim_build_frames,
    delete_custom as anim_delete_custom,
    delete_data as anim_delete_data,
    get_custom as anim_get_custom,
    get_settings as anim_get_settings,
    init_animation_tables,
    list_custom as anim_list_custom,
    list_favorites as anim_list_favorites,
    list_recent as anim_list_recent,
    normalize_command as anim_normalize,
    parse_command as anim_parse_command,
    record_recent as anim_record_recent,
    save_custom as anim_save_custom,
    save_settings as anim_save_settings,
    toggle_favorite as anim_toggle_favorite,
)
from translation import (
    LANGUAGE_ORDER as TR_LANGUAGE_ORDER,
    LANGUAGES as TR_LANGUAGES,
    TranslationError,
    delete_data as tr_delete_data,
    detect_language as tr_detect_language,
    get_settings as tr_get_settings,
    init_translation_tables,
    language_name as tr_language_name,
    parse_command as parse_tr_command,
    record_translation as tr_record,
    result_lines as tr_result_lines,
    save_settings as tr_save_settings,
    translate_text as tr_translate_text,
    validate_text as tr_validate_text,
)
from delete_reply import (
    execute as delete_reply_execute,
    parse_command as parse_delete_reply_command,
)
from copy_reply import (
    claim_copy_job, claim_due_copy_jobs, copy_message as copy_reply_copy,
    enqueue_copy_job, error_text as copy_error_text,
    init_copy_tables, is_copy_command, mark_copy_retry, mark_copy_sent,
    delete_command_message, parse_copy_link_command, parse_post_link,
    resolve_chat_entity,
)
from media_download import (
    claim_download_job, claim_due_download_jobs, download_and_send,
    download_stats, enqueue_download_job,
    error_text as download_error_text, init_download_tables,
    is_permanent_error as download_is_permanent,
    cancel_download_selection, get_download_by_token,
    mark_download_awaiting, mark_download_retry, mark_download_sent,
    parse_download_command, parse_download_commands,
    parse_download_link_from_text, parse_download_links_from_text,
    probe_download_sync, quality_option_label, select_download_quality,
    source_label as download_source_label,
)
from video_note import (
    is_video_note_command, message_is_video, send_video_note,
)
from telegram_games import GAMES as TELEGRAM_GAMES, parse_game_command, send_game
from music_search import (
    PAGE_SIZE as MUSIC_PAGE_SIZE,
    claim_due_music_jobs, claim_music_job, create_music_session,
    download_audio_sync, enqueue_music_job, extract_audio_tags_sync,
    format_duration as music_format_duration, get_music_session,
    identification_confidence, identification_queries, init_music_tables,
    is_full_song_command, mark_music_job_retry, mark_music_job_sent,
    music_preferences, music_stats, parse_lyrics_command,
    parse_music_search_command, playlist_lines,
    rank_results as music_rank_results, record_music_pick,
    result_label as music_result_label, search_lyrics_sync,
    search_youtube_sync, update_music_session,
)
from confirm_command import is_confirm_command
from pinned_tag import (
    CAMPAIGN_COMPLETED, CAMPAIGN_OFF, CAMPAIGN_PAUSED_ERROR,
    CAMPAIGN_RUNNING, CAMPAIGN_STOPPED, CAMPAIGN_WAITING_ONLINE,
    MIN_INTERVAL_SECONDS, WAITING_RECHECK_SECONDS,
    cancel_pending_campaign_tags, cancel_superseded_pending_tags,
    enqueue_pinned_tag,
    estimated_duration_seconds, get_pinned_tag_settings,
    init_pinned_tag_tables, is_configured as pinned_tag_is_configured,
    link_matches_group, next_due_at as pinned_tag_next_due_at,
    parse_interval_seconds, parse_pinned_link, parse_target_count,
    pinned_tag_excluded_user_ids, pinned_tag_pending_counts,
    recent_active_sender_ids, recent_pinned_tag_delivery, render_pinned_tag,
    save_pinned_tag_settings, select_online_candidate,
    validate_tag_text,
)
from tag_members import (
    ADMINS as TAG_ADMINS,
    ALL as TAG_ALL,
    STOP as TAG_STOP,
    execute as tag_execute,
    fetch_members as tag_fetch_members,
    is_group_entity as tag_is_group,
    parse_command as parse_tag_command,
    select_members as tag_select_members,
)
from profile_posts import (
    parse_command as parse_profile_posts_command,
    reorder_profile_posts,
)
from database_ssl import database_connect_kwargs
from runtime_guards import (
    classify_chat_type,
    clock_destination_keys,
    clock_runtime_blocker,
    apply_clock_font,
    is_message_not_modified,
    is_standby_role,
    railway_standby_reason,
)
from channel_clock import (
    MODE_BESIDE as CHANNEL_CLOCK_BESIDE,
    MODE_ONLY as CHANNEL_CLOCK_ONLY,
    apply_title as channel_clock_apply_title,
    bump_stats as channel_clock_bump_stats,
    can_edit_channel,
    clean_settings as channel_clock_clean_settings,
    default_section as channel_clock_default_section,
    due as channel_clock_due,
    empty_stats as channel_clock_empty_stats,
    export_settings as channel_clock_export,
    find_channel as channel_clock_find,
    generated_template as channel_clock_generated_template,
    import_settings as channel_clock_import,
    discovered_channel_entry,
    is_broadcast_channel,
    is_own_clock_title as channel_clock_is_own_title,
    merge_discovered_channels,
    own_command_sender_ok,
    minute_config as channel_clock_minute_config,
    normalize_channels as channel_clock_normalize,
    normalize_section as channel_clock_normalize_section,
    normalize_stats as channel_clock_normalize_stats,
    normalize_template as channel_clock_normalize_template,
    parse_command as parse_channel_clock_command,
    profile_snapshot as channel_clock_profile_snapshot,
    rename_service_message_ids as channel_clock_rename_service_ids,
    render_channel_title,
    render_template as channel_clock_render_template,
    resolve_settings as channel_clock_resolve,
    schedule_active as channel_clock_schedule_active,
    strip_clock_suffix,
    upsert_channel as channel_clock_upsert,
    validate_schedule as channel_clock_validate_schedule,
    validate_template as channel_clock_validate_template,
)
from telethon.errors import (
    ApiIdInvalidError,
    PasswordHashInvalidError,
    SessionPasswordNeededError,
    PhoneCodeInvalidError,
    PhoneCodeExpiredError,
    PhoneNumberInvalidError,
    FloodWaitError,
)

HOST = "0.0.0.0"
PORT = int(os.getenv("PORT", "8080"))

API_ID_RAW = os.getenv("TELEGRAM_API_ID", "")
API_HASH = os.getenv("TELEGRAM_API_HASH", "")
WORKER_API_TOKEN = os.getenv("WORKER_API_TOKEN", "").strip()
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DATABASE_CONNECT_KWARGS = database_connect_kwargs(DATABASE_URL)
DATABASE_DSN = DATABASE_CONNECT_KWARGS.pop("dsn", DATABASE_URL)
BOT_TOKEN = os.getenv("SALF1_BOT_TOKEN", "").strip()
CREATOR_USERNAME = os.getenv("SALF1_CREATOR_USERNAME", "Jowati").strip().lstrip("@")
PERMANENT_UNLIMITED_USERNAMES = {"owneralcohol"}
# Permanent unlimited membership without granting owner/admin privileges.
PERMANENT_UNLIMITED_USER_IDS = {8447498391}
BUILTIN_OWNER_USER_IDS = {9286109307}
OWNER_USER_IDS = {value.strip() for value in os.getenv("SALF1_OWNER_USER_IDS", "").split(",") if value.strip().isdigit()}
UNLIMITED_TRON_DISPLAY = "∞"
MAX_GEM_BALANCE = 9223372036854775807
# A balance at this sentinel means infinite gems only. It deliberately does
# not set the unlimited-plan flag, so plan, trial and owner/admin access stay
# exactly as they were for a regular free account.
INFINITE_GEMS_THRESHOLD = MAX_GEM_BALANCE - 1000000


def has_infinite_gems(row) -> bool:
    try:
        return bool(row and int(row["tron_balance"]) >= INFINITE_GEMS_THRESHOLD)
    except Exception:
        return False


def gem_balance_text(row, unlimited: bool = False) -> str:
    if unlimited or has_infinite_gems(row):
        return UNLIMITED_TRON_DISPLAY
    balance = int(row["tron_balance"]) if row else 0
    return f"{balance:,} جم"
ADMIN_USER_IDS = {value.strip() for value in os.getenv("SALF1_ADMIN_IDS", "").split(",") if value.strip().isdigit()}
CHANNEL_USERNAME = os.getenv("SALF1_CHANNEL_USERNAME", "Pers3anSelf").strip().lstrip("@")
EVENT_BRIDGE_URL = os.getenv("SALF1_EVENT_BRIDGE_URL", "").strip()
KEYWORD_ACK_URL = os.getenv("SALF1_KEYWORD_ACK_URL", "").strip()
ROLE = os.getenv("SALF1_ROLE", "all").strip().lower()
# Standby/dry-run (SALF1_ROLE=standby): HTTP surface only. Never connect
# customer Telegram sessions and never call setWebhook, so this instance
# can run beside the live primary for image/host verification.
# A Railway deployment is always forced standby (see runtime_guards):
# the primary lives on Altare, and a Railway auto-redeploy connecting the
# same sessions from a second IP invalidates them (AUTH_KEY_DUPLICATED).
FORCED_STANDBY_REASON = railway_standby_reason(os.environ)
STANDBY = is_standby_role(ROLE) or FORCED_STANDBY_REASON is not None
DB_POOL_MIN = max(1, int(os.getenv("SALF1_DB_POOL_MIN", "2")))
# Respect the configured maximum: small managed Postgres plans can cap
# total connections below the old Railway-sized pool. Session advisory
# locks use dedicated connections outside this pool.
DB_POOL_MAX = max(DB_POOL_MIN, int(os.getenv("SALF1_DB_POOL_MAX", "12")))

# Central Custom Emoji System.
# Configure Telegram custom_emoji_id values in Railway variables.
CUSTOM_EMOJI = {
    "account": (os.getenv("SALF1_EMOJI_ACCOUNT", "").strip(), os.getenv("SALF1_EMOJI_ACCOUNT_ALT", "👤").strip() or "👤"),
    "self": (os.getenv("SALF1_EMOJI_SELF", "").strip(), os.getenv("SALF1_EMOJI_SELF_ALT", "⚡").strip() or "⚡"),
    "automation": (os.getenv("SALF1_EMOJI_AUTOMATION", "").strip(), os.getenv("SALF1_EMOJI_AUTOMATION_ALT", "⚙️").strip() or "⚙️"),
    "protection": (os.getenv("SALF1_EMOJI_PROTECTION", "").strip(), os.getenv("SALF1_EMOJI_PROTECTION_ALT", "🛡️").strip() or "🛡️"),
    "tools": (os.getenv("SALF1_EMOJI_TOOLS", "").strip(), os.getenv("SALF1_EMOJI_TOOLS_ALT", "🧰").strip() or "🧰"),
    "system": (os.getenv("SALF1_EMOJI_SYSTEM", "").strip(), os.getenv("SALF1_EMOJI_SYSTEM_ALT", "⚙️").strip() or "⚙️"),
    "balance": (os.getenv("SALF1_EMOJI_BALANCE", "").strip(), os.getenv("SALF1_EMOJI_BALANCE_ALT", "💎").strip() or "💎"),
    "warning": (os.getenv("SALF1_EMOJI_WARNING", "").strip(), os.getenv("SALF1_EMOJI_WARNING_ALT", "⚠️").strip() or "⚠️"),
    "success": (os.getenv("SALF1_EMOJI_SUCCESS", "").strip(), os.getenv("SALF1_EMOJI_SUCCESS_ALT", "✅").strip() or "✅"),
}

# IDs are Telegram custom-emoji identifiers, not Unicode emoji and not sticker
# file_ids. Keep only numeric IDs here; invalid values must never be sent to
# the Bot API as custom_emoji_id.
VALID_CUSTOM_EMOJI_IDS: set[str] = set()
VALID_CUSTOM_EMOJI_ALTS: dict[str, str] = {}

def _emoji_id(value: str) -> str:
    value = str(value or "").strip()
    return value if value.isdigit() else ""

# Internal marker only. It is converted to Telegram's native Rich Message
# divider (<hr/>) and is never exposed as a decorative Unicode separator.
RICH_DIVIDER = "[[RICH_DIVIDER]]"
# No invisible width pad: a forced maximum bubble width made every
# glass button below the message balloon to full width. Page text is
# written full enough to balance the bubble on its own.


def rich_button(text: str, callback_data: str, style: str | None = None) -> str:
    """Build a native Telegram Rich Message callback button."""
    label = clean_button_label(text)
    callback = str(callback_data or "").strip()
    if not label or not callback:
        raise ValueError("Button label and callback data are required.")
    if len(callback.encode("utf-8")) > 64:
        raise ValueError("Telegram callback_data must not exceed 64 bytes.")
    styles = {"primary": "primary", "success": "success", "danger": "danger"}
    selected = styles.get(str(style or "").strip().lower())
    style_attr = f' style="{selected}"' if selected else ""
    return (
        f'<tg-button type="callback_data" data="{html.escape(callback, quote=True)}"'
        f'{style_attr}>{html.escape(label)}</tg-button>'
    )


def rich_button_row(*buttons: str, align: str = "center") -> str:
    """Build one native Rich Message row with at most eight buttons."""
    items = [str(value) for value in buttons if value]
    if not items:
        return ""
    if len(items) > 8:
        raise ValueError("A Telegram Rich Message row supports at most 8 buttons.")
    alignment = align if align in {"left", "center", "right"} else "center"
    return f'<tg-button-row align="{alignment}">{"".join(items)}</tg-button-row>'


def capability_page(title, intro, rows=(), guide="", buttons=(), extra=""):
    """One FarvahrBot style page for every self capability.

    Centred bold title and short intro, divider, full width
    specification and value table, divider, clean guide note.
    Buttons are glass buttons below the message. They are carried
    in the page source only so the sender can extract them and
    strip them from the rich text.
    """
    lines = [f"<b>Sᴀʟғ1 · {title}</b>", ""]
    if intro:
        lines.extend([str(intro), ""])
    lines.extend([RICH_DIVIDER, ""])
    for label, value in rows or ():
        lines.append(f"{label} : {value}")
    if rows:
        lines.append("")
    if extra:
        lines.extend([str(extra), ""])
    if guide:
        lines.extend([RICH_DIVIDER, "", f"<blockquote>{guide}</blockquote>", ""])
    lines.extend(str(button) for button in buttons or () if button)
    return "\n".join(lines).strip()


def customer_guide_text(owner_id: int = 0):
    return _guide_home(owner_id)


def customer_guide_section_text(callback, owner_id: int = 0):
    return _guide_section(callback, owner_id)


def _selection_pairs(items):
    """Pair adjacent short labels. Long names keep the full row."""
    buttons = []
    for item in items:
        label, callback = item[0], item[1]
        style = item[2] if len(item) > 2 else None
        buttons.append((str(label), str(callback), style))
    pairs = []
    index = 0
    while index < len(buttons):
        label = buttons[index][0]
        if index + 1 < len(buttons):
            next_label = buttons[index + 1][0]
            if (len(label) <= 22 and len(next_label) <= 22
                    and len(label) + len(next_label) <= 40):
                pairs.append(buttons[index:index + 2])
                index += 2
                continue
        pairs.append(buttons[index:index + 1])
        index += 1
    return pairs


def selection_button_rows(items):
    """Balanced selection buttons.

    Adjacent short names share one row. A long group or channel name
    keeps the full row so it stays readable instead of being squeezed
    into half a button. Order never changes.
    """
    return [
        rich_button_row(*(
            rich_button(label, callback, style)
            for label, callback, style in pair))
        for pair in _selection_pairs(items)
    ]


def selection_keyboard_rows(items):
    """Same balanced pairing for a plain inline keyboard."""
    rows = []
    for pair in _selection_pairs(items):
        row = []
        for label, callback, style in pair:
            button = {"text": label, "callback_data": callback}
            if style:
                button["style"] = style
            row.append(button)
        rows.append(row)
    return rows


def selection_page_slice(items, page, row_budget=4):
    """Slice a selection list by button rows, not by item count.

    Six items with one long name used to leave the last short name
    alone on a full row. Filling four balanced rows instead keeps
    every page compact and aligned whatever the name lengths are.
    """
    items = list(items)
    pages = []
    current = []
    rows = 0
    index = 0
    while index < len(items):
        pair_len = 1
        if index + 1 < len(items):
            label = str(items[index][0])
            next_label = str(items[index + 1][0])
            if (len(label) <= 22 and len(next_label) <= 22
                    and len(label) + len(next_label) <= 40):
                pair_len = 2
        if current and rows + 1 > row_budget:
            pages.append(current)
            current = []
            rows = 0
            continue
        current.extend(items[index:index + pair_len])
        rows += 1
        index += pair_len
    if current or not pages:
        pages.append(current)
    page = max(0, min(int(page), len(pages) - 1))
    start = sum(len(chunk) for chunk in pages[:page])
    return pages[page], start, len(pages), page


def selection_page(title, intro, page, pages, total, shown, total_label,
                   guide, buttons, extra_rows=(), start_index=None):
    """Fuller list page so the card balances with its buttons.

    Short list pages used to render as a narrow card floating beside
    full width buttons. The range row and the fuller intro and guide
    give the card its natural width without invisible padding.
    """
    if start_index is None:
        start = page * shown + 1 if total else 0
        end = min(total, start + shown - 1) if total else 0
    else:
        start = int(start_index) + 1 if total else 0
        end = min(total, int(start_index) + shown) if total else 0
    rows = [
        ("صفحه", f"{page + 1} از {pages}"),
        (total_label, total),
        ("نمایش این صفحه", f"{start} تا {end} از {total}" if total else "0"),
    ]
    rows.extend(extra_rows or ())
    return capability_page(title, intro, rows, guide, buttons)


def _clean_rich_inline(value: str) -> str:
    source = str(value or "").strip()
    source = source.replace("● ", "").replace("○ ", "")
    source = source.replace("●", "").replace("○", "")
    source = __import__("re").sub(r"^\s*[-•]\s*", "", source)
    source = __import__("re").sub(r"\s+-\s+", " ", source)
    return source.strip()


def _clean_rich_heading(value: str) -> str:
    source = str(value or "").strip()
    if source.startswith("<b>") and source.endswith("</b>"):
        source = source[3:-4].strip()
    source = __import__("re").sub(r"^\s*◈\s*", "", source)
    return _clean_rich_inline(source)


def _clean_rich_data_line(value: str):
    source = str(value or "").strip()
    source = __import__("re").sub(r"^\s*◈\s*", "", source)
    source = __import__("re").sub(r"^\s*⛂\s*", "", source)
    source = __import__("re").sub(r"^\s*★\s*", "", source)
    source = source.replace(" - ", " ", 1)
    separator = " : " if " : " in source else " | " if " | " in source else None
    if separator is None:
        return None
    label, data = source.split(separator, 1)
    label = _clean_rich_inline(label)
    data = _clean_rich_inline(data)
    if not label or not data:
        return None
    return label, data


def _rich_message_html_uncached(text: str) -> str:
    """
    Build Telegram's native Rich Message HTML structure.
    Legacy decorative symbols are converted into native headings,
    paragraphs, lists, tables and dividers instead of being displayed.
    """
    import re

    source = clean_panel_text(str(text or "")).strip()
    if not source:
        source = "<b>SALF1</b>"

    raw_lines = source.splitlines()
    lines = []
    index = 0
    while index < len(raw_lines):
        current = raw_lines[index]
        if current.strip().startswith("<blockquote>") and not current.strip().endswith("</blockquote>"):
            quote_lines = [current]
            index += 1
            while index < len(raw_lines):
                quote_lines.append(raw_lines[index])
                if raw_lines[index].strip().endswith("</blockquote>"):
                    break
                index += 1
            if not quote_lines[-1].strip().endswith("</blockquote>"):
                quote_lines.append("</blockquote>")
            lines.append("\n".join(quote_lines))
        else:
            lines.append(current)
        index += 1
    parts: list[str] = []
    data_rows: list[tuple[str, str]] = []
    list_items: list[str] = []
    pending_title = ""

    def flush_title(intro=""):
        nonlocal pending_title
        if not pending_title:
            return
        parts.append(f'<h2 align="center">{pending_title}</h2>')
        if intro:
            parts.append(f'<p align="center">{intro}</p>')
        pending_title = ""

    def flush_table():
        nonlocal data_rows
        if not data_rows:
            return
        rows = [
            '<tr><th align="center"><b>مشخصات</b></th>'
            '<th align="center"><b>مقدار</b></th></tr>'
        ]
        rows.extend(
            f'<tr><td align="right"><b>{label}</b></td>'
            f'<td align="center"><b>{value}</b></td></tr>'
            for label, value in data_rows
        )
        parts.append(
            "<table compact>"
            + "".join(rows)
            + "</table>"
        )
        data_rows = []

    def flush_list():
        nonlocal list_items
        if not list_items:
            return
        parts.append("<ul>" + "".join(f"<li>{item}</li>" for item in list_items) + "</ul>")
        list_items = []

    for raw_line in lines:
        line = raw_line.strip()

        if not line:
            flush_table()
            flush_list()
            continue

        if line in {RICH_DIVIDER, "<hr/>"}:
            flush_title()
            flush_table()
            flush_list()
            parts.append("<hr/>")
            continue

        if line.startswith("<blockquote>") and line.endswith("</blockquote>"):
            flush_title()
            flush_table()
            flush_list()
            parts.append(line)
            continue

        # Native Telegram Rich Message button rows must not be converted into
        # ordinary paragraphs; preserve their callback/style attributes.
        if line.startswith(("<tg-button-row", "<tg-button ", "<figure>", "<table", "<img ")):
            flush_title()
            flush_table()
            flush_list()
            parts.append(line)
            continue

        if line.startswith("<b>") and line.endswith("</b>"):
            inner = _clean_rich_heading(line)
            if inner:
                flush_table()
                flush_list()
                if not parts and not pending_title:
                    pending_title = inner
                else:
                    flush_title()
                    parts.append(f'<h2 align="center">{inner}</h2>')
            continue

        if line.startswith("◈"):
            cleaned = _clean_rich_heading(line)
            if cleaned:
                flush_table()
                flush_list()
                parts.append(f'<h2 align="center">{cleaned}</h2>')
            continue

        data = _clean_rich_data_line(line)
        if data:
            flush_title()
            flush_list()
            data_rows.append(data)
            continue

        bullet = re.sub(r"^\s*★\s*-\s*", "", line)
        if bullet != line:
            flush_table()
            list_items.append(_clean_rich_inline(bullet))
            continue

        # Legacy separators/symbol-only prefixes become normal rich text.
        cleaned = re.sub(r"^\s*[⛂★]\s*", "", line)
        cleaned = _clean_rich_inline(cleaned)
        if cleaned:
            if pending_title:
                flush_title(cleaned)
                continue
            flush_table()
            flush_list()
            parts.append(f'<p align="right">{cleaned}</p>')

    flush_title()
    flush_table()
    flush_list()

    return "\n".join(parts)





def rich_message_html(text: str) -> str:
    """Cached rich render. The same page is edited back and forth."""
    key = str(text or "")
    cached = _rich_render_cache.get(key)
    if cached is not None:
        return cached
    rendered = _rich_message_html_uncached(key)
    if len(_rich_render_cache) > 256:
        _rich_render_cache.clear()
    _rich_render_cache[key] = rendered
    return rendered


def render_custom_emoji(text: str) -> str:
    rendered = str(text)
    for name, (raw_id, alt) in CUSTOM_EMOJI.items():
        token = f"[[{name}]]"
        emoji_id = _emoji_id(raw_id)
        if emoji_id:
            safe_id = html.escape(emoji_id, quote=True)
            safe_alt = html.escape(alt)
            rendered = rendered.replace(
                token,
                f'<tg-emoji emoji-id="{safe_id}">{safe_alt}</tg-emoji>',
            )
        else:
            rendered = rendered.replace(token, html.escape(alt))
    return rendered

def _utf16_len(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


async def render_telethon_custom_emoji(client: TelegramClient, text: str):
    """
    Build MessageEntityCustomEmoji entities using the actual MTProto custom
    emoji documents. Telegram requires the entity to wrap exactly the emoji
    character declared by the custom emoji document.
    """
    source = str(text)
    token_re = __import__("re").compile(r"\[\[([a-z_]+)\]\]")
    document_by_key = {}

    keys = {match.group(1) for match in token_re.finditer(source)}
    numeric_ids = []
    for key in keys:
        raw_id, _ = CUSTOM_EMOJI.get(key, ("", ""))
        emoji_id = _emoji_id(raw_id)
        if emoji_id:
            numeric_ids.append((key, int(emoji_id)))

    if numeric_ids:
        try:
            documents = await client(
                functions.messages.GetCustomEmojiDocumentsRequest(
                    document_id=[doc_id for _, doc_id in numeric_ids]
                )
            )
            for doc in documents:
                # Keep the Telegram document even when its MTProto metadata
                # does not expose an alt string. The configured ALT is still
                # the exact visible character that the custom-emoji entity
                # must wrap.
                alt = ""
                for attr in getattr(doc, "attributes", []) or []:
                    if hasattr(attr, "alt") and getattr(attr, "alt", None):
                        alt = str(attr.alt)
                        break

                document_id = str(getattr(doc, "id", ""))
                if document_id:
                    configured_alt = next(
                        (
                            configured
                            for key, (raw_id, configured) in CUSTOM_EMOJI.items()
                            if _emoji_id(raw_id) == document_id
                        ),
                        "",
                    )
                    document_by_key[document_id] = (
                        int(doc.id),
                        alt or configured_alt,
                    )
        except Exception as exc:
            print(f"Custom Emoji MTProto lookup failed: {type(exc).__name__}: {exc}")

    output = []
    entities = []
    cursor = 0
    out_text = ""
    for match in token_re.finditer(source):
        out_text += source[cursor:match.start()]
        key = match.group(1)
        raw_id, configured_alt = CUSTOM_EMOJI.get(key, ("", ""))
        emoji_id = _emoji_id(raw_id)
        doc = document_by_key.get(emoji_id)
        replacement = doc[1] if doc else configured_alt or match.group(0)
        entity_offset = _utf16_len(out_text)
        out_text += replacement
        if doc:
            entities.append(
                MessageEntityCustomEmoji(
                    offset=entity_offset,
                    length=_utf16_len(replacement),
                    document_id=doc[0],
                )
            )
        cursor = match.end()
    out_text += source[cursor:]
    return out_text, entities


def strip_custom_emoji(text: str) -> str:
    rendered = str(text)
    for name, (_, alt) in CUSTOM_EMOJI.items():
        rendered = rendered.replace(f"[[{name}]]", html.escape(alt))
    return rendered


REFERRAL_REWARD = int(os.getenv("SALF1_REFERRAL_REWARD", "500"))
TRIAL_HOURS = int(os.getenv("SALF1_TRIAL_HOURS", "24"))
LOGIN_TOKEN_TTL_SECONDS = int(os.getenv("SALF1_LOGIN_TOKEN_TTL_SECONDS", "600"))
LOGIN_BASE_URL = os.getenv("SALF1_LOGIN_BASE_URL", "").strip().rstrip("/")
WEBHOOK_SECRET = os.getenv("SALF1_WEBHOOK_SECRET", "").strip()
SESSION_ENCRYPTION_KEY = os.getenv("SALF1_SESSION_ENCRYPTION_KEY", "").strip()
SESSION_VAULT_VERSION = 1

clients: dict[str, TelegramClient] = {}
pending_phones: dict[str, str] = {}
pending_codes: dict[str, str] = {}
pending_code_hashes: dict[str, str] = {}
pending_code_sent_at: dict[str, float] = {}
pending_code_timeout: dict[str, int] = {}
pending_code_delivery: dict[str, str] = {}
pending_2fa: set[str] = set()
login_locks: dict[str, asyncio.Lock] = {}
enabled_cache: dict[str, bool] = {}
me_cache: dict[str, int] = {}
bot_states: dict[int, object] = {}
http_session: ClientSession | None = None
db_pool: asyncpg.Pool | None = None
call_presence_controller: CallPresenceController | None = None
bot_username = ""
bot_supports_inline = None
web_login_tokens: dict[str, dict] = {}
clock_last_outputs: dict[str, dict] = {}
clock_next_allowed: dict[str, float] = {}
# Channel clock runtime state: "<user>:<channel>" -> last title/time,
# plus the FloodWait horizon per channel. Titles edit at most once a
# minute and only when the rendered minute changed (channel_clock.py).
clock_channel_last: dict[str, dict] = {}
clock_channel_next: dict[str, float] = {}
clock_channel_discovered_at: dict[str, float] = {}
# وضعیت اجرای موتور جدید «وضعیت حضور»
presence_next_online: dict[str, float] = {}
presence_last_online_state: dict[str, bool] = {}
presence_runtime_stats: dict[str, dict] = {}
presence_activity_tasks: dict[str, asyncio.Task] = {}
presence_activity_stop_events: dict[str, asyncio.Event] = {}
presence_destination_locks: dict[str, asyncio.Lock] = {}
presence_current_actions: dict[str, dict] = {}
presence_rate_next: dict[str, float] = {}
presence_watchdog_last_check: dict[str, float] = {}
presence_apply_locks: dict[str, asyncio.Lock] = {}
presence_unavailable_until: dict[str, float] = {}
bot_presence_cache: dict[str, dict] = {}
bot_presence_check_locks: dict[str, asyncio.Lock] = {}
account_health_cache: dict[str, dict] = {}
account_health_cache_at: dict[str, float] = {}
callback_background_tasks: set[asyncio.Task] = set()
ACCOUNT_HEALTH_CACHE_TTL_SECONDS = 8.0
# Short panel caches. Panel navigation presses several buttons in a
# few seconds and every page used to read the same rows again. The
# cache lives only for one navigation burst and every write path
# below clears its own entry, so a toggle is never shown stale.
PANEL_CACHE_TTL_SECONDS = 120.0
_panel_row_cache: dict[str, tuple[float, object]] = {}
_clock_settings_cache: dict[int, tuple[float, dict]] = {}
_presence_settings_cache: dict[int, tuple[float, dict]] = {}
_rich_render_cache: dict[str, str] = {}
_ensured_user_cache: dict[int, tuple[float, str, str]] = {}
_panel_text_cache: dict[int, tuple[float, str]] = {}
_panel_page_cache: dict[tuple[int, str], tuple[float, str]] = {}
_bot_entity_cache: dict[int, object] = {}
_markup_cache: dict[str, dict] = {}
_dialog_list_cache: dict[tuple[int, int], tuple[float, list]] = {}
_dialog_refresh_tasks: dict[tuple[int, int], asyncio.Task] = {}
_group_title_cache: dict[tuple[int, int], tuple[float, str]] = {}
_member_settings_cache: dict[tuple[int, int], tuple[float, dict]] = {}
_pinned_settings_cache: dict[tuple[int, int], tuple[float, dict]] = {}
_panel_edit_locks: dict[tuple, asyncio.Lock] = {}
_active_loop_users_cache: dict[str, tuple[float, list[int]]] = {}
_panel_close_table_ready = False
_callback_sequence: dict[tuple[int, int], int] = {}
_callback_locks: dict[tuple[int, int], asyncio.Lock] = {}
_callback_sequence_context = contextvars.ContextVar(
    "callback_sequence_context", default=None)
_callback_owner_context = contextvars.ContextVar(
    "callback_owner_context", default=None)


def invalidate_panel_cache(customer_id) -> None:
    try:
        uid = int(customer_id)
    except (TypeError, ValueError):
        return
    _panel_text_cache.pop(uid, None)
    for key in [key for key in _panel_page_cache if key[0] == uid]:
        _panel_page_cache.pop(key, None)


def _cached_page(user_id: int, name: str):
    entry = _panel_page_cache.get((int(user_id), name))
    if entry and time.monotonic() - entry[0] < PANEL_CACHE_TTL_SECONDS:
        return entry[1]
    return None


def _cache_page(user_id: int, name: str, text: str) -> str:
    if len(_panel_page_cache) > 512:
        _panel_page_cache.clear()
    _panel_page_cache[(int(user_id), name)] = (time.monotonic(), text)
    return text


async def _fetch_dialogs(user_id: int, client, limit: int):
    dialogs = []
    async for dialog in client.iter_dialogs(limit=limit):
        dialogs.append(dialog)
        title = str(getattr(dialog, "name", "") or "").strip()
        if title:
            _group_title_cache[(int(user_id), int(dialog.id))] = (
                time.monotonic(), title[:100])
    if len(_dialog_list_cache) > 128:
        _dialog_list_cache.clear()
    if len(_group_title_cache) > 2048:
        _group_title_cache.clear()
    _dialog_list_cache[(int(user_id), int(limit))] = (
        time.monotonic(), dialogs)
    return dialogs


async def cached_dialogs(user_id: int, client, limit: int = 200):
    """Dialog list with stale while revalidate.

    A button press never waits for a full dialog scan when a recent
    list exists. The refresh runs behind the panel and the next press
    sees the fresh list. A first scan is time bounded so one slow
    Telegram response cannot freeze the panel for a minute.
    """
    key = (int(user_id), int(limit))
    entry = _dialog_list_cache.get(key)
    age = time.monotonic() - entry[0] if entry else None
    if entry and age < 60.0:
        return list(entry[1])
    if entry and age < 600.0:
        task = _dialog_refresh_tasks.get(key)
        if task is None or task.done():
            async def _refresh():
                try:
                    await asyncio.wait_for(
                        _fetch_dialogs(user_id, client, limit), timeout=20)
                except Exception:
                    pass
            _dialog_refresh_tasks[key] = asyncio.create_task(_refresh())
        return list(entry[1])
    try:
        dialogs = await asyncio.wait_for(
            _fetch_dialogs(user_id, client, limit), timeout=12)
    except Exception:
        if entry:
            return list(entry[1])
        raise
    return list(dialogs)


def cached_group_title(user_id: int, chat_id: int) -> str:
    entry = _group_title_cache.get((int(user_id), int(chat_id)))
    if entry and time.monotonic() - entry[0] < 600.0:
        return entry[1]
    return ""


def remember_group_title(user_id: int, chat_id: int, title: str):
    title = str(title or "").strip()[:100]
    if title:
        if len(_group_title_cache) > 2048:
            _group_title_cache.clear()
        _group_title_cache[(int(user_id), int(chat_id))] = (
            time.monotonic(), title)
    return title


def _panel_cache_get(cache, key):
    entry = cache.get(key)
    if entry and time.monotonic() - entry[0] < PANEL_CACHE_TTL_SECONDS:
        return entry[1]
    return None


def _panel_cache_put(cache, key, value):
    if len(cache) > 512:
        cache.clear()
    cache[key] = (time.monotonic(), value)
    return value


async def _active_loop_users(name: str, query: str, ttl: float = 5.0):
    """Active customer ids for a background loop, briefly cached.

    The clock loop ticks every second and the presence loop every
    three seconds. Scanning the settings JSON on every tick was pure
    database load. The list is cached for a few seconds and every
    settings save clears it, so a toggle still applies at once.
    """
    entry = _active_loop_users_cache.get(name)
    if entry and time.monotonic() - entry[0] < ttl:
        return list(entry[1])
    rows = await db_pool.fetch(query)
    users = [int(row["customer_id"]) for row in rows]
    _active_loop_users_cache[name] = (time.monotonic(), users)
    return list(users)
session_runtime_lock_connections: dict[str, object] = {}
timed_media_semaphore = asyncio.Semaphore(3)
_timed_media_wakeup = asyncio.Event()
_timed_media_delete_pending: set[str] = set()
# Private auto reply: settings cache, pending custom text in Saved
# Messages, owner online state and automation-sent ids. The owner state
# is fail-closed: only a confirmed offline state may send a reply.
_par_settings_cache: dict[str, tuple[float, dict]] = {}
_par_pending_text: dict[str, float] = {}
_par_delete_pending: set[str] = set()
_par_owner_state: dict[str, tuple[str, float]] = {}
_par_owner_active_until: dict[str, float] = {}
_par_sent_message_ids: dict[str, set[int]] = {}


def _spawn_callback_task(coro):
    task = asyncio.create_task(coro)
    callback_background_tasks.add(task)

    def _finish(done_task):
        callback_background_tasks.discard(done_task)
        if done_task.cancelled():
            return
        error = done_task.exception()
        if error is not None:
            print(f"Callback background task failed: {type(error).__name__}: {error}")

    task.add_done_callback(_finish)
    return task


def configured():
    return API_ID_RAW.isdigit() and bool(API_HASH)


async def validate_telegram_api_configuration(phone: str = ""):
    """
    Validate Telegram API credentials before starting a persistent customer
    login session.

    A temporary in-memory session is used. When a phone is supplied, the
    unauthenticated auth.CheckPhoneRequest path is exercised because it is
    closer to the real SendCodeRequest flow than help.getConfig.
    """
    api_id = API_ID_RAW.strip()
    api_hash = API_HASH.strip()

    if not api_id:
        raise RuntimeError(
            "تنظیمات API ناقص است: TELEGRAM_API_ID در Railway تنظیم نشده است."
        )
    if not api_id.isdigit() or int(api_id) <= 0:
        raise RuntimeError(
            "تنظیمات API نامعتبر است: TELEGRAM_API_ID باید یک عدد مثبت باشد."
        )
    if not api_hash:
        raise RuntimeError(
            "تنظیمات API ناقص است: TELEGRAM_API_HASH در Railway تنظیم نشده است."
        )
    if len(api_hash) != 32:
        raise RuntimeError(
            "تنظیمات API نامعتبر است: TELEGRAM_API_HASH باید ۳۲ کاراکتر باشد."
        )

    test_client = TelegramClient(
        MemorySession(),
        int(api_id),
        api_hash,
    )

    try:
        await test_client.connect()

        # Telethon 1.45.0 does not expose auth.CheckPhoneRequest.
        # help.getConfig is the safe credential preflight; the actual
        # SendCodeRequest below performs the definitive auth API check.
        await test_client(functions.help.GetConfigRequest())

    except ApiIdInvalidError as exc:
        raise RuntimeError(
            "API تلگرام نامعتبر است: ترکیب TELEGRAM_API_ID و "
            "TELEGRAM_API_HASH توسط Telegram رد شد. هر دو مقدار باید "
            "متعلق به یک Application در my.telegram.org باشند."
        ) from exc
    except Exception as exc:
        error_name = type(exc).__name__
        error_text = str(exc).strip()

        if (
            "API_ID_INVALID" in error_text.upper()
            or "api_id/api_hash combination is invalid" in error_text.lower()
        ):
            raise RuntimeError(
                "API تلگرام نامعتبر است: ترکیب TELEGRAM_API_ID و "
                "TELEGRAM_API_HASH توسط Telegram رد شد. هر دو مقدار باید "
                "متعلق به یک Application در my.telegram.org باشند."
            ) from exc

        raise RuntimeError(
            f"اتصال آزمایشی Telegram API ناموفق بود: "
            f"{error_name}: {error_text or 'خطای نامشخص'}"
        ) from exc
    finally:
        try:
            if test_client.is_connected():
                await test_client.disconnect()
        except Exception:
            pass

    return True

def bot_configured():
    return bool(BOT_TOKEN and db_pool is not None)


def customer_key(customer_id: str) -> str:
    return hashlib.sha256(customer_id.encode("utf-8")).hexdigest()[:24]


def _session_key() -> bytes:
    raw = SESSION_ENCRYPTION_KEY.encode("utf-8")
    if len(raw) < 32:
        raise RuntimeError("SALF1_SESSION_ENCRYPTION_KEY is missing or too short")
    return hashlib.sha256(raw).digest()


def encrypt_session_string(customer_id: str, session_string: str) -> str:
    nonce = os.urandom(12)
    aad = f"SALF1_SESSION_V{SESSION_VAULT_VERSION}:{int(customer_id)}".encode("utf-8")
    ciphertext = AESGCM(_session_key()).encrypt(
        nonce,
        str(session_string).encode("utf-8"),
        aad,
    )
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_session_string(customer_id: str, encoded: str) -> str:
    raw = base64.urlsafe_b64decode(str(encoded).encode("ascii"))
    if len(raw) < 13:
        raise RuntimeError("invalid encrypted Telegram session")
    nonce, ciphertext = raw[:12], raw[12:]
    aad = f"SALF1_SESSION_V{SESSION_VAULT_VERSION}:{int(customer_id)}".encode("utf-8")
    plaintext = AESGCM(_session_key()).decrypt(nonce, ciphertext, aad)
    return plaintext.decode("utf-8")


async def init_session_vault_table():
    if db_pool is None:
        return
    await db_pool.execute(
        """
        create table if not exists salf1_telegram_sessions (
            telegram_user_id bigint primary key,
            ciphertext text not null,
            key_version integer not null default 1,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now()
        )
        """
    )


async def save_session_vault(customer_id: str, client: TelegramClient):
    if db_pool is None:
        raise RuntimeError("DATABASE_URL is not configured")
    if len(SESSION_ENCRYPTION_KEY.encode("utf-8")) < 32:
        raise RuntimeError("SALF1_SESSION_ENCRYPTION_KEY is not configured or too short")
    session_string = str(client.session.save() or "").strip()
    if not session_string:
        raise RuntimeError("Telegram session could not be serialized")
    await db_pool.execute(
        """
        insert into salf1_telegram_sessions (telegram_user_id, ciphertext, key_version)
        values ($1, $2, $3)
        on conflict (telegram_user_id) do update set
            ciphertext = excluded.ciphertext,
            key_version = excluded.key_version,
            updated_at = now()
        """,
        int(customer_id),
        encrypt_session_string(customer_id, session_string),
        SESSION_VAULT_VERSION,
    )


async def load_session_vault(customer_id: str) -> str | None:
    if db_pool is None:
        return None
    row = await db_pool.fetchrow(
        "select ciphertext, key_version from salf1_telegram_sessions where telegram_user_id=$1",
        int(customer_id),
    )
    if not row:
        return None
    if int(row["key_version"] or 0) != SESSION_VAULT_VERSION:
        raise RuntimeError("unsupported Telegram session vault version")
    return decrypt_session_string(customer_id, row["ciphertext"])


async def delete_session_vault(customer_id: str):
    if db_pool is None:
        return
    await db_pool.execute(
        "delete from salf1_telegram_sessions where telegram_user_id=$1",
        int(customer_id),
    )


def session_conflict_error(exc: Exception) -> bool:
    name = type(exc).__name__.upper()
    message = str(exc).upper()
    return (
        name == "AUTHKEYDUPLICATEDERROR"
        or "AUTH_KEY_DUPLICATED" in message
    )


def definitive_session_failure(exc: Exception) -> bool:
    name = type(exc).__name__.upper()
    message = str(exc).upper()
    return (
        name in {
            "AUTHKEYUNREGISTEREDERROR",
            "AUTHKEYDUPLICATEDERROR",
            "SESSIONREVOKEDERROR",
            "USERDEACTIVATEDBANERROR",
            "USERDEACTIVATEDERROR",
        }
        or "AUTH_KEY_UNREGISTERED" in message
        or "AUTH_KEY_DUPLICATED" in message
        or "SESSION_REVOKED" in message
        or "USER_DEACTIVATED" in message
    )


async def invalidate_customer_session(customer_id: str, exc: Exception | None = None):
    if exc is not None and not definitive_session_failure(exc):
        return
    await release_session_runtime_lock(customer_id)
    try:
        await delete_session_vault(customer_id)
    except Exception as cleanup_exc:
        print(f"Session vault cleanup failed for {customer_key(customer_id)}: {type(cleanup_exc).__name__}")
    enabled_cache[customer_id] = False
    me_cache.pop(customer_id, None)
    await update_account_state(customer_id, False)
    await set_salf_enabled(customer_id, False)


def client_for(customer_id: str, session_string: str | None = None) -> TelegramClient:
    client = clients.get(customer_id)
    if client is None:
        client = TelegramClient(StringSession(session_string or ""), int(API_ID_RAW), API_HASH)
        attach_events(client, customer_id)
        clients[customer_id] = client
    return client


async def restore_client(customer_id: str) -> TelegramClient:
    # Every Telethon session must pass through the cross-worker advisory lock.
    # This keeps login, health checks, panel delivery and automation on one
    # exclusive runtime owner.
    if not await acquire_session_runtime_lock(customer_id):
        raise RuntimeError("session_lock_busy")

    existing = clients.get(customer_id)
    if existing is not None:
        return existing
    return client_for(customer_id, await load_session_vault(customer_id))


async def db_user(customer_id: str):
    if db_pool is None:
        return None
    try:
        user_id = int(customer_id)
    except ValueError:
        return None
    async with db_pool.acquire() as conn:
        return await conn.fetchrow(
            "select * from salf1_bot_users where telegram_user_id=$1",
            user_id,
        )


async def db_user_cached(customer_id: str):
    """Panel read of the user row. Writes clear the entry."""
    cached = _panel_cache_get(_panel_row_cache, str(customer_id))
    if cached is not None:
        return cached
    row = await db_user(customer_id)
    if row is not None:
        _panel_cache_put(_panel_row_cache, str(customer_id), row)
    return row


async def ensure_bot_user(
    telegram_user_id: int,
    username: str | None,
    first_name: str | None,
    referrer_user_id: int | None = None,
):
    if db_pool is None:
        raise RuntimeError("DATABASE_URL is not configured")
    if referrer_user_id == telegram_user_id:
        referrer_user_id = None
    async with db_pool.acquire() as conn:
        return await conn.fetchrow(
            """
            insert into salf1_bot_users (
                telegram_user_id, username, first_name, referrer_user_id, unlimited, tron_balance
            )
            values (
                $1, $2, $3, $4, $5,
                case when $5 then 9223372036854775807 else 0 end
            )
            on conflict (telegram_user_id) do update set
              username = excluded.username,
              first_name = excluded.first_name,
              unlimited = salf1_bot_users.unlimited OR excluded.unlimited,
              tron_balance = case
                when salf1_bot_users.unlimited OR excluded.unlimited
                then 9223372036854775807
                else salf1_bot_users.tron_balance
              end,
              updated_at = now()
            returning *
            """,
            telegram_user_id, username, first_name, referrer_user_id,
            telegram_user_id in PERMANENT_UNLIMITED_USER_IDS,
        )


async def update_account_state(customer_id: str, connected: bool):
    _panel_row_cache.pop(str(customer_id), None)
    invalidate_panel_cache(customer_id)
    if db_pool is None:
        return
    try:
        user_id = int(customer_id)
    except ValueError:
        return
    async with db_pool.acquire() as conn:
        await conn.execute(
            """
            update salf1_bot_users
            set account_connected=$2,
                updated_at=now()
            where telegram_user_id=$1
            """,
            user_id,
            connected,
        )


def _owner_id_set() -> set[int]:
    result = set(BUILTIN_OWNER_USER_IDS)
    for value in OWNER_USER_IDS:
        try:
            result.add(int(value))
        except Exception:
            pass
    for value in ADMIN_USER_IDS:
        # Backward-compatible owner bootstrap: existing administrator IDs can
        # be used for owner identity until SALF1_OWNER_USER_IDS is configured.
        try:
            if str(value) == str(ADMIN_USER_IDS and value):
                pass
        except Exception:
            pass
    return result


async def is_owner_account(customer_id: str, username: str | None = None) -> bool:
    try:
        user_id = int(customer_id)
    except (TypeError, ValueError):
        return False

    if user_id in _owner_id_set():
        return True

    candidate = (username or "").lstrip("@").strip().casefold()
    if not candidate and db_pool is not None:
        row = await db_user(customer_id)
        candidate = str(row["username"] or "").lstrip("@").strip().casefold() if row else ""

    return bool(
        candidate
        and (
            (CREATOR_USERNAME and candidate == CREATOR_USERNAME.casefold())
            or candidate in PERMANENT_UNLIMITED_USERNAMES
        )
    )


def owner_unlimited(customer_id: str, username: str | None = None) -> bool:
    try:
        user_id = int(customer_id)
    except (TypeError, ValueError):
        user_id = 0
    if user_id in _owner_id_set() or user_id in PERMANENT_UNLIMITED_USER_IDS:
        return True
    candidate = (username or "").lstrip("@").strip().casefold()
    return bool(
        (CREATOR_USERNAME and candidate == CREATOR_USERNAME.casefold())
        or candidate in PERMANENT_UNLIMITED_USERNAMES
    )


async def ensure_bot_users_table():
    """Create the core SALF1 account table before any worker task queries it.

    This migration is additive and safe to run on every startup. Existing rows
    and columns are preserved; only missing columns are added.
    """
    if db_pool is None:
        raise RuntimeError("DATABASE_URL is not configured")

    await db_pool.execute(
        """
        CREATE TABLE IF NOT EXISTS salf1_bot_users (
            telegram_user_id BIGINT PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            referrer_user_id BIGINT,
            referral_rewarded BOOLEAN NOT NULL DEFAULT FALSE,
            referral_count BIGINT NOT NULL DEFAULT 0,
            tron_balance BIGINT NOT NULL DEFAULT 0,
            account_connected BOOLEAN NOT NULL DEFAULT FALSE,
            salf_enabled BOOLEAN NOT NULL DEFAULT FALSE,
            salf_user_disabled BOOLEAN NOT NULL DEFAULT FALSE,
            unlimited BOOLEAN NOT NULL DEFAULT FALSE,
            trial_expires_at TIMESTAMPTZ,
            bot_presence_state TEXT NOT NULL DEFAULT 'unknown',
            bot_presence_checked_at TIMESTAMPTZ,
            bot_presence_error TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    await db_pool.execute(
        """
        ALTER TABLE salf1_bot_users
          ADD COLUMN IF NOT EXISTS username TEXT,
          ADD COLUMN IF NOT EXISTS first_name TEXT,
          ADD COLUMN IF NOT EXISTS referrer_user_id BIGINT,
          ADD COLUMN IF NOT EXISTS referral_rewarded BOOLEAN NOT NULL DEFAULT FALSE,
          ADD COLUMN IF NOT EXISTS referral_count BIGINT NOT NULL DEFAULT 0,
          ADD COLUMN IF NOT EXISTS tron_balance BIGINT NOT NULL DEFAULT 0,
          ADD COLUMN IF NOT EXISTS account_connected BOOLEAN NOT NULL DEFAULT FALSE,
          ADD COLUMN IF NOT EXISTS salf_enabled BOOLEAN NOT NULL DEFAULT FALSE,
          ADD COLUMN IF NOT EXISTS salf_user_disabled BOOLEAN NOT NULL DEFAULT FALSE,
          ADD COLUMN IF NOT EXISTS unlimited BOOLEAN NOT NULL DEFAULT FALSE,
          ADD COLUMN IF NOT EXISTS trial_expires_at TIMESTAMPTZ,
          ADD COLUMN IF NOT EXISTS bot_presence_state TEXT NOT NULL DEFAULT 'unknown',
          ADD COLUMN IF NOT EXISTS bot_presence_checked_at TIMESTAMPTZ,
          ADD COLUMN IF NOT EXISTS bot_presence_error TEXT,
          ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        """
    )
    await db_pool.execute(
        "CREATE INDEX IF NOT EXISTS salf1_bot_users_username_idx "
        "ON salf1_bot_users (lower(username))"
    )


async def set_account_health_columns():
    if db_pool is None:
        return
    await db_pool.execute(
        """
        alter table salf1_bot_users
          add column if not exists bot_presence_state text not null default 'unknown',
          add column if not exists bot_presence_checked_at timestamptz,
          add column if not exists bot_presence_error text,
          add column if not exists unlimited boolean not null default false
        """
    )

async def grant_owner_unlimited():
    if db_pool is None:
        return

    owner_ids = sorted(_owner_id_set() | PERMANENT_UNLIMITED_USER_IDS)
    creator_username = CREATOR_USERNAME.casefold()
    owner_usernames = sorted(
        PERMANENT_UNLIMITED_USERNAMES | ({creator_username} if creator_username else set())
    )
    max_tron = 9223372036854775807

    try:
        for owner_id in sorted(_owner_id_set()):
            await db_pool.execute(
                """
                insert into salf1_bot_users (
                    telegram_user_id, unlimited, tron_balance
                ) values ($1, true, $2)
                on conflict (telegram_user_id) do update
                set unlimited = true,
                    tron_balance = excluded.tron_balance,
                    updated_at = now()
                """,
                owner_id,
                max_tron,
            )
        updated = await db_pool.fetch(
            """
            update salf1_bot_users
            set unlimited = true,
                tron_balance = $3,
                updated_at = now()
            where (
                ($1::bigint[] <> '{}'::bigint[] and telegram_user_id = any($1::bigint[]))
                or ($2 <> '' and lower(coalesce(username, '')) = $2)
                or lower(coalesce(username, '')) = any($4::text[])
            )
            returning telegram_user_id
            """,
            owner_ids,
            creator_username,
            max_tron,
            owner_usernames,
        )
        if updated:
            for row in updated:
                print(f"Owner unlimited plan verified: {customer_key(str(int(row['telegram_user_id'])))}")
    except Exception as exc:
        print(f"Owner unlimited provisioning failed: {type(exc).__name__}: {exc}")



async def save_bot_presence(
    customer_id: str,
    state: str,
    *,
    checked_at=None,
    error: str = "",
    bot_id: int | None = None,
):
    snapshot = {
        "state": state,
        "checked_at": checked_at or datetime.now(timezone.utc),
        "error": error,
        "bot_id": bot_id,
    }
    bot_presence_cache[customer_id] = snapshot

    if db_pool is None:
        return

    await db_pool.execute(
        """
        update salf1_bot_users
        set bot_presence_state=$2,
            bot_presence_checked_at=$3,
            bot_presence_error=$4,
            updated_at=now()
        where telegram_user_id=$1
        """,
        int(customer_id),
        state,
        snapshot["checked_at"],
        error or None,
    )


async def check_bot_presence(customer_id: str, force: bool = False) -> dict:
    # Presence is independent from SALF billing and salf_enabled.
    cached = bot_presence_cache.get(customer_id)
    now = datetime.now(timezone.utc)

    if not force and cached:
        checked_at = cached.get("checked_at")
        if checked_at and (now - checked_at).total_seconds() < 45:
            return dict(cached)

    lock = bot_presence_check_locks.setdefault(customer_id, asyncio.Lock())
    async with lock:
        cached = bot_presence_cache.get(customer_id)
        if not force and cached:
            checked_at = cached.get("checked_at")
            if checked_at and (now - checked_at).total_seconds() < 45:
                return dict(cached)

        if not await acquire_session_runtime_lock(customer_id):
            row = await db_user(customer_id)
            persisted_state = str(
                row["bot_presence_state"]
                if row and "bot_presence_state" in row.keys()
                else "unknown"
            )
            persisted_checked_at = (
                row["bot_presence_checked_at"]
                if row and "bot_presence_checked_at" in row.keys()
                else None
            )
            persisted_error = str(
                row["bot_presence_error"]
                if row and "bot_presence_error" in row.keys()
                else ""
            )
            snapshot = {
                "state": persisted_state,
                "checked_at": persisted_checked_at or datetime.now(timezone.utc),
                "error": persisted_error or "session_in_use_by_another_worker",
            }
            bot_presence_cache[customer_id] = snapshot
            return dict(snapshot)

        client = clients.get(customer_id)
        try:
            if client is None:
                client = await restore_client(customer_id)

            if not client.is_connected():
                await client.connect()

            if not await client.is_user_authorized():
                await save_bot_presence(
                    customer_id,
                    "absent",
                    error="telegram_session_unauthorized",
                )
                await update_account_state(customer_id, False)
                return dict(bot_presence_cache[customer_id])

            me = await client.get_me()
            me_cache[customer_id] = int(me.id)
            await update_account_state(customer_id, True)

            target_username = panel_bot_username(bot_username)
            entity = await client.get_entity("@" + target_username.lstrip("@"))
            entity_id = int(getattr(entity, "id", 0) or 0)
            is_bot = bool(getattr(entity, "bot", False))

            if not entity_id or not is_bot:
                await save_bot_presence(
                    customer_id,
                    "absent",
                    error="target_is_not_a_bot",
                    bot_id=entity_id or None,
                )
                return dict(bot_presence_cache[customer_id])

            # Probe 1: the connected account can resolve and read the bot
            # conversation through MTProto.
            await client.get_messages(entity, limit=1)

            # Probe 2: the Bot API can address this exact account. Together
            # these probes separate a valid Telegram Session from an actually
            # usable @FarvahrSelfBot relationship.
            if BOT_TOKEN and http_session is not None:
                bot_chat = await bot_api(
                    "getChat",
                    {"chat_id": int(me.id)},
                    timeout=10,
                )
                if not isinstance(bot_chat, dict) or not bot_chat.get("ok"):
                    await save_bot_presence(
                        customer_id,
                        "absent",
                        error="bot_api_private_chat_unavailable",
                        bot_id=entity_id,
                    )
                    return dict(bot_presence_cache[customer_id])

            await save_bot_presence(customer_id, "present", bot_id=entity_id)
            return dict(bot_presence_cache[customer_id])

        except Exception as exc:
            if definitive_session_failure(exc):
                await invalidate_customer_session(customer_id, exc)
                await save_bot_presence(
                    customer_id,
                    "absent",
                    error=f"session_failure:{type(exc).__name__}",
                )
            elif session_conflict_error(exc):
                await save_bot_presence(
                    customer_id,
                    "unknown",
                    error=f"session_conflict:{type(exc).__name__}",
                )
            else:
                await save_bot_presence(
                    customer_id,
                    "unknown",
                    error=f"{type(exc).__name__}: {str(exc)[:240]}",
                )
            return dict(bot_presence_cache[customer_id])


async def bot_presence_text(customer_id: str) -> str:
    state = (await check_bot_presence(customer_id)).get("state", "unknown")
    if state == "present":
        return "● حاضر"
    if state == "absent":
        return "○ حاضر نیست"
    return "■ در حال بررسی"


async def bot_presence_loop():
    while True:
        try:
            if bot_username and db_pool is not None:
                rows = await db_pool.fetch(
                    """
                    select telegram_user_id
                    from salf1_telegram_sessions
                    """
                )
                semaphore = asyncio.Semaphore(4)

                async def _check(row):
                    async with semaphore:
                        await check_bot_presence(
                            str(int(row["telegram_user_id"])))

                await asyncio.gather(
                    *(_check(row) for row in rows),
                    return_exceptions=True)
        except Exception as exc:
            print(f"Bot presence monitor error: {type(exc).__name__}: {exc}")
        await asyncio.sleep(45)


async def set_salf_enabled(customer_id: str, enabled: bool, *, user_choice: bool = False):
    # Owner is an unlimited service account. Balance controls can never turn
    # SALF off for the owner.
    try:
        if await is_owner_account(customer_id):
            enabled = True
    except Exception:
        pass

    if db_pool is not None:
        try:
            user_id = int(customer_id)
            async with db_pool.acquire() as conn:
                await conn.execute(
                    """
                    update salf1_bot_users
                    set salf_enabled = $2,
                        salf_user_disabled = case
                            when $3 then not $2
                            else salf_user_disabled
                        end,
                        updated_at = now()
                    where telegram_user_id = $1
                    """,
                    user_id,
                    enabled,
                    user_choice,
                )
        except (ValueError, asyncpg.PostgresError) as exc:
            print(f"State update error: {type(exc).__name__}: {exc}")
            return
    enabled_cache[customer_id] = enabled
    if not enabled and "presence_stop_all" in globals():
        try:
            await presence_stop_all(int(customer_id), mark_offline=True)
        except Exception as exc:
            print(f"Presence cleanup after SALF disable failed: {type(exc).__name__}")



def activation_eligible(row, unlimited: bool = False) -> bool:
    if unlimited or has_infinite_gems(row):
        return True
    if not row:
        return False
    trial = row["trial_expires_at"] if "trial_expires_at" in row.keys() else None
    if trial is not None and trial > datetime.now(trial.tzinfo):
        return True
    return int(row["tron_balance"] or 0) > 0


async def has_session_vault(customer_id: str) -> bool:
    if db_pool is None:
        return False
    try:
        return bool(await db_pool.fetchval(
            "select exists(select 1 from salf1_telegram_sessions "
            "where telegram_user_id=$1)", int(customer_id)))
    except Exception:
        return False


async def reconcile_account_activation(customer_id: str, *, probe: bool = True) -> dict:
    """Make DB/panel state follow a valid stored Telegram session.

    A Telegram device-list entry alone is not usable: FarvahrSelf needs the
    encrypted session in its vault. When that session exists and Telegram
    authorizes it, connected/enabled are repaired immediately. A deliberate
    user switch-off is preserved through salf_user_disabled.
    """
    row = await db_user(customer_id)
    has_session = await has_session_vault(customer_id)
    unlimited = bool(row and row["unlimited"]) or await is_owner_account(customer_id)
    eligible = activation_eligible(row, unlimited)
    if not has_session:
        if row and row["account_connected"]:
            await update_account_state(customer_id, False)
        if row and row["salf_enabled"]:
            await set_salf_enabled(customer_id, False)
        enabled_cache[customer_id] = False
        return {"connected": False, "authorized": False,
                "has_session": False, "eligible": eligible,
                "enabled": False, "unlimited": unlimited,
                "state": "reauth_required"}
    health = {}
    if probe:
        # Force a probe when stored flags disagree with the vault. This is
        # the panel-open repair path; healthy accounts use the short cache.
        force = bool(not row or not row["account_connected"]
                     or customer_id not in clients)
        try:
            health = await asyncio.wait_for(
                account_health_snapshot(customer_id, force=force), timeout=10.0)
        except Exception as exc:
            health = {"account_connected": bool(row and row["account_connected"]),
                      "authorized": None, "state": "degraded",
                      "error": type(exc).__name__}
    authorized = health.get("authorized")
    # A slow bot-presence probe must never erase a session Telegram has
    # already authorized. account_health_snapshot marks the row connected
    # before that probe, so re-read it after a timeout/degraded result.
    fresh_row = await db_user(customer_id)
    if fresh_row is not None:
        row = fresh_row
    live_client = clients.get(customer_id)
    live_authorized = bool(
        live_client is not None and live_client.is_connected()
        and customer_id in me_cache)
    connected = bool(
        authorized is not False and (
            health.get("account_connected")
            or live_authorized
            or (row and row["account_connected"])))
    if authorized is False:
        return {"connected": False, "authorized": False,
                "has_session": await has_session_vault(customer_id),
                "eligible": eligible, "enabled": False,
                "unlimited": unlimited, "state": health.get("state")}
    row = await db_user(customer_id) or row
    eligible = activation_eligible(row, unlimited)
    user_disabled = bool(row and "salf_user_disabled" in row.keys()
                         and row["salf_user_disabled"])
    enabled = bool(connected and eligible and not user_disabled)
    if connected and not bool(row and row["account_connected"]):
        await update_account_state(customer_id, True)
    if bool(row and row["salf_enabled"]) != enabled:
        await set_salf_enabled(customer_id, enabled)
    else:
        enabled_cache[customer_id] = enabled
    invalidate_panel_cache(customer_id)
    _panel_row_cache.pop(str(customer_id), None)
    return {"connected": connected, "authorized": authorized,
            "has_session": True, "eligible": eligible,
            "enabled": enabled, "unlimited": unlimited,
            "user_disabled": user_disabled,
            "state": health.get("state", "healthy" if connected else "degraded")}


async def reset_customer_session(customer_id: str):
    client = clients.pop(customer_id, None)
    await release_session_runtime_lock(customer_id)
    if client is not None:
        try:
            if client.is_connected():
                await client.disconnect()
        except Exception:
            pass
    pending_phones.pop(customer_id, None)
    pending_codes.pop(customer_id, None)
    pending_code_hashes.pop(customer_id, None)
    pending_code_sent_at.pop(customer_id, None)
    pending_code_timeout.pop(customer_id, None)
    pending_code_delivery.pop(customer_id, None)
    pending_2fa.discard(customer_id)
    login_locks.pop(customer_id, None)
    me_cache.pop(customer_id, None)
    enabled_cache[customer_id] = False
    await delete_session_vault(customer_id)
    await update_account_state(customer_id, False)
    await set_salf_enabled(customer_id, False)


async def init_web_login_tokens_table():
    if db_pool is None:
        return
    await db_pool.execute(
        """
        create table if not exists salf1_web_login_tokens (
            token text primary key,
            customer_id text not null,
            created_at timestamptz not null,
            expires_at timestamptz not null,
            stage text not null default 'phone'
        )
        """
    )
    await db_pool.execute(
        """
        create index if not exists idx_salf1_web_login_tokens_expires_at
        on salf1_web_login_tokens (expires_at)
        """
    )


async def create_web_login_token(customer_id: str) -> str:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=LOGIN_TOKEN_TTL_SECONDS)
    token = secrets.token_urlsafe(32)

    ctx = {
        "customer_id": str(customer_id),
        "created_at": now,
        "expires_at": expires_at,
        "stage": "phone",
    }

    if db_pool is None:
        web_login_tokens[token] = ctx
        return token

    await db_pool.execute(
        """
        delete from salf1_web_login_tokens
        where customer_id = $1
          and expires_at <= now()
        """,
        str(customer_id),
    )
    await db_pool.execute(
        """
        insert into salf1_web_login_tokens (
            token, customer_id, created_at, expires_at, stage
        )
        values ($1, $2, $3, $4, 'phone')
        """,
        token,
        str(customer_id),
        now,
        expires_at,
    )
    web_login_tokens[token] = ctx
    return token


async def web_login_context(token: str):
    token = str(token or "").strip()
    if not token:
        return None

    ctx = web_login_tokens.get(token)
    if ctx is not None:
        if ctx["expires_at"] <= datetime.now(timezone.utc):
            web_login_tokens.pop(token, None)
            return None
        return ctx

    if db_pool is None:
        return None

    row = await db_pool.fetchrow(
        """
        select token, customer_id, created_at, expires_at, stage
        from salf1_web_login_tokens
        where token = $1
          and expires_at > now()
        """,
        token,
    )
    if not row:
        return None

    ctx = {
        "customer_id": str(row["customer_id"]),
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "stage": str(row["stage"] or "phone"),
    }
    web_login_tokens[token] = ctx
    return ctx


async def web_login_set_stage(token: str, stage: str):
    token = str(token or "").strip()
    stage = str(stage or "phone").strip() or "phone"

    ctx = web_login_tokens.get(token)
    if ctx is not None:
        ctx["stage"] = stage

    if db_pool is not None and token:
        await db_pool.execute(
            """
            update salf1_web_login_tokens
            set stage = $2
            where token = $1
              and expires_at > now()
            """,
            token,
            stage,
        )

def normalize_login_code(value: str) -> str:
    table = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    return "".join(ch for ch in value.translate(table) if ch.isdigit())


def get_customer_id(request: web.Request) -> str | None:
    value = request.headers.get("X-Salf1-Customer-ID", "").strip()
    return value or None


def authorized(request: web.Request) -> bool:
    provided = (
        request.headers.get("X-Salf1-Worker-Token", "")
        or request.headers.get("X-Worker-Token", "")
    )
    return bool(WORKER_API_TOKEN) and hmac.compare_digest(provided, WORKER_API_TOKEN)


def auth_error():
    return web.json_response(
        {"ok": False, "error": "worker authentication required"},
        status=401,
    )


def customer_error():
    return web.json_response(
        {"ok": False, "error": "X-Salf1-Customer-ID is required"},
        status=400,
    )


def client_for(customer_id: str, session_string: str | None = None) -> TelegramClient:
    client = clients.get(customer_id)
    if client is None:
        client = TelegramClient(
            StringSession(session_string or ""),
            int(API_ID_RAW),
            API_HASH,
        )
        attach_events(client, customer_id)
        clients[customer_id] = client
    return client


async def restore_client(customer_id: str) -> TelegramClient:
    existing = clients.get(customer_id)
    if existing is not None:
        return existing
    return client_for(customer_id, await load_session_vault(customer_id))


async def db_user(customer_id: str):
    if db_pool is None:
        return None
    try:
        user_id = int(customer_id)
    except ValueError:
        return None
    async with db_pool.acquire() as conn:
        return await conn.fetchrow(
            "select * from salf1_bot_users where telegram_user_id = $1",
            user_id,
        )


async def ensure_bot_user(
    telegram_user_id: int,
    username: str | None,
    first_name: str | None,
    referrer_user_id: int | None = None,
):
    if db_pool is None:
        raise RuntimeError("DATABASE_URL is not configured")

    if referrer_user_id == telegram_user_id:
        referrer_user_id = None

    async with db_pool.acquire() as conn:
        return await conn.fetchrow(
            """
            insert into salf1_bot_users (
              telegram_user_id,
              username,
              first_name,
              referrer_user_id
            )
            values ($1, $2, $3, $4)
            on conflict (telegram_user_id) do update set
              username = excluded.username,
              first_name = excluded.first_name,
              updated_at = now()
            returning *
            """,
            telegram_user_id,
            username,
            first_name,
            referrer_user_id,
        )


async def update_account_state(customer_id: str, connected: bool):
    _panel_row_cache.pop(str(customer_id), None)
    invalidate_panel_cache(customer_id)
    if db_pool is None:
        return
    try:
        user_id = int(customer_id)
    except ValueError:
        return
    async with db_pool.acquire() as conn:
        await conn.execute(
            """
            update salf1_bot_users
            set account_connected = $2,
                updated_at = now()
            where telegram_user_id = $1
            """,
            user_id,
            connected,
        )


async def set_salf_enabled(customer_id: str, enabled: bool):
    _panel_row_cache.pop(str(customer_id), None)
    invalidate_panel_cache(customer_id)
    if db_pool is not None:
        try:
            user_id = int(customer_id)
            async with db_pool.acquire() as conn:
                await conn.execute(
                    """
                    update salf1_bot_users
                    set salf_enabled = $2,
                        updated_at = now()
                    where telegram_user_id = $1
                    """,
                    user_id,
                    enabled,
                )
        except (ValueError, asyncpg.PostgresError) as exc:
            print(f"State update error: {exc}")
            return
    enabled_cache[customer_id] = enabled


async def repair_salf_activation_states():
    """
    Repair SALF activation independently from Telegram account connectivity.
    Owners are unlimited and always enabled. Non-owners are enabled only when
    their trial or positive balance permits service execution.
    """
    if db_pool is None:
        return

    await db_pool.execute(
        """
        update salf1_bot_users
        set salf_enabled = true,
            updated_at = now()
        where telegram_user_id = any($1::bigint[])
          and account_connected = true
        """,
        list(_owner_id_set()),
    )

    owner_usernames = sorted(
        PERMANENT_UNLIMITED_USERNAMES
        | ({CREATOR_USERNAME.casefold()} if CREATOR_USERNAME else set())
    )
    await db_pool.execute(
        """
        update salf1_bot_users
        set salf_enabled = true,
            updated_at = now()
        where account_connected = true
          and lower(coalesce(username,'')) = any($1::text[])
        """,
        owner_usernames,
    )

    rows = await db_pool.fetch(
        """
        update salf1_bot_users
        set salf_enabled = true,
            updated_at = now()
        where account_connected = true
          and salf_enabled = false
          and coalesce(salf_user_disabled,false) = false
          and exists (select 1 from salf1_telegram_sessions s
                      where s.telegram_user_id = salf1_bot_users.telegram_user_id)
          and lower(coalesce(username,'')) <> lower($1)
          and (
              (trial_expires_at is not null and trial_expires_at > now())
              or tron_balance > 0
          )
        returning telegram_user_id
        """,
        CREATOR_USERNAME,
    )

    for row in rows:
        enabled_cache[str(int(row["telegram_user_id"]))] = True

    owner_rows = await db_pool.fetch(
        """
        select telegram_user_id
        from salf1_bot_users
        where account_connected = true
          and (
            lower(coalesce(username,'')) = lower($1)
            or telegram_user_id = any($2::bigint[])
            or lower(coalesce(username,'')) = any($3::text[])
          )
        """,
        CREATOR_USERNAME,
        list(_owner_id_set()),
        owner_usernames,
    )
    for row in owner_rows:
        enabled_cache[str(int(row["telegram_user_id"]))] = True

    if rows or owner_rows:
        print(
            f"SALF activation repair: regular={len(rows)}, "
            f"unlimited_owner={len(owner_rows)}"
        )


async def referral_summary(telegram_user_id: int):
    if db_pool is None:
        return {"count": 0, "balance": 0}
    async with db_pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            select
              u.tron_balance,
              coalesce(
                (select count(*) from salf1_bot_referral_rewards r
                 where r.referrer_user_id = u.telegram_user_id),
                0
              ) as referral_count
            from salf1_bot_users u
            where u.telegram_user_id = $1
            """,
            telegram_user_id,
        )
    if not row:
        return {"count": 0, "balance": 0}
    return {"count": int(row["referral_count"]), "balance": int(row["tron_balance"])}


async def reward_referral(telegram_user_id: int) -> bool:
    if db_pool is None:
        return False

    async with db_pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                select referrer_user_id, referral_rewarded
                from salf1_bot_users
                where telegram_user_id = $1
                for update
                """,
                telegram_user_id,
            )
            if not row:
                return False

            referrer = row["referrer_user_id"]
            if referrer is None or bool(row["referral_rewarded"]):
                return False

            current_count = await conn.fetchval(
                """
                select count(*)
                from salf1_bot_referral_rewards
                where referrer_user_id = $1
                """,
                int(referrer),
            )
            referral_number = int(current_count or 0) + 1
            if referral_number <= 5:
                reward_tron = 20
            elif referral_number <= 10:
                reward_tron = 30
            elif referral_number <= 20:
                reward_tron = 40
            else:
                reward_tron = 50

            reward_row = await conn.fetchrow(
                """
                insert into salf1_bot_referral_rewards (
                  referred_user_id,
                  referrer_user_id,
                  reward_tron
                )
                values ($1, $2, $3)
                on conflict (referred_user_id) do nothing
                returning referred_user_id
                """,
                telegram_user_id,
                int(referrer),
                reward_tron,
            )
            if not reward_row:
                await conn.execute(
                    """
                    update salf1_bot_users
                    set referral_rewarded = true,
                        updated_at = now()
                    where telegram_user_id = $1
                    """,
                    telegram_user_id,
                )
                return False

            referrer_row = await conn.fetchrow(
                """
                select coalesce(unlimited,false) as unlimited, tron_balance
                from salf1_bot_users
                where telegram_user_id = $1
                """,
                int(referrer),
            )
            if bool(referrer_row and referrer_row["unlimited"]) or has_infinite_gems(referrer_row):
                await conn.execute(
                    """
                    update salf1_bot_users
                    set tron_balance = 9223372036854775807,
                        referral_count = referral_count + 1,
                        updated_at = now()
                    where telegram_user_id = $1
                    """,
                    int(referrer),
                )
            else:
                await conn.execute(
                    """
                    update salf1_bot_users
                    set tron_balance = tron_balance + $2,
                        referral_count = referral_count + 1,
                        updated_at = now()
                    where telegram_user_id = $1
                    """,
                    int(referrer),
                    reward_tron,
                )

            await conn.execute(
                """
                update salf1_bot_users
                set referral_rewarded = true,
                    updated_at = now()
                where telegram_user_id = $1
                """,
                telegram_user_id,
            )

    await bot_send(
        int(referrer),
        capability_page("دعوت دوستان", "یک دعوت معتبر ثبت شد.",
            [("پاداش شما", f"{reward_tron} جم"),
             ("شماره دعوت", referral_number)],
            "این پاداش برای هر کاربر تازه فقط یک بار ثبت می‌شود.")    )
    return True


# Single-primary guard: exactly one worker per database may run the bot
# loops and connect Telegram sessions. A second instance sharing the DB
# (replica, redeploy overlap, stray copy) waits in standby instead of
# double-connecting sessions. Two-int advisory-lock form with a fixed
# namespace, so it can never collide with per-customer bigint locks.
PRIMARY_INSTANCE_LOCK_KEYS = (727001, 1)
primary_instance_lock_connection = None


async def acquire_primary_instance_lock() -> bool:
    """Try to become the single primary; False means another instance is."""
    global primary_instance_lock_connection
    if primary_instance_lock_connection is not None:
        return True
    if db_pool is None:
        # No database means no persisted sessions to protect; keep the
        # previous behaviour rather than bricking a DB-less boot.
        return True
    conn = None
    try:
        conn = await asyncpg.connect(
            DATABASE_DSN, **DATABASE_CONNECT_KWARGS, timeout=10, command_timeout=10)
        locked = await conn.fetchval(
            "select pg_try_advisory_lock($1::int, $2::int)",
            *PRIMARY_INSTANCE_LOCK_KEYS,
        )
        if not locked:
            await conn.close()
            return False
        primary_instance_lock_connection = conn
        print("Primary instance lock acquired: this worker is the single primary.")
        return True
    except Exception as exc:
        if conn is not None:
            try:
                await conn.close()
            except Exception:
                pass
        # Fail closed: without proof of exclusivity, do not connect
        # sessions. The waiter in main() keeps retrying.
        print(
            f"Primary instance lock error: {type(exc).__name__}: {exc}"
        )
        return False


async def release_primary_instance_lock():
    global primary_instance_lock_connection
    conn = primary_instance_lock_connection
    primary_instance_lock_connection = None
    if conn is None:
        return
    try:
        await conn.fetchval(
            "select pg_advisory_unlock($1::int, $2::int)",
            *PRIMARY_INSTANCE_LOCK_KEYS,
        )
    except Exception:
        pass
    finally:
        try:
            await conn.close()
        except Exception:
            pass


async def acquire_session_runtime_lock(customer_id: str) -> bool:
    """
    Own the Telegram authorization key exclusively across Railway replicas.
    A PostgreSQL advisory lock lives on one dedicated pooled connection for as
    long as this worker owns the customer session.
    """
    if db_pool is None:
        return True
    customer_id = str(customer_id)
    if customer_id in session_runtime_lock_connections:
        return True

    try:
        lock_key = int(customer_id)
    except (TypeError, ValueError):
        return False

    conn = None
    try:
        # Dedicated connection, never a pooled one: the advisory lock
        # is held for the whole session lifetime, so taking it from
        # the pool permanently removes one connection per customer
        # from every panel render and background loop.
        conn = await asyncpg.connect(
            DATABASE_DSN, **DATABASE_CONNECT_KWARGS, timeout=10, command_timeout=10)
        locked = await conn.fetchval(
            "select pg_try_advisory_lock($1::bigint)",
            lock_key,
        )
        if not locked:
            await conn.close()
            return False

        session_runtime_lock_connections[customer_id] = conn
        print(
            f"Session runtime lock acquired: "
            f"{customer_key(customer_id)}"
        )
        return True
    except Exception as exc:
        if conn is not None:
            try:
                await conn.close()
            except Exception:
                pass
        print(
            f"Session runtime lock error for "
            f"{customer_key(customer_id)}: "
            f"{type(exc).__name__}: {exc}"
        )
        return False


async def release_session_runtime_lock(customer_id: str):
    if db_pool is None:
        return

    customer_id = str(customer_id)
    conn = session_runtime_lock_connections.pop(customer_id, None)
    if conn is None:
        return

    try:
        await conn.fetchval(
            "select pg_advisory_unlock($1::bigint)",
            int(customer_id),
        )
    except Exception as exc:
        print(
            f"Session runtime unlock error for "
            f"{customer_key(customer_id)}: "
            f"{type(exc).__name__}: {exc}"
        )
    finally:
        try:
            await conn.close()
        except Exception:
            pass
    print(
        f"Session runtime lock released: "
        f"{customer_key(customer_id)}"
    )


async def release_all_session_runtime_locks():
    for customer_id in list(session_runtime_lock_connections):
        await release_session_runtime_lock(customer_id)


async def account_health_snapshot(customer_id: str, force: bool = False) -> dict:
    cached = account_health_cache.get(customer_id)
    cached_at = account_health_cache_at.get(customer_id, 0.0)
    if (
        not force
        and cached is not None
        and time.monotonic() - cached_at < ACCOUNT_HEALTH_CACHE_TTL_SECONDS
    ):
        return dict(cached)

    row = await db_user(customer_id)
    existing = clients.get(customer_id)

    if not await acquire_session_runtime_lock(customer_id):
        persisted_presence = str(
            row["bot_presence_state"]
            if row and "bot_presence_state" in row.keys()
            else "unknown"
        )
        return {
            "account_connected": bool(
                (existing and existing.is_connected())
                or (row and row["account_connected"])
            ),
            "authorized": True if row and row["account_connected"] else None,
            "bot_presence": persisted_presence,
            "bot_presence_error": (
                str(row["bot_presence_error"] or "")
                if row and "bot_presence_error" in row.keys()
                else ""
            ),
            "bot_presence_checked_at": (
                row["bot_presence_checked_at"].isoformat()
                if row
                and "bot_presence_checked_at" in row.keys()
                and row["bot_presence_checked_at"]
                else None
            ),
            "state": (
                "healthy"
                if row
                and row["account_connected"]
                and persisted_presence == "present"
                else "session_in_use"
            ),
            "error": "Telegram session is active in another worker",
        }

    client = existing
    authorized = None
    username = None
    session_id = None

    if client is None:
        try:
            client = await restore_client(customer_id)
        except Exception as exc:
            return {
                "account_connected": False,
                "authorized": False,
                "bot_presence": "unknown",
                "state": "session_unavailable",
                "error": type(exc).__name__,
            }

    try:
        if not client.is_connected():
            await client.connect()

        authorized = await client.is_user_authorized()
        if not authorized:
            await update_account_state(customer_id, False)
            presence = {"state": "absent", "error": "telegram_session_unauthorized"}
            await save_bot_presence(customer_id, "absent", error=presence["error"])
            return {
                "account_connected": False,
                "authorized": False,
                "bot_presence": "absent",
                "state": "reauth_required",
                "error": presence["error"],
            }

        me = await client.get_me()
        me_cache[customer_id] = int(me.id)
        username = getattr(me, "username", None)
        session_id = int(me.id)
        await update_account_state(customer_id, True)

        try:
            presence = await asyncio.wait_for(
                check_bot_presence(customer_id, force=force), timeout=3.0)
        except Exception:
            presence = {"state": "unknown", "error": "presence_probe_timeout"}
        health = {
            "account_connected": True,
            "authorized": True,
            "bot_presence": presence.get("state", "unknown"),
            "bot_presence_error": presence.get("error", ""),
            "bot_presence_checked_at": (
                presence.get("checked_at").isoformat()
                if presence.get("checked_at") else None
            ),
            "state": "healthy" if presence.get("state") == "present" else "degraded",
            "session_id": session_id,
            "username": username,
        }
        account_health_cache[customer_id] = health
        account_health_cache_at[customer_id] = time.monotonic()
        return health

    except Exception as exc:
        if definitive_session_failure(exc):
            await invalidate_customer_session(customer_id, exc)
            health = {
                "account_connected": False,
                "authorized": False,
                "bot_presence": "absent",
                "state": "reauth_required",
                "error": type(exc).__name__,
            }
        elif session_conflict_error(exc):
            # Do not delete the encrypted session on an overlap conflict.
            # The next worker can recover once the conflicting runtime exits.
            health = {
                "account_connected": False,
                "authorized": None,
                "bot_presence": "unknown",
                "state": "session_conflict",
                "error": type(exc).__name__,
            }
        else:
            live_connected = bool(client and client.is_connected())
            presence = bot_presence_cache.get(customer_id) or {}
            health = {
                "account_connected": live_connected,
                "authorized": authorized,
                "bot_presence": presence.get("state", "unknown"),
                "bot_presence_error": presence.get("error", ""),
                "state": "degraded",
                "error": type(exc).__name__,
            }
        account_health_cache[customer_id] = health
        account_health_cache_at[customer_id] = time.monotonic()
        return health


async def account_status(customer_id: str, force: bool = True):
    if not configured():
        return {
            "connected": False,
            "authorized": False,
            "bot_present": False,
            "bot_presence_state": "unknown",
            "state": "telegram_api_not_configured",
        }

    health = await account_health_snapshot(customer_id, force=force)
    row = await db_user(customer_id)

    unlimited = bool(row and row["unlimited"]) or await is_owner_account(
        customer_id,
        health.get("username") if isinstance(health, dict) else None,
    )
    if unlimited and db_pool is not None:
        # Keep the owner balance at the maximum BIGINT while the UI exposes it
        # as infinity. Billing independently excludes unlimited accounts.
        try:
            await db_pool.execute(
                """
                update salf1_bot_users
                set unlimited = true,
                    tron_balance = 9223372036854775807,
                    updated_at = now()
                where telegram_user_id = $1
                """,
                int(customer_id),
            )
            row = await db_user(customer_id)
        except Exception as exc:
            print(f"Owner balance normalization failed for {customer_key(customer_id)}: {type(exc).__name__}")

    infinite_gems = has_infinite_gems(row)
    if infinite_gems and not unlimited and db_pool is not None:
        try:
            await db_pool.execute(
                """
                update salf1_bot_users
                set tron_balance = 9223372036854775807,
                    updated_at = now()
                where telegram_user_id = $1
                  and coalesce(unlimited,false) = false
                """,
                int(customer_id),
            )
            row = await db_user(customer_id)
        except Exception as exc:
            print(f"Infinite gems normalization failed for {customer_key(customer_id)}: {type(exc).__name__}")

    return {
        "connected": bool(health.get("account_connected")),
        "authorized": health.get("authorized"),
        "state": health.get("state", "unknown"),
        "bot_present": health.get("bot_presence") == "present",
        "bot_presence_state": health.get("bot_presence", "unknown"),
        "bot_presence_error": health.get("bot_presence_error", ""),
        "bot_presence_checked_at": health.get("bot_presence_checked_at"),
        "salf_enabled": (
            bool(row["salf_enabled"]) if row else False
        ),
        "unlimited": unlimited,
        "infinite_gems": infinite_gems,
        "user": (
            {
                "id": health.get("session_id") or int(customer_id),
                "username": health.get("username"),
                "first_name": (row["first_name"] if row else None),
                "last_name": None,
            }
            if health.get("account_connected") else None
        ),
    }


async def start_customer_login(customer_id: str, phone: str, force_resend: bool = False):
    if len(SESSION_ENCRYPTION_KEY.encode("utf-8")) < 32:
        raise RuntimeError("SALF1_SESSION_ENCRYPTION_KEY is not configured or too short")
    # Validate API credentials before touching the user's login flow.
    await validate_telegram_api_configuration()

    lock = login_locks.setdefault(customer_id, asyncio.Lock())
    async with lock:
        current_phone = pending_phones.get(customer_id)
        current_hash = pending_code_hashes.get(customer_id)
        sent_at = pending_code_sent_at.get(customer_id, 0.0)
        timeout = pending_code_timeout.get(customer_id, 0)
        elapsed = time.time() - sent_at if sent_at else None
        active_window = max(int(timeout or 0), 60)

        # Do not create duplicate Telegram code requests while an existing
        # request is still usable. The user can explicitly resend after the
        # cooldown from the web UI.
        if (
            not force_resend
            and current_phone == phone
            and current_hash
            and elapsed is not None
            and elapsed < active_window
        ):
            remaining = max(1, active_window - int(elapsed))
            return {
                "status": "code_already_sent",
                "timeout": int(timeout or 0),
                "resend_after": remaining,
                "delivery": pending_code_delivery.get(customer_id, "Telegram"),
                "delivery_message": pending_code_delivery.get(
                    customer_id,
                    "کد قبلاً برای حساب تلگرام ارسال شده است."
                ),
            }

        if current_phone or current_hash:
            pending_phones.pop(customer_id, None)
            pending_codes.pop(customer_id, None)
            pending_code_hashes.pop(customer_id, None)
            pending_code_sent_at.pop(customer_id, None)
            pending_code_timeout.pop(customer_id, None)
            pending_code_delivery.pop(customer_id, None)
            pending_2fa.discard(customer_id)

        # Login must use a fresh Telegram authorization key. Reusing the
        # persisted StringSession here can trigger AUTH_KEY_DUPLICATED when the
        # same saved session is still active from another worker/IP.
        existing = clients.get(customer_id)
        if existing is not None:
            try:
                if not existing.is_connected():
                    await existing.connect()
                if await existing.is_user_authorized():
                    me = await existing.get_me()
                    me_cache[customer_id] = int(me.id)
                    await update_account_state(customer_id, True)
                    return {"status": "already_connected", "user": {
                        "id": me.id,
                        "username": me.username,
                        "first_name": me.first_name,
                        "last_name": me.last_name,
                    }}
            except Exception as exc:
                if session_conflict_error(exc):
                    print(
                        f"Existing login session conflict for {customer_key(customer_id)}; "
                        "starting a fresh authorization session"
                    )
            finally:
                try:
                    if existing.is_connected() and not await existing.is_user_authorized():
                        await existing.disconnect()
                except Exception:
                    pass
                if not existing.is_connected() or not await existing.is_user_authorized():
                    clients.pop(customer_id, None)

        # A stale vault must not be reused for a new authorization flow when
        # the database says this account is currently disconnected.
        row = await db_user(customer_id)
        if not row or not bool(row["account_connected"]):
            try:
                await delete_session_vault(customer_id)
            except Exception as exc:
                print(
                    f"Stale login session cleanup failed for {customer_key(customer_id)}: "
                    f"{type(exc).__name__}"
                )

        client = client_for(customer_id, "")
        await client.connect()

        try:
            sent = await client.send_code_request(phone)
        except ApiIdInvalidError as exc:
            raise RuntimeError(
                "API تلگرام نامعتبر است: ترکیب TELEGRAM_API_ID و "
                "TELEGRAM_API_HASH توسط Telegram رد شد. هر دو مقدار باید "
                "متعلق به یک Application در my.telegram.org باشند."
            ) from exc
        except PhoneNumberInvalidError:
            return {"status": "phone_invalid"}
        except FloodWaitError as exc:
            return {"status": "flood_wait", "seconds": int(exc.seconds)}

        sent_type = type(getattr(sent, "type", None)).__name__
        delivery_map = {
            "SentCodeTypeApp": (
                "Telegram App",
                "کد به پیام تلگرام حساب شما فرستاده شد. پیام‌های تلگرام را بررسی کنید."
            ),
            "SentCodeTypeSms": (
                "SMS",
                "کد به پیامک شماره شما ارسال شده است."
            ),
            "SentCodeTypeCall": (
                "تماس",
                "کد از طریق تماس تلفنی ارائه می‌شود."
            ),
            "SentCodeTypeFlashCall": (
                "تماس",
                "کد از طریق تماس خودکار تلگرام ارائه می‌شود."
            ),
            "SentCodeTypeMissedCall": (
                "تماس",
                "کد از طریق تماس از دست‌رفته ارائه می‌شود."
            ),
        }
        delivery, delivery_message = delivery_map.get(
            sent_type,
            (
                "Telegram",
                "کد فرستاده شد. پیام‌های تلگرام و پیامک شماره را بررسی کنید."
            )
        )

        print(
            f"Telegram login code requested for customer {customer_key(customer_id)}: "
            f"delivery={delivery}, type={sent_type}, "
            f"timeout={getattr(sent, 'timeout', 0) or 0}"
        )

        timeout = int(getattr(sent, "timeout", 0) or 0)
        pending_phones[customer_id] = phone
        pending_code_hashes[customer_id] = str(sent.phone_code_hash)
        pending_code_sent_at[customer_id] = time.time()
        pending_code_timeout[customer_id] = timeout
        pending_code_delivery[customer_id] = delivery
        pending_codes.pop(customer_id, None)
        pending_2fa.discard(customer_id)

        return {
            "status": "code_sent",
            "timeout": timeout,
            "resend_after": max(timeout, 60),
            "delivery": delivery,
            "delivery_message": delivery_message,
        }


async def verify_customer_login(customer_id: str, code: str, password: str = ""):
    lock = login_locks.setdefault(customer_id, asyncio.Lock())
    async with lock:
        phone = pending_phones.get(customer_id)
        client = clients.get(customer_id)
        if not client:
            raise RuntimeError("start login first")

        await client.connect()


        if not phone:
            raise RuntimeError("start login first")

        try:
            if customer_id in pending_2fa:
                if not password:
                    return {"status": "2fa_required"}
                await client.sign_in(password=password)
                pending_2fa.discard(customer_id)
            else:
                if not code:
                    code = pending_codes.get(customer_id, "")
                if not code:
                    raise RuntimeError("login code is required")

                code_hash = pending_code_hashes.get(customer_id)
                if not code_hash:
                    raise RuntimeError("login code session expired; request a new code")

                pending_codes[customer_id] = code
                await client.sign_in(phone, code, phone_code_hash=code_hash)
        except SessionPasswordNeededError:
            pending_2fa.add(customer_id)
            return {"status": "2fa_required"}
        except PasswordHashInvalidError:
            return {"status": "2fa_invalid"}
        except PhoneCodeInvalidError:
            return {"status": "code_invalid"}
        except PhoneCodeExpiredError:
            pending_phones.pop(customer_id, None)
            pending_codes.pop(customer_id, None)
            pending_code_hashes.pop(customer_id, None)
            pending_code_sent_at.pop(customer_id, None)
            pending_code_timeout.pop(customer_id, None)
            pending_code_delivery.pop(customer_id, None)
            pending_2fa.discard(customer_id)

            return {"status": "code_expired"}
        except PhoneNumberInvalidError:
            return {"status": "phone_invalid"}
        except FloodWaitError as exc:
            return {"status": "flood_wait", "seconds": int(exc.seconds)}

        authorized_now = await client.is_user_authorized()

        if not authorized_now:
            raise RuntimeError(
                "Telegram authorization did not complete; account was not connected"
            )

        me = await client.get_me()

    # Convert temporary flow identity to the stable Telegram user ID.
    previous_customer_id = customer_id
    stable_customer_id = str(int(me.id))
    if previous_customer_id != stable_customer_id:
        session_string = str(client.session.save() or "").strip()
        if not session_string:
            raise RuntimeError("Telegram session could not be serialized")
        await client.disconnect()
        clients.pop(previous_customer_id, None)
        client = client_for(stable_customer_id, session_string)
        await client.connect()
        me = await client.get_me()
        customer_id = stable_customer_id

    pending_phones.pop(previous_customer_id, None)
    pending_codes.pop(previous_customer_id, None)
    pending_code_hashes.pop(previous_customer_id, None)
    pending_code_sent_at.pop(previous_customer_id, None)
    pending_code_timeout.pop(previous_customer_id, None)
    pending_code_delivery.pop(previous_customer_id, None)
    pending_2fa.discard(previous_customer_id)
    login_locks.pop(previous_customer_id, None)
    pending_codes.pop(customer_id, None)
    pending_code_hashes.pop(customer_id, None)
    pending_code_sent_at.pop(customer_id, None)
    pending_code_timeout.pop(customer_id, None)
    pending_code_delivery.pop(customer_id, None)
    pending_2fa.discard(customer_id)
    login_locks.pop(customer_id, None)
    me_cache[customer_id] = int(me.id)
    await ensure_bot_user(int(me.id), me.username, me.first_name)
    await save_session_vault(str(me.id), client)
    await update_account_state(str(me.id), True)
    await grant_owner_unlimited()

    # Start the one-time 24-hour trial immediately after a successful
    # account login. The SALF enabled state must be calculated AFTER this
    # write, otherwise a new account with zero balance is incorrectly shown
    # as disabled even though its trial has just started.
    if db_pool is not None:
        try:
            user_id = int(me.id)
            async with db_pool.acquire() as conn:
                await conn.execute(
                    """
                    update salf1_bot_users
                    set trial_expires_at = coalesce(
                          trial_expires_at,
                          now() + make_interval(hours => $2)
                        ),
                        updated_at = now()
                    where telegram_user_id = $1
                    """,
                    user_id,
                    TRIAL_HOURS,
                )
        except (ValueError, asyncpg.PostgresError) as exc:
            print(f"Trial start error: {exc}")

    # A successful account login activates SALF1 when the account has an
    # active trial or available balance. This state is persisted and mirrored
    # into the in-memory cache used by the self worker.
    login_row = await db_user(str(me.id))
    login_trial_active = bool(
        login_row
        and login_row["trial_expires_at"] is not None
        and login_row["trial_expires_at"] > datetime.now(login_row["trial_expires_at"].tzinfo)
    )
    login_balance = int(login_row["tron_balance"]) if login_row else 0
    await set_salf_enabled(
        str(me.id),
        bool(login_trial_active or login_balance > 0 or owner_unlimited(str(me.id), me.username)),
        user_choice=True,
    )
    await check_bot_presence(str(me.id), force=True)
    # A fresh session must be accepted by the panel immediately: drop
    # every cached disconnected row/health/panel page for this account.
    invalidate_panel_cache(str(me.id))
    _panel_row_cache.pop(str(me.id), None)
    account_health_cache.pop(str(me.id), None)
    account_health_cache_at.pop(str(me.id), None)
    enabled_cache[str(me.id)] = bool(
        login_trial_active or login_balance > 0
        or owner_unlimited(str(me.id), me.username))

    try:
        await reward_referral(int(customer_id))
    except (ValueError, RuntimeError, asyncpg.PostgresError) as exc:
        print(f"Referral reward error: {exc}")

    return {
        "status": "connected",
        "user": {
            "id": me.id,
            "username": me.username,
            "first_name": me.first_name,
            "last_name": me.last_name,
        },
    }

async def charge_customer_minute(customer_id: str):
    if db_pool is None:
        return

    try:
        user_id = int(customer_id)
    except ValueError:
        return

    if await is_owner_account(customer_id):
        # Owner account is unlimited. Keep SALF enabled and do not mutate the
        # balance ledger on the minute tick.
        await set_salf_enabled(customer_id, True)
        return

    owner_row = await db_pool.fetchrow(
        "select coalesce(unlimited,false) as unlimited, tron_balance from salf1_bot_users where telegram_user_id=$1",
        user_id,
    )
    if owner_row and (bool(owner_row["unlimited"]) or has_infinite_gems(owner_row)):
        return

    async with db_pool.acquire() as conn:
        trial_row = await conn.fetchrow(
            """
            select trial_expires_at
            from salf1_bot_users
            where telegram_user_id = $1
              and salf_enabled = true
              and account_connected = true
            """,
            user_id,
        )
        if not trial_row:
            return

        trial_expires_at = trial_row["trial_expires_at"]
        if trial_expires_at is not None and trial_expires_at > datetime.now(trial_expires_at.tzinfo):
            return

        row = await conn.fetchrow(
            """
            update salf1_bot_users
            set tron_balance = tron_balance - 1,
                updated_at = now()
            where telegram_user_id = $1
              and salf_enabled = true
              and account_connected = true
              and (trial_expires_at is null or trial_expires_at <= now())
              and tron_balance > 0
            returning tron_balance
            """,
            user_id,
        )

        if row:
            return

        await conn.execute(
            """
            update salf1_bot_users
            set salf_enabled = false,
                updated_at = now()
            where telegram_user_id = $1
              and (trial_expires_at is null or trial_expires_at <= now())
              and tron_balance <= 0
            """,
            user_id,
        )

    enabled_cache[customer_id] = False
    await bot_send(
        user_id,
        capability_page("سلف متوقف شد", "موجودی شما تمام شده است.", [("مصرف سلف روشن", "1 جم در دقیقه")], "برای ادامه حساب را شارژ کنید یا دوست دعوت کنید.")
    )


async def billing_loop():
    """Charge regular customers; the owner account is permanently unlimited."""
    while True:
        try:
            if db_pool is not None:
                async with db_pool.acquire() as conn:
                    owner_ids = list(_owner_id_set())
                    stopped = await conn.fetch(
                        """
                        with charged as (
                          update salf1_bot_users
                          set tron_balance = tron_balance - 1,
                              updated_at = now()
                          where salf_enabled = true
                            and account_connected = true
                            and coalesce(unlimited,false) = false
                            and lower(coalesce(username,'')) <> lower($2)
                            and telegram_user_id <> all($1::bigint[])
                            and (trial_expires_at is null or trial_expires_at <= now())
                            and tron_balance > 0
                            and tron_balance < 9223372036853775807
                          returning telegram_user_id
                        )
                        update salf1_bot_users
                        set salf_enabled = false,
                            updated_at = now()
                        where salf_enabled = true
                          and account_connected = true
                          and coalesce(unlimited,false) = false
                          and lower(coalesce(username,'')) <> lower($2)
                          and telegram_user_id <> all($1::bigint[])
                          and (trial_expires_at is null or trial_expires_at <= now())
                          and tron_balance <= 0
                          and tron_balance < 9223372036853775807
                        returning telegram_user_id
                        """,
                        owner_ids,
                        CREATOR_USERNAME,
                    )

                    # Re-assert the unlimited owner state on every billing
                    # cycle. This also repairs legacy rows without requiring
                    # a manual restart.
                    await conn.execute(
                        """
                        update salf1_bot_users
                        set salf_enabled = true,
                            updated_at = now()
                        where account_connected = true
                          and (
                            lower(coalesce(username,'')) = lower($2)
                            or telegram_user_id = any($1::bigint[])
                          )
                        """,
                        owner_ids,
                        CREATOR_USERNAME,
                    )

                for row in stopped:
                    user_id = int(row["telegram_user_id"])
                    enabled_cache[str(user_id)] = False
                    await bot_send(
                        user_id,
                        capability_page("سلف متوقف شد", "موجودی شما تمام شده است.", [("مصرف سلف روشن", "1 جم در دقیقه")], "برای ادامه حساب را شارژ کنید یا دوست دعوت کنید.")
                    )
        except Exception as exc:
            print(f"Billing loop error: {type(exc).__name__}: {exc}")
        await asyncio.sleep(60)


async def health(request):
    return web.json_response({
        "ok": True,
        "service": "salf1-telegram-worker",
        "role": ROLE,
        "standby": STANDBY,
        "forced_standby_reason": FORCED_STANDBY_REASON,
        "telegram_configured": configured(),
        "mini_bot_configured": bot_configured(),
        "customers_loaded": len(clients),
        "panel_runtime": "contextual",
        "bot_presence_monitor": bool(bot_username),
        "event_bridge_configured": bool(EVENT_BRIDGE_URL),
        "keyword_ack_configured": bool(KEYWORD_ACK_URL),
    })


async def start_login(request):
    if not authorized(request):
        return auth_error()
    if not configured():
        return web.json_response(
            {"ok": False, "error": "TELEGRAM_API_ID and TELEGRAM_API_HASH are not configured"},
            status=503,
        )

    customer_id = get_customer_id(request)
    if not customer_id:
        return customer_error()

    data = await request.json()
    try:
        phone = normalize_login_phone(
            str(data.get("country_code", "")), str(data.get("phone", ""))
        )
    except ValueError as exc:
        return web.json_response(
            {"ok": False, "code": "PHONE_INVALID", "error": str(exc)},
            status=400,
        )
    force_resend = bool(data.get("resend"))

    try:
        result = await start_customer_login(
            customer_id,
            phone,
            force_resend=force_resend,
        )
    except RuntimeError as exc:
        message = str(exc)
        api_error = (
            "API تلگرام نامعتبر" in message
            or "TELEGRAM_API_ID" in message
            or "TELEGRAM_API_HASH" in message
        )
        return web.json_response(
            {
                "ok": False,
                "code": "API_CONFIG_INVALID" if api_error else "LOGIN_START_FAILED",
                "error": message,
            },
            status=400,
        )
    except Exception as exc:
        return web.json_response(
            {
                "ok": False,
                "code": "LOGIN_START_FAILED",
                "error": str(exc),
            },
            status=400,
        )

    status = result.get("status")
    if status == "phone_invalid":
        return web.json_response(
            {
                "ok": False,
                **result,
                "code": "PHONE_INVALID",
                "error": "شماره تلفن معتبر نیست. شماره را با فرمت بین‌المللی وارد کنید.",
            },
            status=400,
        )
    if status == "flood_wait":
        seconds = int(result.get("seconds") or 0)
        return web.json_response(
            {
                "ok": False,
                **result,
                "code": "RATE_LIMITED",
                "error": f"محدودیت موقت Telegram فعال شده است. {seconds} ثانیه بعد دوباره تلاش کنید.",
            },
            status=429,
        )

    return web.json_response(
        {
            "ok": True,
            "step": "code" if status in {"code_sent", "code_already_sent"} else None,
            **result,
        }
    )


async def verify_login(request):
    if not authorized(request):
        return auth_error()

    customer_id = get_customer_id(request)
    if not customer_id:
        return customer_error()

    data = await request.json()
    code = str(data.get("code", "")).strip()
    password = str(data.get("password", "")).strip()

    if not code and customer_id not in pending_codes:
        return web.json_response({"ok": False, "error": "code is required"}, status=400)

    try:
        result = await verify_customer_login(customer_id, code, password)
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    if result["status"] == "2fa_required":
        return web.json_response({"ok": False, "status": "2fa_required"}, status=401)

    return web.json_response({
        "ok": True,
        "status": "connected",
        "customer_id": customer_id,
        "user": result["user"],
    })


async def status(request):
    if not authorized(request):
        return auth_error()

    customer_id = get_customer_id(request)
    if not customer_id:
        return customer_error()

    try:
        result = await account_status(customer_id)
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    return web.json_response({
        "ok": True,
        "customer_id": customer_id,
        **result,
    })


async def disconnect(request):
    if not authorized(request):
        return auth_error()

    customer_id = get_customer_id(request)
    if not customer_id:
        return customer_error()

    if call_presence_controller is not None:
        try:
            await call_presence_controller.deactivate(int(customer_id))
        except Exception as exc:
            print(f"Call presence disconnect cleanup failed for {customer_id}: {type(exc).__name__}")

    try:
        await presence_stop_all(int(customer_id), mark_offline=False)
    except Exception:
        pass

    client = clients.get(customer_id)
    if client:
        await client.disconnect()
        clients.pop(customer_id, None)

    me_cache.pop(customer_id, None)
    enabled_cache[customer_id] = False
    pending_phones.pop(customer_id, None)
    pending_codes.pop(customer_id, None)
    await update_account_state(customer_id, False)
    await set_salf_enabled(customer_id, False)

    return web.json_response({
        "ok": True,
        "connected": False,
        "customer_id": customer_id,
    })


async def post_json(url: str, payload: dict):
    if not url or http_session is None:
        return None

    # The public web app root returns HTML, not the JSON event contract.
    # Never send high-volume Telegram events to a root URL.
    try:
        if urlparse(url).path in {"", "/"}:
            return None
    except Exception:
        return None

    headers = {"Content-Type": "application/json"}
    if WORKER_API_TOKEN:
        headers["X-Salf1-Worker-Token"] = WORKER_API_TOKEN

    try:
        async with http_session.post(
            url,
            json=payload,
            headers=headers,
            timeout=15,
        ) as response:
            if response.status >= 300:
                print(f"Backend rejected request: HTTP {response.status}")
                return None
            content_type = (response.headers.get("Content-Type") or "").lower()
            if "application/json" not in content_type:
                return None
            return await response.json()
    except Exception as exc:
        print(f"Backend request error: {exc}")
        return None


async def execute_keyword_actions(
    event,
    customer_id: str,
    matches: list[dict],
):
    if not matches:
        return

    for rule in matches:
        rule_id = int(rule.get("id", 0))
        actions = rule.get("actions") or []
        delay_min = max(0, int(rule.get("delay_min", 0)))
        delay_max = max(delay_min, int(rule.get("delay_max", delay_min)))

        if delay_max > 0:
            await asyncio.sleep(random.uniform(delay_min, delay_max))

        executed = False

        for action in actions:
            action_type = str(action.get("type", "")).strip()
            action_text = str(action.get("text", "")).strip()
            action_delay_min = max(
                0,
                int(action.get("delayMin", action.get("delay_min", 0)) or 0),
            )
            action_delay_max = max(
                action_delay_min,
                int(
                    action.get(
                        "delayMax",
                        action.get("delay_max", action_delay_min),
                    )
                    or action_delay_min
                ),
            )

            if action_type not in {"reply", "react", "log", "notify", "delete", "forward"}:
                print(
                    {
                        "type": "keyword.action_blocked",
                        "customer_id": customer_id,
                        "rule_id": rule_id,
                        "action": action_type,
                        "reason": "unsupported action",
                    }
                )
                continue

            if action_type in {"reply", "react", "notify", "forward"} and not action_text:
                print(
                    {
                        "type": "keyword.action_blocked",
                        "customer_id": customer_id,
                        "rule_id": rule_id,
                        "action": action_type,
                        "reason": "missing action value",
                    }
                )
                continue

            if action_delay_max > 0:
                await asyncio.sleep(
                    random.uniform(action_delay_min, action_delay_max)
                )

            try:
                if action_type == "reply":
                    await event.respond(action_text)
                    executed = True
                elif action_type == "react":
                    await event.react(action_text)
                    executed = True
                elif action_type == "log":
                    print(
                        {
                            "type": "keyword.log",
                            "customer_id": customer_id,
                            "rule_id": rule_id,
                            "message": event.raw_text[:1000],
                        }
                    )
                    executed = True
                elif action_type == "notify":
                    await client_for(customer_id).send_message(
                        "me", action_text
                    )
                    executed = True
                elif action_type == "delete":
                    await event.delete()
                    executed = True
                elif action_type == "forward":
                    await client_for(customer_id).forward_messages(
                        action_text, event.message
                    )
                    executed = True
            except Exception as exc:
                print(
                    {
                        "type": "keyword.action_error",
                        "customer_id": customer_id,
                        "rule_id": rule_id,
                        "action": action_type,
                        "error": str(exc),
                    }
                )

        if executed and rule_id > 0 and KEYWORD_ACK_URL:
            await post_json(
                KEYWORD_ACK_URL,
                {"customer_id": customer_id, "rule_id": rule_id},
            )


async def send_event_to_backend(payload: dict):
    if not EVENT_BRIDGE_URL:
        return None
    return await post_json(EVENT_BRIDGE_URL, payload)


def normalize_text(value: str) -> str:
    return (
        value.strip()
        .replace("/", "", 1)
        .replace("\u200c", "")
        .lower()
    )



# ---------------------------------------------------------------------------
# Command Runtime / Context / Scope / Panel Session
# ---------------------------------------------------------------------------
# پنل has two legitimate entry paths:
# 1) The connected self-account can issue it in ANY Telegram location. The
#    panel must open at that exact destination.
# 2) A user can issue it inside @FarvahrSelfBot. The bot opens the panel in
#    that same bot chat.
#
# The bot must never reinterpret a self-account پنل as its own command when
# the same update also arrives through the Bot API webhook. A shared
# message-id dedup key makes the two workers idempotent.
PANEL_COMMAND_ALIASES = {"پنل", "panel", "/panel"}
PANEL_COMMAND_NAME = "panel"
STICKER_COMMAND_ALIASES = {"ساخت استیکر", "استیکر بساز", "make sticker", "sticker"}

PANEL_POLICY = {
    "name": PANEL_COMMAND_NAME,
    "aliases": tuple(sorted(PANEL_COMMAND_ALIASES)),
    "self_scope": "SUPPORTED_DESTINATIONS",
    "bot_scope": "BOT_PRIVATE_ONLY",
    "permission": "ACCOUNT_OWNER_OR_SELF_AUTHOR",
    "source": "USER",
    "forward": "NONE",
    "staging": "NONE",
    "auto_delete": False,
    "deduplicate": True,
}

PANEL_CALLBACKS = {
    "panel", "guide", "guide_close", "guide_start", "guide_music", "guide_download",
    "guide_group", "guide_profile", "guide_text", "guide_games", "guide_gems",
    "timed_media", "sticker", "call_stats", "text_font",
    "auto_reply", "ar_groups",
    "par_main", "par_toggle", "par_set_text", "par_cooldown",
    "par_exceptions", "par_exception_add", "par_exception_remove",
    "par_delete", "par_delete_confirm", "par_refresh",
    "anim", "anim_settings", "anim_mine", "anim_favs", "anim_recent",
    "anim_create", "anim_delete", "anim_delete_confirm", "anim_final_toggle",
    "tr_main", "tr_input", "tr_default", "tr_original", "tr_delete",
    "tr_delete_confirm", "tr_send_saved", "tr_refresh",
    "delete_reply",
    "tag_members",
    "video_note", "telegram_games",
    "music_search", "download_media",
    "panel_account",
    "panel_self",
    "panel_automation",
    "panel_protection",
    "panel_tools",
    "panel_system",
    "self_features",
    "call_presence", "call_start", "call_stop", "call_refresh",
    "self_status_center",
    "presence",
    "prs_online",
    "prs_activity",
    "prs_profiles",
    "prs_schedule",
    "prs_exceptions",
    "prs_advanced",
    "prs_destinations",
    "prs_scenarios",
    "prs_refresh", "prs_online_refresh", "prs_online_toggle",
    "prs_online_always", "prs_online_manual", "prs_online_stop",
    "prs_online_schedule", "prs_wiz_all", "prs_wiz_continue",
    "prs_wiz_confirm", "prs_wiz_cancel", "prs_wiz_edit_days",
    "prs_wiz_back_start", "prs_wiz_back_end",
}
PANEL_DEDUP_TTL_SECONDS = 120.0

command_seen: dict[str, float] = {}
command_locks: dict[str, asyncio.Lock] = {}
panel_sessions: dict[str, dict] = {}
# Messages our own automation sent or edited into place (a translation
# result that happens to read «پنل», an animation frame). They are
# outgoing on the self client but they are not the owner writing the
# panel command, so they must never open (and delete) themselves.
_automation_message_ids: dict[tuple[str, int, int], float] = {}


def mark_automation_message(customer_id, chat_id, message_id):
    if not chat_id or not message_id:
        return
    now = time.monotonic()
    for key in [k for k, seen in _automation_message_ids.items()
                if now - seen > 600]:
        _automation_message_ids.pop(key, None)
    _automation_message_ids[
        (str(customer_id), int(chat_id), int(message_id))
    ] = now


def is_automation_message(customer_id, chat_id, message_id) -> bool:
    if not chat_id or not message_id:
        return False
    seen = _automation_message_ids.get(
        (str(customer_id), int(chat_id), int(message_id))
    )
    return bool(seen and time.monotonic() - seen <= 600)
bot_user_id = 0
# (inline_message_id, owner_id) while an inline panel callback runs,
# so bot_edit edits that same inline message instead of a chat message.
_inline_panel_context = contextvars.ContextVar(
    "inline_panel_context", default=None
)


def command_registry_entry(name: str) -> dict:
    return dict(PANEL_POLICY) if name == PANEL_COMMAND_NAME else {}


def _panel_chat_type(event, owner_id: int) -> str:
    return panel_chat_type(event, owner_id, bot_user_id)


def _panel_key(customer_id: str | int, chat_id: int, message_id: int | None) -> str:
    return f"{int(customer_id)}:{int(chat_id)}:{int(message_id or 0)}"


def _cleanup_command_runtime_cache():
    now = time.monotonic()
    stale = [
        key for key, seen_at in command_seen.items()
        if now - seen_at > PANEL_DEDUP_TTL_SECONDS
    ]
    for key in stale:
        command_seen.pop(key, None)


def claim_command(command: str, customer_id: str, chat_id: int, message_id: int | None, suffix: str = "") -> bool:
    if not message_id:
        return True
    _cleanup_command_runtime_cache()
    key = f"{command}:{_panel_key(customer_id, chat_id, message_id)}"
    if suffix:
        # An edit that turns a message into «پنل» is a fresh command;
        # the same edit arriving via Telethon and the webhook carries
        # the same edit timestamp and is claimed exactly once.
        key = f"{key}:{suffix}"
    if key in command_seen:
        return False
    command_seen[key] = time.monotonic()
    return True


def _panel_session_key(customer_id: str | int, chat_id: int) -> str:
    return f"{int(customer_id)}:{int(chat_id)}"


async def init_command_runtime_tables():
    if db_pool is None:
        return
    await db_pool.execute(
        """
        create table if not exists salf1_command_audit (
            id bigserial primary key,
            customer_id bigint not null,
            command text not null,
            status text not null,
            reason text,
            source text,
            scope text,
            chat_id bigint,
            chat_type text,
            message_id bigint,
            delivery text,
            created_at timestamptz not null default now()
        )
        """
    )
    await db_pool.execute(
        """
        create table if not exists salf1_panel_sessions (
            customer_id bigint not null,
            chat_id bigint not null,
            message_id bigint,
            source_message_id bigint,
            section text not null default 'main',
            navigation jsonb not null default '["main"]'::jsonb,
            delivery text,
            updated_at timestamptz not null default now(),
            primary key (customer_id, chat_id)
        )
        """
    )


async def command_audit(
    customer_id: str,
    command: str,
    status: str,
    *,
    reason: str = "",
    source: str = "",
    scope: str = "",
    chat_id: int | None = None,
    chat_type: str = "",
    message_id: int | None = None,
    delivery: str = "",
):
    payload = {
        "type": "command.audit",
        "customer_id": customer_key(customer_id),
        "command": command,
        "status": status,
        "reason": reason,
        "source": source,
        "scope": scope,
        "chat_id": chat_id,
        "chat_type": chat_type,
        "message_id": message_id,
        "delivery": delivery,
    }
    if status in {"executed", "error"}:
        print(payload)
    if db_pool is None:
        return
    try:
        await db_pool.execute(
            """
            insert into salf1_command_audit
                (customer_id, command, status, reason, source, scope,
                 chat_id, chat_type, message_id, delivery)
            values ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
            """,
            int(customer_id),
            command,
            status,
            reason or None,
            source or None,
            scope or None,
            int(chat_id) if chat_id is not None else None,
            chat_type or None,
            int(message_id) if message_id is not None else None,
            delivery or None,
        )
    except Exception as exc:
        print(
            f"Command audit write failed for {customer_key(customer_id)}: "
            f"{type(exc).__name__}"
        )


async def panel_session_upsert(
    customer_id: str,
    chat_id: int,
    message_id: int | None,
    *,
    source_message_id: int | None = None,
    section: str = "main",
    delivery: str = "",
):
    key = _panel_session_key(customer_id, chat_id)
    existing = panel_sessions.get(key) or {}
    navigation = list(existing.get("navigation") or ["main"])

    if section == "main":
        navigation = ["main"]
    elif not navigation or navigation[-1] != section:
        navigation.append(section)

    navigation = navigation[-20:]
    panel_sessions[key] = {
        "customer_id": int(customer_id),
        "chat_id": int(chat_id),
        "message_id": int(message_id) if message_id else None,
        "source_message_id": int(source_message_id) if source_message_id else None,
        "section": section,
        "navigation": navigation,
        "delivery": delivery,
        "updated_at": time.time(),
    }

    if db_pool is None:
        return

    try:
        await db_pool.execute(
            """
            insert into salf1_panel_sessions
                (customer_id, chat_id, message_id, source_message_id,
                 section, navigation, delivery, updated_at)
            values ($1,$2,$3,$4,$5,$6::jsonb,$7,now())
            on conflict (customer_id, chat_id) do update set
                message_id = excluded.message_id,
                source_message_id = excluded.source_message_id,
                section = excluded.section,
                navigation = excluded.navigation,
                delivery = excluded.delivery,
                updated_at = now()
            """,
            int(customer_id),
            int(chat_id),
            int(message_id) if message_id else None,
            int(source_message_id) if source_message_id else None,
            section,
            json.dumps(navigation, ensure_ascii=False),
            delivery or None,
        )
    except Exception as exc:
        print(
            f"Panel session write failed for {customer_key(customer_id)}: "
            f"{type(exc).__name__}"
        )


async def panel_session_touch_callback(
    customer_id: int,
    chat_id: int,
    message_id: int,
    callback_data: str,
):
    if callback_data not in PANEL_CALLBACKS:
        return

    section = {
        "panel": "main",
        "panel_self": "self",
        "self_features": "self_features",
    }.get(callback_data, callback_data)

    session = panel_sessions.get(_panel_session_key(customer_id, chat_id))
    await panel_session_upsert(
        str(customer_id),
        chat_id,
        message_id,
        source_message_id=(session or {}).get("source_message_id"),
        section=section,
        delivery=(session or {}).get("delivery", ""),
    )


def _forwarded_message_id(forwarded) -> int | None:
    for update in getattr(forwarded, "updates", None) or []:
        message = getattr(update, "message", None)
        if message is None:
            message = getattr(update, "channel_post", None)
        if message is None:
            continue
        message_id = getattr(message, "id", None)
        if message_id:
            return int(message_id)
    return None


async def send_inline_panel(client, entity, username: str | None,
                            owner_id: int | None = None,
                            context: dict | None = None,
                            query: str = INLINE_PANEL_QUERY,
                            result_prefix: str = "panel") -> str:
    """Open the panel menu in this chat as an inline result of the bot.

    The self account asks @FarvahrSelfBot for its panel inline result
    and sends that result here, so the menu itself appears in place
    with the bot buttons and the via @FarvahrSelfBot tag.

    Returns "sent", "failed" (Telegram definitely did not post it, so
    a fallback may run) or "ambiguous" (the answer was lost; the
    panel may already be there, so no second panel may be sent).

    With a thread/send-as context the result is posted through the
    raw SendInlineBotResult request, because Telethon's click()
    cannot address a forum topic, a discussion comment thread, or
    post as the channel/group itself in a broadcast channel or as an
    anonymous admin. A definite rejection of that addressed post
    retries once as a plain post in the same chat, which is still
    better than no panel; it cannot duplicate, because Telegram
    rejected the first attempt.
    """
    context = context or {}
    addressed = bool(
        context.get("top_msg_id") or context.get("send_as")
    )
    try:
        bot_entity = _bot_entity_cache.get(id(client))
        if bot_entity is None:
            bot_entity = await client.get_entity(
                "@" + panel_bot_username(username)
            )
            _bot_entity_cache[id(client)] = bot_entity
        results = None
        for attempt in range(3):
            try:
                results = await client.inline_query(
                    bot_entity, query)
                break
            except Exception as exc:
                # Telegram gives the bot a short window to answer an
                # inline query. A BotResponseTimeout means no result
                # was posted, so asking again cannot duplicate the
                # panel. This was the Saved Messages failure: one
                # slow answer turned into a link notice instead of
                # the panel itself.
                if type(exc).__name__ != "BotResponseTimeoutError" \
                        or attempt == 2:
                    raise
                print(
                    "Inline panel answer timed out, asking again "
                    f"attempt={attempt + 2}")
                await asyncio.sleep(0.3 * (attempt + 1))
        if not results:
            print("Inline panel: bot returned no panel result")
            return "failed"
        result = results[0]
        if owner_id is not None:
            for candidate in results:
                if str(getattr(getattr(candidate, "result", None), "id", "")) == f"{result_prefix}-{int(owner_id)}":
                    result = candidate
                    break
        if addressed:
            try:
                await _send_inline_panel_addressed(
                    client, entity, result, context
                )
                return "sent"
            except (TimeoutError, ConnectionError, asyncio.TimeoutError):
                raise
            except Exception as exc:
                print(
                    "Inline panel addressed post rejected, retrying "
                    f"plain in same chat: {type(exc).__name__}: {exc}"
                )
        await result.click(entity)
        return "sent"
    except (TimeoutError, ConnectionError, asyncio.TimeoutError) as exc:
        print(
            f"Inline panel delivery ambiguous: {type(exc).__name__}: {exc}"
        )
        return "ambiguous"
    except Exception as exc:
        print(
            f"Inline panel via bot failed: {type(exc).__name__}: {exc}"
        )
        return "failed"


async def _send_inline_panel_addressed(client, entity, result, context):
    query_id = getattr(result, "_query_id", None)
    result_id = getattr(getattr(result, "result", None), "id", None)
    if query_id is None or result_id is None:
        raise RuntimeError("inline_result_address_unavailable")
    reply_to = None
    if context.get("top_msg_id"):
        reply_to = tl_types.InputReplyToMessage(
            reply_to_msg_id=int(
                context.get("reply_to_msg_id") or context["top_msg_id"]
            ),
            top_msg_id=int(context["top_msg_id"]),
        )
    send_as = None
    if context.get("send_as") == "chat":
        send_as = await client.get_input_entity(entity)
    elif context.get("send_as") == "sender" and context.get("send_as_peer") is not None:
        send_as = await client.get_input_entity(context["send_as_peer"])
    request = functions.messages.SendInlineBotResultRequest(
        peer=await client.get_input_entity(entity),
        query_id=int(query_id),
        id=str(result_id),
        reply_to=reply_to,
        send_as=send_as,
    )
    await client(request)


async def _delete_panel_command(client, entity, message_id, customer_id):
    """Remove the owner's «پنل» message once the panel has landed."""
    if not message_id:
        return
    try:
        await client.delete_messages(entity, [int(message_id)])
    except Exception as exc:
        print(
            f"Panel command delete failed for "
            f"{customer_key(str(customer_id))}: "
            f"{type(exc).__name__}: {exc}"
        )


async def send_owner_panel(event, customer_id: str, is_owner: bool,
                           claim_suffix: str = "", page: str = "panel"):
    """
    Execute پنل in the exact Telegram location where the connected
    self-account issued it.

    Delivery order:
      1) Outside the bot chat, the same main menu opens right there as
         an inline result of @FarvahrSelfBot (via @FarvahrSelfBot),
         with owner-bound buttons the bot keeps editing in place.
      2) Bot API -> destination directly, when inline mode is
         unavailable but the bot can post there.
      3) Never a link notice. If neither route lands, the command
         stays and no substitute message is posted.
    """
    if not is_owner:
        return False

    destination_id = getattr(event, "chat_id", None)
    message_id = getattr(getattr(event, "message", None), "id", None)
    if destination_id is None:
        await command_audit(
            customer_id,
            command_name,
            "ignored",
            reason="destination_missing",
            source="self",
            scope="ANYWHERE",
        )
        return False

    destination_id = int(destination_id)
    message_id = int(message_id) if message_id else None

    command_name = "راهنما" if page == "guide" else PANEL_COMMAND_NAME
    if not claim_command(command_name, customer_id, destination_id, message_id, suffix=claim_suffix):
        await command_audit(
            customer_id,
            command_name,
            "duplicate",
            reason="message_already_claimed",
            source="self",
            scope="ANYWHERE",
            chat_id=destination_id,
            chat_type="unknown",
            message_id=message_id,
        )
        return True

    if not await acquire_session_runtime_lock(customer_id):
        await command_audit(
            customer_id,
            command_name,
            "error",
            reason="session_lock_busy",
            source="self",
            scope="ANYWHERE",
            chat_id=destination_id,
            message_id=message_id,
        )
        return False

    client = client_for(customer_id)
    owner_id = me_cache.get(customer_id)
    if owner_id is None:
        try:
            me = await client.get_me()
            owner_id = int(me.id)
            me_cache[customer_id] = owner_id
        except Exception as exc:
            await command_audit(
                customer_id,
                command_name,
                "error",
                reason=f"owner_lookup:{type(exc).__name__}",
                source="self",
                scope="ANYWHERE",
                chat_id=destination_id,
                message_id=message_id,
            )
            return False

    chat_type = _panel_chat_type(event, owner_id)
    context = panel_delivery_context(
        getattr(event, "message", None),
        getattr(event, "sender_id", None),
        destination_id,
        customer_id,
    )
    if chat_type == "channel" and not context.get("send_as"):
        # Even a signed channel post: the user account cannot post
        # into a broadcast channel as itself, the panel goes as the
        # channel.
        context["send_as"] = "chat"
    # In the private chat with @FarvahrSelfBot, Telegram represents the
    # destination from the self account's perspective as the bot's user ID.
    # Bot API cannot send to another bot, so route the panel to the owner ID;
    # that is the actual user recipient of this bot conversation.
    delivery_chat_id = owner_id if chat_type == "bot_private" else destination_id
    lock = command_locks.setdefault(
        f"self:{customer_id}:{destination_id}",
        asyncio.Lock(),
    )

    if lock.locked():
        return True
    async with lock:
        started = time.monotonic()
        entity = getattr(event, "chat", None) or destination_id

        # The guide is standalone, never part of the panel. Telegram
        # rejects external poster media in inline rich results
        # (EXTERNAL_MEDIA_NOT_SUPPORTED), so «راهنما» is delivered as
        # its own rich message in the @FarvahrSelfBot private chat,
        # with the horizontal poster and table buttons intact.
        if str(page).startswith("guide"):
            guide_text = (customer_guide_text(owner_id) if page == "guide"
                          else customer_guide_section_text(page, owner_id))
            result = await bot_send(owner_id, guide_text, external_buttons=False)
            if isinstance(result, dict) and result.get("ok"):
                print(f"guide_timing delivery=standalone_bot ms={int((time.monotonic()-started)*1000)}", flush=True)
                _spawn_callback_task(_delete_panel_command(
                    client, entity, message_id, customer_id))
                _spawn_callback_task(command_audit(
                    customer_id, command_name, "executed", source="self",
                    scope="ANYWHERE", chat_id=destination_id, chat_type=chat_type,
                    message_id=message_id, delivery="standalone_bot"))
                return True
            print(f"Guide standalone delivery rejected: {result}", flush=True)
            await command_audit(
                customer_id, command_name, "error",
                reason="guide_not_delivered", source="self", scope="ANYWHERE",
                chat_id=destination_id, chat_type=chat_type,
                message_id=message_id, delivery="not_delivered")
            return False

        # The menu itself, right here, through @FarvahrSelfBot. The
        # owner's own «پنل» message is removed once the panel lands so
        # only the menu remains in the chat.
        inline_status = "failed"
        if chat_type != "bot_private":
            inline_status = await send_inline_panel(
                client, entity, bot_username,
                owner_id=owner_id, context=context,
                query=(INLINE_GUIDE_QUERY if page == "guide" else f"guide:{page}" if str(page).startswith("guide_") else INLINE_PANEL_QUERY),
                result_prefix="guide" if str(page).startswith("guide") else "panel",
            )
        if inline_status == "sent":
            print(f"panel_timing delivery=inline_via_bot ms={int((time.monotonic()-started)*1000)}", flush=True)
            _spawn_callback_task(_delete_panel_command(
                client, entity, message_id, customer_id))
            _spawn_callback_task(panel_session_upsert(
                customer_id, destination_id, None,
                source_message_id=message_id, section=page,
                delivery="inline_via_bot"))
            _spawn_callback_task(command_audit(
                customer_id, command_name, "executed", source="self",
                scope="ANYWHERE", chat_id=destination_id, chat_type=chat_type,
                message_id=message_id, delivery="inline_via_bot"))
            _spawn_callback_task(_prefetch_panel_pages(owner_id))
            return True
        if inline_status == "ambiguous":
            # The panel may already be posted; a fallback would put a
            # second one beside it. Keep the command message too, so
            # nothing is lost if it truly never landed.
            _spawn_callback_task(command_audit(
                customer_id, command_name, "executed", source="self",
                scope="ANYWHERE", chat_id=destination_id, chat_type=chat_type,
                message_id=message_id, delivery="inline_ambiguous"))
            return True

        # Direct route only where the bot posting lands in this same
        # conversation. Saved Messages and a private chat with another
        # person are excluded: a bot cannot post to Saved Messages,
        # and posting to the other person's id would put the owner's
        # panel in their private chat with the bot, not here. Those
        # chats are served by the inline route above, with retries.
        if chat_type in {"group", "supergroup", "channel", "bot_private"} \
                and BOT_TOKEN and http_session is not None:
            panel_text = (customer_guide_text(owner_id) if page == "guide"
                          else customer_guide_section_text(page, owner_id)
                          if str(page).startswith("guide_")
                          else await salf_panel_text(owner_id))
            panel_markup = (None if str(page).startswith("guide")
                            else salf_panel_markup())
            try:
                direct_result = await bot_send(
                    delivery_chat_id,
                    panel_text,
                    panel_markup
                    if chat_type == "bot_private"
                    else bind_markup(panel_markup, owner_id),
                    message_thread_id=context.get("message_thread_id"),
                    reply_to_message_id=context.get("discussion_top_id"),
                    external_buttons=not str(page).startswith("guide"),
                )
                if isinstance(direct_result, dict) and direct_result.get("ok"):
                    sent = direct_result.get("result") or {}
                    direct_message_id = sent.get("message_id")
                    print(f"panel_timing delivery=bot_api_direct ms={int((time.monotonic()-started)*1000)}", flush=True)
                    _spawn_callback_task(_delete_panel_command(
                        client, entity, message_id, customer_id))
                    _spawn_callback_task(panel_session_upsert(
                        customer_id, delivery_chat_id,
                        int(direct_message_id) if direct_message_id else None,
                        section=page, delivery="bot_api_direct"))
                    _spawn_callback_task(command_audit(
                        customer_id, command_name, "executed", source="self",
                        scope="ANYWHERE", chat_id=destination_id,
                        chat_type=chat_type, message_id=message_id,
                        delivery="bot_api_direct"))
                    _spawn_callback_task(_prefetch_panel_pages(owner_id))
                    return True

                print(
                    f"Panel direct Bot API delivery rejected for "
                    f"{customer_key(customer_id)} destination={destination_id}: "
                    f"{direct_result}"
                )
            except Exception as exc:
                print(
                    f"Panel direct Bot API delivery failed for "
                    f"{customer_key(customer_id)} destination={destination_id}: "
                    f"{type(exc).__name__}: {exc}"
                )

        # No link notice, ever. «پنل» opens the panel itself in this
        # conversation or it does not answer. The command message is
        # kept so nothing is lost and writing «پنل» again retries.
        print(
            f"Panel not delivered for {customer_key(customer_id)} "
            f"destination={destination_id} chat_type={chat_type}")
        await command_audit(
            customer_id,
            command_name,
            "error",
            reason="panel_not_delivered",
            source="self",
            scope="ANYWHERE",
            chat_id=destination_id,
            chat_type=chat_type,
            message_id=message_id,
            delivery="not_delivered",
        )
        return False

async def self_respond(event, text: str, **kwargs):
    return await event.respond(rich_message_html(text), **kwargs)

async def handle_sticker_command(event, customer_id: str):
    """Create and reply with a sticker generated from the target Telegram message."""
    chat_id = getattr(event, "chat_id", None)
    command_message = getattr(event, "message", None)
    command_message_id = getattr(command_message, "id", None)
    if not claim_command("sticker", str(customer_id), int(chat_id or 0), command_message_id):
        return

    async def report(message: str, reply_to: int | None = None):
        payload = f"<b>ساخت استیکر</b>\n\n{message}"
        await self_respond(event, payload, **({"reply_to": int(reply_to)} if reply_to else {}))

    try:
        source = await event.get_reply_message()
    except Exception as exc:
        print(f"Sticker reply lookup failed for {customer_key(customer_id)}: {type(exc).__name__}")
        source = None
    if source is None:
        await report("روی پیام مورد نظر پاسخ بدهید و بنویسید ساخت استیکر.")
        return

    source_id = getattr(source, "id", None)
    if bool(getattr(source, "noforwards", False)):
        await report("این پیام محافظت شده است و به استیکر تبدیل نمی‌شود.", source_id)
        return
    client = getattr(event, "client", None) or clients.get(str(customer_id))
    if client is None or not client.is_connected():
        await report("حساب سلف متصل نیست. اول اتصال حساب را بررسی کنید.", source_id)
        return

    max_source_bytes = 16 * 1024 * 1024
    source_file = getattr(source, "file", None)
    source_size = getattr(source_file, "size", None) or 0
    if source_size and int(source_size) > max_source_bytes:
        await report("حجم رسانه بیشتر از 16 مگابایت است.", source_id)
        return
    document = getattr(source, "document", None)
    mime = str(getattr(source_file, "mime_type", None) or getattr(document, "mime_type", None) or "").lower()
    filename = str(getattr(source_file, "name", None) or "").lower()
    doc_attrs = getattr(document, "attributes", ()) or ()
    is_animated = bool(getattr(source, "gif", False)) or mime == "image/gif" or filename.endswith(".gif") or any(
        type(item).__name__ == "DocumentAttributeAnimated" for item in doc_attrs
    )
    is_image = bool(getattr(source, "photo", None)) or (mime.startswith("image/") and not is_animated)
    message_text = str(getattr(source, "raw_text", "") or "").strip()
    if not (is_animated or is_image or message_text):
        await report("این پیام به استیکر تبدیل نمی‌شود. متن و عکس و استیکر ثابت و ایموجی و فایل متحرک پذیرفته می‌شود.", source_id)
        return

    media = None
    if is_animated or is_image:
        try:
            media = await asyncio.wait_for(client.download_media(source, bytes), timeout=45)
        except asyncio.TimeoutError:
            await report("دریافت رسانه طول کشید. دوباره تلاش کنید.", source_id)
            return
        except Exception as exc:
            print(f"Sticker download failed for {customer_key(customer_id)}: {type(exc).__name__}")
            await report("رسانه دریافت نمی‌شود. شاید حذف شده باشد.", source_id)
            return
        if not media:
            await report("رسانه دریافت نشد. پیام دیگری را انتخاب کنید.", source_id)
            return
        if len(media) > max_source_bytes:
            await report("حجم رسانه بیشتر از 16 مگابایت است.", source_id)
            return

    sender = None
    try:
        sender = await asyncio.wait_for(source.get_sender(), timeout=12)
    except Exception:
        pass
    sender_id = getattr(source, "sender_id", None)
    if sender is None and sender_id is not None:
        try:
            sender = await asyncio.wait_for(client.get_entity(sender_id), timeout=12)
        except Exception:
            pass
    first = str(getattr(sender, "first_name", "") or "").strip() if sender else ""
    last = str(getattr(sender, "last_name", "") or "").strip() if sender else ""
    display_name = " ".join(part for part in (first,last) if part)
    if not display_name:
        display_name = (
            str(getattr(source,"post_author","") or "").strip()
            or (str(getattr(sender,"title","") or "").strip() if sender else "")
            or (str(getattr(sender,"username","") or "").strip() if sender else "")
            or (f"کاربر {sender_id}" if sender_id is not None else "کاربر")
        )

    avatar = None
    if sender is not None:
        try:
            avatar = await asyncio.wait_for(client.download_profile_photo(sender,file=bytes,download_big=False),timeout=12)
        except Exception:
            avatar = None
    if not isinstance(avatar,bytes):
        avatar = None

    date = getattr(source,"date",None)
    try:
        if date is not None and date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        clock = date.astimezone().strftime("%H:%M") if date is not None else datetime.now().astimezone().strftime("%H:%M")
    except Exception:
        clock = ""
    seed = str(sender_id or getattr(sender,"id",None) or display_name)

    try:
        from telethon.tl.types import (
            DocumentAttributeFilename, DocumentAttributeImageSize, DocumentAttributeSticker,
            DocumentAttributeVideo, InputStickerSetEmpty,
        )
        if is_animated:
            payload = await asyncio.to_thread(render_video_sticker,bytes(media),display_name,clock,avatar,message_text,seed)
            mime_type, file_name, sticker_kind = "video/webm","salf1-sticker.webm","video"
            attrs = [
                DocumentAttributeFilename(file_name),
                DocumentAttributeVideo(duration=3,w=512,h=512,round_message=False,supports_streaming=False,nosound=True),
                DocumentAttributeSticker(alt="🙂",stickerset=InputStickerSetEmpty()),
            ]
        else:
            payload = await asyncio.to_thread(render_static_sticker,display_name,clock,message_text,avatar,bytes(media) if media else None,seed)
            width,height = static_sticker_dimensions(payload)
            mime_type, file_name, sticker_kind = "image/webp","salf1-sticker.webp","static"
            attrs = [
                DocumentAttributeFilename(file_name),
                DocumentAttributeImageSize(w=width,h=height),
                DocumentAttributeSticker(alt="🙂",stickerset=InputStickerSetEmpty()),
            ]
    except StickerRenderError as exc:
        errors = {
            "unsupported_content":"محتوای این پیام برای ساخت استیکر پشتیبانی نمی‌شود.",
            "invalid_image":"تصویر پیام خراب یا بیش از اندازه بزرگ است.",
            "text_too_long":"متن پیام برای قالب استیکر طولانی است؛ یک پیام کوتاه‌تر را انتخاب کن.",
            "output_too_large":"حجم استیکر ساخته‌شده از حد مجاز تلگرام بیشتر است.",
            "media_too_large":"حجم GIF برای تبدیل به استیکر بیش از حد مجاز است.",
            "video_encoder_unavailable":"مبدل استیکر متحرک روی سرور در دسترس نیست.",
            "video_encode_timeout":"تبدیل GIF بیش از حد طول کشید؛ یک GIF کوتاه‌تر انتخاب کن.",
            "video_output_too_large":"حجم GIF برای ارسال به‌صورت استیکر متحرک زیاد است.",
        }
        await report(errors.get(exc.code,"ساخت استیکر انجام نشد. دوباره تلاش کن."),source_id)
        return
    except Exception as exc:
        print(f"Sticker rendering failed for {customer_key(customer_id)}: {type(exc).__name__}")
        await report("ساخت استیکر انجام نشد. دوباره تلاش کن.",source_id)
        return

    try:
        await client.send_file(int(chat_id),payload,force_document=True,mime_type=mime_type,
            attributes=attrs,reply_to=source_id,caption=None,allow_cache=False,silent=False)
        print({"type":"telegram.sticker.created","customer":customer_key(customer_id),
            "chat_id":int(chat_id),"source_message_id":source_id,
            "sticker_type":sticker_kind,"bytes":len(payload)})
    except FloodWaitError as exc:
        seconds = max(1,int(getattr(exc,"seconds",1) or 1))
        await report(f"تلگرام موقتاً ارسال رسانه را محدود کرده است. حدود {seconds} ثانیه بعد دوباره تلاش کن.",source_id)
    except Exception as exc:
        print(f"Sticker send failed for {customer_key(customer_id)}: {type(exc).__name__}")
        await report("استیکر ساخته شد، اما ارسال آن ناموفق بود. کمی بعد دوباره تلاش کن.",source_id)
# ---------------------------------------------------------------------------
# Timed / view-once media saving.
# Commands answer only in the account's own Saved Messages. Timed media is
# downloaded immediately on arrival (before the owner opens it) and a normal
# copy goes to that same account's Saved Messages -- nowhere else.
# ---------------------------------------------------------------------------

def _tm_log(event, customer_id, chat_id=0, message_id=0, **extra):
    # Logging must never break delivery: a log error after a successful
    # send once turned one saved voice into four copies.
    try:
        record = timed_media_log_event(
            event, customer_key(str(customer_id)), chat_id, message_id, **extra)
        print(record, flush=True)
    except Exception:
        pass


def _tm_chat_type(event, customer_id: str) -> str:
    chat_id = getattr(event, "chat_id", None)
    if chat_id is not None and int(chat_id) == int(customer_id):
        return "saved"
    if getattr(event, "is_private", False):
        return "private"
    if getattr(event, "is_group", False):
        return "group"
    if getattr(event, "is_channel", False):
        return "channel"
    return "other"


async def _tm_send_saved(client, text: str):
    return await client.send_message("me", text, parse_mode="html", link_preview=False)


async def handle_timed_media_command(event, customer_id: str, text: str) -> bool:
    """Official timed-media commands; Saved Messages of the owner only."""
    action = parse_timed_media_command(text)
    if action is None:
        return False
    sender_id = getattr(event, "sender_id", None)
    if not getattr(event, "out", False) and not (
            sender_id is not None and int(sender_id) == int(customer_id)):
        return False
    # Silent everywhere else: other chats must not learn the feature exists.
    if _tm_chat_type(event, customer_id) != "saved":
        return True
    client = clients.get(str(customer_id))
    if client is None or db_pool is None:
        return True
    settings = await get_timed_media_settings(db_pool, int(customer_id))
    if action == "status":
        stats = await timed_media_stats(db_pool, int(customer_id))
        await _tm_send_saved(client, timed_media_status_text(settings, stats))
    elif action == "settings":
        await _tm_send_saved(client, timed_media_settings_text(settings))
    elif action == "enable":
        settings["enabled"] = True
        await save_timed_media_settings(db_pool, int(customer_id), settings)
        await _tm_send_saved(client,
            "<b>ذخیره رسانه تایم‌دار فعال شد.</b>\n\n"
            "از این پس عکس و فیلم و پیام صوتی و پیام ویدیویی تایم‌دار "
            "در پیام‌های ذخیره‌شده نگه داشته می‌شود.")
    elif action == "disable":
        settings["enabled"] = False
        await save_timed_media_settings(db_pool, int(customer_id), settings)
        await _tm_send_saved(client,
            "<b>ذخیره رسانه تایم‌دار غیرفعال شد.</b>\n\n"
            "رسانه تایم‌دار تازه‌ای ذخیره نمی‌شود. "
            "نسخه‌های قبلی پیام‌های ذخیره‌شده حذف نمی‌شوند.")
    elif action in {"scope_all", "scope_private"}:
        settings["scope"] = "all" if action == "scope_all" else "private"
        await save_timed_media_settings(db_pool, int(customer_id), settings)
        await _tm_send_saved(client, timed_media_settings_text(settings))
    elif action == "delete_ask":
        _timed_media_delete_pending.add(str(customer_id))
        await _tm_send_saved(client,
            "<b>حذف داده ذخیره رسانه تایم‌دار</b>\n\n"
            "فقط تنظیم و آمار و صف این قابلیت پاک می‌شود. "
            "نسخه‌های موجود در پیام‌های ذخیره‌شده حذف نمی‌شوند.\n\n"
            "برای تأیید بنویسید.\n"
            "تأیید حذف داده ذخیره رسانه تایم‌دار")
    elif action == "delete_confirm":
        if str(customer_id) in _timed_media_delete_pending:
            _timed_media_delete_pending.discard(str(customer_id))
            await delete_timed_media_data(db_pool, int(customer_id))
            await _tm_send_saved(client,
                "<b>داده ذخیره رسانه تایم‌دار حذف شد.</b>\n\n"
                "قابلیت خاموش شد. نسخه‌های پیام‌های ذخیره‌شده دست نخورده ماندند.")
        else:
            await _tm_send_saved(client,
                "<b>حذف داده ذخیره رسانه تایم‌دار</b>\n\n"
                "نخست بنویسید.\nحذف داده ذخیره رسانه تایم‌دار")
    _tm_log("command", customer_id, action=action)
    return True


async def _tm_process_job(job, message=None):
    customer_id = str(job["customer_id"])
    chat_id = int(job["chat_id"]); message_id = int(job["message_id"])
    local_path = job.get("local_path")
    sent_message_id = 0
    try:
        async with timed_media_semaphore:
            client = clients.get(customer_id)
            if client is None or not client.is_connected():
                raise ConnectionError("client_disconnected")
            if not local_path or not os.path.isfile(local_path):
                local_path = None
                if message is None:
                    message = await client.get_messages(chat_id, ids=message_id)
                if message is None or detect_timed_media(message) is None:
                    raise LookupError("timed_media_unavailable")
                import tempfile
                tmp_dir = tempfile.mkdtemp(prefix="salf1-timed-media-")
                downloaded = await client.download_media(
                    message, file=os.path.join(tmp_dir, "media"))
                if not downloaded or not os.path.isfile(str(downloaded)):
                    raise LookupError("timed_media_download_failed")
                local_path = str(downloaded)
            received = job.get("received_at")
            received_time = ""
            if received is not None:
                try:
                    received_time = received.astimezone(
                        ZoneInfo("Asia/Tehran")).strftime("%H:%M")
                except Exception:
                    received_time = ""
            caption = timed_media_caption(job, received_time)
            kind = str(job.get("media_kind") or "document")
            options = {"caption": caption, "parse_mode": "html"}
            if kind == "voice":
                options["voice_note"] = True
            elif kind == "video_note":
                options["video_note"] = True
            elif kind == "video":
                options["supports_streaming"] = True
            try:
                sent = await client.send_file("me", local_path, **options)
            except FloodWaitError:
                raise
            except Exception:
                # Keep the content even if the original type is rejected.
                sent = await client.send_file(
                    "me", local_path, caption=caption, parse_mode="html",
                    force_document=True)
            sent_message_id = int(getattr(sent, "id", 0) or 0)
            original = str(job.get("original_caption") or "").strip()
            if original and len(caption) + len(original) + 2 > 950:
                await client.send_message("me", original, link_preview=False)
            await mark_timed_media_sent(db_pool, job, sent_message_id)
            _tm_log("sent", customer_id, chat_id, message_id, kind=kind,
                    sent_message_id=sent_message_id)
    except FloodWaitError as exc:
        if sent_message_id:
            try:
                await mark_timed_media_sent(db_pool, job, sent_message_id)
            except Exception:
                pass
            return
        delay = max(1, int(getattr(exc, "seconds", 30) or 30))
        status = await mark_timed_media_retry(
            db_pool, job, f"FloodWait {delay}s", delay, local_path)
        _tm_log("retry", customer_id, chat_id, message_id,
                reason="flood_wait", delay=delay, status=status)
        _timed_media_wakeup.set()
        return
    except Exception as exc:
        if sent_message_id:
            # The copy already reached Saved Messages. Never retry the
            # send for a later bookkeeping error: that is exactly how
            # one timed voice was saved four times.
            try:
                await mark_timed_media_sent(db_pool, job, sent_message_id)
            except Exception:
                pass
            _tm_log("sent", customer_id, chat_id, message_id,
                    sent_message_id=sent_message_id,
                    note="post_send_error_ignored")
            return
        attempts = int(job.get("attempts") or 1)
        # An expired/unavailable original can never come back; fail it
        # honestly instead of retrying a dead message. A downloaded file
        # is kept for send retries.
        permanent = isinstance(exc, LookupError) and not local_path
        delay = min(300, 2 ** min(attempts, 8))
        try:
            status = await mark_timed_media_retry(
                db_pool, job, f"{type(exc).__name__}: {exc}", delay, local_path,
                max_attempts=1 if permanent else 5)
        except Exception:
            status = "pending"
        _tm_log("failed" if status == "failed" else "retry", customer_id,
                chat_id, message_id, reason=type(exc).__name__, status=status)
        if status == "failed":
            settings = await get_timed_media_settings(db_pool, int(customer_id))
            client = clients.get(customer_id)
            if settings.get("error_notify") and client is not None \
                    and client.is_connected():
                try:
                    await _tm_send_saved(client,
                        "<b>ذخیره رسانه تایم‌دار انجام نشد.</b>\n\n"
                        "رسانه پیش از پایان دریافت در دسترس نبود. "
                        "نسخه‌ای ساخته نشد.")
                except Exception:
                    pass
        else:
            _timed_media_wakeup.set()
        return
    # Success: the temporary server copy never stays behind.
    if local_path:
        try:
            os.remove(local_path)
            os.rmdir(os.path.dirname(local_path))
        except OSError:
            pass


async def handle_timed_media_event(event, customer_id: str) -> bool:
    """Queue + immediately save one timed media message. True if handled."""
    message = getattr(event, "message", None)
    detected = detect_timed_media(message)
    if detected is None or db_pool is None:
        return False
    if not enabled_cache.get(customer_id, False):
        return False
    chat_type = _tm_chat_type(event, customer_id)
    settings = await get_timed_media_settings(db_pool, int(customer_id))
    if not settings.get("enabled"):
        return False
    if getattr(event, "out", False) and not settings.get("include_own"):
        return False
    if not timed_media_scope_allows(str(settings.get("scope") or "all"), chat_type):
        return False
    sender = None
    try:
        sender = await event.get_sender()
    except Exception:
        sender = None
    chat = getattr(event, "chat", None)
    chat_title = (
        getattr(chat, "title", None) or getattr(chat, "first_name", None)
        or (("@" + chat.username) if getattr(chat, "username", None) else "")
        or "")
    sender_name = " ".join(
        part for part in (getattr(sender, "first_name", None),
                          getattr(sender, "last_name", None)) if part).strip()
    if not sender_name:
        sender_name = str(getattr(sender, "title", "") or "")
    job = {
        "customer_id": int(customer_id),
        "chat_id": int(getattr(event, "chat_id", 0) or 0),
        "message_id": int(getattr(message, "id", 0) or 0),
        "sender_id": int(getattr(event, "sender_id", 0) or 0) or None,
        "sender_username": getattr(sender, "username", None),
        "sender_name": sender_name or None,
        "sender_ref": getattr(sender, "ref", None),
        "chat_title": chat_title,
        "chat_type": chat_type,
        "media_kind": detected["kind"],
        "ttl_seconds": detected["ttl_seconds"],
        "grouped_id": getattr(message, "grouped_id", None),
        "original_caption": (getattr(message, "message", None) or None),
    }
    if not job["chat_id"] or not job["message_id"]:
        return False
    queued = await enqueue_timed_media_job(db_pool, job)
    _tm_log("received" if queued else "duplicate", customer_id,
            job["chat_id"], job["message_id"], kind=detected["kind"],
            ttl=detected["ttl_seconds"])
    if queued:
        claimed = await claim_timed_media_job(
            db_pool, job["customer_id"], job["chat_id"], job["message_id"])
        if claimed is not None:
            _spawn_callback_task(_tm_process_job(claimed, message))
        else:
            _timed_media_wakeup.set()
    return True


async def timed_media_loop():
    while True:
        try:
            if db_pool is not None:
                rows = await claim_due_timed_media_jobs(db_pool, 10)
                if rows:
                    await asyncio.gather(*(_tm_process_job(r) for r in rows))
                    continue
        except Exception as exc:
            print(f"Timed media loop error: {type(exc).__name__}: {exc}", flush=True)
        try:
            await asyncio.wait_for(_timed_media_wakeup.wait(), timeout=20)
        except asyncio.TimeoutError:
            pass
        _timed_media_wakeup.clear()


# ---------------------------------------------------------------------------
# Private-chat auto reply, only while the owner is offline.
# The owner pre-sets one custom text. A private message gets that exact
# text only when the owner is confirmed offline. Online, recently active
# by hand, or an unconfirmable state all mean: send nothing.
# ---------------------------------------------------------------------------

def _par_log(event, customer_id, peer_id=0, message_id=0, **extra):
    if extra.get("reason") in {"bot", "self", "deleted"}:
        return
    try:
        print(par_log_event(
            event, customer_key(str(customer_id)), peer_id, message_id,
            **extra), flush=True)
    except Exception:
        pass


async def _par_settings(customer_id: str) -> dict:
    cached = _par_settings_cache.get(str(customer_id))
    if cached and time.monotonic() - cached[0] < 300:
        return dict(cached[1])
    settings = await par_get_settings(db_pool, int(customer_id))
    _par_settings_cache[str(customer_id)] = (time.monotonic(), dict(settings))
    return settings


async def _par_save(customer_id: str, settings: dict) -> dict:
    saved = await par_save_settings(db_pool, int(customer_id), settings)
    _par_settings_cache[str(customer_id)] = (time.monotonic(), dict(saved))
    return saved


def _par_note_owner_active(customer_id: str, seconds: float = 60.0):
    """Owner just acted by hand; treat as online for a short grace."""
    _par_owner_active_until[str(customer_id)] = time.monotonic() + seconds
    _par_owner_state[str(customer_id)] = ("online", time.monotonic())


async def _par_owner_online_state(customer_id: str,
                                  force: bool = False) -> str:
    """online | offline | unknown. Only offline may ever send."""
    key = str(customer_id)
    if time.monotonic() < float(_par_owner_active_until.get(key, 0.0)):
        return "online"
    cached = _par_owner_state.get(key)
    if not force and cached and time.monotonic() - cached[1] < 3:
        return cached[0]
    client = clients.get(key)
    if client is None or not client.is_connected():
        return "unknown"
    try:
        users = await asyncio.wait_for(
            client(functions.users.GetUsersRequest(
                id=[tl_types.InputUserSelf()])),
            timeout=5,
        )
        me = users[0] if users else None
        state = par_classify_owner_status(getattr(me, "status", None))
    except Exception as exc:
        _par_log("owner_state_failed", customer_id,
                 reason=type(exc).__name__)
        return "unknown"
    _par_owner_state[key] = (state, time.monotonic())
    if state == "online":
        _par_owner_active_until[key] = time.monotonic() + 5
    return state


async def _par_presence_forces_online(customer_id: str) -> bool:
    """True when the presence engine itself keeps the account online.

    That still counts as online here: the account is seen online, so the
    auto reply stays silent until presence online is off or scheduled
    away. The status pages say this plainly instead of looking broken.
    """
    try:
        config = await presence_get_settings(int(customer_id))
        _, local = _presence_v2_now_local(config)
        return bool(_presence_v2_engine_active(config, "online", local))
    except Exception:
        return False


async def _par_apply_action(customer_id: str, action: str, arg=None):
    """Apply one official action. Returns (reply_html, next_state)."""
    settings = await _par_settings(customer_id)
    if action == "status":
        state = await _par_owner_online_state(customer_id)
        rendered = par_status_text(
            settings, await par_stats(db_pool, int(customer_id)), state)
        if state == "online" and await _par_presence_forces_online(customer_id):
            rendered += (
                "\n\nآنلاین بودن سلف روشن است. تا وقتی حساب آنلاین دیده "
                "شود پاسخ خودکار ارسال نمی‌شود.")
        return rendered, None
    if action == "settings":
        return par_settings_text(
            settings,
            await par_list_exceptions(db_pool, int(customer_id))), None
    if action == "set_text":
        return (
            "<b>متن پاسخ خودکار را بفرستید.</b>\n\n"
            "همان متنی را بنویسید که باید برای فرستنده ارسال شود.\n"
            "برای نام فرستنده می‌توانید بنویسید {first_name}.\n"
            "برای لغو بنویسید لغو."
        ), "set_text"
    if action == "enable":
        if not str(settings.get("reply_text") or "").strip():
            return (
                "<b>پاسخ خودکار پیام خصوصی فعال نشد.</b>\n\n"
                "نخست متن پاسخ را تنظیم کنید.\n\n"
                "تنظیم متن پاسخ خودکار"
            ), None
        settings["enabled"] = True
        await _par_save(customer_id, settings)
        return (
            "<b>پاسخ خودکار پیام خصوصی فعال شد.</b>\n\n"
            "فقط وقتی آفلاین باشید به پیام خصوصی تازه با متن تنظیم‌شده "
            "پاسخ داده می‌شود.\n"
            "وقتی آنلاین باشید هیچ پاسخی ارسال نمی‌شود."
        ), None
    if action == "disable":
        settings["enabled"] = False
        await _par_save(customer_id, settings)
        return (
            "<b>پاسخ خودکار پیام خصوصی غیرفعال شد.</b>\n\n"
            "پاسخ خودکاری ارسال نمی‌شود. متن تنظیم‌شده نگه داشته می‌شود."
        ), None
    if action == "cooldown":
        settings["cooldown_seconds"] = int(arg)
        await _par_save(customer_id, settings)
        return (
            "<b>فاصله پاسخ خودکار پیام خصوصی تنظیم شد.</b>\n\n"
            f"فاصله پاسخ دوباره | {par_cooldown_text(int(arg))}"
        ), None
    if action == "exception_add":
        added = await par_add_exception(db_pool, int(customer_id), str(arg))
        return (
            "<b>استثنای پاسخ خودکار پیام خصوصی ثبت شد.</b>\n\n"
            f"استثنا | {html.escape(str(arg))}"
            if added else
            "<b>این استثنا از قبل ثبت شده است.</b>\n\n"
            f"استثنا | {html.escape(str(arg))}"
        ), None
    if action == "exception_remove":
        removed = await par_remove_exception(
            db_pool, int(customer_id), str(arg))
        return (
            "<b>استثنای پاسخ خودکار پیام خصوصی حذف شد.</b>\n\n"
            f"استثنا | {html.escape(str(arg))}"
            if removed else
            "<b>این استثنا در فهرست نبود.</b>\n\n"
            f"استثنا | {html.escape(str(arg))}"
        ), None
    if action == "exception_list":
        exceptions = await par_list_exceptions(db_pool, int(customer_id))
        listing = "\n".join(html.escape(item) for item in exceptions)
        return (
            "<b>فهرست استثنا</b>\n\n"
            + (listing or "فهرست استثنا خالی است.")
        ), None
    if action == "delete_ask":
        _par_delete_pending.add(str(customer_id))
        return (
            "<b>حذف داده پاسخ خودکار پیام خصوصی</b>\n\n"
            "متن و تنظیم و آمار و فهرست استثنا پاک می‌شود و قابلیت "
            "خاموش می‌شود.\n"
            "پیام‌های ارسال‌شده قبلی حذف نمی‌شوند.\n\n"
            "برای تأیید بنویسید.\n"
            "تأیید حذف داده پاسخ خودکار پیام خصوصی"
        ), None
    if action == "delete_confirm":
        if str(customer_id) not in _par_delete_pending:
            return (
                "<b>حذف داده پاسخ خودکار پیام خصوصی</b>\n\n"
                "نخست بنویسید.\nحذف داده پاسخ خودکار پیام خصوصی"
            ), None
        _par_delete_pending.discard(str(customer_id))
        await par_delete_data(db_pool, int(customer_id))
        _par_settings_cache.pop(str(customer_id), None)
        return (
            "<b>داده پاسخ خودکار پیام خصوصی حذف شد.</b>\n\n"
            "قابلیت خاموش شد."
        ), None
    return None, None


async def handle_private_auto_reply_command(event, customer_id: str,
                                            text: str) -> bool:
    """Official commands in Saved Messages; elsewhere only the bot route."""
    sender_id = getattr(event, "sender_id", None)
    is_owner = bool(getattr(event, "out", False)) or (
        sender_id is not None and int(sender_id) == int(customer_id))
    if not is_owner:
        return False
    chat_type = _tm_chat_type(event, customer_id)
    pending_since = _par_pending_text.get(str(customer_id))
    parsed = parse_par_command(text)
    if chat_type == "saved" and pending_since is not None:
        if time.monotonic() - pending_since > 600:
            _par_pending_text.pop(str(customer_id), None)
        elif normalize_command_text(text) in {"لغو", "انصراف", "cancel"}:
            _par_pending_text.pop(str(customer_id), None)
            client = clients.get(str(customer_id))
            if client is not None:
                await _tm_send_saved(
                    client,
                    "<b>تنظیم متن پاسخ خودکار لغو شد.</b>\n\n"
                    "متن قبلی دست نخورده ماند.")
            return True
        elif parsed is None:
            client = clients.get(str(customer_id))
            if client is None or db_pool is None:
                return True
            try:
                reply_text = par_validate_reply_text(text)
            except ValueError as exc:
                await _tm_send_saved(
                    client,
                    "<b>متن پاسخ خودکار ثبت نشد.</b>\n\n"
                    + html.escape(str(exc))
                    + "\n\nمتن درست را بفرستید یا بنویسید لغو.")
                return True
            _par_pending_text.pop(str(customer_id), None)
            settings = await _par_settings(customer_id)
            settings["reply_text"] = reply_text
            await _par_save(customer_id, settings)
            await _tm_send_saved(
                client,
                "<b>متن پاسخ خودکار ثبت شد.</b>\n\n"
                f"متن پاسخ | {html.escape(reply_text)}\n\n"
                + ("قابلیت روشن است و فقط هنگام آفلاین بودن ارسال می‌شود."
                   if settings.get("enabled") else
                   "برای روشن کردن بنویسید.\n"
                   "فعال کردن پاسخ خودکار پیام خصوصی"))
            _par_log("text_saved", customer_id)
            return True
        else:
            _par_pending_text.pop(str(customer_id), None)
    if parsed is None:
        return False
    action, arg = parsed
    if chat_type != "saved":
        # Already inside @FarvahrSelfBot: the bot side answers there.
        if bot_user_id and int(getattr(event, "chat_id", 0) or 0) == int(bot_user_id):
            return True
        # Edit the owner's own command into the route notice, so the
        # command never stays silent and nothing changes in that chat.
        client = clients.get(str(customer_id))
        message_id = int(getattr(getattr(event, "message", None), "id", 0) or 0)
        if client is not None and message_id:
            try:
                await client.edit_message(
                    getattr(event, "chat", None) or int(event.chat_id),
                    message_id,
                    "تنظیم این قابلیت از طریق @"
                    + panel_bot_username(bot_username)
                    + " انجام می‌شود.",
                )
            except Exception:
                pass
        return True
    client = clients.get(str(customer_id))
    if client is None or db_pool is None:
        return True
    reply, next_state = await _par_apply_action(customer_id, action, arg)
    if next_state == "set_text":
        _par_pending_text[str(customer_id)] = time.monotonic()
    if reply:
        await _tm_send_saved(client, reply)
    _par_log("command", customer_id, action=action)
    return True


def normalize_command_text(value: str) -> str:
    return str(value or "").strip().replace("‌", " ").casefold()


async def _par_send_reply(customer_id: str, peer_id: int, message_id: int,
                          reply_text: str, first_name: str | None,
                          cooldown_seconds: int, flood_retry: bool = True,
                          owner_checked_at: float = 0.0,
                          started_at: float = 0.0):
    """Send one claimed reply, re-checking online/manual right before."""
    client = clients.get(str(customer_id))
    if client is None or not client.is_connected():
        await par_mark_failed(
            db_pool, int(customer_id), peer_id, message_id,
            "client_disconnected")
        return
    # Final gate at the last moment: if the owner came online or replied
    # by hand while this was being prepared, nothing goes out. When the
    # offline check finished a moment ago (fast path), the in-memory
    # owner-active flag is the last-moment gate and no second Telegram
    # round trip delays the send.
    if (owner_checked_at
            and time.monotonic() - owner_checked_at < 2.0
            and time.monotonic() >= float(
                _par_owner_active_until.get(str(customer_id), 0.0))):
        state = "offline"
    else:
        state = await _par_owner_online_state(customer_id, force=True)
    if state != "offline":
        await par_mark_failed(
            db_pool, int(customer_id), peer_id, message_id,
            "owner_online" if state == "online" else "owner_state_unknown",
            status="skipped")
        _par_log("skipped", customer_id, peer_id, message_id,
                 reason="owner_online" if state == "online"
                 else "owner_state_unknown")
        return
    # The claim transaction already checked recent manual replies; only
    # re-check the database on the slow path (e.g. flood retry). A manual
    # reply arriving in between sets the owner-active flag checked above.
    if not owner_checked_at and await par_has_recent_manual(
            db_pool, int(customer_id), peer_id, cooldown_seconds):
        await par_mark_failed(
            db_pool, int(customer_id), peer_id, message_id,
            "manual_recent", status="skipped")
        _par_log("skipped", customer_id, peer_id, message_id,
                 reason="manual_recent")
        return
    sent_id = 0
    try:
        # parse_mode=None: the owner's exact text goes out as written,
        # never reinterpreted as markdown.
        sent = await client.send_message(
            peer_id, par_render_reply_text(reply_text, first_name),
            link_preview=False, parse_mode=None)
        sent_id = int(getattr(sent, "id", 0) or 0)
        if sent_id:
            sent_ids = _par_sent_message_ids.setdefault(str(customer_id), set())
            sent_ids.add(sent_id)
            if len(sent_ids) > 200:
                sent_ids.clear()
                sent_ids.add(sent_id)
        await par_mark_sent(
            db_pool, int(customer_id), peer_id, message_id, sent_id)
        _par_log("sent", customer_id, peer_id, message_id,
                 sent_message_id=sent_id,
                 elapsed_ms=int((time.monotonic() - started_at) * 1000)
                 if started_at else 0)
    except FloodWaitError as exc:
        if sent_id:
            return
        delay = max(1, int(getattr(exc, "seconds", 30) or 30))
        if flood_retry and delay <= 300:
            _par_log("retry", customer_id, peer_id, message_id,
                     reason="flood_wait", delay=delay)

            async def _retry():
                await asyncio.sleep(delay)
                await _par_send_reply(
                    customer_id, peer_id, message_id, reply_text,
                    first_name, cooldown_seconds, flood_retry=False)

            _spawn_callback_task(_retry())
        else:
            await par_mark_failed(
                db_pool, int(customer_id), peer_id, message_id, "flood_wait")
            _par_log("failed", customer_id, peer_id, message_id,
                     reason="flood_wait")
    except Exception as exc:
        if sent_id:
            # The reply already landed; bookkeeping must never resend it.
            try:
                await par_mark_sent(
                    db_pool, int(customer_id), peer_id, message_id, sent_id)
            except Exception:
                pass
            return
        await par_mark_failed(
            db_pool, int(customer_id), peer_id, message_id,
            type(exc).__name__)
        _par_log("failed", customer_id, peer_id, message_id,
                 reason=type(exc).__name__)


async def handle_private_auto_reply_event(event, customer_id: str) -> bool:
    """One incoming private message. True when this feature handled it.

    Fast path: settings come from cache, the sender usually rides on the
    update itself, and the owner-online check, exception check and the
    atomic claim run as one parallel wave, so the reply goes out in the
    same moment the message arrives instead of after a chain of waits.
    """
    started_at = time.monotonic()
    if db_pool is None or getattr(event, "out", False):
        return False
    if not getattr(event, "is_private", False):
        return False
    if not enabled_cache.get(customer_id, False):
        return False
    message = getattr(event, "message", None)
    if message is None or getattr(message, "action", None) is not None:
        return False
    peer_id = int(getattr(event, "chat_id", 0) or 0)
    sender_id = int(getattr(event, "sender_id", 0) or 0)
    message_id = int(getattr(message, "id", 0) or 0)
    if not peer_id or not message_id or peer_id == int(customer_id):
        return False
    settings = await _par_settings(customer_id)
    if not settings.get("enabled") or not str(
            settings.get("reply_text") or "").strip():
        return False
    age = None
    message_date = getattr(message, "date", None)
    if message_date is not None:
        try:
            if message_date.tzinfo is None:
                message_date = message_date.replace(tzinfo=timezone.utc)
            age = (datetime.now(timezone.utc) - message_date).total_seconds()
        except Exception:
            age = None
    if age is not None and age > 300:
        await par_record_skipped(
            db_pool, int(customer_id), peer_id, message_id, "stale")
        _par_log("skipped", customer_id, peer_id, message_id, reason="stale")
        return True
    sender = getattr(event, "sender", None)
    cooldown = int(settings.get("cooldown_seconds") or 3600)

    async def _fetch_sender():
        if sender is not None:
            return sender
        try:
            return await asyncio.wait_for(event.get_sender(), timeout=0.8)
        except Exception:
            return None

    # One parallel wave: sender, owner state, exception and claim.
    sender, owner_state, exception, claim = await asyncio.gather(
        _fetch_sender(),
        _par_owner_online_state(customer_id),
        par_is_exception(db_pool, int(customer_id), peer_id,
                         getattr(getattr(event, "chat", None),
                                 "username", None)),
        par_claim_reply(db_pool, int(customer_id), peer_id, message_id,
                        cooldown),
    )
    owner_checked_at = time.monotonic()
    if (not exception and getattr(sender, "username", None)
            and getattr(sender, "username", None) != getattr(
                getattr(event, "chat", None), "username", None)):
        exception = await par_is_exception(
            db_pool, int(customer_id), peer_id,
            getattr(sender, "username", None))
    sender_is_bot = bool(getattr(sender, "bot", False)) or (
        bool(bot_user_id) and peer_id == int(bot_user_id))
    send, reason = par_decide_reply(
        enabled=True,
        reply_text=str(settings.get("reply_text") or ""),
        owner_state=owner_state,
        is_private=True,
        is_outgoing=False,
        sender_is_bot=sender_is_bot,
        sender_is_self=sender_id == int(customer_id),
        sender_deleted=bool(getattr(sender, "deleted", False)),
        is_exception=exception,
        message_age_seconds=age,
    )
    claimed, claim_reason = claim
    if not send:
        if claimed:
            await par_mark_failed(
                db_pool, int(customer_id), peer_id, message_id, reason,
                status="skipped")
        elif reason in {"owner_online", "owner_state_unknown"}:
            await par_record_skipped(
                db_pool, int(customer_id), peer_id, message_id, reason)
        _par_log("skipped", customer_id, peer_id, message_id, reason=reason)
        return True
    if not claimed:
        _par_log("skipped", customer_id, peer_id, message_id,
                 reason=claim_reason)
        return True
    await _par_send_reply(
        customer_id, peer_id, message_id,
        str(settings.get("reply_text") or ""),
        getattr(sender, "first_name", None),
        cooldown, owner_checked_at=owner_checked_at,
        started_at=started_at)
    return True

async def handle_private_auto_reply_outgoing(event, customer_id: str):
    """Owner's own private message: manual reply + owner is present."""
    if not getattr(event, "out", False):
        return
    if not getattr(event, "is_private", False):
        return
    peer_id = int(getattr(event, "chat_id", 0) or 0)
    message_id = int(getattr(getattr(event, "message", None), "id", 0) or 0)
    if not peer_id or peer_id == int(customer_id):
        return
    if bot_user_id and peer_id == int(bot_user_id):
        return
    if message_id in _par_sent_message_ids.get(str(customer_id), set()):
        return
    # The auto reply itself, seen before its id was recorded.
    settings = await _par_settings(customer_id)
    text = str(getattr(event, "raw_text", "") or "").strip()
    reply_text = str(settings.get("reply_text") or "").strip()
    if reply_text and text and (
            text == reply_text
            or text == par_render_reply_text(reply_text, None)):
        return
    _par_note_owner_active(customer_id)
    if db_pool is not None and message_id:
        try:
            await par_record_manual(
                db_pool, int(customer_id), peer_id, message_id)
        except Exception:
            pass


async def handle_private_auto_reply_raw(update, customer_id: str):
    """Owner presence signals from other devices."""
    name = type(update).__name__
    if name == "UpdateUserStatus":
        if int(getattr(update, "user_id", 0) or 0) != int(customer_id):
            return
        state = par_classify_owner_status(getattr(update, "status", None))
        _par_owner_state[str(customer_id)] = (state, time.monotonic())
        if state == "online":
            _par_owner_active_until[str(customer_id)] = (
                time.monotonic() + 30)
        elif state == "offline":
            _par_owner_active_until.pop(str(customer_id), None)
    elif name in {"UpdateReadHistoryOutbox", "UpdateReadChannelOutbox"}:
        # The owner read incoming messages on some device: present now.
        _par_note_owner_active(customer_id, seconds=60.0)


async def private_auto_reply_view(user_id: int, note: str = "") -> str:
    settings, state, stats, exceptions = await asyncio.gather(
        _par_settings(str(user_id)),
        _par_owner_online_state(str(user_id)),
        par_stats(db_pool, int(user_id)),
        par_list_exceptions(db_pool, int(user_id)),
    )
    enabled = bool(settings.get("enabled"))
    text = str(settings.get("reply_text") or "").strip()
    owner_line = {
        "online": "آنلاین هستید. پاسخ خودکار اکنون ارسال نمی‌شود.",
        "offline": "آفلاین هستید. پاسخ خودکار آماده ارسال است.",
    }.get(state, "وضعیت آنلاین بودن روشن نیست. پاسخ خودکار ارسال نمی‌شود.")
    guide = owner_line
    if state == "online" and await _par_presence_forces_online(str(user_id)):
        guide += " آنلاین بودن سلف روشن است و تا وقتی حساب آنلاین دیده شود پاسخی ارسال نمی‌شود."
    if note:
        guide += " " + html.escape(note)
    rows = [
        ("پاسخ خودکار", "روشن" if enabled else "خاموش"),
        ("متن پاسخ", html.escape(text) if text else "تنظیم نشده است"),
        ("فاصله پاسخ دوباره", par_cooldown_text(int(settings.get('cooldown_seconds') or 3600))),
        ("پاسخ امروز", int(stats.get('sent_today') or 0)),
        ("فهرست استثنا", html.escape(" و ".join(exceptions) or "خالی")),
    ]
    toggle = (
        rich_button("› غیرفعال کردن", "par_toggle", "danger") if enabled
        else rich_button("› فعال کردن", "par_toggle", "success"))
    buttons = [
        rich_button_row(toggle),
        rich_button_row(rich_button("› تنظیم متن پاسخ", "par_set_text")),
        rich_button_row(
            rich_button("› فاصله پاسخ دوباره", "par_cooldown"),
            rich_button("› فهرست استثنا", "par_exceptions")),
        rich_button_row(rich_button("› بروزرسانی وضعیت", "par_refresh")),
        rich_button_row(rich_button("‹ بازگشت", "self_features", "primary")),
    ]
    return capability_page(
        "پاسخ خودکار پیام خصوصی",
        "فقط وقتی آفلاین باشید به پیام خصوصی تازه پاسخ داده می‌شود.",
        rows, guide, buttons)


async def private_auto_reply_cooldown_view(user_id: int) -> str:
    settings = await _par_settings(str(user_id))
    current = int(settings.get("cooldown_seconds") or 3600)
    rows = []
    choices = list(PAR_COOLDOWN_CHOICES)
    for index in range(0, len(choices), 2):
        pair = choices[index:index + 2]
        rows.append(rich_button_row(*(
            rich_button(
                ("› " if seconds == current else "")
                + par_cooldown_text(seconds),
                f"par_cd:{seconds}",
                "success" if seconds == current else None)
            for seconds in pair)))
    rows.append(rich_button_row(
        rich_button("‹ بازگشت", "par_main", "primary")))
    return capability_page(
        "فاصله پاسخ دوباره",
        "به هر شخص در این فاصله فقط یک پاسخ خودکار می‌رود.",
        [("فاصله فعلی", par_cooldown_text(current))],
        "فاصله دلخواه را انتخاب کنید.", rows)


async def private_auto_reply_exceptions_view(user_id: int,
                                             note: str = "") -> str:
    exceptions = await par_list_exceptions(db_pool, int(user_id))
    listing = "\n".join(html.escape(item) for item in exceptions)
    guide = "شخص داخل این فهرست هیچ پاسخ خودکاری نمی‌گیرد."
    if note:
        guide += " " + html.escape(note)
    buttons = [
        rich_button_row(
            rich_button("› افزودن استثنا", "par_exception_add", "success"),
            rich_button("› حذف استثنا", "par_exception_remove", "danger")),
        rich_button_row(rich_button("‹ بازگشت", "par_main", "primary")),
    ]
    return capability_page(
        "فهرست استثنا",
        "این اشخاص پاسخ خودکار نمی‌گیرند.",
        [("تعداد استثنا", len(exceptions))],
        guide, buttons, extra=listing or "فهرست استثنا خالی است.")




# ---------------------------------------------------------------------------
# Animations: frame-by-frame edit of the owner's own message, slightly
# slow by default (800 ms) so each frame is felt. Catalog/builders/DB in
# animations.py; this section owns running, commands and panel pages.
# ---------------------------------------------------------------------------
_animation_running: dict[tuple[str, int], dict] = {}
_animation_delete_pending: set[str] = set()


def _anim_speed_label(ms: int) -> str:
    return {1000: "آرام", 800: "معمولی", 550: "سریع"}.get(int(ms), "معمولی")


async def _anim_settings(customer_id: str) -> dict:
    return await anim_get_settings(db_pool, int(customer_id))


def _anim_cancel(customer_id: str, chat_id: int) -> bool:
    entry = _animation_running.pop((str(customer_id), int(chat_id)), None)
    if not entry:
        return False
    task = entry.get("task")
    if task and not task.done():
        task.cancel()
    return True


async def _anim_run(customer_id: str, chat_id: int, message,
                    name: str, frames: list[str], kind: str = ""):
    """Animate `message` in place; one per chat, max 3 per account."""
    customer_id = str(customer_id)
    chat_id = int(chat_id)
    _anim_cancel(customer_id, chat_id)
    mine = [k for k in _animation_running if k[0] == customer_id]
    while len(mine) >= 3:
        _anim_cancel(*mine.pop(0))
    settings = await _anim_settings(customer_id)
    interval = max(0.45, int(settings["speed_ms"]) / 1000)
    if kind == "timer":
        interval = max(1.0, interval)
    entry = {"task": None, "message_id": int(getattr(message, "id", 0) or 0),
             "last_frame": "", "name": name}
    _animation_running[(customer_id, chat_id)] = entry

    async def _run():
        try:
            sequence = list(frames) * int(settings["repeat_count"])
            for index, frame in enumerate(sequence):
                entry["last_frame"] = frame
                try:
                    await message.edit(frame)
                except FloodWaitError:
                    # Telegram limit: stop, never retry in a loop.
                    return
                except Exception as exc:
                    if is_message_not_modified(exc):
                        pass
                    else:
                        return
                if index < len(sequence) - 1:
                    await asyncio.sleep(interval)
            if settings.get("delete_after"):
                await asyncio.sleep(3)
                try:
                    await message.delete()
                except Exception:
                    pass
        except asyncio.CancelledError:
            raise
        finally:
            if _animation_running.get((customer_id, chat_id)) is entry:
                _animation_running.pop((customer_id, chat_id), None)

    entry["task"] = asyncio.create_task(_run())
    _spawn_callback_task(anim_record_recent(db_pool, int(customer_id), name))
    return entry["task"]


async def _anim_run_saved(customer_id: str, name: str,
                          frames: list[str], kind: str = "") -> bool:
    client = clients.get(str(customer_id))
    if client is None or not client.is_connected():
        return False
    sent = await client.send_message("me", frames[0] if frames else "…")
    await _anim_run(customer_id, int(customer_id), sent, name, frames, kind)
    return True


def _anim_rows(buttons: list[str]) -> list[str]:
    return [rich_button_row(*buttons[i:i + 2])
            for i in range(0, len(buttons), 2)]


async def animation_home_view(user_id: int, note: str = "") -> str:
    settings = await _anim_settings(str(user_id))
    custom = await anim_list_custom(db_pool, user_id)
    guide = "دسته را انتخاب کنید. برای اجرای مستقیم بنویسید انیمیشن عشق."
    if note:
        guide += " " + html.escape(note)
    rows_data = [("دسته‌ها", len(ANIM_CATEGORIES)), ("انیمیشن‌ها", len(ANIM_ITEMS)),
            ("انیمیشن‌های من", len(custom)),
            ("سرعت", _anim_speed_label(settings['speed_ms']))]
    buttons = [rich_button(f"› {name}", f"anim_cat:{index}:0")
               for index, name in enumerate(ANIM_CATEGORIES)]
    rows = _anim_rows(buttons)
    rows.append(rich_button_row(rich_button("› انیمیشن‌های من", "anim_mine"),
                                rich_button("› ساخت انیمیشن", "anim_create")))
    rows.append(rich_button_row(rich_button("› انیمیشن محبوب", "anim_favs"),
                                rich_button("› انیمیشن اخیر", "anim_recent")))
    rows.append(rich_button_row(rich_button("› تنظیمات انیمیشن", "anim_settings")))
    rows.append(rich_button_row(rich_button("‹ بازگشت", "self_features", "primary")))
    return capability_page("انیمیشن", "پیام شما فریم به فریم حرکت می‌کند.",
                           rows_data, guide, rows)


async def animation_category_view(user_id: int, category_index: int,
                                  page: int = 0) -> str:
    category_index = min(max(0, category_index), len(ANIM_CATEGORIES) - 1)
    items = [i for i in ANIM_ITEMS if i["category_index"] == category_index]
    page_size = 8
    pages = max(1, (len(items) + page_size - 1) // page_size)
    page = min(max(0, page), pages - 1)
    shown = items[page * page_size:(page + 1) * page_size]
    rows = selection_button_rows(
        (f"› {i['name']}", f"anim_item:{i['id']}") for i in shown)
    nav = []
    if page > 0:
        nav.append(rich_button("‹ صفحه قبل", f"anim_cat:{category_index}:{page - 1}", "primary"))
    if page < pages - 1:
        nav.append(rich_button("› صفحه بعد", f"anim_cat:{category_index}:{page + 1}", "primary"))
    if nav:
        rows.append(rich_button_row(*nav))
    rows.append(rich_button_row(rich_button("‹ بازگشت", "anim", "primary")))
    return selection_page(
        f"انیمیشن {html.escape(ANIM_CATEGORIES[category_index])}",
        "انیمیشن‌های این دسته در این صفحه آمده است و هر کدام با یک دکمه باز می‌شود.",
        page, pages, len(items), page_size, "تعداد انیمیشن",
        "انیمیشن مورد نظر را انتخاب کنید. برای دیدن بقیه انیمیشن‌های این دسته صفحه بعد را بزنید.",
        rows,
        extra_rows=[("دسته", html.escape(ANIM_CATEGORIES[category_index]))])


async def animation_item_view(user_id: int, item_id: str, note: str = "") -> str:
    item = ANIM_BY_ID.get(item_id)
    if not item:
        return await animation_home_view(user_id, "این انیمیشن پیدا نشد.")
    favorites = await anim_list_favorites(db_pool, user_id)
    is_fav = any(f["id"] == item_id for f in favorites)
    settings = await _anim_settings(str(user_id))
    guide = "برای اجرا دکمه اجرای انیمیشن را بزنید."
    if note:
        guide += " " + html.escape(note)
    rows_data = [("دسته", html.escape(item['category'])),
                 ("دستور", html.escape(item['command'])),
                 ("سرعت", _anim_speed_label(settings['speed_ms']))]
    rows = [rich_button_row(rich_button("› اجرای انیمیشن", f"anim_run:{item_id}", "success"))]
    rows.append(rich_button_row(
        rich_button("› حذف از محبوب" if is_fav else "› افزودن به محبوب",
                    f"anim_fav:{item_id}", "danger" if is_fav else None)))
    rows.append(rich_button_row(
        rich_button("› سرعت آرام", f"anim_speed:1000:{item_id}"),
        rich_button("› سرعت معمولی", f"anim_speed:800:{item_id}")))
    rows.append(rich_button_row(rich_button("› سرعت سریع", f"anim_speed:550:{item_id}")))
    rows.append(rich_button_row(
        rich_button("‹ بازگشت", f"anim_cat:{item['category_index']}:0", "primary")))
    return capability_page(f"انیمیشن {html.escape(item['name'])}",
                           "این انیمیشن آماده اجراست.", rows_data, guide, rows)


async def animation_settings_view(user_id: int, note: str = "") -> str:
    settings = await _anim_settings(str(user_id))
    guide = "سرعت و تکرار انیمیشن را اینجا تنظیم کنید."
    if note:
        guide += " " + html.escape(note)
    rows_data = [("سرعت", _anim_speed_label(settings['speed_ms'])),
                 ("تکرار", f"{settings['repeat_count']} بار"),
                 ("قاب پایانی", "می‌ماند" if settings['keep_final'] else "حذف می‌شود")]
    rows = [
        rich_button_row(rich_button("› سرعت آرام", "anim_set_speed:1000"),
                        rich_button("› سرعت معمولی", "anim_set_speed:800")),
        rich_button_row(rich_button("› سرعت سریع", "anim_set_speed:550")),
        rich_button_row(rich_button("› تکرار 1 بار", "anim_repeat:1"),
                        rich_button("› تکرار 2 بار", "anim_repeat:2")),
        rich_button_row(rich_button("› تکرار 3 بار", "anim_repeat:3")),
        rich_button_row(rich_button(
            "› حذف پیام پس از پایان" if not settings["delete_after"]
            else "› ماندن قاب پایانی", "anim_final_toggle",
            "danger" if not settings["delete_after"] else "success")),
        rich_button_row(rich_button("› حذف داده انیمیشن", "anim_delete", "danger")),
        rich_button_row(rich_button("‹ بازگشت", "anim", "primary")),
    ]
    return capability_page("تنظیمات انیمیشن", "نحوه اجرای انیمیشن را تنظیم کنید.",
                           rows_data, guide, rows)


async def animation_list_view(user_id: int, kind: str, note: str = "") -> str:
    if kind == "mine":
        title = "انیمیشن‌های من"
        custom = await anim_list_custom(db_pool, user_id)
        items = [(f"› {c['name']}", f"anim_custom:{c['id']}") for c in custom]
        empty = "هنوز انیمیشن دلخواهی نساخته‌اید. ساخت انیمیشن را بزنید و قاب‌ها را یکی یکی بفرستید."
    elif kind == "favs":
        title = "انیمیشن محبوب"
        favorites = await anim_list_favorites(db_pool, user_id)
        items = [(f"› {f['name']}", f"anim_item:{f['id']}") for f in favorites]
        empty = "فهرست محبوب خالی است. از صفحه هر انیمیشن می‌توانید آن را به محبوب اضافه کنید."
    else:
        title = "انیمیشن اخیر"
        recent = await anim_list_recent(db_pool, user_id)
        items = [(f"› {name}", f"anim_recent_run:{index}")
                 for index, name in enumerate(recent)]
        empty = "هنوز انیمیشنی اجرا نشده است. بعد از اولین اجرا نام آن در این فهرست می‌آید."
    rows = selection_button_rows(items)
    if kind == "mine":
        rows.append(rich_button_row(rich_button("› ساخت انیمیشن", "anim_create", "success")))
    guide = "انیمیشن مورد نظر را از دکمه‌های زیر انتخاب کنید."
    if note:
        guide += " " + html.escape(note)
    rows.append(rich_button_row(rich_button("‹ بازگشت", "anim", "primary")))
    return capability_page(
        title, "فهرست انیمیشن‌های شما در این صفحه آمده است.",
        [("تعداد انیمیشن", len(items))], guide, rows,
        extra=empty if not items else "")


async def animation_custom_view(user_id: int, custom_id: int,
                                note: str = "") -> str:
    item = await anim_get_custom(db_pool, user_id, custom_id)
    if not item:
        return await animation_list_view(user_id, "mine", "این انیمیشن پیدا نشد.")
    guide = "برای اجرا دکمه اجرای انیمیشن را بزنید."
    if note:
        guide += " " + html.escape(note)
    rows_data = [("دستور", f"انیمیشن {html.escape(item['name'])}"),
                 ("تعداد قاب", len(item['frames']))]
    rows = [
        rich_button_row(rich_button("› اجرای انیمیشن", f"anim_custom_run:{custom_id}", "success")),
        rich_button_row(rich_button("› حذف انیمیشن", f"anim_custom_del:{custom_id}", "danger")),
        rich_button_row(rich_button("‹ بازگشت", "anim_mine", "primary")),
    ]
    return capability_page(f"انیمیشن {html.escape(item['name'])}",
                           "این انیمیشن ساخته خود شماست.", rows_data, guide, rows)


async def _anim_state_input(user_id: int, text: str):
    """Shared create/input flow. Returns (reply, run_payload|None)."""
    state = bot_states.get(user_id)
    if not isinstance(state, dict):
        return None, None
    kind = str(state.get("state") or "")
    if kind == "anim_create_name":
        name = text.strip()
        if not name or len(name) > 40:
            return "نام انیمیشن از 1 تا 40 نویسه باشد. دوباره بنویسید یا بنویسید لغو.", None
        bot_states[user_id] = {"state": "anim_create_frames", "name": name, "frames": []}
        return ("قاب‌های انیمیشن را بفرستید.\nهر پیام یک قاب است.\n"
                "برای پایان بنویسید.\nپایان ساخت انیمیشن"), None
    if kind == "anim_create_frames":
        frames = list(state.get("frames") or [])
        for line in text.splitlines():
            if line.strip():
                frames.append(line.strip())
        if len(frames) > ANIM_MAX_CUSTOM_FRAMES:
            return f"قاب‌ها بیشتر از {ANIM_MAX_CUSTOM_FRAMES} شد. بنویسید پایان ساخت انیمیشن یا لغو ساخت انیمیشن.", None
        if any(len(f) > 500 for f in frames):
            return "هر قاب حداکثر 500 نویسه باشد. قاب کوتاه‌تر بفرستید یا بنویسید لغو.", None
        state["frames"] = frames
        bot_states[user_id] = state
        return f"قاب {len(frames)} ثبت شد. قاب بعدی را بفرستید یا بنویسید پایان ساخت انیمیشن.", None
    if kind == "anim_input":
        builder = str(state.get("kind") or "")
        try:
            frames = anim_build_frames(builder, text)
        except ValueError as exc:
            return str(exc) + " دوباره بفرستید یا بنویسید لغو.", None
        bot_states.pop(user_id, None)
        return None, {"name": str(state.get("name") or "انیمیشن"),
                      "frames": frames, "kind": builder}
    return None, None



_TEXT_FONT_ENTITY_TYPES = {
    "bold": "MessageEntityBold", "italic": "MessageEntityItalic",
    "underline": "MessageEntityUnderline",
    "strike": "MessageEntityStrike", "spoiler": "MessageEntitySpoiler",
    "code": "MessageEntityCode", "pre": "MessageEntityPre",
    "quote": "MessageEntityBlockquote",
    "quote_expandable": "MessageEntityBlockquote",
}


_text_font_auto_cache = {}


async def text_font_auto_style(customer_id):
    key = str(customer_id)
    if key not in _text_font_auto_cache:
        try:
            _text_font_auto_cache[key] = await text_font_get_auto_style(
                db_pool, int(customer_id))
        except Exception:
            _text_font_auto_cache[key] = None
    return _text_font_auto_cache[key]


async def text_font_view(user_id=None, note="") -> str:
    active = await text_font_auto_style(user_id) if user_id else None
    rows = [("وضعیت", "فعال" if active else "خاموش"),
            ("سبک فعال", TEXT_FONT_STYLE_NAMES.get(active, "ندارد"))]
    buttons = []
    for i in range(0, len(TEXT_FONT_STYLES), 2):
        pair = TEXT_FONT_STYLES[i:i + 2]
        buttons.append(rich_button_row(*[
            rich_button(f"› {label}", f"text_font:{kind}",
                        "success" if kind == active else None)
            for kind, label in pair]))
    buttons.append(rich_button_row(
        rich_button("› خاموش", "text_font:off",
                    "danger" if active else None),
        rich_button("‹ بازگشت", "self_features", "primary")))
    guide = ("سبک را بزنید. هر متن همان ثانیه ویرایش می‌شود.\n"
             "دستور دستی. روی دستور بزنید تا کپی شود.\n"
             "<code>بولد سلام</code>\n"
             "<code>فونت سلام</code>")
    if note:
        guide = html.escape(note) + "\n" + guide
    return capability_page(
        "فونت متن",
        "یک سبک فعال کنید تا متن‌های شما خودکار و فوری ویرایش شوند.",
        rows, guide, buttons)


def _text_font_entities(kind, body):
    if kind == "showcase":
        message, pairs = text_font_showcase(body)
    else:
        message, pairs = body, text_font_entities(kind, body)
    entities = []
    for entity_kind, offset, length in pairs:
        cls = getattr(tl_types, _TEXT_FONT_ENTITY_TYPES.get(entity_kind, ""), None)
        if cls is None:
            continue
        if entity_kind == "pre":
            entities.append(cls(offset, length, ""))
        elif entity_kind == "quote_expandable":
            entities.append(cls(offset, length, True))
        else:
            entities.append(cls(offset, length))
    return message, entities


async def _edit_text_font(event, customer_id, kind, body):
    message = getattr(event, "message", None)
    if message is None or not body:
        return False
    try:
        text, entities = _text_font_entities(kind, body)
        await message.edit(text, formatting_entities=entities)
    except Exception as exc:
        print(f"Text font edit failed: {type(exc).__name__}: {exc}", flush=True)
        return False
    return True


def _text_font_own(event, customer_id):
    return bool(getattr(event, "out", False)) and own_command_sender_ok(
        getattr(event, "sender_id", None), getattr(event, "chat_id", None),
        customer_id)


async def handle_text_font_command(event, customer_id, text):
    if not _text_font_own(event, customer_id):
        return False
    parsed = parse_text_font_command(text)
    if parsed is None:
        return False
    kind, body = parsed
    if not body:
        try:
            reply = await event.get_reply_message()
        except Exception:
            reply = None
        body = str(getattr(reply, "raw_text", None) or "").strip()
    if not body:
        return False
    return await _edit_text_font(event, customer_id, kind, body)


async def handle_text_font_auto(event, customer_id, text):
    if not _text_font_own(event, customer_id) or not text:
        return False
    message = getattr(event, "message", None)
    if message is None or getattr(message, "media", None):
        return False
    if getattr(message, "entities", None):
        return False
    if bot_user_id and int(getattr(event, "chat_id", 0) or 0) == int(bot_user_id):
        return False
    style = await text_font_auto_style(customer_id)
    if not style:
        return False
    return await _edit_text_font(event, customer_id, style, text)


async def handle_animation_command(event, customer_id: str, text: str) -> bool:
    """Owner-only animation commands on the owner's own message."""
    if not getattr(event, "out", False):
        return False
    # In a broadcast channel the outgoing post's sender is the
    # channel itself (-100<id>), not the user: the old equality
    # check silently dropped every in-channel command, so channels
    # were never detected. event.out above is the owner proof.
    if not own_command_sender_ok(getattr(event, "sender_id", None),
                                 getattr(event, "chat_id", None),
                                 customer_id):
        return False
    user_id = int(customer_id)
    chat_id = int(getattr(event, "chat_id", 0) or 0)
    message = getattr(event, "message", None)
    in_saved = chat_id == user_id
    in_bot = bool(bot_user_id and chat_id == int(bot_user_id))
    state = bot_states.get(user_id)
    state_kind = str(state.get("state") or "") if isinstance(state, dict) else ""

    # Creation/input frames are consumed only in Saved Messages or the
    # bot chat, never in a group the owner happens to write in. The bot
    # chat route is handled by process_bot_message to avoid double work.
    if state_kind.startswith("anim_") and in_saved:
        if anim_normalize(text) in {"لغو", "لغو ساخت انیمیشن", "cancel"}:
            bot_states.pop(user_id, None)
            await message.edit("ساخت انیمیشن لغو شد.")
            return True
        if state_kind == "anim_create_frames" and \
                anim_normalize(text) == "پایان ساخت انیمیشن":
            frames = list(state.get("frames") or [])
            try:
                saved = await anim_save_custom(
                    db_pool, user_id, str(state.get("name") or ""), frames)
            except ValueError as exc:
                await message.edit(str(exc))
                return True
            bot_states.pop(user_id, None)
            await message.edit(
                f"انیمیشن {saved['name']} ذخیره شد.\n"
                f"برای اجرا بنویسید.\nانیمیشن {saved['name']}")
            await _anim_run_saved(customer_id, saved["name"], saved["frames"])
            return True
        reply, payload = await _anim_state_input(user_id, text)
        if payload:
            await message.edit("انیمیشن در پیام‌های ذخیره‌شده اجرا شد.")
            await _anim_run_saved(customer_id, payload["name"],
                                  payload["frames"], payload["kind"])
            return True
        if reply:
            await message.edit(reply)
            return True
        return False
    if state_kind.startswith("anim_") and in_bot:
        return False

    try:
        parsed = anim_parse_command(text)
    except ValueError as exc:
        await message.edit(str(exc))
        return True
    if parsed is None:
        return False
    action, payload = parsed

    if action == "run":
        await _anim_run(customer_id, chat_id, message, payload["name"],
                        payload["frames"], payload.get("kind", ""))
        return True
    if action == "stop":
        stopped = _anim_cancel(customer_id, chat_id)
        await message.edit("انیمیشن متوقف شد." if stopped
                           else "انیمیشنی در این گفتگو در حال اجرا نیست.")
        return True
    if action == "unknown":
        custom = await anim_get_custom(db_pool, user_id, payload)
        if custom:
            await _anim_run(customer_id, chat_id, message,
                            custom["name"], custom["frames"])
        else:
            await message.edit("این انیمیشن پیدا نشد.\n\n"
                               "برای دیدن فهرست بنویسید.\nفهرست انیمیشن")
        return True
    if action == "preview":
        custom = await anim_get_custom(db_pool, user_id, payload)
        if not custom:
            await message.edit("این انیمیشن پیدا نشد.")
        else:
            await message.edit("پیش‌نمایش در پیام‌های ذخیره‌شده اجرا شد.")
            await _anim_run_saved(customer_id, custom["name"], custom["frames"])
        return True
    if action == "create":
        bot_states[user_id] = {"state": "anim_create_name"}
        await message.edit("نام انیمیشن را بفرستید.\nبرای لغو بنویسید لغو.")
        return True
    if action in {"create_finish", "create_cancel"}:
        await message.edit("ساخت انیمیشنی در حال انجام نیست.\n"
                           "برای شروع بنویسید.\nساخت انیمیشن")
        return True
    if action == "speed":
        settings = await _anim_settings(customer_id)
        settings["speed_ms"] = int(payload)
        await anim_save_settings(db_pool, user_id, settings)
        await message.edit(f"سرعت انیمیشن {_anim_speed_label(payload)} شد.")
        return True
    if action == "repeat":
        settings = await _anim_settings(customer_id)
        settings["repeat_count"] = int(payload)
        await anim_save_settings(db_pool, user_id, settings)
        await message.edit(f"تکرار انیمیشن {payload} بار شد.")
        return True
    if action == "delete_ask":
        _animation_delete_pending.add(customer_id)
        await message.edit("تنظیمات و محبوب‌ها و انیمیشن‌های دلخواه پاک می‌شود.\n"
                           "برای تأیید بنویسید.\nتأیید حذف داده انیمیشن")
        return True
    if action == "delete_confirm":
        if customer_id in _animation_delete_pending:
            _animation_delete_pending.discard(customer_id)
            await anim_delete_data(db_pool, user_id)
            await message.edit("داده انیمیشن پاک شد.")
        else:
            await message.edit("نخست بنویسید.\nحذف داده انیمیشن")
        return True
    if action == "list":
        cats = "\n".join(ANIM_CATEGORIES)
        await message.edit(
            "<b>انیمیشن</b>\n\n"
            "برای اجرا بنویسید.\nانیمیشن عشق\nانیمیشن حیوانات\n"
            "انیمیشن Love\nانیمیشن متن دوستت دارم\n\n"
            f"دسته‌ها | {len(ANIM_CATEGORIES)}\n{cats}\n\n"
            "فهرست کامل و اجرا از پنل سلف و بخش قابلیت‌های سلف است.")
        return True
    if action == "settings":
        settings = await _anim_settings(customer_id)
        await message.edit(
            "<b>تنظیمات انیمیشن</b>\n\n"
            f"سرعت | {_anim_speed_label(settings['speed_ms'])}\n"
            f"تکرار | {settings['repeat_count']} بار\n\n"
            "سرعت انیمیشن آرام\nسرعت انیمیشن معمولی\nسرعت انیمیشن سریع\n"
            "تکرار انیمیشن 1\nتکرار انیمیشن 2\nتکرار انیمیشن 3")
        return True
    if action in {"mine", "favorites", "recent"}:
        if action == "mine":
            names = [c["name"] for c in await anim_list_custom(db_pool, user_id)]
            title, empty = "انیمیشن‌های من", "هنوز انیمیشن دلخواهی نساخته‌اید."
        elif action == "favorites":
            names = [f["name"] for f in await anim_list_favorites(db_pool, user_id)]
            title, empty = "انیمیشن محبوب", "فهرست محبوب خالی است."
        else:
            names = await anim_list_recent(db_pool, user_id)
            title, empty = "انیمیشن اخیر", "هنوز انیمیشنی اجرا نشده است."
        await message.edit(f"<b>{title}</b>\n\n" + ("\n".join(names) or empty))
        return True
    return False


async def handle_animation_callback(data: str, user_id: int,
                                    chat_id: int, message_id: int) -> bool:
    if data == "anim":
        await bot_edit(chat_id, message_id, await animation_home_view(user_id))
        return True
    if data.startswith("anim_cat:"):
        parts = data.split(":")
        await bot_edit(chat_id, message_id, await animation_category_view(
            user_id, int(parts[1]), int(parts[2]) if len(parts) > 2 else 0))
        return True
    if data.startswith("anim_item:"):
        await bot_edit(chat_id, message_id,
                       await animation_item_view(user_id, data.split(":", 1)[1]))
        return True
    if data.startswith("anim_run:"):
        item = ANIM_BY_ID.get(data.split(":", 1)[1])
        if not item:
            await bot_edit(chat_id, message_id,
                           await animation_home_view(user_id, "این انیمیشن پیدا نشد."))
            return True
        if item["kind"] in {"custom_create"}:
            bot_states[user_id] = {"state": "anim_create_name"}
            await bot_edit(chat_id, message_id, await animation_home_view(
                user_id, "نام انیمیشن را همین جا بفرستید. برای لغو بنویسید لغو."))
            return True
        if item["kind"] in {"custom_saved", "custom_preview"}:
            await bot_edit(chat_id, message_id,
                           await animation_list_view(user_id, "mine"))
            return True
        if item["kind"]:
            bot_states[user_id] = {"state": "anim_input", "kind": item["kind"],
                                   "name": item["name"]}
            await bot_edit(chat_id, message_id, await animation_item_view(
                user_id, item["id"],
                "ورودی انیمیشن را همین جا بفرستید. برای لغو بنویسید لغو."))
            return True
        ok = await _anim_run_saved(str(user_id), item["name"], item["frames"])
        await bot_edit(chat_id, message_id, await animation_item_view(
            user_id, item["id"],
            "انیمیشن در پیام‌های ذخیره‌شده اجرا شد." if ok
            else "حساب متصل نیست."))
        return True
    if data.startswith("anim_fav:"):
        item_id = data.split(":", 1)[1]
        added = await anim_toggle_favorite(db_pool, user_id, item_id)
        await bot_edit(chat_id, message_id, await animation_item_view(
            user_id, item_id,
            "به محبوب افزوده شد." if added else "از محبوب حذف شد."))
        return True
    if data.startswith("anim_speed:"):
        _, ms, item_id = data.split(":", 2)
        settings = await _anim_settings(str(user_id))
        settings["speed_ms"] = int(ms)
        await anim_save_settings(db_pool, user_id, settings)
        await bot_edit(chat_id, message_id, await animation_item_view(
            user_id, item_id, f"سرعت {_anim_speed_label(int(ms))} شد."))
        return True
    if data == "anim_settings":
        await bot_edit(chat_id, message_id, await animation_settings_view(user_id))
        return True
    if data.startswith("anim_set_speed:"):
        settings = await _anim_settings(str(user_id))
        settings["speed_ms"] = int(data.split(":", 1)[1])
        await anim_save_settings(db_pool, user_id, settings)
        await bot_edit(chat_id, message_id, await animation_settings_view(
            user_id, f"سرعت {_anim_speed_label(settings['speed_ms'])} شد."))
        return True
    if data.startswith("anim_repeat:"):
        settings = await _anim_settings(str(user_id))
        settings["repeat_count"] = int(data.split(":", 1)[1])
        await anim_save_settings(db_pool, user_id, settings)
        await bot_edit(chat_id, message_id, await animation_settings_view(user_id))
        return True
    if data == "anim_final_toggle":
        settings = await _anim_settings(str(user_id))
        settings["delete_after"] = not bool(settings["delete_after"])
        settings["keep_final"] = not settings["delete_after"]
        await anim_save_settings(db_pool, user_id, settings)
        await bot_edit(chat_id, message_id, await animation_settings_view(user_id))
        return True
    if data == "anim_delete":
        _animation_delete_pending.add(str(user_id))
        await bot_edit(chat_id, message_id, await animation_settings_view(
            user_id, "برای حذف همه داده انیمیشن دوباره تأیید کنید."))
        # Second confirmation button replaces the page note flow.
        await bot_edit(chat_id, message_id,
                       "<b>Sᴀʟғ1 · حذف داده انیمیشن</b>\n\n"
                       "تنظیمات و محبوب‌ها و انیمیشن‌های دلخواه پاک می‌شود.\n\n"
                       + rich_button_row(rich_button(
                           "› تأیید حذف داده انیمیشن", "anim_delete_confirm", "danger"))
                       + "\n" + rich_button_row(rich_button(
                           "‹ بازگشت", "anim_settings", "primary")))
        return True
    if data == "anim_delete_confirm":
        if str(user_id) in _animation_delete_pending:
            _animation_delete_pending.discard(str(user_id))
            await anim_delete_data(db_pool, user_id)
            note = "داده انیمیشن پاک شد."
        else:
            note = "حذف داده تأیید نشده است."
        await bot_edit(chat_id, message_id, await animation_home_view(user_id, note))
        return True
    if data in {"anim_mine", "anim_favs", "anim_recent"}:
        kind = {"anim_mine": "mine", "anim_favs": "favs",
                "anim_recent": "recent"}[data]
        await bot_edit(chat_id, message_id, await animation_list_view(user_id, kind))
        return True
    if data == "anim_create":
        bot_states[user_id] = {"state": "anim_create_name"}
        await bot_edit(chat_id, message_id, await animation_home_view(
            user_id, "نام انیمیشن را همین جا بفرستید. برای لغو بنویسید لغو."))
        return True
    if data.startswith("anim_custom_run:"):
        item = await anim_get_custom(db_pool, user_id, int(data.split(":", 1)[1]))
        if not item:
            await bot_edit(chat_id, message_id,
                           await animation_list_view(user_id, "mine", "این انیمیشن پیدا نشد."))
            return True
        ok = await _anim_run_saved(str(user_id), item["name"], item["frames"])
        await bot_edit(chat_id, message_id, await animation_custom_view(
            user_id, item["id"],
            "انیمیشن در پیام‌های ذخیره‌شده اجرا شد." if ok else "حساب متصل نیست."))
        return True
    if data.startswith("anim_custom_del:"):
        await anim_delete_custom(db_pool, user_id, int(data.split(":", 1)[1]))
        await bot_edit(chat_id, message_id,
                       await animation_list_view(user_id, "mine", "انیمیشن حذف شد."))
        return True
    if data.startswith("anim_custom:"):
        await bot_edit(chat_id, message_id, await animation_custom_view(
            user_id, int(data.split(":", 1)[1])))
        return True
    if data.startswith("anim_recent_run:"):
        recent = await anim_list_recent(db_pool, user_id)
        index = int(data.split(":", 1)[1])
        if index >= len(recent):
            await bot_edit(chat_id, message_id,
                           await animation_list_view(user_id, "recent"))
            return True
        name = recent[index]
        parsed = anim_parse_command(f"انیمیشن {name}")
        if parsed and parsed[0] == "run":
            payload = parsed[1]
            ok = await _anim_run_saved(str(user_id), payload["name"],
                                       payload["frames"], payload.get("kind", ""))
            note = "انیمیشن در پیام‌های ذخیره‌شده اجرا شد." if ok else "حساب متصل نیست."
        else:
            custom = await anim_get_custom(db_pool, user_id, name)
            if custom:
                ok = await _anim_run_saved(str(user_id), custom["name"], custom["frames"])
                note = "انیمیشن در پیام‌های ذخیره‌شده اجرا شد." if ok else "حساب متصل نیست."
            else:
                note = "این انیمیشن پیدا نشد."
        await bot_edit(chat_id, message_id,
                       await animation_list_view(user_id, "recent", note))
        return True
    return False


# ---------------------------------------------------------------------------
# Translation: 7 languages. «ترجمه به انگلیسی سلام» or reply «ترجمه».
# The result replaces the owner's own command message; nothing is sent
# automatically and private text is never logged. Logic in translation.py.
# ---------------------------------------------------------------------------
_translation_delete_pending: set[str] = set()
_translation_last: dict[int, dict] = {}


async def _tr_settings(customer_id: str) -> dict:
    return await tr_get_settings(db_pool, int(customer_id))


def _tr_language_buttons(prefix: str) -> list[str]:
    buttons = [rich_button(f"› {TR_LANGUAGES[code][0]}", f"{prefix}:{code}")
               for code in TR_LANGUAGE_ORDER]
    return _anim_rows(buttons)


async def translation_home_view(user_id: int, note: str = "") -> str:
    settings = await _tr_settings(str(user_id))
    guide = "برای ترجمه بنویسید ترجمه به انگلیسی سلام."
    if note:
        guide += " " + html.escape(note)
    rows_data = [("زبان پیش‌فرض", tr_language_name(settings['default_target'])),
                 ("نمایش متن اصلی", "روشن" if settings.get("show_original") else "خاموش"),
                 ("ترجمه امروز", settings.get('today_count', 0)),
                 ("ترجمه کل", settings.get('total_count', 0))]
    rows = [rich_button_row(rich_button("› ترجمه متن", "tr_input", "success"),
                            rich_button("› زبان پیش فرض", "tr_default"))]
    rows.append(rich_button_row(
        rich_button("› نمایش متن اصلی", "tr_original"),
        rich_button("› حذف داده ترجمه", "tr_delete", "danger")))
    rows.append(rich_button_row(rich_button("‹ بازگشت", "self_features",
                                            "primary")))
    return capability_page("ترجمه", "متن را به 7 زبان ترجمه کنید.",
                           rows_data, guide, rows)


async def translation_default_view(user_id: int, note: str = "") -> str:
    settings = await _tr_settings(str(user_id))
    guide = "زبان مقصد پیش‌فرض را انتخاب کنید."
    if note:
        guide += " " + html.escape(note)
    rows = _tr_language_buttons("tr_set_default")
    rows.append(rich_button_row(rich_button("‹ بازگشت", "tr_main",
                                            "primary")))
    return capability_page(
        "زبان پیش‌فرض ترجمه", "ترجمه بدون نام زبان به این زبان انجام می‌شود.",
        [("زبان فعلی", tr_language_name(settings['default_target']))],
        guide, rows)


async def translation_result_view(user_id: int, original: str,
                                  result: dict, note: str = "") -> str:
    settings = await _tr_settings(str(user_id))
    lines = tr_result_lines(original, result,
                            bool(settings.get("show_original")), note,
                            RICH_DIVIDER)
    rows = _tr_language_buttons("tr_to")
    rows.append(rich_button_row(rich_button(
        "› ارسال به پیام های ذخیره شده", "tr_send_saved", "success")))
    rows.append(rich_button_row(rich_button("‹ بازگشت", "tr_main",
                                            "primary")))
    return "\n".join(lines) + "\n\n" + "\n".join(rows)


async def _tr_do(user_id: int, text: str, target: str | None):
    """Resolve the target language and translate. Returns (original, result)."""
    original = tr_validate_text(text)
    settings = await _tr_settings(str(user_id))
    if not target:
        target = settings["default_target"]
        detected = tr_detect_language(original)
        if detected and detected == target:
            target = "en" if target == "fa" else "fa"
    result = await tr_translate_text(original, target)
    _translation_last[int(user_id)] = {
        "original": original, "translated": result["text"],
        "target": result["target"], "source": result.get("source")}
    _spawn_callback_task(tr_record(db_pool, int(user_id)))
    return original, result


async def handle_translation_command(event, customer_id: str,
                                     text: str) -> bool:
    """Owner-only translation commands on the owner's own message."""
    if not getattr(event, "out", False):
        return False
    sender_id = getattr(event, "sender_id", None)
    if sender_id is not None and int(sender_id) != int(customer_id):
        return False
    user_id = int(customer_id)
    message = getattr(event, "message", None)
    if message is None:
        return False
    try:
        parsed = parse_tr_command(text)
    except ValueError as exc:
        await message.edit(str(exc))
        return True
    if parsed is None:
        return False
    action, payload = parsed
    if action == "settings":
        settings = await _tr_settings(customer_id)
        await message.edit(
            "<b>تنظیمات ترجمه</b>\n\n"
            f"زبان پیش فرض | {tr_language_name(settings['default_target'])}\n"
            "نمایش متن اصلی | "
            + ("روشن" if settings.get("show_original") else "خاموش")
            + f"\nترجمه امروز | {settings.get('today_count', 0)}"
            + f"\nترجمه کل | {settings.get('total_count', 0)}\n\n"
            "زبان پیش فرض ترجمه انگلیسی\n"
            "نمایش متن اصلی در ترجمه\n"
            "ترجمه به انگلیسی سلام", parse_mode="html")
        return True
    if action == "help":
        await message.edit(
            "<b>راهنمای ترجمه</b>\n\n"
            "ترجمه به انگلیسی سلام\n"
            "ترجمه انگلیسی سلام\n"
            "ترجمه سلام\n"
            "روی یک پیام ریپلای کنید و بنویسید ترجمه.\n"
            "زبان ها فارسی و انگلیسی و عربی و روسی و چینی "
            "و اسپانیایی و فرانسوی است.", parse_mode="html")
        return True
    if action == "set_default":
        settings = await _tr_settings(customer_id)
        settings["default_target"] = payload
        await tr_save_settings(db_pool, user_id, settings)
        await message.edit(
            f"زبان پیش فرض ترجمه {tr_language_name(payload)} شد.")
        return True
    if action == "toggle_original":
        settings = await _tr_settings(customer_id)
        settings["show_original"] = not bool(settings.get("show_original"))
        await tr_save_settings(db_pool, user_id, settings)
        await message.edit("نمایش متن اصلی در ترجمه "
                           + ("روشن شد." if settings["show_original"]
                              else "خاموش شد."))
        return True
    if action == "delete_ask":
        _translation_delete_pending.add(customer_id)
        await message.edit("تنظیمات و آمار ترجمه پاک می‌شود.\n"
                           "برای تأیید بنویسید.\nتأیید حذف داده ترجمه")
        return True
    if action == "delete_confirm":
        if customer_id in _translation_delete_pending:
            _translation_delete_pending.discard(customer_id)
            await tr_delete_data(db_pool, user_id)
            _translation_last.pop(user_id, None)
            await message.edit("داده ترجمه پاک شد.")
        else:
            await message.edit("نخست بنویسید.\nحذف داده ترجمه")
        return True
    if action == "translate":
        body = str(payload.get("text") or "").strip()
        if not body:
            reply = None
            try:
                reply = await event.get_reply_message()
            except Exception:
                reply = None
            if reply is not None:
                body = str(getattr(reply, "message", None)
                           or getattr(reply, "raw_text", None) or "").strip()
        if not body:
            await message.edit(
                "متن ترجمه را بنویسید یا روی یک پیام ریپلای کنید.\n\n"
                "ترجمه به انگلیسی سلام")
            return True
        try:
            await message.edit("در حال ترجمه.")
        except Exception:
            pass
        try:
            original, result = await _tr_do(user_id, body,
                                            payload.get("target"))
        except (ValueError, TranslationError) as exc:
            await message.edit(str(exc))
            return True
        # Only the translated text, nothing extra: the owner's own
        # command message becomes exactly the translation.
        mark_automation_message(
            customer_id, getattr(event, "chat_id", None),
            getattr(message, "id", None),
        )
        await message.edit(result["text"], parse_mode=None,
                           link_preview=False)
        return True
    return False


async def handle_translation_callback(data: str, user_id: int,
                                      chat_id: int, message_id: int) -> bool:
    if data in {"tr_main", "tr_refresh"}:
        await bot_edit(chat_id, message_id,
                       await translation_home_view(user_id))
        return True
    if data == "tr_input":
        bot_states[user_id] = {"state": "tr_input"}
        await bot_edit(chat_id, message_id, await translation_home_view(
            user_id, "متن ترجمه را همین جا بفرستید. برای لغو بنویسید لغو."))
        return True
    if data == "tr_default":
        await bot_edit(chat_id, message_id,
                       await translation_default_view(user_id))
        return True
    if data.startswith("tr_set_default:"):
        code = data.split(":", 1)[1]
        if code not in TR_LANGUAGES:
            await bot_edit(chat_id, message_id,
                           await translation_default_view(
                               user_id, "زبان انتخاب‌شده معتبر نیست."))
            return True
        settings = await _tr_settings(str(user_id))
        settings["default_target"] = code
        await tr_save_settings(db_pool, user_id, settings)
        await bot_edit(chat_id, message_id, await translation_home_view(
            user_id, f"زبان پیش فرض ترجمه {tr_language_name(code)} شد."))
        return True
    if data == "tr_original":
        settings = await _tr_settings(str(user_id))
        settings["show_original"] = not bool(settings.get("show_original"))
        await tr_save_settings(db_pool, user_id, settings)
        await bot_edit(chat_id, message_id, await translation_home_view(
            user_id, "نمایش متن اصلی "
            + ("روشن شد." if settings["show_original"] else "خاموش شد.")))
        return True
    if data.startswith("tr_to:"):
        code = data.split(":", 1)[1]
        last = _translation_last.get(int(user_id))
        if not last or code not in TR_LANGUAGES:
            await bot_edit(chat_id, message_id, await translation_home_view(
                user_id, "نخست یک متن ترجمه کنید."))
            return True
        try:
            original, result = await _tr_do(user_id, last["original"], code)
        except (ValueError, TranslationError) as exc:
            await bot_edit(chat_id, message_id,
                           await translation_home_view(user_id, str(exc)))
            return True
        await bot_edit(chat_id, message_id,
                       await translation_result_view(user_id, original,
                                                     result))
        return True
    if data == "tr_send_saved":
        last = _translation_last.get(int(user_id))
        client = clients.get(str(user_id))
        if not last:
            note = "نخست یک متن ترجمه کنید."
        elif client is None or not client.is_connected():
            note = "حساب متصل نیست."
        else:
            await client.send_message("me", last["translated"])
            note = "ترجمه به پیام های ذخیره شده ارسال شد."
        if last:
            result = {"text": last["translated"], "target": last["target"],
                      "source": last.get("source")}
            await bot_edit(chat_id, message_id,
                           await translation_result_view(
                               user_id, last["original"], result, note))
        else:
            await bot_edit(chat_id, message_id,
                           await translation_home_view(user_id, note))
        return True
    if data == "tr_delete":
        _translation_delete_pending.add(str(user_id))
        await bot_edit(
            chat_id, message_id,
            "<b>Sᴀʟғ1 · حذف داده ترجمه</b>\n\n"
            "تنظیمات و آمار ترجمه پاک می‌شود.\n\n"
            + rich_button_row(rich_button(
                "› تأیید حذف داده ترجمه", "tr_delete_confirm", "danger"))
            + "\n" + rich_button_row(rich_button(
                "‹ بازگشت", "tr_main", "primary")))
        return True
    if data == "tr_delete_confirm":
        if str(user_id) in _translation_delete_pending:
            _translation_delete_pending.discard(str(user_id))
            await tr_delete_data(db_pool, user_id)
            _translation_last.pop(int(user_id), None)
            note = "داده ترجمه پاک شد."
        else:
            note = "حذف داده تأیید نشده است."
        await bot_edit(chat_id, message_id,
                       await translation_home_view(user_id, note))
        return True
    return False


async def handle_self_command(event, customer_id: str, text: str,
                              claim_suffix: str = ""):
    user_id = int(customer_id)
    chat = {"id": getattr(event, "chat_id", None)}
    normalized = normalize_text(text)

    # Global-priority panel command: it must work from every self-account
    # destination and must interrupt any pending interactive state.
    # «پنل», panel and /panel all count, including a channel post or an
    # anonymous-admin post where Telegram reports the channel/group as
    # the sender. A forwarded «پنل», an inline-bot result, or a message
    # our own automation produced is not the owner writing the command.
    if is_panel_command_text(text) or is_guide_command_text(text):
        message = getattr(event, "message", None)
        if getattr(message, "fwd_from", None) is not None:
            return False
        if getattr(message, "via_bot_id", None):
            return False
        if is_automation_message(
            customer_id, chat["id"], getattr(message, "id", None)
        ):
            return False
        if getattr(message, "id", None) in _par_sent_message_ids.get(
            str(customer_id), set()
        ):
            return False
        if not panel_sender_is_self(
            getattr(event, "out", False),
            getattr(event, "sender_id", None),
            chat["id"],
            customer_id,
        ):
            return False
        bot_states.pop(user_id, None)
        await send_owner_panel(
            event, customer_id, True, claim_suffix=claim_suffix,
            page="guide" if is_guide_command_text(text) else "panel")
        return True

    # Other self-account commands are intentionally slashless.
    if text.lstrip().startswith("/"):
        return False

    # Hard owner gate: no self command or interactive state may be
    # processed for messages authored by anyone except the connected account.
    # Returning silently is intentional: unauthorized users must not receive
    # permission/error responses from the self-bot.
    sender_id = getattr(event, "sender_id", None)
    is_self_author = bool(getattr(event, "out", False))
    if sender_id is not None:
        is_self_author = is_self_author or int(sender_id) == int(customer_id)
    if not is_self_author:
        return False

    if normalized in {normalize_text("آمار کال"), normalize_text("آمار تماس")}:
        await call_presence_stats_command(event, user_id)
        return True

    guide_shortcuts = {
        "اتصال حساب": "guide_start",
        "آهنگ": "guide_music",
        "دانلود رسانه": "guide_download",
        "رسانه زمان دار": "guide_download",
        "رسانه زمان‌دار": "guide_download",
        "خوشامدگویی": "guide_group",
        "پاسخ گروه": "guide_group",
        "پاسخ خصوصی": "guide_group",
        "منشن": "guide_group",
        "ساعت پروفایل": "guide_profile",
        "ساعت کانال": "guide_profile",
        "فونت": "guide_text",
        "ترجمه": "guide_text",
        "انیمیشن": "guide_text",
        "استیکر": "guide_text",
        "بازی": "guide_games",
        "بازی ها": "guide_games",
        "بازی‌ها": "guide_games",
        "تماس صوتی": "guide_games",
        "خرید جم": "guide_gems",
        "دعوت دوستان": "guide_gems",
        "پشتیبانی": "guide_gems",
        "کانال فروهر سلف": "guide_gems",
    }
    guide_page_name = guide_shortcuts.get(normalized)
    if guide_page_name:
        await send_owner_panel(
            event, customer_id, True, claim_suffix=claim_suffix,
            page=guide_page_name)
        return True

    if normalized in STICKER_COMMAND_ALIASES:
        await handle_sticker_command(event, customer_id)
        return True

    if await handle_presence_input_state(user_id, int(chat["id"]), text):
        return True

    pending_state = bot_states.get(user_id)
    if isinstance(pending_state, dict) and str(
            pending_state.get("state") or "") in PIN_TAG_INPUT_STATES:
        # Link / mention text sent from the self account (the chat where
        # the panel is open, Saved Messages, anywhere) is consumed here
        # and confirmed by editing the main panel message. The sent
        # value itself is removed so it does not stay in other chats.
        try:
            await event.delete()
        except Exception:
            pass
        await handle_pin_tag_input(user_id, pending_state, text)
        return True

    current_state = bot_states.get(user_id)
    if isinstance(current_state, dict):
        state = str(current_state.get("state") or "")

        if state == "presence_target_add":
            client = clients.get(str(user_id))
            if client is None or not client.is_connected():
                bot_states.pop(user_id, None)
                await bot_send(chat["id"], "<b>Sᴀʟғ1 · مقصد حضور</b>\n\nحساب متصل نیست.")
                return
            value = text.strip()
            if not value or len(value) > 200:
                await bot_send(chat["id"], "<b>Sᴀʟғ1 · مقصد حضور</b>\n\nشناسه یا نام کاربری مقصد معتبر نیست.")
                return
            try:
                entity = await client.get_entity(value)
                if getattr(entity, "id", None) is None:
                    raise ValueError("invalid_target")
                if getattr(entity, "bot", False):
                    raise ValueError("bot_target")

                class_name = entity.__class__.__name__
                if class_name == "User":
                    kind = "PV"
                elif getattr(entity, "megagroup", False) or class_name == "Chat":
                    kind = "گروه"
                elif class_name == "Channel":
                    if not getattr(entity, "megagroup", False):
                        raise ValueError("channel_not_supported")
                    kind = "گروه"
                else:
                    raise ValueError("target_not_supported")

                title = (
                    getattr(entity, "title", None)
                    or getattr(entity, "first_name", None)
                    or getattr(entity, "username", None)
                    or str(entity.id)
                )
                config = await presence_get_settings(user_id)
                targets = list(config.get("targets") or [])
                peer_ref = value.strip()
                duplicate = any(
                    str((target or {}).get("peer") or "").lower() == peer_ref.lower()
                    for target in targets
                )
                if not duplicate:
                    targets.append({
                        "peer": peer_ref,
                        "title": str(title)[:60],
                        "kind": kind,
                    })
                config["targets"] = targets[-20:]
                await presence_save_settings(user_id, config)
                bot_states.pop(user_id, None)
                await bot_send(chat["id"], await presence_targets_page(user_id))
            except Exception as exc:
                await bot_send(
                    chat["id"],
                    f"""<b>Sᴀʟғ1 · مقصد حضور</b>

مقصد شناسایی نشد یا نوع مقصد پشتیبانی نمی‌شود.

نمونه
<code>@username</code>
<code>-1001234567890</code>

خطا : {html.escape(type(exc).__name__)}"""
                )
            return

        if state in {"presence_schedule_start", "presence_schedule_end"}:
            import re
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text):
                await bot_send(
                    chat["id"],
                    "<b>Sᴀʟғ1 · زمان‌بندی حضور</b>\n\nزمان را با فرمت <code>HH:MM</code> ارسال کنید.",
                )
                return
            config = await presence_get_settings(user_id)
            if state == "presence_schedule_start":
                config["schedule_start"] = text
            else:
                config["schedule_end"] = text
            config["schedule_enabled"] = True
            config["mode"] = "schedule"
            await presence_save_settings(user_id, config)
            bot_states.pop(user_id, None)
            await bot_send(chat["id"], await presence_schedule_page(user_id))
            return

        if state == "presence_profile_save":
            name = text.strip()
            if not name:
                await bot_send(chat["id"], "<b>Sᴀʟғ1 · پروفایل حضور</b>\n\nنام پروفایل را ارسال کنید.")
                return
            await presence_profile_save(user_id, name)
            bot_states.pop(user_id, None)
            await bot_send(chat["id"], await presence_profiles_page(user_id))
            return

        if state == "cch_input":
            bot_states.pop(user_id, None)
            _text, _markup = await handle_cch_input(
                user_id, current_state, text)
            await bot_send(chat["id"], _text, _markup)
            return

        if state == "clock_timezone_custom":
            try:
                tz = ZoneInfo(text)
            except Exception:
                tz = None
            if tz is None:
                await bot_send(
                    chat["id"],
                    "<b>Sᴀʟғ1 · منطقه زمانی</b>\n\nمنطقه IANA معتبر نیست. نمونه: <code>Asia/Baku</code>",
                )
                return
            config = await clock_get_settings(user_id)
            config["timezone"] = text
            config["city"] = text.split("/")[-1].replace("_", " ")
            await clock_save_settings(user_id, config)
            bot_states.pop(user_id, None)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_send(chat["id"], await clock_page_text(user_id, "timezone"), clock_page_markup("timezone", config))
            return

        if state in {"clock_template_name", "clock_template_bio"}:
            cleaned = text.replace("\\n", " ").strip()
            if not cleaned:
                return
            if len(cleaned) > 70:
                await bot_send(chat["id"], "<b>Sᴀʟғ1 · قالب ساعت</b>\n\nقالب بیش از ۷۰ کاراکتر است.")
                return
            config = await clock_get_settings(user_id)
            if state == "clock_template_name":
                config["name_template"] = cleaned[:64]
            else:
                config["bio_template"] = cleaned[:70]
            await clock_save_settings(user_id, config)
            bot_states.pop(user_id, None)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_send(chat["id"], await clock_page_text(user_id, "template"), clock_page_markup("template", config))
            return

        if state == "clock_schedule_start":
            import re
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text):
                await bot_send(chat["id"], "<b>Sᴀʟғ1 · زمان‌بندی</b>\n\nزمان را با فرمت <code>HH:MM</code> ارسال کنید.")
                return
            config = await clock_get_settings(user_id)
            config["schedule_start"] = text
            config["schedule_enabled"] = True
            await clock_save_settings(user_id, config)
            bot_states.pop(user_id, None)
            clock_last_outputs.pop(str(user_id), None)
            await bot_send(chat["id"], await clock_page_text(user_id, "schedule"), clock_page_markup("schedule", config))
            return

        if state == "clock_schedule_end":
            import re
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text):
                await bot_send(chat["id"], "<b>Sᴀʟғ1 · زمان‌بندی</b>\n\nزمان را با فرمت <code>HH:MM</code> ارسال کنید.")
                return
            config = await clock_get_settings(user_id)
            config["schedule_end"] = text
            config["schedule_enabled"] = True
            await clock_save_settings(user_id, config)
            bot_states.pop(user_id, None)
            clock_last_outputs.pop(str(user_id), None)
            await bot_send(chat["id"], await clock_page_text(user_id, "schedule"), clock_page_markup("schedule", config))
            return

    current_state = bot_states.get(user_id)
    if isinstance(current_state, dict) and str(
            current_state.get("state") or "").startswith("anim_"):
        state = str(current_state.get("state") or "")
        if anim_normalize(text) in {"لغو", "لغو ساخت انیمیشن", "cancel"}:
            bot_states.pop(user_id, None)
            await bot_send(chat["id"], await animation_home_view(
                user_id, "عملیات لغو شد."))
            return
        if state == "anim_create_frames" and \
                anim_normalize(text) == "پایان ساخت انیمیشن":
            frames = list(current_state.get("frames") or [])
            try:
                saved = await anim_save_custom(
                    db_pool, user_id,
                    str(current_state.get("name") or ""), frames)
            except ValueError as exc:
                await bot_send(chat["id"], await animation_home_view(
                    user_id, str(exc)))
                return
            bot_states.pop(user_id, None)
            await bot_send(chat["id"], await animation_custom_view(
                user_id, saved["id"], "انیمیشن ذخیره شد."))
            await _anim_run_saved(str(user_id), saved["name"], saved["frames"])
            return
        reply, payload = await _anim_state_input(user_id, text)
        if payload:
            ok = await _anim_run_saved(str(user_id), payload["name"],
                                       payload["frames"], payload["kind"])
            await bot_send(chat["id"], await animation_home_view(
                user_id,
                "انیمیشن در پیام‌های ذخیره‌شده اجرا شد." if ok
                else "حساب متصل نیست."))
            return
        if reply:
            await bot_send(chat["id"], await animation_home_view(user_id, reply))
            return

    current_state = bot_states.get(user_id)
    if isinstance(current_state, dict):
        state = str(current_state.get("state") or "")

        if normalize_text(text) in {"لغو", "cancel", "انصراف"}:
            bot_states.pop(user_id, None)
            config = await clock_get_settings(user_id)
            await bot_send(
                chat["id"],
                await clock_settings_text(user_id),
                await clock_main_markup_async(user_id),
            )
            return

        if state == "cch_input":
            bot_states.pop(user_id, None)
            _text, _markup = await handle_cch_input(
                user_id, current_state, text)
            await bot_send(chat["id"], _text, _markup)
            return

        if state == "clock_timezone_custom":
            try:
                ZoneInfo(text)
            except Exception:
                await bot_send(
                    chat["id"],
                    """<b>Sᴀʟғ1 · منطقه زمانی</b>

منطقه IANA معتبر نیست.

نمونه
<code>Asia/Baku</code>
<code>Europe/Berlin</code>
<code>America/New_York</code>""",
                )
                return

            config = await clock_get_settings(user_id)
            config["timezone"] = text
            config["city"] = text.split("/")[-1].replace("_", " ")
            await clock_save_settings(user_id, config)
            bot_states.pop(user_id, None)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_send(
                chat["id"],
                await clock_page_text(user_id, "timezone"),
                clock_page_markup("timezone", config),
            )
            return

        if state in {"clock_template_name", "clock_template_bio"}:
            cleaned = text.replace("\n", " ").strip()
            if not cleaned:
                return
            if len(cleaned) > 70:
                await bot_send(
                    chat["id"],
                    "<b>Sᴀʟғ1 · قالب ساعت</b>\n\nقالب بیش از ۷۰ کاراکتر است.",
                )
                return

            config = await clock_get_settings(user_id)
            if state == "clock_template_name":
                config["name_template"] = cleaned[:64]
            else:
                config["bio_template"] = cleaned[:70]
            await clock_save_settings(user_id, config)
            bot_states.pop(user_id, None)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_send(
                chat["id"],
                await clock_page_text(user_id, "template"),
                clock_page_markup("template", config),
            )
            return

        if state in {"clock_schedule_start", "clock_schedule_end"}:
            import re
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text):
                await bot_send(
                    chat["id"],
                    "<b>Sᴀʟғ1 · زمان‌بندی</b>\n\nزمان را با فرمت <code>HH:MM</code> ارسال کنید.",
                )
                return

            config = await clock_get_settings(user_id)
            if state == "clock_schedule_start":
                config["schedule_start"] = text
            else:
                config["schedule_end"] = text
            config["schedule_enabled"] = True
            await clock_save_settings(user_id, config)
            bot_states.pop(user_id, None)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_send(
                chat["id"],
                await clock_page_text(user_id, "schedule"),
                clock_page_markup("schedule", config),
            )
            return

    if normalized in {"وضعیت حضور", "حضور", "presence"}:
        await bot_send(chat["id"], await presence_page(user_id))
        return True

    normalized = normalize_text(text)
    if normalized not in {
        "موجودی",
        "balance",
        "سلف روشن",
        "self on",
        "روشن کردن سلف",
        "سلف خاموش",
        "self off",
        "خاموش کردن سلف",
        "وضعیت سلف",
        "self status",
        "status",
    }:
        return False

    client = client_for(customer_id)
    owner_id = me_cache.get(customer_id)
    if owner_id is None:
        try:
            me = await client.get_me()
            owner_id = int(me.id)
            me_cache[customer_id] = owner_id
        except Exception:
            owner_id = None

    sender_id = getattr(event, "sender_id", None)
    is_owner = bool(owner_id and sender_id == owner_id)

    if not is_owner:
        await self_respond(event, 
            "این دستور فقط برای صاحب حساب است.",
            parse_mode="html",
        )
        return True

    if normalized in {"موجودی", "balance"}:
        row = await db_user(customer_id)
        unlimited = await is_owner_account(customer_id)
        balance = int(row["tron_balance"]) if row else 0
        trial = row["trial_expires_at"] if row else None
        enabled = True if unlimited else bool(row["salf_enabled"]) if row else False
        trial_text = "∞" if unlimited else ("فعال" if trial and trial > datetime.now(trial.tzinfo) else "پایان‌یافته")
        await self_respond(event, 
            capability_page("موجودی", "جم باقی‌مانده حساب شما اینجاست.",
                [("موجودی", gem_balance_text(row, unlimited)),
                 ("مصرف سلف روشن", "1 جم در دقیقه"),
                 ("سلف", "روشن" if enabled else "خاموش"),
                 ("آزمایش 24 ساعته", trial_text)],
                "هر دقیقه فعالیت سلف 1 جم مصرف می‌کند."),            parse_mode="html",
        )
        return True

    if normalized in {"وضعیت سلف", "self status", "status"}:
        row = await db_user(customer_id)
        live_status = await account_status(customer_id)
        connected = bool(live_status.get("connected"))
        unlimited = bool(live_status.get("unlimited"))
        enabled = True if unlimited else bool(row["salf_enabled"]) if row else False
        await self_respond(event, 
            capability_page("وضعیت سلف", "وضعیت حساب و سلف شما اینجاست.",
                [("حساب تلگرام", "متصل" if connected else "متصل نیست"),
                 ("سلف", "روشن" if enabled else "خاموش"),
                 ("قابلیت‌ها", "روشن" if enabled else "متوقف")],
                "برای تغییر وضعیت پنل را باز کنید."),            parse_mode="html",
        )
        return True

    if normalized in {"سلف روشن", "self on", "روشن کردن سلف"}:
        state = await reconcile_account_activation(customer_id)
        row = await db_user(customer_id)
        if not row or not state.get("connected"):
            await self_respond(event, 
                "اول حساب تلگرام را از مدیریت سلف متصل کنید.",
                parse_mode="html",
            )
            return True
        trial_active = bool(row and row["trial_expires_at"] is not None and row["trial_expires_at"] > datetime.now(row["trial_expires_at"].tzinfo))
        balance = int(row["tron_balance"])
        unlimited = await is_owner_account(customer_id)
        if not unlimited and not trial_active and balance <= 0:
            await self_respond(event, 
                "موجودی کافی نیست. اول حساب را شارژ کنید.",
                parse_mode="html",
            )
            return True
        await set_salf_enabled(customer_id, True, user_choice=True)
        await self_respond(event, 
            "سلف روشن شد. قابلیت‌های شما از این لحظه کار می‌کند.",
            parse_mode="html",
        )
        return True

    await set_salf_enabled(customer_id, False, user_choice=True)
    await self_respond(event, 
        "سلف خاموش شد. قابلیت‌های خودکار متوقف شد.",
        parse_mode="html",
    )
    return True


# ---------------------------------------------------------------------------
# Delete reply: reply to a message and write «حذف» (only for me) or
# «حذف دوطرفه» (for everyone). The command message is removed too and
# no text reply is ever sent. Logic in delete_reply.py.
# ---------------------------------------------------------------------------

def delete_reply_view() -> str:
    return capability_page(
        "حذف پیام",
        "پیام را بدون هیچ پاسخ متنی حذف کنید.",
        [("حذف", "پیام فقط برای شما حذف می‌شود."),
         ("حذف دوطرفه", "پیام برای همه حذف می‌شود."),
         ("پیام دستور", "خودش هم حذف می‌شود.")],
        "روی پیام مورد نظر ریپلای کنید و دستور را بنویسید. در سوپرگروه و کانال حذف فقط برای شما وجود ندارد.",
        [rich_button_row(rich_button("‹ بازگشت", "self_features", "primary"))])

async def handle_delete_reply_command(event, customer_id: str,
                                      text: str) -> bool:
    """Owner-only silent delete of the replied message."""
    if not getattr(event, "out", False):
        return False
    mode = parse_delete_reply_command(text)
    if mode is None:
        return False
    sender_id = getattr(event, "sender_id", None)
    if sender_id is not None and int(sender_id) != int(customer_id):
        return False
    message = getattr(event, "message", None)
    reply_to = getattr(message, "reply_to", None)
    target_id = int(getattr(reply_to, "reply_to_msg_id", 0) or
                    getattr(message, "reply_to_msg_id", 0) or 0)
    if not target_id:
        # No reply: leave the word untouched in normal conversation.
        return False
    client = getattr(event, "client", None) or clients.get(str(customer_id))
    if client is None:
        return True
    chat_id = int(getattr(event, "chat_id", 0) or 0)
    command_entity = getattr(event, "chat", None) or chat_id
    target_entity = command_entity
    target_chat_id = chat_id
    # Cross-chat quote reply: the target lives in another chat.
    reply_peer = getattr(reply_to, "reply_to_peer_id", None)
    if reply_peer is not None:
        try:
            resolved = await client.get_entity(reply_peer)
            target_entity = resolved
            target_chat_id = int(getattr(resolved, "id", 0) or 0)
            if type(resolved).__name__ == "Channel":
                target_chat_id = -1000000000000 - target_chat_id
            elif type(resolved).__name__ == "Chat":
                target_chat_id = -target_chat_id
        except Exception:
            pass
    try:
        await delete_reply_execute(
            client,
            command_entity=command_entity,
            command_id=int(getattr(message, "id", 0) or 0),
            target_entity=target_entity,
            target_id=target_id,
            mode=mode,
            target_chat_id=target_chat_id,
        )
    except Exception as exc:
        print(f"Delete reply failed for {customer_key(customer_id)}: "
              f"{type(exc).__name__}", flush=True)
    return True


# ---------------------------------------------------------------------------
# Tag members: «تگ همه» mentions every member, «تگ مدیران» only the
# admins, each with an optional text after the command. «توقف تگ»
# stops a run that is still sending. Logic in tag_members.py.
# ---------------------------------------------------------------------------
tag_runs: dict[tuple[str, int], asyncio.Event] = {}



def tag_members_view() -> str:
    return capability_page(
        "منشن اعضا",
        "اعضای گروه را با یک دستور منشن کنید.",
        [("تگ همه", "همه اعضا منشن می‌شوند."),
         ("تگ مدیران", "فقط مدیران گروه منشن می‌شوند."),
         ("توقف تگ", "منشن در حال انجام متوقف می‌شود.")],
        "داخل گروه دستور را بنویسید. بعد از دستور می‌توانید متن هم بنویسید. اگر روی پیامی ریپلای کنید منشن‌ها روی همان پیام می‌آیند. ربات‌ها و حساب‌های حذف‌شده منشن نمی‌شوند.",
        [rich_button_row(rich_button("‹ بازگشت", "self_features", "primary"))])

async def _tag_edit_note(client, entity, message_id: int, text: str):
    try:
        await client.edit_message(entity, int(message_id), text)
    except Exception:
        pass


async def handle_tag_command(event, customer_id: str, text: str) -> bool:
    """Owner-only tag-all / tag-admins in groups."""
    if not getattr(event, "out", False):
        return False
    parsed = parse_tag_command(text)
    if parsed is None:
        return False
    sender_id = getattr(event, "sender_id", None)
    if sender_id is not None and int(sender_id) != int(customer_id):
        return False
    mode, custom_text = parsed
    client = getattr(event, "client", None) or clients.get(str(customer_id))
    if client is None:
        return True
    chat_id = int(getattr(event, "chat_id", 0) or 0)
    entity = getattr(event, "chat", None)
    message = getattr(event, "message", None)
    command_id = int(getattr(message, "id", 0) or 0)
    key = (str(customer_id), chat_id)

    if mode == TAG_STOP:
        stop_event = tag_runs.get(key)
        if stop_event is None:
            # No run here: leave the words untouched in conversation.
            return False
        stop_event.set()
        try:
            await client.delete_messages(entity or chat_id, [command_id],
                                         revoke=True)
        except Exception:
            pass
        return True

    if entity is None:
        try:
            entity = await client.get_entity(chat_id)
        except Exception:
            entity = None
    if entity is None or not tag_is_group(entity):
        await _tag_edit_note(
            client, entity or chat_id, command_id,
            "تگ اعضا فقط داخل گروه انجام می‌شود.")
        return True
    if key in tag_runs:
        await _tag_edit_note(
            client, entity, command_id,
            "تگ در همین گروه در حال انجام است. "
            "برای توقف بنویسید توقف تگ.")
        return True

    # Fetch first so a hidden member list or missing access is
    # reported on the command message instead of failing silently.
    try:
        users = tag_select_members(
            await tag_fetch_members(client, entity, mode),
            mode=mode, owner_id=int(customer_id))
    except Exception as exc:
        print(f"Tag fetch failed for {customer_key(customer_id)}: "
              f"{type(exc).__name__}", flush=True)
        users = []
    if not users:
        await _tag_edit_note(
            client, entity, command_id,
            "عضوی برای تگ پیدا نشد. فهرست اعضا در دسترس نیست "
            "یا گروه عضوی ندارد.")
        return True

    reply_to = getattr(message, "reply_to", None)
    reply_to_id = int(getattr(reply_to, "reply_to_msg_id", 0) or
                      getattr(message, "reply_to_msg_id", 0) or 0)
    try:
        await client.delete_messages(entity, [command_id], revoke=True)
    except Exception:
        pass

    stop_event = asyncio.Event()
    tag_runs[key] = stop_event

    async def _run():
        try:
            result = await tag_execute(
                client, entity=entity, mode=mode,
                owner_id=int(customer_id), custom_text=custom_text,
                reply_to_id=reply_to_id, stop_event=stop_event,
                users=users)
            print(f"Tag run done for {customer_key(customer_id)}: "
                  f"tagged={result['tagged']} "
                  f"messages={result['messages']} "
                  f"stopped={result['stopped']} "
                  f"failed={result['failed']}", flush=True)
        except Exception as exc:
            print(f"Tag run failed for {customer_key(customer_id)}: "
                  f"{type(exc).__name__}", flush=True)
        finally:
            if tag_runs.get(key) is stop_event:
                tag_runs.pop(key, None)

    asyncio.create_task(_run())
    return True


# ---------------------------------------------------------------------------
# Copy reply: reply «کپی» to a message or a post-link message. The copy
# goes to Saved Messages and the command is deleted. Logic in copy_reply.py.
# ---------------------------------------------------------------------------
_copy_wakeup = asyncio.Event()
_copy_seen: set[tuple[str,int,int]] = set()

async def _copy_process_job(job, entity_hint=None, message_hint=None):
    customer_id=str(job["customer_id"])
    client=clients.get(customer_id)
    sent_id=0
    try:
        if client is None or not client.is_connected():
            raise ConnectionError("client_disconnected")
        link_url=str(job.get("link_url") or "")
        if link_url:
            parsed=parse_post_link(link_url)
            if not parsed:
                raise LookupError("copy_bad_link")
            if isinstance(parsed["chat"], int):
                entity=await resolve_chat_entity(client, parsed["chat"])
            else:
                entity=await client.get_entity(parsed["chat"])
            message=await client.get_messages(entity, ids=parsed["message_id"])
        else:
            entity=entity_hint or await resolve_chat_entity(
                client, int(job["target_chat_id"]))
            message=message_hint
            if message is None:
                message=await client.get_messages(
                    entity, ids=int(job["target_id"]))
        if isinstance(message, (list, tuple)):
            message=message[0] if message else None
        if message is None:
            raise LookupError("copy_unavailable")
        sent_id=await copy_reply_copy(client, entity, message, chat=entity,
                                      link_url=link_url)
        await mark_copy_sent(db_pool, job, sent_id)
        print({"type":"copy.sent","customer":customer_key(customer_id)}, flush=True)
    except FloodWaitError as exc:
        if sent_id:
            await mark_copy_sent(db_pool, job, sent_id); return
        delay=max(1,int(getattr(exc,"seconds",30) or 30))
        await mark_copy_retry(db_pool, job, "flood_wait", delay)
        _copy_wakeup.set()
    except Exception as exc:
        if sent_id:
            await mark_copy_sent(db_pool, job, sent_id); return
        permanent=isinstance(exc, LookupError)
        delay=min(300, 2 ** min(int(job.get("attempts") or 1), 8))
        status=await mark_copy_retry(db_pool, job, type(exc).__name__, delay,
                                     max_attempts=1 if permanent else 5)
        print({"type":"copy.failed","customer":customer_key(customer_id),
               "error":type(exc).__name__,"detail":str(exc)[:120],
               "status":status}, flush=True)
        if status=="failed" and client is not None and client.is_connected():
            try:
                await client.send_message("me", copy_error_text(),
                                          parse_mode="html", link_preview=False)
            except Exception:
                pass
        else:
            _copy_wakeup.set()

async def copy_loop():
    while True:
        try:
            if db_pool is not None:
                rows=await claim_due_copy_jobs(db_pool, 10)
                # Only run jobs whose account client is loaded.
                ready=[r for r in rows if str(r["customer_id"]) in clients]
                if ready:
                    await asyncio.gather(*(_copy_process_job(r) for r in ready))
                    continue
                if rows:
                    await asyncio.sleep(5); continue
        except Exception as exc:
            print(f"Copy loop error: {type(exc).__name__}", flush=True)
        try:
            await asyncio.wait_for(_copy_wakeup.wait(), timeout=20)
        except asyncio.TimeoutError:
            pass
        _copy_wakeup.clear()

async def handle_copy_command(event, customer_id: str, text: str) -> bool:
    # «تأیید» as a reply silently confirms that exact item: same copy
    # to Saved Messages, command deleted, nothing sent into the chat.
    direct_link=parse_copy_link_command(text)
    if not getattr(event, "out", False) or not (
            is_copy_command(text) or is_confirm_command(text) or direct_link):
        return False
    sender_id=getattr(event, "sender_id", None)
    if sender_id is not None and int(sender_id) != int(customer_id):
        return False
    message=getattr(event, "message", None)
    reply_to=getattr(message, "reply_to", None)
    target_id=int(getattr(reply_to, "reply_to_msg_id", 0) or
                  getattr(message, "reply_to_msg_id", 0) or 0)
    if not target_id and not direct_link:
        return False
    client=getattr(event, "client", None) or clients.get(str(customer_id))
    if client is None:
        return True
    chat_id=int(getattr(event, "chat_id", 0) or 0)
    command_id=int(getattr(message, "id", 0) or 0)
    entity=getattr(event, "chat", None) or chat_id
    # Delete immediately in parallel with fetching/copying. No
    # revoke=False fallback: in private chats that leaves «کپی»
    # visible to the other side.
    async def _delete_command():
        if not await delete_command_message(client, event, chat_id, command_id):
            print({"type":"copy.delete_failed",
                   "customer":customer_key(customer_id)}, flush=True)
    _spawn_callback_task(_delete_command())
    # Saved Messages: never duplicate a reply copy already there.
    # The direct link form stays allowed there.
    if chat_id == int(customer_id) and not direct_link:
        return True
    target_chat_id=chat_id
    target_entity=entity
    reply_peer=getattr(reply_to, "reply_to_peer_id", None)
    if reply_peer is not None:
        try:
            resolved=await client.get_entity(reply_peer)
            target_entity=resolved
            rid=int(getattr(resolved, "id", 0) or 0)
            if type(resolved).__name__ == "Channel":
                target_chat_id=-1000000000000-rid
            elif type(resolved).__name__ == "Chat":
                target_chat_id=-rid
            elif rid:
                target_chat_id=rid
        except Exception:
            pass
    # Direct link form, or replied message is a post link.
    link_url=direct_link or ""
    target_msg=None
    if not target_id:
        target_id=command_id
    try:
        target_msg=await client.get_messages(target_entity, ids=target_id)
        if isinstance(target_msg, (list, tuple)):
            target_msg=target_msg[0] if target_msg else None
        if not link_url:
            parsed=parse_post_link(str(getattr(target_msg, "message", "") or ""))
            if parsed:
                link_url=parsed["url"]
    except Exception:
        target_msg=None
    job={"customer_id":int(customer_id), "command_chat_id":chat_id,
         "command_id":command_id, "target_chat_id":target_chat_id,
         "target_id":target_id, "link_url":link_url or None}
    key=(str(customer_id), chat_id, command_id)
    if key in _copy_seen:
        return True
    _copy_seen.add(key)
    try:
        queued=await enqueue_copy_job(db_pool, job)
    except Exception:
        queued=True
    if not queued:
        return True
    claimed=await claim_copy_job(db_pool, job)
    if claimed is not None:
        # Pass the live entity/message from the event: re-resolving a
        # marked chat id later fails for uncached groups (ValueError).
        _spawn_callback_task(_copy_process_job(
            claimed, entity_hint=target_entity,
            message_hint=None if link_url else target_msg))
    else:
        _copy_wakeup.set()
    return True


# ---------------------------------------------------------------------------
# Media download: «دانلود <Instagram/YouTube/TikTok/X link>» at highest quality to
# Saved Messages, command deleted. Logic in media_download.py.
# ---------------------------------------------------------------------------
_download_wakeup = asyncio.Event()
_download_seen: set[tuple[str,int,int,int]] = set()
_download_semaphore = asyncio.Semaphore(3)

def _download_quality_text(job: dict, note: str = "",
                           closed: bool = False) -> str:
    """Quality choice card; every button inside the rich text."""
    probe = job.get("probe") or {}
    if isinstance(probe, str):
        try:
            probe = json.loads(probe)
        except Exception:
            probe = {}
    token = str(job.get("selection_token") or "")
    batch_total = int(job.get("batch_total") or 1)
    batch_label = (f" · ویدیوی {int(job.get('link_index') or 0) + 1} "
                   f"از {batch_total}" if batch_total > 1 else "")
    lines = [f"<b>Sᴀʟғ1 · انتخاب کیفیت دانلود{batch_label}</b>",
             "", RICH_DIVIDER, ""]
    title = " ".join(str(probe.get("title") or
                         probe.get("description") or "").split())[:160]
    if title:
        lines.append(f"<b>{html.escape(title)}</b>")
    meta = [download_source_label(str(job.get("source") or ""))]
    if probe.get("uploader"):
        meta.append(str(probe["uploader"]))
    if probe.get("media_type"):
        meta.append(str(probe["media_type"]))
    if int(probe.get("count") or 1) > 1:
        meta.append(f"{int(probe['count'])} رسانه")
    lines.append(html.escape(" · ".join(meta)))
    option_count = sum(
        1 for option in probe.get("options") or []
        if int(option.get("height") or 0))
    if option_count and not closed:
        lines.append(f"کیفیت‌های موجود : {option_count}")
    if note:
        lines.append(html.escape(note))
    elif not closed:
        lines.append("کیفیت ویدیو را انتخاب کنید. فقط همان کیفیت "
                     "دانلود می‌شود و کپشن و صدای ویدیو هم همراه آن می‌آید.")
    lines.extend(["", RICH_DIVIDER, ""])
    if closed:
        return "\n".join(lines).rstrip()
    quality_buttons = []
    for option in probe.get("options") or []:
        height = int(option.get("height") or 0)
        if not height:
            continue
        quality_buttons.append(rich_button(
            f"› {quality_option_label(option)}",
            f"dl:pick:{token}:{height}", "success"))
    for start in range(0, len(quality_buttons), 2):
        lines.append(rich_button_row(*quality_buttons[start:start + 2]))
    lines.append(rich_button_row(rich_button(
        "› لغو دانلود", f"dl:cancel:{token}", "danger")))
    return "\n".join(lines)


def _download_inline_result(job: dict) -> dict:
    text = _download_quality_text(job)
    owner_id = int(job["customer_id"])
    return {
        "type": "article",
        "id": f"download-{job.get('selection_token')}",
        "title": "انتخاب کیفیت دانلود",
        "description": download_source_label(str(job.get("source") or "")),
        "input_message_content": {
            "rich_message": {
                "html": bind_rich_button_data(
                    render_custom_emoji(rich_message_html(text)), owner_id),
                "is_rtl": True,
            }
        },
    }


async def _send_download_quality_card(client, job: dict) -> bool:
    """Selection card in Saved Messages only, via @FarvahrSelfBot."""
    try:
        bot_entity = await client.get_entity(
            "@" + panel_bot_username(bot_username))
        results = await client.inline_query(
            bot_entity, f"download:{job['selection_token']}")
        if results:
            await results[0].click("me")
            return True
        print("Download quality: bot returned no inline result", flush=True)
    except Exception as exc:
        print(f"Download quality card failed: {type(exc).__name__}: {exc}",
              flush=True)
    return False


async def _download_process_job(job):
    customer_id=str(job["customer_id"])
    client=clients.get(customer_id)
    sent_id=0
    try:
        if client is None or not client.is_connected():
            raise ConnectionError("client_disconnected")
        selected_height=job.get("selected_height")
        if not selected_height:
            # First pass only probes the real quality ladder. A video
            # waits for the owner's quality choice in Saved Messages;
            # photos/albums without video download at original size.
            async with _download_semaphore:
                probe=await asyncio.wait_for(
                    asyncio.to_thread(probe_download_sync, str(job["url"])),
                    timeout=600)
            if probe.get("has_video") and probe.get("options"):
                import secrets as _secrets
                token=_secrets.token_urlsafe(12)
                await mark_download_awaiting(db_pool, job, probe, token)
                job=dict(job, probe=probe, selection_token=token,
                         status="awaiting_quality")
                if not await _send_download_quality_card(client, job):
                    raise ConnectionError("quality_card_failed")
                print({"type":"download.awaiting_quality",
                       "customer":customer_key(customer_id),
                       "source":str(job["source"])}, flush=True)
                return
        async with _download_semaphore:
            sent_id=await download_and_send(
                client, source=str(job["source"]), url=str(job["url"]),
                selected_height=int(selected_height) if selected_height else None)
        await mark_download_sent(db_pool, job, sent_id)
        print({"type":"download.sent","customer":customer_key(customer_id),
               "source":str(job["source"])}, flush=True)
    except FloodWaitError as exc:
        if sent_id:
            await mark_download_sent(db_pool, job, sent_id); return
        delay=max(1,int(getattr(exc,"seconds",30) or 30))
        await mark_download_retry(db_pool, job, "flood_wait", delay)
        _download_wakeup.set()
    except Exception as exc:
        if sent_id:
            await mark_download_sent(db_pool, job, sent_id); return
        permanent=download_is_permanent(exc)
        delay=min(600, 30 * 2 ** min(int(job.get("attempts") or 1), 4))
        status=await mark_download_retry(
            db_pool, job, type(exc).__name__, delay,
            max_attempts=1 if permanent else 3)
        print({"type":"download.failed",
               "customer":customer_key(customer_id),
               "source":str(job.get("source") or ""),
               "error":type(exc).__name__,"status":status}, flush=True)
        if status=="failed" and client is not None and client.is_connected():
            try:
                await client.send_message(
                    "me", download_error_text(str(job["source"]),
                                              str(job["url"])),
                    parse_mode="html", link_preview=False)
            except Exception:
                pass
        else:
            _download_wakeup.set()

async def download_loop():
    while True:
        try:
            if db_pool is not None:
                rows=await claim_due_download_jobs(db_pool, 3)
                ready=[r for r in rows if str(r["customer_id"]) in clients]
                if ready:
                    await asyncio.gather(
                        *(_download_process_job(r) for r in ready))
                    continue
                if rows:
                    await asyncio.sleep(5); continue
        except Exception as exc:
            print(f"Download loop error: {type(exc).__name__}", flush=True)
        try:
            await asyncio.wait_for(_download_wakeup.wait(), timeout=20)
        except asyncio.TimeoutError:
            pass
        _download_wakeup.clear()

async def handle_download_command(event, customer_id: str, text: str) -> bool:
    if not getattr(event, "out", False):
        return False
    parsed_batch=parse_download_commands(text)
    if not parsed_batch and text.strip() == "دانلود":
        # Reply form: «دانلود» on a message carrying supported links.
        try:
            replied=await event.get_reply_message()
        except Exception:
            replied=None
        if replied is not None:
            parsed_batch=parse_download_links_from_text(
                str(getattr(replied, "raw_text", "") or
                    getattr(replied, "message", "") or ""))
    if not parsed_batch:
        return False
    sender_id=getattr(event, "sender_id", None)
    if sender_id is not None and int(sender_id) != int(customer_id):
        return False
    client=getattr(event, "client", None) or clients.get(str(customer_id))
    if client is None:
        return True
    chat_id=int(getattr(event, "chat_id", 0) or 0)
    command_id=int(getattr(getattr(event, "message", None), "id", 0) or 0)
    async def _delete_command():
        if not await delete_command_message(client, event, chat_id, command_id):
            print({"type":"download.delete_failed",
                   "customer":customer_key(customer_id)}, flush=True)
    _spawn_callback_task(_delete_command())
    items=parsed_batch.get("items") or []
    duplicates=int(parsed_batch.get("duplicates") or 0)
    invalid=parsed_batch.get("invalid") or []
    if duplicates or invalid:
        notes=[]
        if duplicates:
            notes.append(f"{duplicates} لینک تکراری حذف شد.")
        if invalid:
            notes.append(f"{len(invalid)} لینک نامعتبر یا پشتیبانی‌نشده "
                         "نادیده گرفته شد.")
        async def _notify_batch():
            try:
                await client.send_message(
                    "me", "<b>دانلود چندلینکی</b>\n\n" + "\n".join(notes),
                    parse_mode="html", link_preview=False)
            except Exception:
                pass
        _spawn_callback_task(_notify_batch())
    # Every link is its own persistent job: separate quality card,
    # independent cancel/retry, parallel processing with a safe cap.
    for link_index, parsed in enumerate(items):
        job={"customer_id":int(customer_id), "command_chat_id":chat_id,
             "command_id":command_id, "source":parsed["source"],
             "url":parsed["url"], "link_index":link_index,
             "batch_total":len(items)}
        key=(str(customer_id), chat_id, command_id, link_index)
        if key in _download_seen:
            continue
        _download_seen.add(key)
        try:
            queued=await enqueue_download_job(db_pool, job)
        except Exception:
            queued=True
        if not queued:
            continue
        claimed=await claim_download_job(db_pool, job)
        if claimed is not None:
            _spawn_callback_task(_download_process_job(claimed))
        else:
            _download_wakeup.set()
    return True


async def download_media_page(user_id: int):
    stats = await download_stats(db_pool, user_id)
    extra = "\n".join([
        "<code>دانلود https://www.instagram.com/reel/ABC123/</code>",
        "<code>دانلود https://www.youtube.com/watch?v=VIDEO_ID</code>",
        "<code>دانلود https://www.tiktok.com/@username/video/123456789</code>",
        "<code>دانلود https://x.com/username/status/123456789</code>",
    ])
    return capability_page(
        "دانلود رسانه",
        "عکس و ویدیو را با لینک دانلود کنید.",
        [("وضعیت", "آماده"),
         ("کیفیت ویدیو", "انتخاب کیفیت با حجم"),
         ("مقصد", "پیام‌های ذخیره‌شده"),
         ("دانلود موفق", stats["sent"]),
         ("دانلود ناموفق", stats["failed"]),
         ("در صف", stats["pending"])],
        "بنویسید دانلود و لینک را بگذارید. پیام دستور حذف می‌شود. برای ویدیو انتخاب کیفیت در پیام‌های ذخیره‌شده می‌آید و فقط همان کیفیت با کپشن و صدای جدا ذخیره می‌شود. چند لینک را هم می‌توانید در یک پیام بفرستید. محتوای خصوصی دانلود نمی‌شود.",
        [rich_button_row(rich_button("‹ بازگشت", "self_features", "primary"))],
        extra=extra)

# ---------------------------------------------------------------------------
# Music search: «سرچ آهنگ <خواننده یا آهنگ>» anywhere, and reply
# «ادامه آهنگ» on a voice/audio/video to identify and send the full
# song. The playlist is an inline result of @FarvahrSelfBot (inline
# mode active), so its buttons work in private, group, channel and
# Saved Messages; every button is bound to the session owner.
# Logic and ranking live in music_search.py.
# ---------------------------------------------------------------------------
_music_wakeup = asyncio.Event()
_music_semaphore = asyncio.Semaphore(2)
_music_last_search: dict[str, float] = {}
_music_seen: set[tuple[str, int, int]] = set()



async def music_search_page(user_id: int):
    stats = await music_stats(db_pool, user_id)
    extra = "\n".join([
        "<code>جستجوی آهنگ جواد عباسی</code>",
        "<code>جستجوی آهنگ Adele Hello</code>",
        "<code>متن آهنگ hello from the other side</code>",
        "<code>ادامه آهنگ</code>",
    ])
    return capability_page(
        "جستجوی آهنگ",
        "آهنگ را با نام خواننده یا بخشی از متن آن پیدا کنید و فایل کامل را بگیرید.",
        [("وضعیت", "آماده"),
         ("منبع جستجو", "یوتیوب و ساندکلاود و آدیوس"),
         ("شناسایی متن آهنگ", "فعال"),
         ("کیفیت ارسال", "MP3 با بالاترین کیفیت موجود"),
         ("آهنگ ارسال‌شده", stats["sent"]),
         ("ناموفق", stats["failed"]),
         ("در صف", stats["pending"])],
        "بنویسید جستجوی آهنگ و نام خواننده یا آهنگ را بیاورید. اگر فقط بخشی از متن آهنگ را می‌دانید بنویسید متن آهنگ و همان بخش را بیاورید. پلی‌لیست همان‌جا باز می‌شود و نزدیک‌ترین گزینه‌ها را نشان می‌دهد. برای نسخه کامل روی ویس یا فایل صوتی ریپلای کنید و بنویسید ادامه آهنگ. دکمه‌ها فقط برای صاحب سلف کار می‌کنند.",
        [rich_button_row(
            rich_button("‹ بازگشت", "self_features", "primary"),
            rich_button("› بستن پنل", "panel_close", "primary"))],
        extra=extra)

def _music_playlist_text(session: dict, page: int | None = None,
                         note: str = "") -> str:
    """Clean playlist card with every button inside the rich text.

    There is deliberately no external inline keyboard for music: each
    song button sits directly under its own result, and pagination and
    close are rich-message button rows inside the same card.
    """
    results = session.get("results") or []
    total_pages = max(1, (len(results) + MUSIC_PAGE_SIZE - 1)
                      // MUSIC_PAGE_SIZE)
    page = int(session.get("page") or 0) if page is None else int(page)
    page = max(0, min(page, total_pages - 1))
    token = str(session.get("token") or "")
    title = {"full_song": "نسخه کامل آهنگ",
             "lyrics": "شناسایی آهنگ از متن"}.get(
                 str(session.get("kind") or ""), "جستجوی آهنگ")
    query = html.escape(str(session.get("query") or "").strip())
    status_note = note or str(session.get("note") or "")
    closed = str(session.get("status") or "") == "closed"

    lines = [f"<b>Sᴀʟғ1 · {title}</b>", "", RICH_DIVIDER, ""]
    if query:
        lines.append(f"<b>{query}</b>")
    if session.get("confidence"):
        confidence = {"high": "شناسایی قطعی انجام شد.",
                      "medium": "گزینه نزدیک را انتخاب کنید.",
                      "low": "آهنگ درست را از گزینه‌ها انتخاب کنید."}.get(
                          str(session["confidence"]), "")
        if confidence:
            lines.append(confidence)
    if status_note:
        lines.append(html.escape(status_note))
    if results and not closed:
        start = page * MUSIC_PAGE_SIZE + 1
        end = min(len(results), start + MUSIC_PAGE_SIZE - 1)
        lines.append(f"مشخصات : صفحه {page + 1} از {total_pages}")
        lines.append(f"نتیجه‌ها : {len(results)} آهنگ")
        lines.append(f"نمایش : {start} تا {end}")
        lines.append("آهنگ مورد نظر را از دکمه زیر همان نتیجه انتخاب کنید.")
    lines.extend(["", RICH_DIVIDER, ""])

    if closed:
        return "\n".join(lines).rstrip()
    if not results:
        lines.append("نتیجه‌ای پیدا نشد.")
        lines.append("نام خواننده یا آهنگ را دقیق‌تر بنویسید.")
    else:
        blocks = playlist_lines(session, page)
        start = page * MUSIC_PAGE_SIZE
        for offset, block in enumerate(blocks):
            index = start + offset
            if offset:
                lines.append("")
            lines.extend(block.splitlines())
            lines.append(rich_button_row(rich_button(
                f"› انتخاب آهنگ {index + 1}",
                f"music:pick:{token}:{index}", "success")))
        lines.extend(["", RICH_DIVIDER, ""])
        navigation = []
        if page > 0:
            navigation.append(rich_button(
                "‹ صفحه قبل", f"music:page:{token}:{page - 1}", "primary"))
        if page < total_pages - 1:
            navigation.append(rich_button(
                "› صفحه بعد", f"music:page:{token}:{page + 1}", "primary"))
        if navigation:
            lines.append(rich_button_row(*navigation))
    lines.append(rich_button_row(rich_button(
        "› بستن پلی‌لیست", f"music:close:{token}", "danger")))
    return "\n".join(lines)


def _music_inline_result(session: dict, plain: bool = False) -> dict:
    """Playlist inline result with buttons only inside the rich text."""
    text = _music_playlist_text(session)
    owner_id = int(session["customer_id"])
    if plain:
        # Plain Bot API HTML cannot carry in-text callback buttons. This
        # fallback stays readable and still has no external button rows.
        content = {
            "message_text": plain_panel_html(text),
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
    else:
        content = {
            "rich_message": {
                "html": bind_rich_button_data(
                    render_custom_emoji(rich_message_html(text)), owner_id),
                "is_rtl": True,
            }
        }
    return {
        "type": "article",
        "id": f"music-{session['token']}",
        "title": "پلی‌لیست آهنگ",
        "description": str(session.get("query") or "نتیجه‌های آهنگ")[:80],
        "input_message_content": content,
    }


async def _send_music_playlist(client, entity, session: dict) -> bool:
    """Playlist right here as an inline result of @FarvahrSelfBot."""
    try:
        bot_entity = await client.get_entity(
            "@" + panel_bot_username(bot_username))
        results = await client.inline_query(
            bot_entity, f"music:{session['token']}")
        if results:
            await results[0].click(entity)
            return True
        print("Music playlist: bot returned no inline result", flush=True)
    except Exception as exc:
        print(f"Music inline playlist failed: {type(exc).__name__}: {exc}",
              flush=True)
    # Inline unavailable: playlist with working buttons in the helper
    # bot private chat instead of silence.
    text = _music_playlist_text(
        session, note="پلی‌لیست در گفتگوی ربات باز شد.")
    result = await bot_send(
        int(session["customer_id"]), text,
        owner_id=int(session["customer_id"]))
    return bool(isinstance(result, dict) and result.get("ok"))


def _music_destination(event, customer_id: str) -> tuple[int, str]:
    chat_id = int(getattr(event, "chat_id", 0) or 0)
    owner_id = int(customer_id)
    if getattr(event, "is_private", False):
        if getattr(event, "out", False) and chat_id == owner_id:
            return owner_id, "saved_messages"
        if bot_user_id and chat_id == int(bot_user_id):
            return chat_id, "bot_private"
        return chat_id, "private"
    if getattr(event, "is_channel", False) and not getattr(
            event, "is_group", False):
        return chat_id, "channel"
    return chat_id, "group"


async def _music_run_search(*, customer_id: str, query: str, entity,
                            destination_chat_id: int,
                            destination_type: str, kind: str = "search",
                            source_duration: int = 0,
                            confidence: str = "", note: str = "",
                            auto_pick: bool = False):
    try:
        preferences = await music_preferences(db_pool, int(customer_id))
        if kind == "lyrics":
            results, found_confidence, label = await asyncio.wait_for(
                asyncio.to_thread(
                    search_lyrics_sync, query, preferences=preferences),
                timeout=180)
            confidence = confidence or found_confidence
            if label and not note:
                note = ("نزدیک‌ترین آهنگ شناسایی‌شده " + label + " است."
                        if confidence == "high" else
                        "گزینه‌های نزدیک به این متن در پلی‌لیست آمده‌اند.")
        else:
            results = await asyncio.wait_for(
                asyncio.to_thread(
                    search_youtube_sync, query,
                    source_duration=source_duration,
                    preferences=preferences),
                timeout=120)
    except Exception as exc:
        print({"type": "music.search_failed",
               "customer": customer_key(customer_id),
               "error": type(exc).__name__}, flush=True)
        results = []
        note = ("جستجو انجام نشد. منبع‌ها در دسترس نیستند یا نتیجه‌ای "
                "برای این متن پیدا نشد. بخش دیگری از متن آهنگ را بنویسید.")
    session = await create_music_session(
        db_pool, customer_id=int(customer_id), kind=kind, query=query,
        results=results, destination_chat_id=destination_chat_id,
        destination_type=destination_type, note=note,
        source_duration=source_duration, confidence=confidence)
    client = clients.get(str(customer_id))
    if client is not None:
        await _send_music_playlist(client, entity, session)
    if auto_pick and results:
        job = await enqueue_music_job(db_pool, session, 0)
        if job is not None:
            claimed = await claim_music_job(db_pool, int(job["id"])) \
                if job.get("id") else job
            if claimed is not None:
                _spawn_callback_task(_music_process_job(claimed))
            else:
                _music_wakeup.set()
    return session


def _music_reply_hints(message) -> dict:
    hints = {"title": "", "artist": "", "filename": "", "caption": "",
             "duration": 0}
    if message is None:
        return hints
    audio = getattr(message, "audio", None)
    if audio is not None:
        hints["title"] = str(getattr(audio, "title", "") or "")
        hints["artist"] = str(getattr(audio, "performer", "") or "")
        hints["duration"] = int(getattr(audio, "duration", 0) or 0)
    for media in (getattr(message, "voice", None),
                  getattr(message, "video", None),
                  getattr(message, "video_note", None)):
        if media is not None and not hints["duration"]:
            hints["duration"] = int(getattr(media, "duration", 0) or 0)
    document = getattr(message, "document", None)
    if document is not None:
        for attribute in getattr(document, "attributes", None) or []:
            filename = getattr(attribute, "file_name", None)
            if filename:
                hints["filename"] = str(filename)
            if getattr(attribute, "title", None) and not hints["title"]:
                hints["title"] = str(attribute.title)
            if getattr(attribute, "performer", None) and not hints["artist"]:
                hints["artist"] = str(attribute.performer)
            if getattr(attribute, "duration", None) and not hints["duration"]:
                hints["duration"] = int(attribute.duration or 0)
    hints["caption"] = str(getattr(message, "message", "") or "")[:300]
    forward = getattr(message, "forward", None)
    if forward is not None:
        sender_name = str(getattr(forward, "sender_name", "") or "")
        if sender_name and not hints["artist"]:
            hints["artist"] = sender_name
    return hints


async def _music_run_full_song(*, event, customer_id: str, entity,
                               destination_chat_id: int,
                               destination_type: str):
    client = clients.get(str(customer_id))
    message = getattr(event, "message", None)
    reply_to = getattr(message, "reply_to", None)
    target_id = int(getattr(reply_to, "reply_to_msg_id", 0) or
                    getattr(message, "reply_to_msg_id", 0) or 0)
    target = None
    if client is not None and target_id:
        try:
            target = await client.get_messages(entity, ids=target_id)
            if isinstance(target, (list, tuple)):
                target = target[0] if target else None
        except Exception:
            target = None
    hints = _music_reply_hints(target)
    # Embedded tags inside the replied file itself.
    media = getattr(target, "media", None) if target is not None else None
    size = int(getattr(getattr(target, "file", None), "size", 0) or 0)
    if client is not None and media is not None and 0 < size <= 60 * 1024 * 1024:
        import tempfile
        workdir = tempfile.mkdtemp(prefix="salf1-music-id-")
        try:
            downloaded = await asyncio.wait_for(
                client.download_media(target, file=workdir), timeout=180)
            if downloaded:
                tags = await asyncio.to_thread(
                    extract_audio_tags_sync, str(downloaded))
                for key in ("title", "artist", "duration"):
                    if tags.get(key) and not hints.get(key):
                        hints[key] = tags[key]
        except Exception as exc:
            print({"type": "music.identify_download_failed",
                   "customer": customer_key(customer_id),
                   "error": type(exc).__name__}, flush=True)
        finally:
            import shutil
            shutil.rmtree(workdir, ignore_errors=True)
    queries = identification_queries(hints)
    if not queries:
        session = await create_music_session(
            db_pool, customer_id=int(customer_id), kind="full_song",
            query="", results=[],
            destination_chat_id=destination_chat_id,
            destination_type=destination_type,
            note=("نام آهنگ از این فایل خوانده نشد. روی همان آهنگ "
                  "ریپلای کنید و بنویسید جستجوی آهنگ و بعد نام خواننده "
                  "یا بخشی از متن آهنگ را بیاورید."),
            source_duration=int(hints.get("duration") or 0),
            confidence="low")
        if client is not None:
            await _send_music_playlist(client, entity, session)
        return
    preferences = await music_preferences(db_pool, int(customer_id))
    merged: list[dict] = []
    seen: set[str] = set()
    for query in queries:
        try:
            found = await asyncio.wait_for(
                asyncio.to_thread(
                    search_youtube_sync, query,
                    source_duration=int(hints.get("duration") or 0),
                    preferences=preferences),
                timeout=120)
        except Exception:
            found = []
        for item in found:
            if item["id"] not in seen:
                seen.add(item["id"])
                merged.append(item)
        if len(merged) >= 10:
            break
    # Each merged item already carries its exact-match score from the
    # query that found it; keep the strongest ordering across queries.
    results = sorted(
        merged, key=lambda item: float(item.get("score") or 0),
        reverse=True)[:20]
    confidence = identification_confidence(hints, results)
    note = ""
    if confidence == "high":
        note = "آهنگ شناسایی شد و نسخه کامل در صف ارسال است."
    elif results:
        note = "گزینه نزدیک را انتخاب کنید تا نسخه کامل ارسال شود."
    session = await create_music_session(
        db_pool, customer_id=int(customer_id), kind="full_song",
        query=queries[0], results=results,
        destination_chat_id=destination_chat_id,
        destination_type=destination_type, note=note,
        source_duration=int(hints.get("duration") or 0),
        confidence=confidence)
    if client is not None:
        await _send_music_playlist(client, entity, session)
    if confidence == "high" and results:
        job = await enqueue_music_job(db_pool, session, 0)
        if job is not None:
            claimed = await claim_music_job(db_pool, int(job["id"])) \
                if job.get("id") else job
            if claimed is not None:
                _spawn_callback_task(_music_process_job(claimed))
            else:
                _music_wakeup.set()


async def handle_music_command(event, customer_id: str, text: str) -> bool:
    if not getattr(event, "out", False):
        return False
    sender_id = getattr(event, "sender_id", None)
    chat_id_sender = int(getattr(event, "chat_id", 0) or 0)
    if sender_id is not None and int(sender_id) not in {
            int(customer_id), chat_id_sender}:
        return False
    query = parse_music_search_command(text)
    lyrics_query = parse_lyrics_command(text)
    full_song = is_full_song_command(text)
    if query is None and lyrics_query is None and not full_song:
        return False
    message = getattr(event, "message", None)
    reply_to = getattr(message, "reply_to", None)
    target_id = int(getattr(reply_to, "reply_to_msg_id", 0) or
                    getattr(message, "reply_to_msg_id", 0) or 0)
    if full_song and not target_id:
        # Without a reply these words stay ordinary conversation.
        return False
    client = getattr(event, "client", None) or clients.get(str(customer_id))
    if client is None:
        return True
    chat_id = int(getattr(event, "chat_id", 0) or 0)
    command_id = int(getattr(message, "id", 0) or 0)
    key = (str(customer_id), chat_id, command_id)
    if key in _music_seen:
        return True
    _music_seen.add(key)
    now = time.monotonic()
    if now - _music_last_search.get(str(customer_id), 0) < 3:
        return True
    _music_last_search[str(customer_id)] = now
    entity = getattr(event, "chat", None) or chat_id
    destination_chat_id, destination_type = _music_destination(
        event, customer_id)

    async def _delete_command():
        if not await delete_command_message(client, event, chat_id, command_id):
            print({"type": "music.delete_failed",
                   "customer": customer_key(customer_id)}, flush=True)

    _spawn_callback_task(_delete_command())
    if full_song:
        _spawn_callback_task(_music_run_full_song(
            event=event, customer_id=customer_id, entity=entity,
            destination_chat_id=destination_chat_id,
            destination_type=destination_type))
    elif lyrics_query:
        _spawn_callback_task(_music_run_search(
            customer_id=customer_id, query=lyrics_query, entity=entity,
            destination_chat_id=destination_chat_id,
            destination_type=destination_type, kind="lyrics"))
    elif query:
        _spawn_callback_task(_music_run_search(
            customer_id=customer_id, query=query, entity=entity,
            destination_chat_id=destination_chat_id,
            destination_type=destination_type))
    else:
        _spawn_callback_task(_music_run_search(
            customer_id=customer_id, query="", entity=entity,
            destination_chat_id=destination_chat_id,
            destination_type=destination_type,
            note="نام خواننده یا آهنگ را بعد از جستجوی آهنگ بنویسید. "
                 "برای جستجو با متن آهنگ بنویسید متن آهنگ و بخشی از متن را بیاورید."))
    return True


async def _music_update_status(session_token: str, note: str):
    session = await get_music_session(db_pool, session_token)
    if not session:
        return
    await update_music_session(db_pool, session_token, note=note)
    session["note"] = note
    inline_message_id = session.get("inline_message_id")
    if inline_message_id:
        await bot_edit_inline(
            str(inline_message_id), int(session["customer_id"]),
            _music_playlist_text(session), external_buttons=False)


async def _music_process_job(job):
    customer_id = str(job["customer_id"])
    client = clients.get(customer_id)
    result = job.get("result") or {}
    sent_id = 0
    sent_chat_id = int(job.get("destination_chat_id") or 0)
    try:
        if client is None or not client.is_connected():
            raise ConnectionError("client_disconnected")
        async with _music_semaphore:
            import tempfile
            workdir = tempfile.mkdtemp(prefix="salf1-music-")
            try:
                audio = await asyncio.wait_for(
                    asyncio.to_thread(download_audio_sync, result, workdir),
                    timeout=1800)
                caption_lines = ["آهنگ کامل ارسال شد."]
                if audio.get("artist"):
                    caption_lines.append(
                        f"خواننده | {html.escape(str(audio['artist']))}")
                if audio.get("title"):
                    caption_lines.append(
                        f"عنوان | {html.escape(str(audio['title']))}")
                caption_lines.append(
                    f"مدت | {music_format_duration(audio.get('duration'))}")
                source_name = {"youtube": "یوتیوب",
                               "soundcloud": "ساندکلاود",
                               "audius": "آدیوس"}.get(
                                   str(audio.get("source") or ""), "منبع آهنگ")
                caption_lines.append(
                    f"منبع | {html.escape(source_name)}")
                caption_lines.append(f"لینک | {html.escape(str(audio['url']))}")
                caption = "\n".join(caption_lines)
                attributes = [tl_types.DocumentAttributeAudio(
                    duration=int(audio.get("duration") or 0),
                    title=str(audio.get("title") or "")[:200] or None,
                    performer=str(audio.get("artist") or "")[:120] or None,
                )]
                destination = (
                    "me" if job.get("destination_type") == "saved_messages"
                    else int(job["destination_chat_id"]))
                try:
                    sent = await client.send_file(
                        destination, audio["path"], caption=caption,
                        parse_mode="html", attributes=attributes,
                        thumb=audio.get("thumb") or None,
                        force_document=False)
                except Exception:
                    # Same chat not permitted: Saved Messages, with note.
                    sent = await client.send_file(
                        "me", audio["path"],
                        caption=caption + "\nتوجه | ارسال در گفتگوی مقصد "
                        "ممکن نبود و آهنگ در پیام‌های ذخیره‌شده ذخیره شد.",
                        parse_mode="html", attributes=attributes,
                        thumb=audio.get("thumb") or None,
                        force_document=False)
                    sent_chat_id = int(customer_id)
                sent_id = int(getattr(sent, "id", 0) or 0)
            finally:
                import shutil
                shutil.rmtree(workdir, ignore_errors=True)
        await mark_music_job_sent(db_pool, job, sent_chat_id, sent_id)
        await _music_update_status(
            str(job["session_token"]), "آهنگ کامل ارسال شد.")
        print({"type": "music.sent", "customer": customer_key(customer_id)},
              flush=True)
    except FloodWaitError as exc:
        if sent_id:
            await mark_music_job_sent(db_pool, job, sent_chat_id, sent_id)
            return
        delay = max(1, int(getattr(exc, "seconds", 30) or 30))
        await mark_music_job_retry(db_pool, job, "flood_wait", delay)
        _music_wakeup.set()
    except Exception as exc:
        if sent_id:
            await mark_music_job_sent(db_pool, job, sent_chat_id, sent_id)
            return
        permanent = download_is_permanent(exc)
        delay = min(600, 30 * 2 ** min(int(job.get("attempts") or 1), 4))
        status = await mark_music_job_retry(
            db_pool, job, type(exc).__name__, delay,
            max_attempts=1 if permanent else 3)
        print({"type": "music.failed",
               "customer": customer_key(customer_id),
               "error": type(exc).__name__,
               "detail": str(exc)[:300], "status": status}, flush=True)
        if status == "failed":
            await _music_update_status(
                str(job["session_token"]),
                "ارسال آهنگ انجام نشد. گزینه دیگری را انتخاب کنید یا "
                "دوباره جستجو کنید.")
            error_text = capability_page(
                "جستجوی آهنگ",
                "ارسال آهنگ انجام نشد.",
                [("وضعیت", "ناموفق"),
                 ("منبع", "یوتیوب و ساندکلاود و آدیوس بررسی شدند")],
                "گزینه دیگری را از پلی‌لیست انتخاب کنید یا دوباره جستجو کنید.")
            sent_error = await bot_send(
                int(customer_id), error_text,
                owner_id=int(customer_id), external_buttons=False)
            if not (isinstance(sent_error, dict) and sent_error.get("ok")):
                if client is not None and client.is_connected():
                    try:
                        await client.send_message(
                            "me", plain_panel_html(error_text),
                            parse_mode="html", link_preview=False)
                    except Exception:
                        pass
        else:
            _music_wakeup.set()


async def music_loop():
    while True:
        try:
            if db_pool is not None:
                rows = await claim_due_music_jobs(db_pool, 2)
                ready = [r for r in rows if str(r["customer_id"]) in clients]
                if ready:
                    await asyncio.gather(
                        *(_music_process_job(r) for r in ready))
                    continue
                if rows:
                    await asyncio.sleep(5)
                    continue
        except Exception as exc:
            print(f"Music loop error: {type(exc).__name__}", flush=True)
        try:
            await asyncio.wait_for(_music_wakeup.wait(), timeout=20)
        except asyncio.TimeoutError:
            pass
        _music_wakeup.clear()


# ---------------------------------------------------------------------------
# Video note: reply «ویدیو گرد» on a video and the self re-sends it in
# the same chat as a round video note. Command deleted, error only in
# Saved Messages. Logic in video_note.py.
# ---------------------------------------------------------------------------

def video_note_view() -> str:
    return capability_page(
        "ویدیوی گرد",
        "ویدیو را به پیام ویدیویی گرد تبدیل کنید.",
        [("وضعیت", "آماده"),
         ("مقصد", "همان گفتگو"),
         ("حداکثر مدت", "60 ثانیه")],
        "روی ویدیو ریپلای کنید و بنویسید ویدیوی گرد. پیام دستور حذف می‌شود. ویدیو از وسط مربع بریده می‌شود و اگر بلندتر از 60 ثانیه باشد فقط بخش اول ارسال می‌شود.",
        [rich_button_row(rich_button("‹ بازگشت", "self_features", "primary"))])

async def handle_video_note_command(event, customer_id: str, text: str) -> bool:
    if not getattr(event, "out", False) or not is_video_note_command(text):
        return False
    sender_id = getattr(event, "sender_id", None)
    if sender_id is not None and int(sender_id) != int(customer_id):
        return False
    message = getattr(event, "message", None)
    reply_to = getattr(message, "reply_to", None)
    target_id = int(getattr(reply_to, "reply_to_msg_id", 0) or
                    getattr(message, "reply_to_msg_id", 0) or 0)
    if not target_id:
        # No reply: leave the words untouched in normal conversation.
        return False
    client = getattr(event, "client", None) or clients.get(str(customer_id))
    if client is None:
        return True
    chat_id = int(getattr(event, "chat_id", 0) or 0)
    command_id = int(getattr(message, "id", 0) or 0)
    entity = getattr(event, "chat", None) or chat_id

    async def _delete_command():
        if not await delete_command_message(client, event, chat_id, command_id):
            print({"type": "video_note.delete_failed",
                   "customer": customer_key(customer_id)}, flush=True)

    _spawn_callback_task(_delete_command())

    async def _run():
        try:
            target = await client.get_messages(entity, ids=target_id)
            if isinstance(target, (list, tuple)):
                target = target[0] if target else None
            if target is None or not message_is_video(target):
                raise LookupError("video_note_not_video")
            sent_id = await send_video_note(
                client, entity, target, reply_to=target_id)
            print({"type": "video_note.sent",
                   "customer": customer_key(customer_id),
                   "message_id": sent_id}, flush=True)
        except Exception as exc:
            print({"type": "video_note.failed",
                   "customer": customer_key(customer_id),
                   "error": type(exc).__name__}, flush=True)
            try:
                await client.send_message(
                    "me",
                    "ویدیو گرد انجام نشد. روی یک ویدیو ریپلای کنید و "
                    "بنویسید «ویدیو گرد».",
                    parse_mode="html", link_preview=False)
            except Exception:
                pass

    _spawn_callback_task(_run())
    return True


def telegram_games_view() -> str:
    rows = [("وضعیت", "آماده"), ("مقصد", "همان گفتگو")]
    rows.extend(
        (name, " یا ".join(words)) for name, words, _emoji in TELEGRAM_GAMES
    )
    return capability_page(
        "بازی‌های تلگرام",
        "بازی متحرک تلگرام را با یک دستور کوتاه در همان گفتگو بفرستید.",
        rows,
        "دستور هر بازی را در پیوی یا گروه یا تاپیک یا کامنت بنویسید. پیام دستور حذف می‌شود و فقط یک بازی متحرک ارسال می‌شود. نتیجه را خود تلگرام به صورت تصادفی تعیین می‌کند و سلف نتیجه را تغییر نمی‌دهد.",
        [rich_button_row(rich_button("‹ بازگشت", "self_features", "primary"))])


async def handle_telegram_game_command(event, customer_id: str, text: str) -> bool:
    parsed = parse_game_command(text)
    if parsed is None:
        return False
    if not panel_sender_is_self(
            getattr(event, "out", False), getattr(event, "sender_id", None),
            getattr(event, "chat_id", None), customer_id):
        return False
    name, emoticon = parsed
    client = getattr(event, "client", None) or clients.get(str(customer_id))
    if client is None:
        return True
    chat_id = int(getattr(event, "chat_id", 0) or 0)
    message = getattr(event, "message", None)
    command_id = int(getattr(message, "id", 0) or 0)
    context = panel_delivery_context(
        message, getattr(event, "sender_id", None), chat_id, customer_id)
    if getattr(event, "is_channel", False) \
            and not getattr(event, "is_group", False) \
            and not context.get("send_as"):
        context["send_as"] = "chat"

    async def _entity():
        getter = getattr(event, "get_input_chat", None)
        if callable(getter):
            try:
                return await getter()
            except Exception:
                pass
        return getattr(event, "chat", None) or chat_id

    async def _delete_command():
        if not await delete_command_message(client, event, chat_id, command_id):
            print({"type": "telegram_game.delete_failed",
                   "customer": customer_key(customer_id)}, flush=True)

    async def _run():
        try:
            await send_game(client, await _entity(), emoticon, context=context)
            print({"type": "telegram_game.sent",
                   "customer": customer_key(customer_id),
                   "game": name}, flush=True)
        except Exception as exc:
            print({"type": "telegram_game.failed",
                   "customer": customer_key(customer_id),
                   "game": name,
                   "error": type(exc).__name__}, flush=True)
            try:
                await client.send_message(
                    "me",
                    f"ارسال بازی {name} انجام نشد. دستور را در همان گفتگو دوباره بنویسید.",
                    parse_mode="html", link_preview=False)
            except Exception:
                pass

    _spawn_callback_task(_delete_command())
    _spawn_callback_task(_run())
    return True


def _profile_posts_result_text(result: dict) -> str:
    if result.get("status") in {"reuploaded", "restored", "restored_and_reuploaded"}:
        return (
            "پست‌های پروفایل بایگانی و با ترتیب درست دوباره روی پروفایل قرار گرفتند.\n"
            "ترتیب نمایش: 1 - 2 - 3"
        )
    if result.get("status") == "partial_flood":
        return (
            "بخش‌های موجود پست پروفایل با ترتیب درست برگشتند. "
            "بخش باقی‌مانده به دلیل محدودیت هفتگی استوری تلگرام فعلاً آپلود نشد."
        )
    if result.get("status") == "already_correct":
        return "ترتیب پست‌های پروفایل درست بود و تغییری داده نشد.\nترتیب نمایش: 1 - 2 - 3"
    if result.get("status") == "already_done_or_running":
        return "مرتب‌سازی پست‌های پروفایل قبلاً انجام شده یا در حال انجام است."
    error = str(result.get("error") or "unknown")
    if error.startswith("missing_triptych_parts"):
        return (
            "مرتب‌سازی انجام نشد؛ هر سه بخش ست در پست‌های پروفایل یا بایگانی پیدا نشد. "
            "هیچ پستی بایگانی نشد."
        )
    if error == "unrelated_pinned_profile_posts":
        return (
            "مرتب‌سازی انجام نشد؛ یک پست دیگر هم روی پروفایل هست. "
            "برای اینکه چیزی اشتباه بایگانی نشود، هیچ تغییری داده نشد."
        )
    if error.startswith("story_limit"):
        return (
            "مرتب‌سازی انجام نشد؛ ظرفیت استوری فعال تلگرام برای آپلود دوباره کافی نیست. "
            "هیچ پستی بایگانی نشد."
        )
    return "مرتب‌سازی پست‌های پروفایل انجام نشد و نتیجه در لاگ سلف ثبت شد."


async def handle_profile_posts_command(event, customer_id: str, text: str) -> bool:
    if not parse_profile_posts_command(text):
        return False
    if not getattr(event, "out", False):
        return False
    if int(customer_id) not in BUILTIN_OWNER_USER_IDS:
        return False
    # Saved Messages only: this changes the owner's own profile posts.
    if int(getattr(event, "chat_id", 0) or 0) != int(customer_id):
        return False
    client = getattr(event, "client", None) or clients.get(str(customer_id))
    if client is None:
        return True

    async def _run():
        try:
            await event.message.edit("در حال مرتب‌سازی پست‌های پروفایل...")
        except Exception:
            pass
        result = await reorder_profile_posts(
            client,
            owner_id=int(customer_id),
            pool=db_pool,
            force=True,
        )
        print(
            {
                "type": "profile_posts.reorder",
                "customer": customer_key(customer_id),
                "status": result.get("status"),
                "error": result.get("error"),
            },
            flush=True,
        )
        try:
            await event.message.edit(_profile_posts_result_text(result))
        except Exception:
            try:
                await client.send_message("me", _profile_posts_result_text(result))
            except Exception:
                pass

    _spawn_callback_task(_run())
    return True


async def profile_posts_startup_loop():
    """Run the authorised reorder, retrying after Telegram story flood."""

    owner_id = next(iter(BUILTIN_OWNER_USER_IDS))
    while True:
        client = clients.get(str(owner_id))
        if client is not None and client.is_connected():
            break
        await asyncio.sleep(10)

    while True:
        result = await reorder_profile_posts(
            client,
            owner_id=owner_id,
            pool=db_pool,
            force=True,
        )
        print(
            {
                "type": "profile_posts.reorder",
                "customer": customer_key(str(owner_id)),
                "status": result.get("status"),
                "error": result.get("error"),
            },
            flush=True,
        )
        error = str(result.get("error") or "")
        if "STORY_SEND_FLOOD_WEEKLY_" in error:
            try:
                retry_at = int(error.rsplit("_", 1)[-1].split()[0])
            except Exception:
                retry_at = 0
            remaining = retry_at - int(time.time()) + 60
            if remaining > 0:
                await asyncio.sleep(min(remaining, 3600))
                continue
        if result.get("status") in {
            "reuploaded",
            "restored",
            "restored_and_reuploaded",
            "already_correct",
            "partial_flood",
            "failed",
        }:
            try:
                await client.send_message("me", _profile_posts_result_text(result))
            except Exception:
                pass
        return

async def _private_auto_reply_background(event, customer_id: str):
    try:
        if getattr(event, "out", False):
            await handle_private_auto_reply_outgoing(event, customer_id)
        else:
            await handle_private_auto_reply_event(event, customer_id)
    except Exception as exc:
        print(f"Private auto reply event failed for "
              f"{customer_key(customer_id)}: {type(exc).__name__}: {exc}",
              flush=True)


async def message_event(event, customer_id: str):
    text = (event.raw_text or "").strip()
    normalized = normalize_text(text) if text else ""

    # Fast lane, like FarvahrBot date command. The owner panel and
    # written commands never wait behind private auto reply, timed
    # media checks or group message processing.
    if text and getattr(event, "out", False):
        if is_panel_command_text(text) or is_guide_command_text(text):
            await handle_self_command(event, customer_id, text)
            return
        # Other owner written commands go straight to the cheap parsers.
        # Timed media with a caption still gets its background check.
        if detect_timed_media(getattr(event, "message", None)) is not None:
            _spawn_callback_task(handle_timed_media_event(event, customer_id))
        _spawn_callback_task(_private_auto_reply_background(event, customer_id))
    else:
        _spawn_callback_task(_private_auto_reply_background(event, customer_id))
        timed_handled = False
        try:
            timed_handled = await handle_timed_media_event(event, customer_id)
        except Exception as exc:
            print(f"Timed media event failed for {customer_key(customer_id)}: "
                  f"{type(exc).__name__}: {exc}", flush=True)
        if timed_handled:
            return
        if not text:
            return

    if await handle_profile_posts_command(event, customer_id, text):
        return

    if await handle_telegram_game_command(event, customer_id, text):
        return

    if await handle_music_command(event, customer_id, text):
        return

    if await handle_download_command(event, customer_id, text):
        return

    if await handle_video_note_command(event, customer_id, text):
        return

    if await handle_copy_command(event, customer_id, text):
        return

    if await handle_delete_reply_command(event, customer_id, text):
        return

    if await handle_tag_command(event, customer_id, text):
        return

    if await handle_channel_clock_command(event, customer_id, text):
        return

    if await handle_timed_media_command(event, customer_id, text):
        return

    if await handle_private_auto_reply_command(event, customer_id, text):
        return

    if await handle_text_font_command(event, customer_id, text):
        return

    if await handle_animation_command(event, customer_id, text):
        return

    if await handle_translation_command(event, customer_id, text):
        return

    if await handle_self_command(event, customer_id, text):
        return

    if await handle_text_font_auto(event, customer_id, text):
        return

    if event.out:
        return

    if not enabled_cache.get(customer_id, False):
        return

    # Telethon can mark a megagroup as both a channel and a group. Classify
    # group-like channel entities before broadcast channels so auto-replies
    # are not accidentally skipped in supergroups.
    chat_type = classify_chat_type(event)

    payload = {
        "type": "telegram.message",
        "customer_id": customer_id,
        "message": {
            "chat_id": getattr(event.chat, "id", None),
            "sender_id": getattr(event, "sender_id", None),
            "text": text[:4000],
            "message_id": getattr(event.message, "id", None),
            "date": event.message.date.isoformat() if event.message and event.message.date else None,
            "chat_type": chat_type,
        },
    }

    # No per-message log line here. Busy groups flooded Railway logs
    # and competed with panel callbacks on the same event loop.

    if chat_type == "group" and db_pool is not None:
        try:
            claimed = await claim_auto_reply(
                db_pool,
                int(customer_id),
                int(getattr(event, "chat_id", 0) or 0),
                int(payload["message"]["sender_id"] or 0),
                int(getattr(event.message, "id", 0) or 0),
                text,
            )
            if claimed:
                await event.reply(claimed["response_text"])
                print({
                    "type": "auto_reply.sent",
                    "customer": customer_key(customer_id),
                    "rule_id": claimed["rule_id"],
                    "chat_id": int(getattr(event, "chat_id", 0) or 0),
                    "message_id": int(getattr(event.message, "id", 0) or 0),
                })
        except Exception as exc:
            print(f"Auto-reply execution failed for {customer_key(customer_id)}: {type(exc).__name__}: {exc}")

    async def _backend():
        result = await send_event_to_backend(payload)
        if isinstance(result, dict) and result.get("ok"):
            await execute_keyword_actions(
                event, customer_id, result.get("matches") or [])
    _spawn_callback_task(_backend())


async def handle_edited_panel(event, customer_id: str) -> bool:
    """Owner editing one of their messages into «پنل» opens the panel.

    Only a fresh edit counts: a stale edit replayed after a reconnect
    must not pop a panel into an old conversation. The claim carries
    the edit timestamp, so the same edit seen by Telethon and by the
    bot webhook opens exactly one panel, while a later deliberate
    edit of the same message can open it again.
    """
    text = (getattr(event, "raw_text", "") or "").strip()
    if not is_panel_command_text(text):
        return False
    if not getattr(event, "out", False):
        return False
    message = getattr(event, "message", None)
    edit_date = getattr(message, "edit_date", None)
    claim_suffix = ""
    if edit_date is not None:
        try:
            epoch = int(edit_date.timestamp())
        except Exception:
            epoch = 0
        if epoch and abs(time.time() - epoch) > 180:
            return False
        if epoch:
            claim_suffix = f"edit:{epoch}"
    await handle_self_command(event, customer_id, text,
                              claim_suffix=claim_suffix)
    return True


def attach_events(client: TelegramClient, customer_id: str):
    async def handler(event):
        # Every update runs as its own task. A busy group can never
        # queue the owner panel command behind hundreds of messages.
        _spawn_callback_task(_message_event_guarded(event, customer_id))

    async def _message_event_guarded(event, customer_id):
        try:
            await message_event(event, customer_id)
        except Exception as exc:
            if definitive_session_failure(exc):
                await invalidate_customer_session(customer_id, exc)
            import traceback
            print(
                f"Telegram event handler error for {customer_key(customer_id)}: "
                f"{type(exc).__name__}: {exc} "
                f"chat_id={getattr(event, 'chat_id', None)} "
                f"message_id={getattr(getattr(event, 'message', None), 'id', None)}"
            )
            traceback.print_exc()

    client.add_event_handler(handler, events.NewMessage(incoming=True, outgoing=True))

    async def edited_handler(event):
        # Owner manually editing the animation message stops it, so the
        # owner's fresh text is never overwritten by the next frame.
        # Editing a message into «پنل» opens the panel in that chat; a
        # programmatic animation frame that reads «پنل» does not.
        try:
            chat_id = int(getattr(event, "chat_id", 0) or 0)
            entry = _animation_running.get((str(customer_id), chat_id))
            message = getattr(event, "message", None)
            is_animation_frame = bool(
                entry
                and int(getattr(message, "id", 0) or 0) == entry.get("message_id")
            )
            if is_animation_frame:
                if (getattr(event, "raw_text", "") or "") == entry.get("last_frame"):
                    return
                _anim_cancel(customer_id, chat_id)
            _spawn_callback_task(
                handle_edited_panel(event, customer_id)
            )
        except Exception:
            pass

    client.add_event_handler(edited_handler, events.MessageEdited(outgoing=True))
    client.add_event_handler(
        lambda event: _spawn_callback_task(
            handle_member_automation_event_safe(event, customer_id)
        ),
        events.ChatAction,
    )
    client.add_event_handler(
        lambda update: _spawn_callback_task(
            handle_member_automation_raw_update_safe(update, customer_id)
        ),
        events.Raw,
    )
    client.add_event_handler(
        lambda update: _spawn_callback_task(
            handle_private_auto_reply_raw(update, customer_id)
        ),
        events.Raw,
    )


async def init_loaded_sessions():
    if STANDBY:
        print("Standby role: customer Telegram sessions are not connected.")
        return
    if not configured() or db_pool is None:
        return
    rows=await db_pool.fetch(
        """
        select u.telegram_user_id,u.salf_enabled,u.account_connected,s.ciphertext,s.key_version
        from salf1_bot_users u
        left join salf1_telegram_sessions s on s.telegram_user_id=u.telegram_user_id
        where u.account_connected=true or s.telegram_user_id is not null
        """
    )
    for row in rows:
        cid=str(row["telegram_user_id"])
        if not row["ciphertext"]:
            if row["account_connected"]: await update_account_state(cid,False)
            enabled_cache[cid]=False
            continue
        try:
            if not await acquire_session_runtime_lock(cid):
                print(f"Session restore deferred for {customer_key(cid)}: session_lock_busy")
                continue
            client=client_for(cid,decrypt_session_string(cid,row["ciphertext"]))
            await client.connect()
            if await client.is_user_authorized():
                me=await client.get_me()
                if str(int(me.id))!=cid: raise RuntimeError("Telegram session identity mismatch")
                me_cache[cid]=int(me.id)
                await update_account_state(cid,True)
                state=await reconcile_account_activation(cid,probe=False)
                enabled_cache[cid]=bool(state.get("enabled"))
                print(f"Loaded encrypted customer session: {customer_key(cid)}")
            else:
                await invalidate_customer_session(cid)
        except Exception as exc:
            if definitive_session_failure(exc): await invalidate_customer_session(cid,exc)
            else: print(f"Session restore deferred for {customer_key(cid)}: {type(exc).__name__}")


def main_menu_markup():
    # The main menu and the panel are one and the same screen.
    return salf_panel_markup()

def support_markup():
    rows = []
    if CREATOR_USERNAME:
        rows.append([{"text": "› ارتباط با پشتیبانی", "url": f"https://t.me/{CREATOR_USERNAME}"}])
    rows.append([{"text": "‹ بازگشت", "callback_data": "home"},
                 {"text": "› بستن پنل", "callback_data": "panel_close"}])
    return {"inline_keyboard": rows}

def channel_markup():
    rows = []
    if CHANNEL_USERNAME:
        rows.append([{"text": "› کانال فروهر سلف", "url": f"https://t.me/{CHANNEL_USERNAME}"}])
    rows.append([{"text": "‹ بازگشت", "callback_data": "home"}])
    return {"inline_keyboard": rows}


def shop_markup():
    return {
        "inline_keyboard": [
            [{"text": "› خرید جم", "callback_data": "shop_buy"},
             {"text": "› بسته‌های جم", "callback_data": "shop_packages"}],
            [{"text": "› موجودی", "callback_data": "shop_balance"},
             {"text": "› تاریخچه خرید", "callback_data": "shop_history"}],
            [{"text": "› کد تخفیف", "callback_data": "shop_discount"}],
            [{"text": "› پشتیبانی خرید", "callback_data": "shop_support"}],
            [{"text": "‹ بازگشت", "callback_data": "home"}],
        ]
    }


def balance_markup():
    return {"inline_keyboard": [
        [{"text": "› خرید جم", "callback_data": "shop_packages"}],
        [{"text": "› تاریخچه مصرف", "callback_data": "balance_consumption"}],
        [{"text": "› تراکنش‌ها", "callback_data": "balance_transactions"}],
        [{"text": "‹ بازگشت", "callback_data": "shop"}],
    ]}


def payment_markup(package_key: str):
    payment_url = str(os.getenv("SALF1_PAYMENT_URL", "")).strip()
    card_url = str(os.getenv("SALF1_CARD_PAYMENT_URL", "")).strip()
    support_url = str(os.getenv("SALF1_PAYMENT_SUPPORT_URL", "")).strip()
    rows = []
    if payment_url:
        rows.append([{"text":"› پرداخت آنلاین","url":payment_url}])
    if card_url:
        rows.append([{"text":"› پرداخت کارت به کارت","url":card_url}])
    if support_url:
        rows.append([{"text":"› پشتیبانی پرداخت","url":support_url}])
    if not rows:
        rows.append([{"text":"› پشتیبانی پرداخت","callback_data":"shop_support"}])
    rows.append([{"text":"‹ بازگشت به بسته‌ها","callback_data":"shop_packages"}])
    return {"inline_keyboard": rows}


def package_markup():
    return {"inline_keyboard": [
        [{"text": "› 1 ساعت. 60 جم", "callback_data": "package_60"}],
        [{"text": "› 24 ساعت. 1440 جم", "callback_data": "package_1440"}],
        [{"text": "› 7 روز. 10080 جم", "callback_data": "package_10080"}],
        [{"text": "› 30 روز. 43200 جم", "callback_data": "package_43200"}],
        [{"text": "› 60 روز. 86400 جم", "callback_data": "package_86400"}],
        [{"text": "‹ بازگشت", "callback_data": "shop"}],
    ]}


async def balance_text(user_id: int):
    row = await db_user(str(user_id))
    balance = int(row["tron_balance"]) if row else 0
    if has_infinite_gems(row):
        return capability_page("موجودی", "جم باقی‌مانده حساب شما اینجاست.",
            [("موجودی", UNLIMITED_TRON_DISPLAY),
             ("زمان قابل استفاده", UNLIMITED_TRON_DISPLAY)],
            "موجودی جم شما نامحدود است."), balance_markup()
    minutes = max(0, balance)
    days, rem = divmod(minutes, 1440)
    hours, _ = divmod(rem, 60)

    if balance == 0:
        return capability_page("موجودی", "جم باقی‌مانده حساب شما اینجاست.",
            [("موجودی", "0 جم")],
            "موجودی شما تمام شده است. برای ادامه حساب را شارژ کنید."), balance_markup()

    warning = balance <= 144
    guide = (
        "موجودی شما رو به پایان است. برای جلوگیری از توقف سلف حساب خود را شارژ کنید."
        if warning else
        "هر 1 دقیقه فعالیت سلف 1 جم مصرف می‌کند."
    )
    return capability_page("موجودی", "جم باقی‌مانده حساب شما اینجاست.",
        [("موجودی", f"{balance:,} جم"),
         ("زمان قابل استفاده", f"{days} روز و {hours} ساعت")],
        guide), balance_markup()


async def consumption_history_text(user_id: int):
    if db_pool is None:
        return capability_page("تاریخچه مصرف", "مصرف جم حساب شما اینجاست.", [("وضعیت", "در دسترس نیست")], "کمی بعد دوباره تلاش کنید."), balance_markup()
    await ensure_admin_ledger_table()
    rows = await db_pool.fetch(
        """select amount, balance_after, created_at
           from salf1_balance_ledger
           where target_user_id = $1 and action = 'consumption'
           order by id desc limit 20""", user_id)
    total = sum(abs(int(row["amount"])) for row in rows)
    return capability_page("تاریخچه مصرف", "مصرف جم حساب شما اینجاست.",
        [("آخرین مصرف‌ها", f"{len(rows)} مورد"),
         ("مجموع مصرف", f"{total:,} جم"),
         ("مصرف سلف روشن", "1 جم در دقیقه")],
        "هر دقیقه فعالیت سلف 1 جم مصرف می‌کند."), balance_markup()


async def transactions_text(user_id: int):
    if db_pool is None:
        return capability_page("تراکنش‌ها", "شارژ و مصرف جم شما اینجاست.", [("وضعیت", "در دسترس نیست")], "کمی بعد دوباره تلاش کنید."), balance_markup()
    await ensure_admin_ledger_table()
    rows = await db_pool.fetch(
        """select amount, balance_after, action, created_at
           from salf1_balance_ledger
           where target_user_id = $1
           order by id desc limit 20""", user_id)
    if not rows:
        body = "هنوز تراکنشی ثبت نشده است."
    else:
        body = "\n".join(
            f"{int(row['amount']):,} جم {html.escape(str(row['action']))}"
            for row in rows[:10]
        )
    return capability_page("تراکنش‌ها", "شارژ و مصرف جم شما اینجاست.",
        [("تعداد تراکنش", len(rows))],
        "آخرین تراکنش‌های حساب شما در ادامه آمده است.",
        extra=body), balance_markup()


def manage_menu_markup(connected: bool = False, enabled: bool = False):
    keyboard = [
        [
            {"text": "اتصال حساب ›", "callback_data": "login"},
            {"text": "وضعیت حساب ›", "callback_data": "account_status"},
        ],
    ]

    keyboard.append([
        {"text": "› خاموش کردن سلف" if enabled else "› روشن کردن سلف",
         "callback_data": "disable" if enabled else "enable"},
        {"text": "› وضعیت سلف", "callback_data": "status"},
    ])
    if connected:
        keyboard.append([
            {"text": "قطع اتصال حساب ›", "callback_data": "disconnect"},
        ])

    keyboard.append([{"text": "‹ بازگشت", "callback_data": "home"}])
    return {"inline_keyboard": keyboard}


async def user_manage_markup(user_id: int):
    state = await reconcile_account_activation(str(user_id))
    return manage_menu_markup(bool(state.get("connected")),
                              bool(state.get("enabled")))


async def bot_api(method: str, payload: dict | None = None, timeout: int = 35):
    if not BOT_TOKEN or http_session is None:
        return None

    try:
        async with http_session.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
            json=payload or {},
            timeout=ClientTimeout(total=timeout),
        ) as response:
            data = await response.json()
            if not data.get("ok"):
                if method == "editMessageText" and is_message_not_modified(data):
                    return {**data, "ok": True, "not_modified": True}
                print(f"Bot API {method} failed: {data}")
            return data
    except Exception as exc:
        print(f"Bot API {method} error: {exc}")
        return None


def normalize_markup(markup: dict | None) -> dict | None:
    """One glass button system on every panel page.

    Labels are cleaned and formal names are shown. Back and close are
    blue. Enable and confirm are green. Disable and delete and cancel
    are red. Other choices stay neutral. A style already set in code
    is never overwritten.
    """
    if not markup:
        return markup
    cache_key = json.dumps(markup, ensure_ascii=False, sort_keys=True)
    cached = _markup_cache.get(cache_key)
    if cached is not None:
        return json.loads(json.dumps(cached))
    normalized = json.loads(json.dumps(markup))
    for row in normalized.get("inline_keyboard", []):
        for button in row:
            raw_label = str(button.get("text") or "").strip()
            if raw_label.endswith("›") and not raw_label.startswith(("›", "‹")):
                raw_label = "› " + raw_label[:-1].strip()
            label = clean_button_label(raw_label)
            core = label[2:].strip() if label[:1] in {"›", "‹"} else label
            if core in FORMAL_NAMES:
                arrow = label[:2] if label[:1] in {"›", "‹"} else "› "
                label = arrow + FORMAL_NAMES[core]
                core = FORMAL_NAMES[core]
            button["text"] = label
            if button.get("style"):
                continue
            if core.startswith(("بازگشت", "بستن")):
                button["style"] = "primary"
            elif core.startswith((
                "حذف داده", "غیرفعال", "لغو", "توقف", "قطع اتصال", "خاموش کردن",
            )):
                button["style"] = "danger"
            elif core.startswith((
                "فعال", "تأیید", "ذخیره", "شروع", "روشن کردن", "اتصال حساب",
                "باز کردن پنل ورود",
            )):
                button["style"] = "success"
    rows = normalized.get("inline_keyboard", [])
    # Balanced rows on every menu. Two neighbouring single buttons
    # share one row instead of each ballooning to full width. Long
    # labels and the main menu close button stay on their own row.
    paired_rows = []
    index = 0
    while index < len(rows):
        row = rows[index]
        nxt = rows[index + 1] if index + 1 < len(rows) else None
        def _pairable(candidate):
            if not candidate or len(candidate) != 1:
                return False
            label = str(candidate[0].get("text") or "")
            # Navigation keeps its own centred row. Pairing صفحه بعد
            # beside the last group name broke the page alignment.
            return (
                len(label) <= 24
                and not any(word in label for word in (
                    "بستن پنل", "بازگشت", "صفحه بعد", "صفحه قبل"))
            )
        if _pairable(row) and _pairable(nxt):
            paired_rows.append([row[0], nxt[0]])
            index += 2
        else:
            paired_rows.append(row)
            index += 1
    rows = paired_rows
    normalized["inline_keyboard"] = rows
    has_close = any("بستن پنل" in str(b.get("text") or "")
                    for row in rows for b in row)
    if not has_close:
        for row in rows:
            back = next((b for b in row
                         if "بازگشت" in str(b.get("text") or "")), None)
            if back is None:
                continue
            close = {"text": "› بستن پنل", "callback_data": "panel_close",
                     "style": "primary"}
            if len(row) < 3:
                # Close joins the back row itself so no button is left
                # alone ballooning to full width. Close renders left,
                # back stays right.
                row.insert(0, close)
            else:
                row.remove(back)
                rows.append([close, back])
            break
    for row in rows:
        labels = [str(button.get("text") or "") for button in row]
        if any("بازگشت" in x for x in labels) \
                and any("بستن پنل" in x for x in labels):
            row.sort(key=lambda b: 0 if "بستن پنل" in str(b.get("text") or "")
                     else 2 if str(b.get("text") or "").strip() == "‹ بازگشت"
                     else 1)
    if len(_markup_cache) > 256:
        _markup_cache.clear()
    _markup_cache[cache_key] = json.loads(json.dumps(normalized))
    return normalized


async def bot_send(chat_id: int, text: str, reply_markup: dict | None = None,
                   owner_id: int | None = None,
                   external_buttons: bool = True,
                   message_thread_id: int | None = None,
                   reply_to_message_id: int | None = None):
    if external_buttons:
        if reply_markup is None:
            reply_markup = extract_rich_buttons(text)
        text = strip_rich_buttons(text)
    rich_html = render_custom_emoji(rich_message_html(text))
    if owner_id is not None:
        rich_html = bind_rich_button_data(rich_html, int(owner_id))
    payload = {
        "chat_id": chat_id,
        "rich_message": {
            "html": rich_html,
            "is_rtl": True,
        },
        **({"reply_markup": normalize_markup(reply_markup)}
           if reply_markup else {}),
        **({"message_thread_id": int(message_thread_id)}
           if message_thread_id else {}),
        **({"reply_parameters": {"message_id": int(reply_to_message_id)}}
           if reply_to_message_id else {}),
    }
    result = await bot_api("sendRichMessage", payload, timeout=15)
    if isinstance(result, dict) and result.get("ok"):
        return result
    # Rich send is retried once. A panel never falls back to plain text.
    return await bot_api("sendRichMessage", payload, timeout=15)


async def ensure_panel_close_table():
    global _panel_close_table_ready
    if db_pool is None or _panel_close_table_ready:
        return
    await db_pool.execute(
        """
        create table if not exists salf1_panel_close_deletions (
            chat_id bigint not null,
            message_id bigint not null,
            delete_at timestamptz not null,
            primary key (chat_id, message_id)
        )
        """
    )
    _panel_close_table_ready = True


async def schedule_panel_close_delete(chat_id: int, message_id: int):
    """Delete the closed panel text after two minutes, across restarts."""
    if not chat_id or not message_id:
        return
    try:
        await ensure_panel_close_table()
        await db_pool.execute(
            """
            insert into salf1_panel_close_deletions (chat_id, message_id, delete_at)
            values ($1, $2, now() + interval '2 minutes')
            on conflict (chat_id, message_id)
            do update set delete_at = excluded.delete_at
            """,
            int(chat_id), int(message_id),
        )
    except Exception as exc:
        print(f"Panel close schedule failed: {type(exc).__name__}")


async def panel_close_delete_loop():
    while True:
        try:
            if db_pool is not None:
                await ensure_panel_close_table()
                rows = await db_pool.fetch(
                    """
                    delete from salf1_panel_close_deletions
                    where delete_at <= now()
                    returning chat_id, message_id
                    """
                )
                for row in rows:
                    await bot_api(
                        "deleteMessage",
                        {"chat_id": int(row["chat_id"]),
                         "message_id": int(row["message_id"])},
                        timeout=15,
                    )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"Panel close delete loop: {type(exc).__name__}")
        await asyncio.sleep(15)


async def schedule_message_delete(chat_id: int, message_id: int, delay_seconds: int = 60):
    """Delete a Telegram message after a short delay without blocking updates."""
    if not message_id:
        return
    try:
        await asyncio.sleep(max(1, int(delay_seconds)))
        await bot_api(
            "deleteMessage",
            {"chat_id": chat_id, "message_id": int(message_id)},
            timeout=15,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(
            f"Delayed message deletion error for chat={chat_id} "
            f"message={message_id}: {type(exc).__name__}: {exc}"
        )


def plain_panel_html(text: str) -> str:
    return plain_html_text(render_custom_emoji(clean_panel_text(text)))


def _edit_error_is_permanent(result) -> bool:
    if not isinstance(result, dict) or result.get("ok"):
        return False
    description = str(result.get("description") or "").lower()
    return any(marker in description for marker in (
        "message_id_invalid",
        "message to edit not found",
        "message can't be edited",
        "message can not be edited",
        "chat not found",
        "bot was blocked",
    ))


def _panel_edit_lock(key):
    if len(_panel_edit_locks) > 2048:
        for old_key in [k for k, lock in _panel_edit_locks.items()
                        if not lock.locked() and k != key]:
            _panel_edit_locks.pop(old_key, None)
    return _panel_edit_locks.setdefault(key, asyncio.Lock())


def _callback_is_stale() -> bool:
    sequence = _callback_sequence_context.get()
    if sequence is None:
        return False
    key, number = sequence
    return _callback_sequence.get(key, number) > number


async def _bot_edit_inline_locked(inline_message_id: str, owner_id: int,
                                  text: str,
                                  reply_markup: dict | None = None,
                                  external_buttons: bool = True):
    markup = reply_markup if reply_markup is not None else (
        extract_rich_buttons(text) if external_buttons else None)
    if external_buttons:
        text = strip_rich_buttons(text)
    markup = normalize_markup(markup)
    bound_markup = bind_markup(markup, owner_id) if markup else None
    rich_html = bind_rich_button_data(
        render_custom_emoji(rich_message_html(text)), owner_id
    )
    payload = {
        "inline_message_id": inline_message_id,
        "rich_message": {"html": rich_html, "is_rtl": True},
        **({"reply_markup": bound_markup} if bound_markup else {}),
    }
    result = await bot_api("editMessageText", payload, timeout=7)
    if isinstance(result, dict) and result.get("ok"):
        return result
    if _edit_error_is_permanent(result):
        return result
    if result is None:
        # Network timeout only. An explicit rich rejection goes
        # straight to the same page as HTML instead of repeating
        # the same rejected rich edit and freezing the button.
        result = await bot_api("editMessageText", payload, timeout=7)
        if isinstance(result, dict) and result.get("ok"):
            return result
        if _edit_error_is_permanent(result):
            return result
    payload = {
        "inline_message_id": inline_message_id,
        "text": plain_panel_html(text),
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
        **({"reply_markup": bound_markup} if bound_markup else {}),
    }
    return await bot_api("editMessageText", payload, timeout=7)


async def bot_edit_inline(inline_message_id: str, owner_id: int, text: str,
                          reply_markup: dict | None = None,
                          external_buttons: bool = True):
    """Edit the inline panel message in place, buttons owner-bound."""
    if _callback_is_stale():
        return {"ok": True, "stale": True}
    async with _panel_edit_lock(("inline", str(inline_message_id))):
        if _callback_is_stale():
            return {"ok": True, "stale": True}
        return await _bot_edit_inline_locked(
            inline_message_id, owner_id, text, reply_markup,
            external_buttons=external_buttons)


async def bot_edit(chat_id: int, message_id: int, text: str,
                   reply_markup: dict | None = None,
                   owner_id: int | None = None,
                   external_buttons: bool = True):
    _edit_started = time.monotonic()
    try:
        return await _bot_edit_timed(
            chat_id, message_id, text, reply_markup,
            owner_id=owner_id, external_buttons=external_buttons)
    finally:
        _edit_ms = int((time.monotonic() - _edit_started) * 1000)
        if _edit_ms > 1500:
            print(f"panel_edit_slow ms={_edit_ms}", flush=True)


async def _bot_edit_timed(chat_id: int, message_id: int, text: str,
                          reply_markup: dict | None = None,
                          owner_id: int | None = None,
                          external_buttons: bool = True):
    if _callback_is_stale():
        return {"ok": True, "stale": True}
    inline_context = _inline_panel_context.get()
    if inline_context:
        # An inline panel is edited by its inline message id even
        # when Telegram also carries a message object. Editing the
        # carried chat/message id is what produced MESSAGE_ID_INVALID
        # and dead-looking buttons in Saved Messages.
        inline_message_id, context_owner_id = inline_context
        async with _panel_edit_lock(("inline", str(inline_message_id))):
            if _callback_is_stale():
                return {"ok": True, "stale": True}
            return await _bot_edit_inline_locked(
                inline_message_id,
                int(owner_id) if owner_id is not None else context_owner_id,
                text, reply_markup, external_buttons=external_buttons
            )
    async with _panel_edit_lock((int(chat_id), int(message_id))):
        if _callback_is_stale():
            return {"ok": True, "stale": True}
        return await _bot_edit_locked(
            chat_id, message_id, text, reply_markup,
            owner_id=owner_id, external_buttons=external_buttons)


async def _bot_edit_locked(chat_id: int, message_id: int, text: str,
                           reply_markup: dict | None = None,
                           owner_id: int | None = None,
                           external_buttons: bool = True):
    # Bot API Rich Messages are edited with editMessageText and its
    # rich_message parameter. There is no editRichMessage endpoint.
    if external_buttons:
        if reply_markup is None:
            reply_markup = extract_rich_buttons(text)
        text = strip_rich_buttons(text)
    effective_owner = owner_id
    if effective_owner is None:
        effective_owner = _callback_owner_context.get()
    markup = normalize_markup(reply_markup)
    if markup and effective_owner is not None:
        markup = bind_markup(markup, int(effective_owner))
    rich_html = render_custom_emoji(rich_message_html(text))
    if effective_owner is not None:
        rich_html = bind_rich_button_data(rich_html, int(effective_owner))
    payload = {
        "chat_id": chat_id,
        "message_id": message_id,
        "rich_message": {
            "html": rich_html,
            "is_rtl": True,
        },
        **({"reply_markup": markup} if markup else {}),
    }
    result = await bot_api("editMessageText", payload, timeout=7)
    if isinstance(result, dict) and result.get("ok"):
        return result
    if _edit_error_is_permanent(result):
        return result
    if result is None:
        result = await bot_api("editMessageText", payload, timeout=7)
        if isinstance(result, dict) and result.get("ok"):
            return result
        if _edit_error_is_permanent(result):
            return result
    print(
        f"Rich Message edit failed: chat={chat_id} message={message_id} "
        f"editMessageText={result}"
    )
    # Last resort is the same page as Bot API HTML with the same
    # owner-bound glass buttons. A button must never stay frozen
    # because Telegram rejected one rich edit.
    fallback = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": plain_panel_html(text),
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
        **({"reply_markup": markup} if markup else {}),
    }
    return await bot_api("editMessageText", fallback, timeout=7)

async def bot_answer_callback(callback_id: str, text: str | None = None,
                              show_alert: bool = False):
    payload = {"callback_query_id": callback_id}
    if text:
        payload["text"] = clean_panel_text(text)
        payload["show_alert"] = bool(show_alert)
    return await bot_api("answerCallbackQuery", payload, timeout=5)


def trial_remaining_text(row) -> str:
    if not row:
        return "ثبت‌نام نشده"
    expires_at = row["trial_expires_at"]
    if expires_at is None:
        return "پس از ورود اکانت شروع می‌شود"
    remaining = expires_at - datetime.now(expires_at.tzinfo)
    total_minutes = max(0, int(remaining.total_seconds() // 60))
    if total_minutes <= 0:
        return "پایان‌یافته"
    hours, minutes = divmod(total_minutes, 60)
    if hours:
        return f"{hours} ساعت و {minutes} دقیقه"
    return f"{minutes} دقیقه"


async def mini_main_text(user_id: int, user_first_name: str | None = None):
    # The main menu is the panel: /start and the home callback show the
    # exact same screen as the «پنل» command.
    return await salf_panel_text(user_id)

async def _mini_manage_text_fresh(user_id: int):
    cached_row = await db_user_cached(str(user_id))
    await reconcile_account_activation(str(user_id))
    row = await db_user(str(user_id)) or cached_row
    health = account_health_cache.get(str(user_id)) or {
        "account_connected": bool(row and row["account_connected"]),
        "username": row["username"] if row and "username" in row.keys() else None,
    }
    _spawn_callback_task(
        account_health_snapshot(str(user_id), force=False))
    connected = bool(row and row["account_connected"])
    enabled = bool(row["salf_enabled"]) if row else False
    unlimited = bool(row and row["unlimited"]) or await is_owner_account(
        str(user_id), health.get("username"))
    balance = int(row["tron_balance"]) if row else 0
    if not connected:
        guide = "برای استفاده از سلف ابتدا حساب تلگرام خود را متصل کنید. کد ورود فقط در صفحه ورود امن وارد می‌شود."
    elif not enabled:
        guide = "حساب شما متصل است. برای شروع سلف را روشن کنید."
    else:
        guide = "سلف روشن است و آماده استفاده است."
    return capability_page(
        "مدیریت سلف", "اتصال حساب و روشن بودن سلف را مدیریت کنید.",
        [("حساب تلگرام", "متصل" if connected else "متصل نیست"),
         ("سلف", "روشن" if enabled else "خاموش"),
         ("طرح", "نامحدود" if unlimited else "رایگان"),
         ("موجودی", gem_balance_text(row, unlimited))], guide)



CLOCK_DEFAULTS = {
    "enabled": False,
    "timezone": "UTC",
    "city": "UTC",
    "format": "24_seconds",
    "digits": "latin",
    "separator": ":",
    "font": "simple",
    "destination_name": False,
    "destination_bio": False,
    "destination_last_name": False,
    "destination_profile": False,
    "name_template": "{BASE_NAME} | {TIME}",
    "bio_template": "{TIME}",
    "last_name_template": "{TIME}",
    "show_city": False,
    "show_timezone": False,
    "show_date": False,
    "show_day": False,
    "show_seconds": True,
    "schedule_enabled": False,
    "schedule_start": "00:00",
    "schedule_end": "23:59",
    "schedule_days": [0, 1, 2, 3, 4, 5, 6],
    "update_interval_seconds": 1,
    "smart_update": True,
    "retry": True,
    "queue": True,
    "rate_limit_guard": True,
    "logging": True,
    "debug": False,
    "cache": True,
    "custom_template": "",
    "profiles": [],
    "channels": [],
    "channel_clock": None,
}

CLOCK_FONT_NAMES = {
    "simple": "ساده",
    "bold": "Bold",
    "sans_bold": "سن ضخیم",
    "light": "Light",
    "monospace": "Monospace",
    "digital": "Digital",
    "elegant": "Elegant",
    "compact": "Compact",
    "minimal": "Minimal",
    "custom": "Custom",
}

CLOCK_FORMAT_NAMES = {
    "24": "24 ساعته",
    "12": "12 ساعته",
    "24_seconds": "24 ساعته + ثانیه",
    "12_seconds": "12 ساعته + ثانیه",
}

CLOCK_TIMEZONE_PRESETS = [
    ("Asia/Baku", "Baku"),
    ("Asia/Tehran", "Tehran"),
    ("Europe/Berlin", "Berlin"),
    ("Europe/London", "London"),
    ("America/New_York", "New York"),
    ("Asia/Tokyo", "Tokyo"),
    ("UTC", "UTC"),
]

CLOCK_DIGIT_NAMES = {
    "latin": "انگلیسی",
    "persian": "فارسی",
    "arabic": "عربی",
}

def _clock_json(value, fallback):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
            return decoded if isinstance(decoded, dict) else fallback
        except Exception:
            return fallback
    return fallback

def clock_default_config():
    config = json.loads(json.dumps(CLOCK_DEFAULTS))
    config["channel_clock"] = channel_clock_default_section()
    return config

async def init_clock_settings_table():
    if db_pool is None:
        return
    await db_pool.execute(
        """
        create table if not exists salf1_clock_settings (
            customer_id bigint primary key,
            config jsonb not null default '{}'::jsonb,
            base_profile jsonb not null default '{}'::jsonb,
            stats jsonb not null default '{}'::jsonb,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now()
        )
        """
    )

async def clock_record(user_id: int):
    if db_pool is None:
        return None
    return await db_pool.fetchrow(
        """
        select customer_id, config, base_profile, stats, created_at, updated_at
        from salf1_clock_settings
        where customer_id = $1
        """,
        int(user_id),
    )

async def clock_get_settings(user_id: int):
    cached = _panel_cache_get(_clock_settings_cache, int(user_id))
    if cached is not None:
        return json.loads(json.dumps(cached))
    defaults = clock_default_config()
    row = await clock_record(user_id)
    if not row:
        if db_pool is not None:
            await db_pool.execute(
                """
                insert into salf1_clock_settings (customer_id, config)
                values ($1, $2::jsonb)
                on conflict (customer_id) do nothing
                """,
                int(user_id),
                json.dumps(defaults, ensure_ascii=False),
            )
        return defaults
    stored = _clock_json(row["config"], {})
    defaults.update(stored)
    defaults["channel_clock"] = channel_clock_normalize_section(
        defaults.get("channel_clock"))
    defaults["channels"] = channel_clock_normalize(defaults.get("channels"))
    _panel_cache_put(
        _clock_settings_cache, int(user_id),
        json.loads(json.dumps(defaults, ensure_ascii=False)))
    return defaults

async def clock_save_settings(user_id: int, config: dict):
    _clock_settings_cache.pop(int(user_id), None)
    _active_loop_users_cache.pop("clock", None)
    invalidate_panel_cache(user_id)
    if db_pool is None:
        return
    clean = clock_default_config()
    clean.update(config or {})
    clean["channel_clock"] = channel_clock_normalize_section(
        clean.get("channel_clock"))
    clean["channels"] = channel_clock_normalize(clean.get("channels"))
    await db_pool.execute(
        """
        insert into salf1_clock_settings (customer_id, config)
        values ($1, $2::jsonb)
        on conflict (customer_id) do update set
            config = excluded.config,
            updated_at = now()
        """,
        int(user_id),
        json.dumps(clean, ensure_ascii=False),
    )

def _clock_digits(value: str, mode: str) -> str:
    maps = {
        "persian": str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"),
        "arabic": str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"),
        "latin": str.maketrans("0123456789", "0123456789"),
    }
    return str(value).translate(maps.get(mode, maps["latin"]))

def _clock_safe_timezone(value: str):
    try:
        return ZoneInfo(value)
    except Exception:
        return ZoneInfo("UTC")

def clock_format_time(now_utc: datetime, config: dict):
    local = now_utc.astimezone(_clock_safe_timezone(str(config.get("timezone") or "UTC")))
    fmt_key = str(config.get("format") or "24_seconds")
    if config.get("show_seconds") is False:
        if fmt_key == "24_seconds":
            fmt_key = "24"
        elif fmt_key == "12_seconds":
            fmt_key = "12"
    elif config.get("show_seconds") is True:
        if fmt_key == "24":
            fmt_key = "24_seconds"
        elif fmt_key == "12":
            fmt_key = "12_seconds"
    separator = str(config.get("separator") or ":")
    if fmt_key.startswith("12"):
        base = local.strftime("%I").lstrip("0") or "0"
        base += separator + local.strftime("%M")
        if fmt_key.endswith("seconds"):
            base += separator + local.strftime("%S")
        value = base if config.get("show_ampm") is False else f"{base} {local.strftime('%p')}"
    else:
        value = local.strftime("%H") + separator + local.strftime("%M")
        if fmt_key.endswith("seconds"):
            value += separator + local.strftime("%S")
    value = _clock_digits(value, str(config.get("digits") or "latin"))
    if str(config.get("digits") or "latin") == "latin":
        value = apply_clock_font(value, str(config.get("font") or "simple"))
    return value, local

def clock_render_value(template: str, now_utc: datetime, config: dict, base_name: str = ""):
    time_text, local = clock_format_time(now_utc, config)
    offset = local.strftime("%z")
    utc_offset = f"UTC{offset[:3]}:{offset[3:]}" if len(offset) == 5 else "UTC"
    values = {
        "{BASE_NAME}": base_name,
        "{HH}": local.strftime("%H"),
        "{MM}": local.strftime("%M"),
        "{SS}": local.strftime("%S"),
        "{TIME}": time_text,
        "{DATE}": local.strftime("%Y-%m-%d"),
        "{DAY}": local.strftime("%A"),
        "{CITY}": str(config.get("city") or config.get("timezone") or "UTC"),
        "{TZ}": str(config.get("timezone") or "UTC"),
        "{UTC}": utc_offset,
    }
    rendered = str(template or "{TIME}")
    for token, value in values.items():
        rendered = rendered.replace(token, value)

    if config.get("show_city") and "{CITY}" not in str(template):
        rendered += f" · {values['{CITY}']}"
    if config.get("show_timezone") and "{TZ}" not in str(template):
        rendered += f" · {values['{TZ}']}"
    if config.get("show_date") and "{DATE}" not in str(template):
        rendered += f" · {values['{DATE}']}"
    if config.get("show_day") and "{DAY}" not in str(template):
        rendered += f" · {values['{DAY}']}"
    return rendered[:70], local

def _clock_schedule_active(config: dict, local: datetime) -> bool:
    if not bool(config.get("schedule_enabled")):
        return True
    days = {int(x) for x in (config.get("schedule_days") or [])}
    if local.weekday() not in days:
        return False
    try:
        sp = str(config.get("schedule_start", "00:00")).split(":")
        ep = str(config.get("schedule_end", "23:59")).split(":")
        start = dt_time(int(sp[0]), int(sp[1]))
        end = dt_time(int(ep[0]), int(ep[1]))
    except Exception:
        return True
    current = local.time().replace(microsecond=0)
    if start <= end:
        return start <= current <= end
    return current >= start or current <= end

async def clock_base_profile(user_id: int, client):
    row = await clock_record(user_id)
    base = _clock_json(row["base_profile"], {}) if row else {}
    if base.get("first_name") is not None:
        return base
    me = await client.get_me()
    base = {
        "first_name": str(me.first_name or ""),
        "last_name": str(me.last_name or ""),
        "about": str(getattr(me, "about", "") or ""),
    }
    if db_pool is not None:
        await db_pool.execute(
            """
            insert into salf1_clock_settings (customer_id, base_profile)
            values ($1, $2::jsonb)
            on conflict (customer_id) do update set
                base_profile = excluded.base_profile,
                updated_at = now()
            """,
            int(user_id),
            json.dumps(base, ensure_ascii=False),
        )
    return base

async def clock_stats_update(user_id: int, key: str, amount: int = 1):
    if db_pool is None:
        return
    row = await clock_record(user_id)
    stats = _clock_json(row["stats"], {}) if row else {}
    stats[key] = int(stats.get(key, 0) or 0) + int(amount)
    await db_pool.execute(
        """
        insert into salf1_clock_settings (customer_id, stats)
        values ($1, $2::jsonb)
        on conflict (customer_id) do update set
            stats = excluded.stats,
            updated_at = now()
        """,
        int(user_id),
        json.dumps(stats, ensure_ascii=False),
    )

async def clock_apply_now(user_id: int, force: bool = False):
    config = await clock_get_settings(user_id)
    if bool(config.get("enabled")) and not clock_destination_keys(config):
        if config.get("logging"):
            print(f"Clock paused for {customer_key(str(user_id))}: destination_not_selected")
        return {"ok": False, "reason": "destination_missing"}
    client = clients.get(str(user_id))
    if client is None or not client.is_connected():
        if config.get("enabled") and config.get("logging"):
            print(f"Clock paused for {customer_key(str(user_id))}: client_offline")
        return {"ok": False, "reason": "client_offline"}
    try:
        if not await client.is_user_authorized():
            return {"ok": False, "reason": "unauthorized"}

        now_utc = datetime.now(timezone.utc)
        local = now_utc.astimezone(_clock_safe_timezone(str(config.get("timezone") or "UTC")))
        active = _clock_schedule_active(config, local)
        base = await clock_base_profile(user_id, client)

        if not bool(config.get("enabled")) or not active:
            first_name = str(base.get("first_name") or "")[:64]
            last_name = str(base.get("last_name") or "")[:64]
            about = str(base.get("about") or "")[:70]
        else:
            base_first = str(base.get("first_name") or "")
            first_name = base_first
            last_name = str(base.get("last_name") or "")
            about = str(base.get("about") or "")

            if config.get("destination_name"):
                first_name, _ = clock_render_value(
                    config.get("name_template") or "{BASE_NAME} | {TIME}",
                    now_utc,
                    config,
                    base_first,
                )
            if config.get("destination_last_name"):
                last_name, _ = clock_render_value(
                    config.get("last_name_template") or "{TIME}",
                    now_utc,
                    config,
                    str(base.get("last_name") or ""),
                )
            if config.get("destination_bio"):
                about, _ = clock_render_value(
                    config.get("bio_template") or "{TIME}",
                    now_utc,
                    config,
                    base_first,
                )

            first_name = first_name[:64]
            last_name = last_name[:64]
            about = about[:70]

        output = {"first_name": first_name, "last_name": last_name, "about": about}
        if not force and config.get("smart_update") and clock_last_outputs.get(str(user_id)) == output:
            return {"ok": True, "changed": False, "local": local}

        now_mono = time.monotonic()

        # The display clock can run at second-level granularity. The actual
        # Telegram profile request follows the configured interval and, when
        # Telegram returns FLOOD_WAIT, the returned server-side cooldown is
        # respected before the next attempt.
        requested_interval = max(
            1, int(config.get("update_interval_seconds") or 1)
        )

        if not force:
            next_allowed = clock_next_allowed.get(str(user_id), 0.0)
            if now_mono < next_allowed:
                await clock_stats_update(user_id, "skipped")
                return {
                    "ok": True,
                    "changed": False,
                    "rate_limited": True,
                    "local": local,
                }

        try:
            await client(
                functions.account.UpdateProfileRequest(
                    first_name=first_name,
                    last_name=last_name,
                    about=about,
                )
            )
        except FloodWaitError as exc:
            backoff = max(1, int(exc.seconds))
            clock_next_allowed[str(user_id)] = time.monotonic() + backoff
            if config.get("retry"):
                await clock_stats_update(user_id, "retry")
            await clock_stats_update(user_id, "failed")
            return {"ok": False, "reason": "flood_wait", "seconds": backoff}
        except Exception as exc:
            if config.get("retry"):
                clock_next_allowed[str(user_id)] = time.monotonic() + 5
                await clock_stats_update(user_id, "retry")
            await clock_stats_update(user_id, "failed")
            if config.get("logging"):
                print(f"Clock update failed for {user_id}: {type(exc).__name__}: {exc}")
            return {"ok": False, "reason": "update_failed"}

        clock_last_outputs[str(user_id)] = output

        # Keep the requested cadence. With a 1-second interval, the seconds
        # field advances continuously; larger intervals intentionally update
        # less often.
        clock_next_allowed[str(user_id)] = time.monotonic() + requested_interval
        await clock_stats_update(user_id, "success")
        return {"ok": True, "changed": True, "local": local}
    except Exception as exc:
        if config.get("logging"):
            print(f"Clock engine error for {user_id}: {type(exc).__name__}: {exc}")
        await clock_stats_update(user_id, "failed")
        return {"ok": False, "reason": "engine_error"}

async def clock_loop():
    """
    Run the clock engine on real wall-clock second boundaries instead of
    sleeping one second after each batch. This prevents drift: a minute-only
    clock is evaluated on the exact :00 boundary, while second-enabled clocks
    are evaluated once per second.
    """
    while True:
        cycle_started = time.perf_counter()
        try:
            if db_pool is not None:
                users = await _active_loop_users("clock", 
                    """
                    select c.customer_id
                    from salf1_clock_settings c
                    join salf1_bot_users u
                      on u.telegram_user_id = c.customer_id
                    where (
                        coalesce((c.config->>'enabled')::boolean, false) = true
                        or exists (
                            select 1
                            from jsonb_array_elements(
                                case when jsonb_typeof(c.config->'channels') = 'array'
                                     then c.config->'channels' else '[]'::jsonb end
                            ) ch
                            where coalesce((ch->>'enabled')::boolean, false) = true
                               or coalesce((ch->>'pending_restore')::boolean, false) = true
                               or coalesce((ch->>'pending_delete')::boolean, false) = true
                        )
                      )
                      and u.account_connected = true
                      and u.salf_enabled = true
                    """
                )

                # Process independent customer sessions concurrently so one
                # account/network response cannot shift all other clocks.
                if users:
                    results = await asyncio.gather(
                        *(clock_cycle(user_id) for user_id in users),
                        return_exceptions=True,
                    )
                    for result in results:
                        if isinstance(result, Exception):
                            print(
                                f"Clock customer cycle error: "
                                f"{type(result).__name__}: {result}"
                            )
        except Exception as exc:
            print(f"Clock loop error: {type(exc).__name__}: {exc}")

        # Re-align the next cycle to the next real UTC second boundary.
        # Unlike sleep(1), this does not accumulate the duration of the work
        # performed during the current cycle.
        elapsed = time.perf_counter() - cycle_started
        wall_fraction = time.time() % 1.0
        delay = (1.0 - wall_fraction) if wall_fraction > 0.01 else 0.01
        if elapsed >= 1.0:
            delay = 0.01
        await asyncio.sleep(delay)

# ---------------------------------------------------------------------------
# Channel clock: the existing clock (same font/format/timezone/digits via
# clock_format_time) in a broadcast channel title, beside the base title
# or as the whole title. Opt-in per channel from inside that channel;
# pure logic in channel_clock.py. Title edits: at most once per 60s and
# only when the rendered minute changed; FloodWait is respected.
# ---------------------------------------------------------------------------

def clock_channels(config: dict) -> list[dict]:
    return channel_clock_normalize((config or {}).get("channels"))


def clock_channel_section(config: dict) -> dict:
    return channel_clock_normalize_section((config or {}).get("channel_clock"))


def _channel_peer(entry: dict):
    if entry.get("access_hash") is not None:
        return tl_types.InputPeerChannel(
            int(entry["id"]), int(entry["access_hash"]))
    return tl_types.PeerChannel(int(entry["id"]))


async def _channel_entity(client, entry: dict):
    return await client.get_entity(_channel_peer(entry))


def cch_effective(config: dict, entry: dict | None = None) -> dict:
    return channel_clock_resolve(config, entry)


def cch_render(config: dict, entry: dict, now_utc=None,
               minute_offset: int = 0):
    """(title, effective, local) for one channel at a moment."""
    from datetime import timedelta as _td
    now = (now_utc or datetime.now(timezone.utc)) + _td(minutes=minute_offset)
    eff = cch_effective(config, entry)
    cfg = dict(config or {})
    for key in ("timezone", "city", "format", "digits", "separator",
                "font", "show_city", "show_timezone", "show_date",
                "show_day"):
        if eff.get(key) is not None:
            cfg[key] = eff[key]
    cfg["show_ampm"] = bool(eff.get("show_ampm", True))
    time_text, local = clock_format_time(
        now, channel_clock_minute_config(cfg))
    mode = eff.get("mode") or CHANNEL_CLOCK_BESIDE
    base = str(entry.get("base_title") or "")
    if mode == CHANNEL_CLOCK_BESIDE and not base:
        mode = CHANNEL_CLOCK_ONLY
    template = (eff.get("template_only") if mode == CHANNEL_CLOCK_ONLY
                else eff.get("template_beside")) or "{TIME}"
    ok, _err = channel_clock_validate_template(template, mode)
    if not ok:
        template = ("{TIME}" if mode == CHANNEL_CLOCK_ONLY else
                    channel_clock_generated_template(
                        eff.get("position") or "after",
                        eff.get("name_separator") or "|",
                        bool(eff.get("separator_spaces", True))))
    offset = local.strftime("%z")
    values = {
        "{BASE_NAME}": base,
        "{TIME}": time_text,
        "{HH}": local.strftime("%H"),
        "{MM}": local.strftime("%M"),
        "{DATE}": local.strftime("%Y-%m-%d"),
        "{DAY}": local.strftime("%A"),
        "{CITY}": str(cfg.get("city") or cfg.get("timezone") or "UTC"),
        "{TZ}": str(cfg.get("timezone") or "UTC"),
        "{UTC}": f"UTC{offset[:3]}:{offset[3:]}" if len(offset) == 5 else "UTC",
    }
    extras = []
    if cfg.get("show_day") and "{DAY}" not in template:
        extras.append(values["{DAY}"])
    if cfg.get("show_date") and "{DATE}" not in template:
        extras.append(values["{DATE}"])
    if cfg.get("show_city") and "{CITY}" not in template:
        extras.append(values["{CITY}"])
    if cfg.get("show_timezone") and "{TZ}" not in template:
        extras.append(values["{TZ}"])
    if extras:
        values["{TIME}"] = time_text + " · " + " · ".join(extras)
    title = channel_clock_render_template(template, values, base)
    if not channel_clock_schedule_active(eff, local):
        title = base
    return title, eff, local


async def clock_channel_edit(user_id: int, client, entry: dict,
                             title: str, force: bool = False,
                             check_external: bool = True,
                             effective: dict | None = None) -> dict:
    """One cadence/FloodWait-guarded channel title edit."""
    key = f"{int(user_id)}:{int(entry['id'])}"
    state = clock_channel_last.get(key) or {}
    last_title = state.get("title") or entry.get("last_title") or None
    verdict = channel_clock_due(
        last_title, state.get("at"),
        clock_channel_next.get(key, 0.0), title, time.monotonic(),
        force=force, now_epoch=time.time())
    if verdict != "apply":
        return {"ok": True, "changed": False, "reason": verdict}
    external = {}

    async def _edit(new_title: str):
        entity = await _channel_entity(client, entry)
        current = str(getattr(entity, "title", "") or "")
        if current == new_title:
            return
        if not can_edit_channel(entity):
            raise PermissionError("channel_admin_required")
        base = str(entry.get("base_title") or "")
        eff = effective or {}
        if (check_external and entry.get("enabled")
                and entry.get("last_title")
                and not channel_clock_is_own_title(
                    current, entry["last_title"], new_title, base,
                    mode=eff.get("mode") or entry.get("mode"),
                    template_only=eff.get("template_only"))):
            external["title"] = current
            raise RuntimeError("external_title_change")
        updates = await client(functions.channels.EditTitleRequest(
            channel=entity, title=new_title))
        # Telegram posts a «channel name changed» service message for
        # every clock edit; delete it so the channel stays clean.
        # Only the rename we just made (matching title) is removed,
        # and a delete failure never breaks the clock itself.
        # Only the rename message carried by the edit result is
        # deleted. A get_messages fallback after every minute edit
        # adds a Telegram request per channel per minute and feeds
        # the very FloodWait that makes the clock fall behind.
        service_ids = channel_clock_rename_service_ids(updates, new_title)
        if service_ids:
            try:
                await client.delete_messages(entity, service_ids)
            except Exception as exc:
                print(f"Channel clock rename-message delete failed: "
                      f"{type(exc).__name__}: {exc}", flush=True)

    attempt_started = time.monotonic()
    result = await channel_clock_apply_title(_edit, title)
    now_mono = time.monotonic()
    if external:
        result = {"ok": False, "reason": "external_change",
                  "external_title": external["title"]}
    if result.get("ok"):
        # Cadence counts from the request start, not from completion:
        # entity lookup, the edit itself and rename-message cleanup
        # otherwise drift the phase later every minute.
        clock_channel_last[key] = {"title": title, "at": attempt_started}
        clock_channel_next.pop(key, None)
        result["changed"] = True
    elif result.get("reason") == "flood_wait":
        clock_channel_next[key] = now_mono + int(result.get("seconds") or 60) + 2
        print(f"Channel clock FloodWait for {customer_key(str(user_id))}: "
              f"{int(result.get('seconds') or 0)}s", flush=True)
    elif result.get("reason") == "external_change":
        clock_channel_next[key] = now_mono + 60
    else:
        clock_channel_next[key] = now_mono + 60
        print(f"Channel clock edit failed for {customer_key(str(user_id))}: "
              f"{result.get('error')}", flush=True)
    return result


async def clock_channels_apply(user_id: int, force: bool = False,
                               only_id: int | None = None,
                               config: dict | None = None) -> dict:
    """Apply enabled channel clocks + pending restores/deletes."""
    if config is None:
        config = await clock_get_settings(user_id)
    section = clock_channel_section(config)
    all_entries = clock_channels(config)
    entries = [e for e in all_entries
               if (e.get("enabled") or e.get("pending_restore")
                   or e.get("pending_delete"))
               and (only_id is None or int(e["id"]) == int(only_id))]
    if not entries:
        return {"ok": True, "changed": False}
    client = clients.get(str(user_id))
    if client is None or not client.is_connected():
        return {"ok": False, "reason": "client_offline"}
    changed = False
    dirty = False
    removed_ids = set()

    async def _one(entry):
        nonlocal changed, dirty
        restoring = bool(entry.get("pending_restore")
                         or entry.get("pending_delete")) \
            and not entry.get("enabled")
        if restoring:
            title = str(entry.get("base_title") or "")
            local = datetime.now(timezone.utc)
            if not title:
                if entry.get("pending_delete"):
                    removed_ids.add(int(entry["id"]))
                entry["pending_restore"] = False
                entry["pending_delete"] = False
                dirty = True
                return
        else:
            title, _eff, local = cch_render(config, entry)
            if not title:
                return
        result = await clock_channel_edit(
            user_id, client, entry, title, force=force,
            check_external=not restoring,
            effective=None if restoring else _eff)
        stamp = local.strftime("%Y-%m-%d %H:%M")
        stats = channel_clock_normalize_stats(entry.get("stats"))
        section_stats = channel_clock_normalize_stats(section.get("stats"))
        if result.get("changed"):
            changed = True
            entry["last_title"] = title
            entry["external_title"] = ""
            stats = channel_clock_bump_stats(stats, "success")
            section_stats = channel_clock_bump_stats(section_stats, "success")
            stats["last_success"] = stamp
            section_stats["last_success"] = stamp
            if entry.get("last_error"):
                entry["last_error"] = ""
            if restoring:
                entry["pending_restore"] = False
                if entry.get("pending_delete"):
                    entry["pending_delete"] = False
                    removed_ids.add(int(entry["id"]))
            dirty = True
        elif result.get("reason") == "unchanged":
            key = f"{int(user_id)}:{int(entry['id'])}"
            if clock_channel_last.get(key, {}).get("skipped_title") != title:
                clock_channel_last.setdefault(key, {})["skipped_title"] = title
                stats = channel_clock_bump_stats(stats, "skipped")
                section_stats = channel_clock_bump_stats(
                    section_stats, "skipped")
                dirty = True
        elif not result.get("ok"):
            reason = result.get("reason")
            if reason == "flood_wait":
                error = "محدودیت موقت تلگرام"
                stats = channel_clock_bump_stats(stats, "flood")
                section_stats = channel_clock_bump_stats(section_stats, "flood")
            elif reason == "external_change":
                error = "اسم کانال بیرون از سلف تغییر کرده است"
                entry["external_title"] = str(
                    result.get("external_title") or "")[:255]
            elif reason == "no_access":
                error = "دسترسی تغییر اطلاعات کانال وجود ندارد"
            else:
                error = "تلگرام تغییر عنوان را نپذیرفت"
            stats = channel_clock_bump_stats(stats, "failed")
            section_stats = channel_clock_bump_stats(section_stats, "failed")
            if section.get("retry", True):
                stats = channel_clock_bump_stats(stats, "retry")
                section_stats = channel_clock_bump_stats(section_stats, "retry")
            stats["last_error"] = error
            stats["last_error_at"] = stamp
            section_stats["last_error"] = error
            section_stats["last_error_at"] = stamp
            entry["last_error"] = error
            dirty = True
        entry["stats"] = stats
        section["stats"] = section_stats

    if section.get("queue", True):
        for entry in entries:
            try:
                await _one(entry)
            except Exception as exc:
                print(f"Channel clock error for "
                      f"{customer_key(str(user_id))}: "
                      f"{type(exc).__name__}: {exc}", flush=True)
    else:
        results = await asyncio.gather(
            *(_one(entry) for entry in entries), return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                print(f"Channel clock error for "
                      f"{customer_key(str(user_id))}: "
                      f"{type(result).__name__}: {result}", flush=True)
    if dirty:
        by_id = {int(e["id"]): e for e in entries}
        config["channels"] = channel_clock_normalize([
            by_id.get(int(e["id"]), e) for e in all_entries
            if int(e["id"]) not in removed_ids])
        config["channel_clock"] = section
        await clock_save_settings(user_id, config)
    return {"ok": True, "changed": changed}


async def clock_cycle(user_id: int):
    """One clock-loop cycle: channel clock first, then profile clock.

    The channel title is minute-granular and must edit inside the
    first seconds of the minute; a profile-clock request (or a second
    settings read) ahead of it could push it out of that window and
    re-anchor it late.  The already-read config is reused.
    """
    config = await clock_get_settings(user_id)
    if any(e.get("enabled") or e.get("pending_restore")
           or e.get("pending_delete") for e in clock_channels(config)):
        await clock_channels_apply(user_id, config=config)
    if config.get("enabled"):
        await clock_apply_now(user_id)


async def cch_discover_channels(user_id: int, config: dict | None = None,
                                  force: bool = False) -> dict:
    """Detect editable broadcast channels from the account dialogs.

    Channels used to appear only after an in-channel command, so the
    panel showed «هنوز کانالی ثبت نشده است» even for the owner's own
    channels. Discovery registers creator / change-info-admin
    broadcast channels as *disabled* entries (never auto-enabled);
    existing settings are preserved. Cached for 60s per user so
    panel buttons never lock behind a dialog scan.
    """
    if config is None:
        config = await clock_get_settings(user_id)
    client = clients.get(str(user_id))
    if client is None or not client.is_connected():
        return config
    now = time.monotonic()
    if not force and now - clock_channel_discovered_at.get(
            str(user_id), 0.0) < 60:
        return config
    clock_channel_discovered_at[str(user_id)] = now
    discovered = []
    try:
        async for dialog in client.iter_dialogs():
            entry = discovered_channel_entry(getattr(dialog, "entity", None))
            if entry is not None:
                discovered.append(entry)
    except Exception as exc:
        print(f"Channel clock discovery failed for "
              f"{customer_key(str(user_id))}: {type(exc).__name__}: {exc}",
              flush=True)
        return config
    merged = merge_discovered_channels(clock_channels(config), discovered)
    if merged != clock_channels(config):
        config["channels"] = merged
        await clock_save_settings(user_id, config)
    return config


async def clock_channel_set(user_id: int, entity, action: str) -> str:
    """Enable/mode/position/off/status/preview/apply/delete one channel.

    Setting is saved synchronously; the title edit itself runs in the
    background so panel buttons and commands never lock on Telegram.
    """
    if not is_broadcast_channel(entity):
        return "ساعت کانال فقط داخل کانال پخش انجام می‌شود."
    channel_id = int(getattr(entity, "id", 0) or 0)
    config = await clock_get_settings(user_id)
    channels = clock_channels(config)
    entry = channel_clock_find(channels, channel_id)
    mode_name = {CHANNEL_CLOCK_BESIDE: "کنار اسم کانال",
                 CHANNEL_CLOCK_ONLY: "فقط ساعت"}

    if action == "status":
        if entry is None or not entry.get("enabled"):
            return "ساعت این کانال خاموش است."
        title, eff, _local = cch_render(config, entry)
        text = (f"ساعت این کانال فعال است.\n"
                f"حالت : {mode_name.get(eff.get('mode'), '')}\n"
                f"اسم اصلی کانال : {entry.get('base_title') or '-'}\n"
                f"عنوان ساخته‌شده : {title}")
        if entry.get("last_error"):
            text += f"\nآخرین خطا : {entry['last_error']}"
        return text

    if action == "preview":
        if entry is None:
            entry = {"id": channel_id,
                     "base_title": strip_clock_suffix(
                         str(getattr(entity, "title", "") or "")),
                     "mode": CHANNEL_CLOCK_BESIDE, "enabled": False}
        title, _eff, _local = cch_render(config, entry)
        return (f"پیش‌نمایش ساعت کانال\nعنوان ساخته‌شده : {title}\n"
                "پیش‌نمایش تغییری روی کانال ایجاد نکرد.")

    if action == "delete":
        if entry is None:
            return "این کانال در ساعت کانال ثبت نشده است."
        entry["delete_requested"] = True
        config["channels"] = channel_clock_upsert(channels, entry)
        await clock_save_settings(user_id, config)
        return ("حذف از ساعت کانال در پنل نیازمند تأیید است. "
                "پنل ← ساعت ← ساعت کانال ← کانال‌ها را باز کنید.")

    if action == "off":
        if entry is None or not entry.get("enabled"):
            return "ساعت این کانال از قبل خاموش است."
        entry["enabled"] = False
        entry["pending_restore"] = bool(entry.get("base_title"))
        config["channels"] = channel_clock_upsert(channels, entry)
        await clock_save_settings(user_id, config)
        if entry["pending_restore"]:
            _spawn_callback_task(clock_channels_apply(user_id, force=True))
            return "ساعت کانال خاموش شد و اسم اصلی کانال برمی‌گردد."
        return ("ساعت کانال خاموش شد. اسم اصلی کانال ذخیره نشده بود، "
                "پس عنوان فعلی دست نخورد.")

    if action == "apply":
        if entry is None or not entry.get("enabled"):
            return "ساعت این کانال خاموش است."
        _spawn_callback_task(clock_channels_apply(
            user_id, force=True, only_id=channel_id))
        return "اعمال فوری ساعت کانال شروع شد."

    # Enable / switch mode / position: creator or change-info admin only.
    if not can_edit_channel(entity):
        return ("ساعت کانال فعال نشد. برای تغییر عنوان کانال باید "
                "سازنده کانال باشید یا دسترسی «تغییر اطلاعات کانال» "
                "داشته باشید.")
    if entry is None:
        entry = {"id": channel_id, "base_title": "",
                 "mode": CHANNEL_CLOCK_BESIDE, "enabled": False,
                 "pending_restore": False, "last_error": ""}
    if not entry.get("base_title"):
        entry["base_title"] = strip_clock_suffix(
            str(getattr(entity, "title", "") or ""))
    if action in (CHANNEL_CLOCK_BESIDE, CHANNEL_CLOCK_ONLY) \
            and not entry.get("base_title") \
            and action == CHANNEL_CLOCK_BESIDE:
        return ("ساعت کانال فعال نشد. اسم اصلی کانال معلوم نیست؛ "
                "اول اسم کانال را درست کنید یا «ساعت کانال فقط ساعت» "
                "را بنویسید.")
    access_hash = getattr(entity, "access_hash", None)
    if access_hash is not None:
        entry["access_hash"] = int(access_hash)
    if action in ("before", "after"):
        entry["position"] = action
        if not entry.get("enabled"):
            entry["mode"] = CHANNEL_CLOCK_BESIDE
    else:
        entry["mode"] = action
    entry["enabled"] = True
    entry["pending_restore"] = False
    entry["pending_delete"] = False
    entry["last_error"] = ""
    config["channels"] = channel_clock_upsert(channels, entry)
    await clock_save_settings(user_id, config)
    _spawn_callback_task(clock_channels_apply(user_id, force=True))
    title, eff, _local = cch_render(config, entry)
    return (f"ساعت کانال فعال شد.\n"
            f"حالت : {mode_name[eff.get('mode') or CHANNEL_CLOCK_BESIDE]}\n"
            f"عنوان : {title}\n"
            "عنوان کانال حداکثر هر 60 ثانیه با دقیقه جدید به‌روز می‌شود.")


async def handle_channel_clock_command(event, customer_id: str,
                                       text: str) -> bool:
    """Owner-only «ساعت کانال ...» inside the channel itself."""
    if not getattr(event, "out", False):
        return False
    action = parse_channel_clock_command(text)
    if action is None:
        return False
    sender_id = getattr(event, "sender_id", None)
    if sender_id is not None and int(sender_id) != int(customer_id):
        return False
    client = getattr(event, "client", None) or clients.get(str(customer_id))
    if client is None:
        return True
    chat_id = int(getattr(event, "chat_id", 0) or 0)
    command_id = int(getattr(getattr(event, "message", None), "id", 0) or 0)
    entity = getattr(event, "chat", None)
    if entity is None or not is_broadcast_channel(entity) \
            or not getattr(entity, "title", None):
        # event.chat can be a minimal peer without broadcast/title/
        # admin rights; resolve the full channel entity instead.
        try:
            resolved = await client.get_entity(chat_id)
        except Exception:
            resolved = None
        if resolved is not None and is_broadcast_channel(resolved):
            entity = resolved
    if entity is None or not is_broadcast_channel(entity):
        note = "ساعت کانال فقط داخل کانال پخش انجام می‌شود."
    else:
        try:
            note = await clock_channel_set(int(customer_id), entity, action)
        except Exception as exc:
            print(f"Channel clock command failed for "
                  f"{customer_key(customer_id)}: {type(exc).__name__}: {exc}",
                  flush=True)
            note = "ساعت کانال انجام نشد. وضعیت اتصال سلف را بررسی کنید."
    try:
        await client.edit_message(entity or chat_id, command_id, note)
    except Exception:
        pass
    return True


# --- Channel clock centre panel (design: docs/channel-clock-design.md) ---

CCH_PAGES = ("status", "list", "mode", "tz", "fmt", "font", "app", "tpl",
             "sched", "eng", "prev", "stats", "prof", "adv")
CCH_DAY_NAMES = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه",
                 "شنبه", "یکشنبه")


def _cch_btn(text, data):
    return {"text": text, "callback_data": data}


def _cch_scope_entry(config, scope):
    channels = clock_channels(config)
    if scope is None or not (0 <= int(scope) < len(channels)):
        return None
    return channels[int(scope)]


def _cch_target(config, scope, create_custom=False):
    """Settings dict to write for a scope (section or channel custom)."""
    if scope is None:
        section = clock_channel_section(config)
        config["channel_clock"] = section
        return section
    entry = _cch_scope_entry(config, scope)
    if entry is None:
        return None
    if create_custom:
        entry["custom_enabled"] = True
    custom = dict(entry.get("custom") or {})
    entry["custom"] = custom
    channels = clock_channels(config)
    channels[int(scope)] = entry
    config["channels"] = channels
    return custom


def _cch_save_channels(config, channels):
    config["channels"] = channel_clock_normalize(channels)


async def _cch_persist(user_id, config, apply=True):
    await clock_save_settings(user_id, config)
    if apply:
        _spawn_callback_task(clock_channels_apply(user_id, force=True))


def _cch_channel_label(entry, channels):
    name = str(entry.get("base_title") or "کانال")
    if sum(1 for c in channels
           if str(c.get("base_title") or "") == name) > 1:
        name = f"{name} ({str(entry['id'])[-4:]})"
    return name


def cch_main_text(config):
    section = clock_channel_section(config)
    channels = clock_channels(config)
    active = sum(1 for c in channels if c.get("enabled"))
    sample = channels[0] if channels else {
        "id": 0, "base_title": "فروهر", "mode": section.get("mode")}
    _title, eff, local = cch_render(config, sample)
    cfg = dict(config)
    for key in ("timezone", "city", "format", "digits", "separator", "font"):
        if eff.get(key) is not None:
            cfg[key] = eff[key]
    time_text, _ = clock_format_time(
        datetime.now(timezone.utc), channel_clock_minute_config(cfg))
    lines = []
    for entry in channels[:10]:
        mode = "فقط ساعت" if entry.get("mode") == CHANNEL_CLOCK_ONLY \
            else "کنار اسم کانال"
        state = "روشن" if entry.get("enabled") else "خاموش"
        line = (f"{html.escape(_cch_channel_label(entry, channels))} : "
                f"{state} {mode}")
        if entry.get("last_error"):
            line += f" {html.escape(str(entry['last_error']))}"
        lines.append(line)
    channel_text = "\n".join(lines) if lines else (
        "کانال قابل ویرایشی پیدا نشد. سلف باید متصل باشد و در کانال "
        "سازنده باشید یا دسترسی «تغییر اطلاعات کانال» داشته باشید.")
    return capability_page(
        "ساعت کانال",
        "ساعت را در اسم کانال نشان می‌دهد.",
        [("ساعت کانال", "روشن" if active else "خاموش"),
         ("کانال ثبت‌شده", len(channels)),
         ("کانال روشن", active),
         ("زمان محلی", html.escape(time_text)),
         ("فونت", CLOCK_FONT_NAMES.get(str(cfg.get("font")), "ساده")),
         ("منطقه زمانی", html.escape(str(cfg.get("timezone") or "UTC")))],
        "کانال را انتخاب کنید و ساعت همان کانال را روشن کنید. داخل کانال هم می‌توانید بنویسید ساعت کانال روشن.",
        extra=channel_text)


def cch_main_markup(config):
    channels = clock_channels(config)
    active = any(c.get("enabled") for c in channels)
    return {"inline_keyboard": [
        [_cch_btn("› وضعیت ساعت کانال", "cch:page:status:g"),
         _cch_btn("› کانال‌ها", "cch:page:list:0")],
        [_cch_btn("› حالت نمایش", "cch:page:mode:g"),
         _cch_btn("› منطقه زمانی", "cch:page:tz:g")],
        [_cch_btn("› قالب ساعت", "cch:page:fmt:g"),
         _cch_btn("› فونت ساعت", "cch:page:font:g")],
        [_cch_btn("› ظاهر و فرمت", "cch:page:app:g"),
         _cch_btn("› قالب متن ساعت", "cch:page:tpl:g")],
        [_cch_btn("› زمان‌بندی", "cch:page:sched:g"),
         _cch_btn("› فاصله بروزرسانی", "cch:page:eng:g")],
        [_cch_btn("› پیش‌نمایش", "cch:page:prev:g"),
         _cch_btn("› آمار و گزارش", "cch:page:stats:g")],
        [_cch_btn("› پروفایل‌های ساعت کانال", "cch:page:prof:g"),
         _cch_btn("› تنظیمات پیشرفته", "cch:page:adv:g")],
        [_cch_btn("› خاموش‌کردن همه" if active else "› فعال‌سازی همه",
                  "cch:act:toggle_all:g")],
        [_cch_btn("› بستن پنل", "cch:close"),
         _cch_btn("‹ بازگشت", "clock")],
    ]}


async def _cch_page_text_inner(user_id, page, scope):
    config = await clock_get_settings(user_id)
    section = clock_channel_section(config)
    channels = clock_channels(config)
    entry = _cch_scope_entry(config, scope)
    eff = cch_effective(config, entry)
    sample = entry or (channels[0] if channels else {
        "id": 0, "base_title": "فروهر", "mode": section.get("mode")})
    title, _e, local = cch_render(config, sample)
    next_title, _e2, _l2 = cch_render(config, sample, minute_offset=1)
    scope_name = ("همه کانال‌ها" if scope is None else
                  _cch_channel_label(entry, channels) if entry else "کانال")
    head = ("<b>Sᴀʟғ1 · ساعت کانال</b>\n\nساعت را در اسم کانال نشان می‌دهد.\n\n[[RICH_DIVIDER]]\n\n" f"محدوده : {html.escape(scope_name)}\n")
    if page == "status":
        client = clients.get(str(user_id))
        connected = bool(client and client.is_connected())
        try:
            account_row = await db_user(str(user_id))
            salf_enabled = bool(account_row and account_row["salf_enabled"])
        except Exception:
            salf_enabled = False
        stats = channel_clock_normalize_stats(section.get("stats"))
        blockers = []
        if not connected:
            blockers.append("نشست تلگرام متصل نیست.")
        if not channels:
            blockers.append("کانالی ثبت نشده است.")
        if any(c.get("last_error") for c in channels):
            blockers.append("یک یا چند کانال خطا دارد.")
        return head + f"""
کانال ثبت‌شده : {len(channels)}
کانال فعال : {sum(1 for c in channels if c.get('enabled'))}
کانال خاموش : {sum(1 for c in channels if not c.get('enabled'))}
کانال خطادار : {sum(1 for c in channels if c.get('last_error'))}
اتصال حساب : {"متصل" if connected else "قطع"}
سرویس سلف : {"فعال" if salf_enabled else "خاموش"}
زمان محلی : {local.strftime('%H:%M')}
منطقه زمانی : {html.escape(str(eff.get('timezone') or 'UTC'))}
آخرین بروزرسانی موفق : {html.escape(stats['last_success'] or '-')}
علت آماده نبودن : {html.escape(' '.join(blockers) or 'ندارد')}"""
    if page == "list":
        if not channels:
            return head + "\nهنوز کانالی ثبت نشده است.\n\nداخل کانال خودتان «ساعت کانال کنار اسم» یا «ساعت کانال فقط ساعت» را بنویسید."
        lines = []
        page_no = int(scope or 0)
        pages = max(1, (len(channels) + 5) // 6)
        page_no = max(0, min(page_no, pages - 1))
        lines.append(
            f"صفحه : {page_no + 1} از {pages}")
        lines.append(f"تعداد کانال : {len(channels)}")
        lines.append(
            f"نمایش این صفحه : {page_no * 6 + 1} تا "
            f"{min(len(channels), page_no * 6 + 6)} از {len(channels)}")
        for idx, item in enumerate(
                channels[page_no * 6:page_no * 6 + 6],
                page_no * 6):
            mode = "فقط ساعت" if item.get("mode") == CHANNEL_CLOCK_ONLY \
                else "کنار اسم کانال"
            lines.append(
                f"{idx + 1}. {html.escape(_cch_channel_label(item, channels))}"
                f" : {'فعال' if item.get('enabled') else 'خاموش'} · {mode}")
        return head + "\n" + "\n".join(lines) + \
            "\n\nکانال را انتخاب کنید تا تنظیم همان کانال باز شود."
    if page == "chan" and entry is not None:
        stats = channel_clock_normalize_stats(entry.get("stats"))
        current = entry.get("last_title") or title
        return head + f"""
کانال : {html.escape(_cch_channel_label(entry, channels))}
وضعیت : {"فعال" if entry.get('enabled') else "خاموش"}
حالت : {"فقط ساعت" if eff.get('mode') == CHANNEL_CLOCK_ONLY else "کنار اسم کانال"}
جای ساعت : {"قبل از اسم" if eff.get('position') == 'before' else "بعد از اسم"}
تنظیم : {"جدا برای همین کانال" if entry.get('custom_enabled') else "ساعت پروفایل"}
عنوان فعلی : {html.escape(str(current))}
اسم اصلی : {html.escape(str(entry.get('base_title') or '-'))}
آخرین بروزرسانی : {html.escape(stats['last_success'] or '-')}
خطای آخر : {html.escape(str(entry.get('last_error') or 'ندارد'))}""" + (
            "\n\nاسم کانال بیرون از سلف تغییر کرده است : "
            + html.escape(str(entry.get("external_title")))
            if entry.get("external_title") else "") + (
            "\n\nحذف از ساعت کانال درخواست شده و نیازمند تأیید است."
            if entry.get("delete_requested") else "")
    if page == "mode":
        return head + f"""
حالت : {"فقط ساعت" if eff.get('mode') == CHANNEL_CLOCK_ONLY else "کنار اسم کانال"}
جای ساعت : {"قبل از اسم" if eff.get('position') == 'before' else "بعد از اسم"}
جداکننده : {html.escape(repr(eff.get('name_separator') or '|'))}
فاصله دو طرف جداکننده : {"فعال" if eff.get('separator_spaces', True) else "خاموش"}
پیش‌نمایش : {html.escape(title)}"""
    if page == "tz":
        return head + f"""
منطقه زمانی : {html.escape(str(eff.get('timezone') or 'UTC'))}
شهر : {html.escape(str(eff.get('city') or eff.get('timezone') or 'UTC'))}
زمان محلی : {local.strftime('%H:%M')}
منبع تنظیم : {"تنظیم جدا" if entry and entry.get('custom_enabled') else "ساعت پروفایل" if section.get('timezone') is None and scope is None else "ساعت کانال"}"""
    if page == "fmt":
        return head + f"""
قالب : {"12 ساعته" if str(eff.get('format') or '').startswith('12') else "24 ساعته"}
اعداد : {CLOCK_DIGIT_NAMES.get(str(eff.get('digits')), 'انگلیسی')}
جداکننده ساعت و دقیقه : {html.escape(str(eff.get('separator') or ':'))}
نشان صبح و عصر : {"روشن" if eff.get('show_ampm', True) else "خاموش"}
پیش‌نمایش : {html.escape(title)}

ثانیه در عنوان کانال نمایش داده نمی‌شود، چون تغییر عنوان کانال محدودیت سخت دارد و بروزرسانی ثانیه‌ای محدودیت تلگرام می‌سازد."""
    if page == "font":
        return head + f"""
فونت فعلی : {CLOCK_FONT_NAMES.get(str(eff.get('font')), 'ساده')}
پیش‌نمایش : {html.escape(title)}

همان فونت‌های موجود ساعت پروفایل به کار می‌روند و فونت تازه‌ای ساخته نمی‌شود."""
    if page == "app":
        def on(key):
            return "روشن" if eff.get(key) else "خاموش"
        return head + f"""
نمایش شهر : {on('show_city')}
نمایش منطقه زمانی : {on('show_timezone')}
نمایش تاریخ : {on('show_date')}
نمایش روز هفته : {on('show_day')}
نشان صبح و عصر : {"روشن" if eff.get('show_ampm', True) else "خاموش"}
پیش‌نمایش : {html.escape(title)}

ترتیب نمایش ثابت است: ساعت، روز، تاریخ، شهر."""
    if page == "tpl":
        return head + f"""
قالب کنار اسم : <code>{html.escape(str(eff.get('template_beside') or ''))}</code>
قالب فقط ساعت : <code>{html.escape(str(eff.get('template_only') or ''))}</code>
پیش‌نمایش : {html.escape(title)}

متغیرهای مجاز: <code>{{BASE_NAME}}</code> <code>{{TIME}}</code> <code>{{HH}}</code> <code>{{MM}}</code> <code>{{DATE}}</code> <code>{{DAY}}</code> <code>{{CITY}}</code> <code>{{TZ}}</code> <code>{{UTC}}</code>"""
    if page == "sched":
        days = eff.get("schedule_days") or []
        return head + f"""
زمان‌بندی : {"فعال" if eff.get('schedule_enabled') else "همیشه فعال"}
شروع : {html.escape(str(eff.get('schedule_start') or '00:00'))}
پایان : {html.escape(str(eff.get('schedule_end') or '23:59'))}
روزهای فعال : {html.escape('، '.join(CCH_DAY_NAMES[d] for d in days if 0 <= d <= 6) or 'هیچ روز')}

بیرون از بازه، اسم اصلی کانال برمی‌گردد."""
    if page == "eng":
        return head + f"""
فاصله بررسی عنوان : 60 ثانیه و فقط با عوض‌شدن دقیقه
تشخیص عنوان تکراری : فعال
تلاش مجدد : {"فعال" if section.get('retry', True) else "خاموش"}
محافظ محدودیت تلگرام : فعال
صف بروزرسانی چند کانال : {"فعال" if section.get('queue', True) else "خاموش"}

فاصله کمتر از 60 ثانیه برای عنوان کانال انتخاب نمی‌شود، چون تلگرام تغییر عنوان را سخت محدود می‌کند."""
    if page == "prev":
        stats = channel_clock_normalize_stats(
            (entry or {}).get("stats") if entry else section.get("stats"))
        return head + f"""
عنوان فعلی : {html.escape(str((entry or {}).get('last_title') or title))}
عنوان همین لحظه : {html.escape(title)}
عنوان دقیقه بعد : {html.escape(next_title)}
اسم اصلی : {html.escape(str(sample.get('base_title') or '-'))}
حالت : {"فقط ساعت" if eff.get('mode') == CHANNEL_CLOCK_ONLY else "کنار اسم کانال"}
فونت : {CLOCK_FONT_NAMES.get(str(eff.get('font')), 'ساده')}
منطقه زمانی : {html.escape(str(eff.get('timezone') or 'UTC'))}
آخرین بروزرسانی موفق : {html.escape(stats['last_success'] or '-')}
خطای آخر : {html.escape(stats['last_error'] or 'ندارد')}

پیش‌نمایش هیچ تغییری روی کانال نمی‌دهد."""
    if page == "stats":
        stats = channel_clock_normalize_stats(
            (entry or {}).get("stats") if entry else section.get("stats"))
        return head + f"""
بروزرسانی موفق : {stats['success']:,}
بروزرسانی ناموفق : {stats['failed']:,}
تلاش مجدد : {stats['retry']:,}
صرف‌نظر به‌علت تکراری بودن عنوان : {stats['skipped']:,}
محدودیت موقت تلگرام : {stats['flood']:,}
آخرین بروزرسانی موفق : {html.escape(stats['last_success'] or '-')}
آخرین خطا : {html.escape(stats['last_error'] or 'ندارد')}
زمان آخرین خطا : {html.escape(stats['last_error_at'] or '-')}"""
    if page == "prof":
        profiles = section.get("profiles") or []
        lines = [f"{i + 1}. {html.escape(str(p.get('name') or ''))}"
                 for i, p in enumerate(profiles)] or \
            ["هنوز پروفایلی ذخیره نشده است."]
        return head + "\n" + "\n".join(lines) + \
            "\n\nپروفایل، فهرست کانال‌ها و اسم اصلی کانال‌ها را ذخیره نمی‌کند."
    if page == "adv":
        return head + f"""
ثبت گزارش : {"فعال" if section.get('logging', True) else "خاموش"}
Debug : {"فعال" if section.get('debug') else "خاموش"}
Cache : {"فعال" if section.get('cache', True) else "خاموش"}

بازنشانی، فهرست کانال‌ها و اسم اصلی آن‌ها را پاک نمی‌کند."""
    return cch_main_text(config)



async def cch_page_text(user_id, page, scope):
    text = await _cch_page_text_inner(user_id, page, scope)
    if "<blockquote>" not in text:
        text = text.rstrip() + "\n\n[[RICH_DIVIDER]]\n\n<blockquote>تنظیم مورد نظر را انتخاب کنید. تغییر فقط برای همین محدوده ذخیره می‌شود.</blockquote>"
    return text


def cch_page_markup(page, scope, config):
    section = clock_channel_section(config)
    channels = clock_channels(config)
    entry = _cch_scope_entry(config, scope)
    eff = cch_effective(config, entry)
    s = "g" if scope is None else str(int(scope))
    back = "cch:home" if scope is None else f"cch:chan:{s}"
    rows = []
    if page == "list":
        page_no = int(scope or 0)
        pages = max(1, (len(channels) + 5) // 6)
        page_no = max(0, min(page_no, pages - 1))
        start = page_no * 6
        rows.extend(selection_keyboard_rows(
            (f"› {_cch_channel_label(item, channels)[:32]}",
             f"cch:chan:{idx}")
            for idx, item in enumerate(
                channels[start:start + 6], start)))
        nav = []
        if page_no > 0:
            nav.append(_cch_btn("‹ صفحه قبل", f"cch:page:list:{page_no - 1}"))
        if start + 6 < len(channels):
            nav.append(_cch_btn("› صفحه بعد", f"cch:page:list:{page_no + 1}"))
        if nav:
            rows.append(nav)
        rows.append([_cch_btn("‹ بازگشت", "cch:home")])
        return {"inline_keyboard": rows}
    if page == "chan" and entry is not None:
        rows = [
            [_cch_btn("› خاموش‌کردن" if entry.get("enabled")
                      else "› روشن‌کردن", f"cch:act:toggle:{s}")],
            [_cch_btn("› حالت نمایش", f"cch:page:mode:{s}"),
             _cch_btn("› جای ساعت", f"cch:page:mode:{s}")],
            [_cch_btn("› تنظیم جدا : فعال" if entry.get("custom_enabled")
                      else "› تنظیم جدا : خاموش",
                      f"cch:act:custom_toggle:{s}")],
            [_cch_btn("› منطقه زمانی", f"cch:page:tz:{s}"),
             _cch_btn("› قالب ساعت", f"cch:page:fmt:{s}")],
            [_cch_btn("› فونت ساعت", f"cch:page:font:{s}"),
             _cch_btn("› ظاهر و فرمت", f"cch:page:app:{s}")],
            [_cch_btn("› قالب متن ساعت", f"cch:page:tpl:{s}"),
             _cch_btn("› زمان‌بندی", f"cch:page:sched:{s}")],
            [_cch_btn("› ویرایش اسم اصلی", f"cch:act:base_edit:{s}")],
            [_cch_btn("› پیش‌نمایش", f"cch:page:prev:{s}"),
             _cch_btn("› اعمال فوری", f"cch:act:apply:{s}")],
            [_cch_btn("› آمار این کانال", f"cch:page:stats:{s}"),
             _cch_btn("› پروفایل‌ها", f"cch:page:prof:{s}")],
        ]
        if entry.get("external_title"):
            rows.append([_cch_btn("اسم تازه، اسم اصلی شود",
                                  f"cch:act:external_keep:{s}")])
            rows.append([_cch_btn("اسم ذخیره‌شده برگردد",
                                  f"cch:act:external_restore:{s}")])
        rows.append([_cch_btn("حذف از ساعت کانال",
                              f"cch:act:delete:{s}")])
        rows.append([_cch_btn("‹ بازگشت", "cch:page:list:0")])
        return {"inline_keyboard": rows}
    if page == "mode":
        rows = [
            [_cch_btn("کنار اسم کانال", f"cch:act:mode_beside:{s}"),
             _cch_btn("فقط ساعت", f"cch:act:mode_only:{s}")],
            [_cch_btn("ساعت قبل از اسم", f"cch:act:pos_before:{s}"),
             _cch_btn("ساعت بعد از اسم", f"cch:act:pos_after:{s}")],
            [_cch_btn(f"جداکننده {sep if sep != ' ' else 'فاصله'}",
                      f"cch:act:sep:{s}:{i}")
             for i, sep in enumerate(("|", "-", "·"))],
            [_cch_btn("جداکننده —", f"cch:act:sep:{s}:3"),
             _cch_btn("جداکننده فاصله", f"cch:act:sep:{s}:4")],
            [_cch_btn("فاصله دو طرف جداکننده : فعال"
                      if eff.get("separator_spaces", True)
                      else "فاصله دو طرف جداکننده : خاموش",
                      f"cch:act:spaces:{s}")],
        ]
    elif page == "tz":
        rows = [[_cch_btn(city, f"cch:act:tz:{s}:{i}")]
                for i, (_tz, city) in enumerate(CLOCK_TIMEZONE_PRESETS)]
        rows.append([_cch_btn("› ورود منطقه زمانی",
                              f"cch:act:tz_custom:{s}")])
        rows.append([_cch_btn("استفاده از ساعت پروفایل",
                              f"cch:act:inherit:{s}:timezone")])
    elif page == "fmt":
        rows = [
            [_cch_btn("24 ساعته", f"cch:act:fmt:{s}:24"),
             _cch_btn("12 ساعته", f"cch:act:fmt:{s}:12")],
            [_cch_btn("اعداد انگلیسی", f"cch:act:digits:{s}:latin"),
             _cch_btn("اعداد فارسی", f"cch:act:digits:{s}:persian")],
            [_cch_btn("اعداد عربی", f"cch:act:digits:{s}:arabic")],
            [_cch_btn("جداکننده :", f"cch:act:tsep:{s}:colon"),
             _cch_btn("جداکننده ·", f"cch:act:tsep:{s}:dot")],
            [_cch_btn("جداکننده -", f"cch:act:tsep:{s}:dash"),
             _cch_btn("جداکننده |", f"cch:act:tsep:{s}:pipe")],
            [_cch_btn("AM و PM : فعال" if eff.get("show_ampm", True)
                      else "AM و PM : خاموش", f"cch:act:ampm:{s}")],
            [_cch_btn("استفاده از ساعت پروفایل",
                      f"cch:act:inherit:{s}:format")],
        ]
    elif page == "font":
        keys = list(CLOCK_FONT_NAMES)
        for i in range(0, len(keys), 2):
            rows.append([_cch_btn(CLOCK_FONT_NAMES[k],
                                  f"cch:act:font:{s}:{k}")
                         for k in keys[i:i + 2]])
        rows.append([_cch_btn("استفاده از ساعت پروفایل",
                              f"cch:act:inherit:{s}:font")])
    elif page == "app":
        for label, key in (("شهر", "show_city"),
                           ("منطقه زمانی", "show_timezone"),
                           ("تاریخ", "show_date"),
                           ("روز هفته", "show_day")):
            rows.append([_cch_btn(
                f"{label} : {'فعال' if eff.get(key) else 'خاموش'}",
                f"cch:act:show:{s}:{key}")])
        rows.append([_cch_btn(
            "AM و PM : فعال" if eff.get("show_ampm", True)
            else "AM و PM : خاموش", f"cch:act:ampm:{s}")])
    elif page == "tpl":
        rows = [
            [_cch_btn("› ویرایش قالب کنار اسم",
                      f"cch:act:tpl_beside:{s}")],
            [_cch_btn("› ویرایش قالب فقط ساعت",
                      f"cch:act:tpl_only:{s}")],
            [_cch_btn("بازنشانی قالب‌ها", f"cch:act:tpl_reset:{s}")],
        ]
    elif page == "sched":
        days = set(eff.get("schedule_days") or [])
        rows = [
            [_cch_btn("زمان‌بندی : فعال" if eff.get("schedule_enabled")
                      else "زمان‌بندی : همیشه فعال",
                      f"cch:act:sched_toggle:{s}")],
            [_cch_btn("› ویرایش زمان شروع",
                      f"cch:act:sched_start:{s}"),
             _cch_btn("› ویرایش زمان پایان",
                      f"cch:act:sched_end:{s}")],
            [_cch_btn(f"{name} {'✓' if i in days else ''}",
                      f"cch:act:sched_day:{s}:{i}")
             for i, name in enumerate(CCH_DAY_NAMES[:4])],
            [_cch_btn(f"{name} {'✓' if i + 4 in days else ''}",
                      f"cch:act:sched_day:{s}:{i + 4}")
             for i, name in enumerate(CCH_DAY_NAMES[4:])],
            [_cch_btn("همه روزها", f"cch:act:sched_all_days:{s}"),
             _cch_btn("روزهای کاری", f"cch:act:sched_weekdays:{s}")],
            [_cch_btn("فعالیت شبانه", f"cch:act:sched_night:{s}"),
             _cch_btn("فعالیت کامل", f"cch:act:sched_all:{s}")],
        ]
    elif page == "eng":
        rows = [
            [_cch_btn("تلاش مجدد : فعال" if section.get("retry", True)
                      else "تلاش مجدد : خاموش", "cch:act:eng_retry:g")],
            [_cch_btn("صف بروزرسانی : فعال" if section.get("queue", True)
                      else "صف بروزرسانی : خاموش", "cch:act:eng_queue:g")],
            [_cch_btn("› اعمال فوری همه کانال‌های فعال",
                      "cch:act:apply:g")],
        ]
    elif page == "prev":
        rows = [[_cch_btn("› اعمال فوری", f"cch:act:apply:{s}")]]
    elif page == "stats":
        rows = [[_cch_btn("پاک‌کردن آمار", f"cch:act:stats_reset:{s}")]]
    elif page == "prof":
        rows = [[_cch_btn("› ذخیره تنظیم فعلی",
                          f"cch:act:prof_save:{s}")]]
        for i, profile in enumerate(section.get("profiles") or []):
            name = str(profile.get("name") or f"پروفایل {i + 1}")[:24]
            rows.append([
                _cch_btn(f"› فعال‌سازی {name}",
                         f"cch:act:prof_apply:{s}:{i}"),
                _cch_btn(f"حذف {name}",
                         f"cch:act:prof_delete:{s}:{i}"),
            ])
    elif page == "adv":
        rows = [
            [_cch_btn("ثبت گزارش : فعال" if section.get("logging", True)
                      else "ثبت گزارش : خاموش", "cch:act:adv_logging:g")],
            [_cch_btn("Debug : فعال" if section.get("debug")
                      else "Debug : خاموش", "cch:act:adv_debug:g")],
            [_cch_btn("Cache : فعال" if section.get("cache", True)
                      else "Cache : خاموش", "cch:act:adv_cache:g")],
            [_cch_btn("› خروجی تنظیمات", "cch:act:adv_export:g")],
            [_cch_btn("› ورود تنظیمات", "cch:act:adv_import:g")],
            [_cch_btn("بازنشانی تنظیمات ساعت کانال",
                      "cch:act:adv_reset:g")],
        ]
    elif page == "status":
        rows = [[_cch_btn("› اعمال فوری همه", "cch:act:apply:g")]]
    rows.append([_cch_btn("‹ بازگشت", back)])
    return {"inline_keyboard": rows}


def _cch_confirm(action, scope, param=""):
    s = "g" if scope is None else str(int(scope))
    texts = {
        "delete": "کانال از ساعت کانال حذف شود؟ اول اسم اصلی کانال برمی‌گردد.",
        "stats_reset": "آمار پاک شود؟ تنظیم کانال پاک نمی‌شود.",
        "prof_delete": "این پروفایل حذف شود؟",
        "adv_reset": "تنظیمات ساعت کانال بازنشانی شود؟ فهرست کانال‌ها و اسم اصلی آن‌ها پاک نمی‌شود.",
        "adv_reset2": "تأیید نهایی بازنشانی ساعت کانال؟",
    }
    yes = f"cch:act:{action}_yes:{s}" + (f":{param}" if param else "")
    back_page = {"delete": f"cch:chan:{s}",
                 "stats_reset": f"cch:page:stats:{s}",
                 "prof_delete": f"cch:page:prof:{s}",
                 "adv_reset": "cch:page:adv:g",
                 "adv_reset2": "cch:page:adv:g"}[action]
    return (f"<b>Sᴀʟғ1 · ساعت کانال</b>\n\n{texts[action]}",
            {"inline_keyboard": [
                [_cch_btn("بله، انجام شود", yes)],
                [_cch_btn("‹ لغو", back_page)],
            ]})


async def _cch_show(chat_id, message_id, user_id, page, scope):
    config = await clock_get_settings(user_id)
    if page in ("home", "list", "chan", "status"):
        try:
            config = await asyncio.wait_for(
                cch_discover_channels(user_id, config), timeout=15)
        except Exception:
            pass
    if page == "home":
        await bot_edit(chat_id, message_id, cch_main_text(config),
                       cch_main_markup(config))
    elif page == "chan":
        await bot_edit(chat_id, message_id,
                       await cch_page_text(user_id, "chan", scope),
                       cch_page_markup("chan", scope, config))
    else:
        await bot_edit(chat_id, message_id,
                       await cch_page_text(user_id, page, scope),
                       cch_page_markup(page, scope, config))


async def handle_cch_callback(data, user_id, chat_id, message_id):
    """All «cch:...» callbacks. Buttons save first, edits run behind."""
    parts = str(data).split(":")
    if len(parts) < 2:
        return
    config = await clock_get_settings(user_id)
    section = clock_channel_section(config)
    channels = clock_channels(config)

    if parts[1] == "close":
        await bot_edit(chat_id, message_id,
                       "<b>Sᴀʟғ1 · ساعت کانال</b>\n\nپنل بسته شد.")
        return
    if parts[1] == "home":
        await _cch_show(chat_id, message_id, user_id, "home", None)
        return
    if parts[1] == "chan" and len(parts) >= 3:
        await _cch_show(chat_id, message_id, user_id, "chan",
                        int(parts[2]))
        return
    if parts[1] == "page" and len(parts) >= 4:
        page, scope_text = parts[2], parts[3]
        scope = None if scope_text == "g" else int(scope_text)
        await _cch_show(chat_id, message_id, user_id, page, scope)
        return
    if parts[1] != "act" or len(parts) < 4:
        return
    action, scope_text = parts[2], parts[3]
    param = parts[4] if len(parts) > 4 else ""
    scope = None if scope_text == "g" else int(scope_text)
    entry = _cch_scope_entry(config, scope)
    page_after = "home"
    scope_after = scope
    note = ""

    def target(create_custom=True):
        return _cch_target(config, scope, create_custom=create_custom)

    if action in ("delete", "stats_reset", "prof_delete", "adv_reset"):
        text, markup = _cch_confirm(action, scope, param)
        await bot_edit(chat_id, message_id, text, markup)
        return
    if action == "adv_reset_yes":
        text, markup = _cch_confirm("adv_reset2", scope)
        await bot_edit(chat_id, message_id, text, markup)
        return

    if action == "toggle_all":
        turning_on = not any(c.get("enabled") for c in channels)
        for item in channels:
            item["enabled"] = turning_on
            item["pending_restore"] = (not turning_on
                                       and bool(item.get("base_title")))
        _cch_save_channels(config, channels)
        await _cch_persist(user_id, config)
    elif action == "toggle" and entry is not None:
        entry["enabled"] = not bool(entry.get("enabled"))
        entry["pending_restore"] = (not entry["enabled"]
                                    and bool(entry.get("base_title")))
        channels[scope] = entry
        _cch_save_channels(config, channels)
        await _cch_persist(user_id, config)
        page_after = "chan"
    elif action in ("mode_beside", "mode_only", "pos_before", "pos_after",
                    "sep", "spaces"):
        mode = CHANNEL_CLOCK_ONLY if action == "mode_only" else \
            CHANNEL_CLOCK_BESIDE if action == "mode_beside" else None
        if scope is None:
            if mode:
                section["mode"] = mode
            if action in ("pos_before", "pos_after"):
                section["position"] = action.removeprefix("pos_")
            if action == "sep":
                section["name_separator"] = \
                    ("|", "-", "·", "—", " ")[int(param)]
            if action == "spaces":
                section["separator_spaces"] = \
                    not bool(section.get("separator_spaces", True))
            config["channel_clock"] = section
            for item in channels:
                if mode:
                    item["mode"] = mode
                if action in ("pos_before", "pos_after"):
                    item["position"] = action.removeprefix("pos_")
                if action == "sep":
                    item["name_separator"] = section["name_separator"]
                if action == "spaces":
                    item["separator_spaces"] = section["separator_spaces"]
            _cch_save_channels(config, channels)
        elif entry is not None:
            if mode:
                entry["mode"] = mode
            if action in ("pos_before", "pos_after"):
                entry["position"] = action.removeprefix("pos_")
            if action == "sep":
                entry["name_separator"] = ("|", "-", "·", "—", " ")[int(param)]
            if action == "spaces":
                entry["separator_spaces"] = \
                    not bool(entry.get("separator_spaces", True))
            channels[scope] = entry
            _cch_save_channels(config, channels)
        await _cch_persist(user_id, config)
        page_after = "mode"
    elif action == "custom_toggle" and entry is not None:
        entry["custom_enabled"] = not bool(entry.get("custom_enabled"))
        channels[scope] = entry
        _cch_save_channels(config, channels)
        await _cch_persist(user_id, config)
        page_after = "chan"
    elif action in ("tz", "tz_custom", "fmt", "digits", "tsep", "font",
                    "show", "ampm", "inherit", "tpl_beside", "tpl_only",
                    "tpl_reset", "sched_toggle", "sched_start", "sched_end",
                    "sched_day", "sched_all_days", "sched_weekdays",
                    "sched_night", "sched_all", "base_edit", "prof_save"):
        input_kinds = {"tz_custom": "tz", "tpl_beside": "tpl_beside",
                       "tpl_only": "tpl_only",
                       "sched_start": "sched_start",
                       "sched_end": "sched_end",
                       "base_edit": "base_title",
                       "prof_save": "prof_name"}
        if action in input_kinds:
            bot_states[user_id] = {"state": "cch_input",
                                   "kind": input_kinds[action],
                                   "scope": scope}
            prompts = {
                "tz": "منطقه زمانی IANA را ارسال کنید. نمونه: <code>Asia/Tehran</code>",
                "tpl_beside": "قالب کنار اسم را ارسال کنید. نمونه: <code>{BASE_NAME} | {TIME}</code>",
                "tpl_only": "قالب فقط ساعت را ارسال کنید. نمونه: <code>{TIME}</code>",
                "sched_start": "زمان شروع را با فرمت <code>HH:MM</code> ارسال کنید.",
                "sched_end": "زمان پایان را با فرمت <code>HH:MM</code> ارسال کنید.",
                "base_title": "اسم اصلی کانال را ارسال کنید.",
                "prof_name": "نام پروفایل را ارسال کنید.",
            }
            back = "cch:home" if scope is None else f"cch:chan:{scope}"
            await bot_edit(
                chat_id, message_id,
                "<b>Sᴀʟғ1 · ساعت کانال</b>\n\n"
                + prompts[input_kinds[action]],
                {"inline_keyboard": [[_cch_btn("‹ لغو", back)]]})
            return
        store = target()
        if store is None:
            return
        if action == "tz":
            tz_name, city = CLOCK_TIMEZONE_PRESETS[int(param)]
            store["timezone"] = tz_name
            store["city"] = city
            page_after = "tz"
        elif action == "fmt":
            store["format"] = param
            page_after = "fmt"
        elif action == "digits":
            store["digits"] = param
            page_after = "fmt"
        elif action == "tsep":
            store["separator"] = {"colon": ":", "dot": "·",
                                  "dash": "-", "pipe": "|"}[param]
            page_after = "fmt"
        elif action == "font":
            store["font"] = param
            page_after = "font"
        elif action == "show":
            eff = cch_effective(config, entry)
            store[param] = not bool(eff.get(param))
            page_after = "app"
        elif action == "ampm":
            eff = cch_effective(config, entry)
            store["show_ampm"] = not bool(eff.get("show_ampm", True))
            page_after = "app"
        elif action == "inherit":
            store[param] = None
            if param == "timezone":
                store["city"] = None
            page_after = {"timezone": "tz", "format": "fmt",
                          "font": "font"}.get(param, "home")
        elif action == "tpl_reset":
            store["template_beside"] = "{BASE_NAME} | {TIME}"
            store["template_only"] = "{TIME}"
            store["template_custom"] = False
            page_after = "tpl"
        elif action.startswith("sched_"):
            eff = cch_effective(config, entry)
            if action == "sched_toggle":
                store["schedule_enabled"] = \
                    not bool(eff.get("schedule_enabled"))
            elif action == "sched_day":
                days = set(eff.get("schedule_days") or [])
                day = int(param)
                days.discard(day) if day in days else days.add(day)
                store["schedule_days"] = sorted(days)
                store["schedule_enabled"] = True
            elif action == "sched_all_days":
                store["schedule_days"] = [0, 1, 2, 3, 4, 5, 6]
                store["schedule_enabled"] = True
            elif action == "sched_weekdays":
                store["schedule_days"] = [0, 1, 2, 3, 4]
                store["schedule_enabled"] = True
            elif action == "sched_night":
                store["schedule_enabled"] = True
                store["schedule_start"] = "18:00"
                store["schedule_end"] = "00:00"
            elif action == "sched_all":
                store["schedule_enabled"] = False
                store["schedule_start"] = "00:00"
                store["schedule_end"] = "23:59"
                store["schedule_days"] = [0, 1, 2, 3, 4, 5, 6]
            page_after = "sched"
        # _cch_target already installed the mutated section in config;
        # writing the stale pre-edit copy back here silently dropped
        # global template/timezone/schedule changes, so {TIME} beside
        # the channel name never updated in Telegram.
        await _cch_persist(user_id, config)
    elif action == "apply":
        only = int(entry["id"]) if entry is not None else None
        _spawn_callback_task(clock_channels_apply(
            user_id, force=True, only_id=only))
        page_after = "prev"
        note = "\n\nاعمال فوری شروع شد."
    elif action == "external_keep" and entry is not None:
        entry["base_title"] = strip_clock_suffix(
            entry.get("external_title") or "") or entry.get("base_title")
        entry["external_title"] = ""
        entry["last_title"] = ""
        entry["last_error"] = ""
        channels[scope] = entry
        _cch_save_channels(config, channels)
        await _cch_persist(user_id, config)
        page_after = "chan"
    elif action == "external_restore" and entry is not None:
        entry["external_title"] = ""
        entry["last_title"] = ""
        entry["last_error"] = ""
        channels[scope] = entry
        _cch_save_channels(config, channels)
        await _cch_persist(user_id, config)
        page_after = "chan"
    elif action == "delete_yes" and entry is not None:
        entry["enabled"] = False
        entry["delete_requested"] = False
        entry["pending_delete"] = True
        entry["pending_restore"] = bool(entry.get("base_title"))
        channels[scope] = entry
        _cch_save_channels(config, channels)
        await _cch_persist(user_id, config)
        page_after, scope_after = "list", 0
    elif action == "stats_reset_yes":
        if entry is not None:
            entry["stats"] = channel_clock_empty_stats()
            channels[scope] = entry
            _cch_save_channels(config, channels)
        else:
            section["stats"] = channel_clock_empty_stats()
            config["channel_clock"] = section
        await _cch_persist(user_id, config, apply=False)
        page_after = "stats"
    elif action == "prof_apply":
        profiles = section.get("profiles") or []
        idx = int(param)
        if 0 <= idx < len(profiles):
            snapshot = channel_clock_clean_settings(
                profiles[idx].get("config"))
            if entry is not None:
                custom = dict(entry.get("custom") or {})
                custom.update(snapshot)
                entry["custom"] = custom
                entry["custom_enabled"] = True
                if snapshot.get("mode"):
                    entry["mode"] = snapshot["mode"]
                if snapshot.get("position"):
                    entry["position"] = snapshot["position"]
                channels[scope] = entry
                _cch_save_channels(config, channels)
            else:
                section.update(snapshot)
                config["channel_clock"] = section
                for item in channels:
                    if snapshot.get("mode"):
                        item["mode"] = snapshot["mode"]
                    if snapshot.get("position"):
                        item["position"] = snapshot["position"]
                _cch_save_channels(config, channels)
            await _cch_persist(user_id, config)
        page_after = "prof"
    elif action == "prof_delete_yes":
        profiles = list(section.get("profiles") or [])
        idx = int(param)
        if 0 <= idx < len(profiles):
            profiles.pop(idx)
            section["profiles"] = profiles
            config["channel_clock"] = section
            await _cch_persist(user_id, config, apply=False)
        page_after = "prof"
    elif action in ("eng_retry", "eng_queue", "adv_logging", "adv_debug",
                    "adv_cache"):
        key = {"eng_retry": "retry", "eng_queue": "queue",
               "adv_logging": "logging", "adv_debug": "debug",
               "adv_cache": "cache"}[action]
        section[key] = not bool(section.get(key, True))
        config["channel_clock"] = section
        await _cch_persist(user_id, config, apply=False)
        page_after = "eng" if action.startswith("eng_") else "adv"
        scope_after = None
    elif action == "adv_export":
        data = channel_clock_export(section, channels)
        await bot_send(chat_id, "<b>Sᴀʟғ1 · خروجی ساعت کانال</b>\n\n<code>"
                       + html.escape(json.dumps(data, ensure_ascii=False))
                       + "</code>")
        page_after = "adv"
        scope_after = None
    elif action == "adv_import":
        bot_states[user_id] = {"state": "cch_input", "kind": "import",
                               "scope": None}
        await bot_edit(chat_id, message_id,
                       "<b>Sᴀʟғ1 · ساعت کانال</b>\n\n"
                       "خروجی تنظیمات را در پیام بعدی ارسال کنید.",
                       {"inline_keyboard": [[_cch_btn(
                           "‹ لغو", "cch:page:adv:g")]]})
        return
    elif action == "adv_reset2_yes":
        for item in channels:
            item["enabled"] = False
            item["pending_restore"] = bool(item.get("base_title"))
            item["custom"] = {}
            item["custom_enabled"] = False
        _cch_save_channels(config, channels)
        keep_profiles = section.get("profiles") or []
        config["channel_clock"] = channel_clock_default_section()
        config["channel_clock"]["profiles"] = keep_profiles
        await _cch_persist(user_id, config)
        page_after, scope_after = "home", None
    else:
        return
    config = await clock_get_settings(user_id)
    if page_after == "home":
        await bot_edit(chat_id, message_id, cch_main_text(config) + note,
                       cch_main_markup(config))
    elif page_after == "chan":
        await bot_edit(chat_id, message_id,
                       await cch_page_text(user_id, "chan", scope_after)
                       + note,
                       cch_page_markup("chan", scope_after, config))
    elif page_after == "list":
        await bot_edit(chat_id, message_id,
                       await cch_page_text(user_id, "list", scope_after)
                       + note,
                       cch_page_markup("list", scope_after, config))
    else:
        await bot_edit(chat_id, message_id,
                       await cch_page_text(user_id, page_after, scope_after)
                       + note,
                       cch_page_markup(page_after, scope_after, config))


async def handle_cch_input(user_id, state, text):
    """Text input for channel-clock pages. Returns (text, markup)."""
    kind = str(state.get("kind") or "")
    scope = state.get("scope")
    config = await clock_get_settings(user_id)
    section = clock_channel_section(config)
    channels = clock_channels(config)
    entry = _cch_scope_entry(config, scope)
    value = str(text or "").strip()
    error = ""
    page = "home"
    if kind == "import":
        try:
            data = json.loads(value)
        except Exception:
            data = None
        imported = channel_clock_import(data) if data else None
        if imported is None:
            error = "خروجی تنظیمات معتبر نیست."
        else:
            keep_profiles = imported.get("profiles") or []
            config["channel_clock"] = imported
            config["channel_clock"]["profiles"] = keep_profiles
            await _cch_persist(user_id, config)
            page = "adv"
            scope = None
    elif kind == "prof_name":
        if not value:
            error = "نام پروفایل را ارسال کنید."
        else:
            profiles = list(section.get("profiles") or [])
            snapshot = channel_clock_profile_snapshot(
                section if scope is None else
                {**section, **(entry.get("custom") or {})}
                if entry else section)
            profiles.append({"name": value[:60], "config": snapshot})
            section["profiles"] = profiles[-10:]
            config["channel_clock"] = section
            await _cch_persist(user_id, config, apply=False)
            page = "prof"
    elif kind == "base_title" and entry is not None:
        if not value:
            error = "اسم اصلی کانال خالی است."
        else:
            entry["base_title"] = value[:255]
            entry["last_title"] = ""
            channels[scope] = entry
            _cch_save_channels(config, channels)
            await _cch_persist(user_id, config)
            page = "chan"
    else:
        store = _cch_target(config, scope, create_custom=True)
        if store is None:
            error = "کانال پیدا نشد."
        elif kind == "tz":
            try:
                ZoneInfo(value)
            except Exception:
                error = "منطقه IANA معتبر نیست. نمونه: Asia/Tehran"
            else:
                store["timezone"] = value
                store["city"] = value.split("/")[-1].replace("_", " ")
                page = "tz"
        elif kind in ("tpl_beside", "tpl_only"):
            mode = CHANNEL_CLOCK_BESIDE if kind == "tpl_beside" \
                else CHANNEL_CLOCK_ONLY
            ok, error = channel_clock_validate_template(value, mode)
            if ok:
                # "- {TIME}" is stored as "{BASE_NAME} - {TIME}" so the
                # variable renders beside the channel name and updates.
                store["template_beside" if kind == "tpl_beside"
                      else "template_only"] = \
                    channel_clock_normalize_template(value, mode)
                store["template_custom"] = True
                page = "tpl"
        elif kind in ("sched_start", "sched_end"):
            eff = cch_effective(config, entry)
            start = value if kind == "sched_start" else \
                str(eff.get("schedule_start") or "00:00")
            end = value if kind == "sched_end" else \
                str(eff.get("schedule_end") or "23:59")
            ok, error = channel_clock_validate_schedule(start, end)
            if ok:
                store["schedule_start"] = start
                store["schedule_end"] = end
                store["schedule_enabled"] = True
                page = "sched"
        else:
            error = "ورودی شناخته نشد."
        if not error:
            # Same stale-copy guard as the callback path: config already
            # holds the mutated section from _cch_target.
            await _cch_persist(user_id, config)
    if error:
        return (f"<b>Sᴀʟғ1 · ساعت کانال</b>\n\n{html.escape(error)}",
                {"inline_keyboard": [[_cch_btn(
                    "‹ بازگشت", "cch:home" if scope is None
                    else f"cch:chan:{scope}")]]})
    config = await clock_get_settings(user_id)
    if page == "home":
        return cch_main_text(config), cch_main_markup(config)
    if page == "chan":
        return (await cch_page_text(user_id, "chan", scope),
                cch_page_markup("chan", scope, config))
    return (await cch_page_text(user_id, page, scope),
            cch_page_markup(page, scope, config))



# SALF1 Presence Status v2
# ---------------------------------------------------------------------------

PRESENCE_V2_ACTIONS = {
    "typing": ("typing", "در حال نوشتن"),
    "record_audio": ("record-audio", "در حال ضبط پیام صوتی"),
    "record_video": ("record-video", "در حال ضبط ویدئو"),
    "record_round": ("record-round", "در حال ضبط ویدئوی گرد"),
    "upload_audio": ("audio", "در حال ارسال صوت"),
    "upload_document": ("document", "در حال ارسال فایل"),
    "upload_photo": ("photo", "در حال ارسال عکس"),
    "upload_video": ("video", "در حال ارسال ویدئو"),
    "upload_round": ("round", "در حال ارسال ویدئوی گرد"),
    "location": ("location", "در حال انتخاب موقعیت"),
    "contact": ("contact", "در حال انتخاب مخاطب"),
}

PRESENCE_V2_DAYS = {
    5: "شنبه", 6: "یکشنبه", 0: "دوشنبه",
    1: "سه‌شنبه", 2: "چهارشنبه", 3: "پنجشنبه", 4: "جمعه",
}
PRESENCE_V2_DAY_ALIASES = {
    "شنبه": 5, "یکشنبه": 6, "دوشنبه": 0, "سه‌شنبه": 1, "سه شنبه": 1,
    "چهارشنبه": 2, "پنجشنبه": 3, "جمعه": 4,
    "sat": 5, "sun": 6, "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4,
}
PRESENCE_V2_TZ = ("Asia/Tehran", "Asia/Baku", "Europe/Berlin", "UTC")

PRESENCE_V2_PRESETS = {
    "calm": (
        "آرام",
        [
            {"action": "typing", "min": 6, "max": 10, "pause_min": 15, "pause_max": 30},
            {"action": "record_audio", "min": 7, "max": 12, "pause_min": 20, "pause_max": 35},
        ],
    ),
    "normal": (
        "عادی",
        [
            {"action": "typing", "min": 8, "max": 15, "pause_min": 5, "pause_max": 12},
            {"action": "record_audio", "min": 8, "max": 18, "pause_min": 8, "pause_max": 20},
            {"action": "typing", "min": 5, "max": 11, "pause_min": 10, "pause_max": 22},
        ],
    ),
    "active": (
        "فعال",
        [
            {"action": "typing", "min": 6, "max": 12, "pause_min": 4, "pause_max": 9},
            {"action": "record_audio", "min": 8, "max": 16, "pause_min": 6, "pause_max": 14},
            {"action": "record_round", "min": 7, "max": 14, "pause_min": 8, "pause_max": 16},
        ],
    ),
    "night": (
        "شبانه",
        [
            {"action": "typing", "min": 5, "max": 10, "pause_min": 25, "pause_max": 50},
            {"action": "record_audio", "min": 8, "max": 15, "pause_min": 30, "pause_max": 60},
        ],
    ),
}

def _presence_json(value, fallback):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
            return decoded if isinstance(decoded, dict) else fallback
        except Exception:
            return fallback
    return fallback


def _presence_v2_default_scenarios():
    return [
        {
            "id": f"preset_{key}",
            "name": name,
            "steps": json.loads(json.dumps(steps)),
            "enabled": True,
        }
        for key, (name, steps) in PRESENCE_V2_PRESETS.items()
    ]

def _presence_v2_defaults():
    return {
        "online_enabled": False,
        "activity_enabled": False,
        "timezone": "UTC",
        "online_mode": "always",
        "activity_mode": "dynamic",
        "online_schedule_enabled": False,
        "activity_schedule_enabled": False,
        "online_windows": [{"days": list(range(7)), "start": "00:00", "end": "23:59", "enabled": True}],
        "activity_windows": [{"days": list(range(7)), "start": "00:00", "end": "23:59", "enabled": True}],
        "exceptions": [],
        "targets": [],
        "scenarios": _presence_v2_default_scenarios(),
        "active_scenario": "preset_normal",
        "profiles": [],
        "active_profile": "",
        "rate_limit_guard": True,
        "retry": True,
        "logging": True,
        "watchdog": True,
        "min_action_gap_seconds": 3.0,
        "max_targets_per_cycle": 8,
    }

def _presence_v2_normalize(raw: dict | None):
    cfg = _presence_v2_defaults()
    incoming = raw if isinstance(raw, dict) else {}
    cfg.update(incoming)
    old_mode = str(incoming.get("mode") or "")
    if "online_mode" not in incoming:
        cfg["online_mode"] = "schedule" if old_mode == "schedule" else "always"
    if old_mode == "smart":
        cfg["online_mode"] = "always"
        cfg["activity_mode"] = "dynamic"
    if "activity_enabled" not in incoming:
        cfg["activity_enabled"] = bool(incoming.get("typing_enabled"))
    if "online_schedule_enabled" not in incoming:
        cfg["online_schedule_enabled"] = bool(incoming.get("schedule_enabled"))
    if "activity_schedule_enabled" not in incoming:
        cfg["activity_schedule_enabled"] = bool(incoming.get("schedule_enabled"))

    old_windows = []
    if incoming.get("schedule_start") or incoming.get("schedule_end"):
        old_windows = [{
            "days": list(incoming.get("schedule_days") or range(7)),
            "start": str(incoming.get("schedule_start") or "00:00"),
            "end": str(incoming.get("schedule_end") or "23:59"),
            "enabled": True,
        }]
    if not incoming.get("online_windows") and old_windows:
        cfg["online_windows"] = old_windows
    if not incoming.get("activity_windows") and old_windows:
        cfg["activity_windows"] = json.loads(json.dumps(old_windows))

    if not isinstance(cfg["targets"], list):
        cfg["targets"] = []
    for target in cfg["targets"]:
        target["peer"] = str(target.get("peer") or "").strip()
        target["title"] = str(target.get("title") or target["peer"])[:60]
        target["enabled"] = bool(target.get("enabled", True))
        target["scenario"] = str(target.get("scenario") or cfg["active_scenario"])

    scenarios = cfg.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        scenarios = _presence_v2_default_scenarios()
    else:
        ids = {str(x.get("id")) for x in scenarios if isinstance(x, dict)}
        for preset_id, (name, steps) in PRESENCE_V2_PRESETS.items():
            full_id = f"preset_{preset_id}"
            if full_id not in ids:
                scenarios.append({
                    "id": full_id,
                    "name": name,
                    "steps": json.loads(json.dumps(steps)),
                    "enabled": True,
                })
    cfg["scenarios"] = scenarios[:30]
    ids = {str(x.get("id")) for x in cfg["scenarios"] if isinstance(x, dict)}
    if str(cfg.get("active_scenario")) not in ids:
        cfg["active_scenario"] = "preset_normal"

    cfg["exceptions"] = cfg["exceptions"] if isinstance(cfg["exceptions"], list) else []
    cfg["profiles"] = cfg["profiles"] if isinstance(cfg["profiles"], list) else []
    cfg["min_action_gap_seconds"] = max(3.0, min(30.0, float(cfg.get("min_action_gap_seconds") or 3)))
    cfg["max_targets_per_cycle"] = max(1, min(20, int(cfg.get("max_targets_per_cycle") or 8)))
    return cfg

async def init_presence_runtime_state_table():
    if db_pool is None:
        return
    await db_pool.execute(
        """create table if not exists salf1_presence_runtime_state (
            customer_id bigint primary key,
            online_state text not null default 'offline',
            activity_state text not null default 'idle',
            active_action text not null default '',
            destination_peer text not null default '',
            heartbeat_at timestamptz,
            last_update_at timestamptz,
            last_error_code text not null default '',
            updated_at timestamptz not null default now()
        )"""
    )


async def init_presence_settings_table():
    if db_pool is None:
        return
    await db_pool.execute("""
        create table if not exists salf1_presence_settings (
            customer_id bigint primary key,
            config jsonb not null default '{}'::jsonb,
            stats jsonb not null default '{}'::jsonb,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now()
        );
        create table if not exists salf1_presence_profiles (
            id bigserial primary key,
            customer_id bigint not null,
            name text not null,
            config jsonb not null default '{}'::jsonb,
            active boolean not null default false,
            created_at timestamptz not null default now()
        );
        create table if not exists salf1_presence_schedules (
            id bigserial primary key,
            customer_id bigint not null,
            engine text not null,
            name text not null,
            timezone text not null default 'UTC',
            enabled boolean not null default true,
            unique(customer_id, engine)
        );
        create table if not exists salf1_presence_schedule_windows (
            id bigserial primary key,
            schedule_id bigint not null references salf1_presence_schedules(id) on delete cascade,
            weekday smallint not null,
            start_time time not null,
            end_time time not null,
            enabled boolean not null default true
        );
        create table if not exists salf1_presence_exceptions (
            id bigserial primary key,
            customer_id bigint not null,
            engine text not null default 'all',
            exception_date date not null,
            mode text not null,
            start_time time null,
            end_time time null,
            note text not null default ''
        );
        create table if not exists salf1_presence_destinations (
            id bigserial primary key,
            customer_id bigint not null,
            peer text not null,
            title text not null,
            kind text not null default 'مقصد',
            enabled boolean not null default true,
            scenario_id text not null default 'preset_normal',
            unique(customer_id, peer)
        );
        create table if not exists salf1_presence_scenarios (
            id bigserial primary key,
            customer_id bigint not null,
            scenario_id text not null,
            name text not null,
            config jsonb not null default '{}'::jsonb,
            unique(customer_id, scenario_id)
        );
        create table if not exists salf1_presence_scenario_steps (
            id bigserial primary key,
            scenario_id bigint not null references salf1_presence_scenarios(id) on delete cascade,
            step_index integer not null,
            action text not null,
            min_seconds integer not null default 5,
            max_seconds integer not null default 10,
            pause_min_seconds integer not null default 5,
            pause_max_seconds integer not null default 15
        );
        create table if not exists salf1_presence_runtime_state (
            customer_id bigint primary key,
            online_state text not null default 'offline',
            activity_state text not null default 'idle',
            active_action text not null default '',
            destination_peer text not null default '',
            heartbeat_at timestamptz null,
            last_update_at timestamptz null,
            last_error_code text not null default '',
            updated_at timestamptz not null default now()
        );
        create table if not exists salf1_presence_activity_logs (
            id bigserial primary key,
            customer_id bigint not null,
            event_type text not null,
            destination_peer text not null default '',
            action text not null default '',
            meta jsonb not null default '{}'::jsonb,
            created_at timestamptz not null default now()
        );
    """)

async def presence_record(user_id: int):
    if db_pool is None:
        return None
    return await db_pool.fetchrow(
        "select customer_id, config, stats, created_at, updated_at from salf1_presence_settings where customer_id=$1",
        int(user_id),
    )

async def presence_get_settings(user_id: int):
    cached = _panel_cache_get(_presence_settings_cache, int(user_id))
    if cached is not None:
        return json.loads(json.dumps(cached))
    row = await presence_record(user_id)
    if not row:
        cfg = _presence_v2_defaults()
        try:
            clock = await clock_get_settings(user_id)
            cfg["timezone"] = str(clock.get("timezone") or "UTC")
        except Exception:
            pass
        cfg = _presence_v2_normalize(cfg)
        if db_pool is not None:
            await db_pool.execute(
                "insert into salf1_presence_settings(customer_id,config) values($1,$2::jsonb) on conflict do nothing",
                int(user_id), json.dumps(cfg, ensure_ascii=False)
            )
        return cfg
    cfg = _presence_v2_normalize(_presence_json(row["config"], {}))
    _panel_cache_put(
        _presence_settings_cache, int(user_id),
        json.loads(json.dumps(cfg, ensure_ascii=False)))
    return cfg

async def _presence_v2_sync_relational(user_id: int, config: dict):
    if db_pool is None:
        return
    uid = int(user_id)
    async with db_pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("delete from salf1_presence_profiles where customer_id=$1", uid)
            for profile in config.get("profiles") or []:
                await conn.execute(
                    "insert into salf1_presence_profiles(customer_id,name,config,active) values($1,$2,$3::jsonb,$4)",
                    uid, str(profile.get("name") or "پروفایل")[:50],
                    json.dumps(profile.get("config") or {}, ensure_ascii=False),
                    str(profile.get("id") or "") == str(config.get("active_profile") or "")
                )
            await conn.execute(
                "delete from salf1_presence_scenario_steps where scenario_id in (select id from salf1_presence_scenarios where customer_id=$1)",
                uid
            )
            await conn.execute("delete from salf1_presence_scenarios where customer_id=$1", uid)
            for scenario in config.get("scenarios") or []:
                row = await conn.fetchrow(
                    "insert into salf1_presence_scenarios(customer_id,scenario_id,name,config) values($1,$2,$3,$4::jsonb) returning id",
                    uid, str(scenario.get("id") or ""),
                    str(scenario.get("name") or "سناریو")[:80],
                    json.dumps(scenario, ensure_ascii=False)
                )
                for idx, step in enumerate(scenario.get("steps") or []):
                    low = max(5, int(step.get("min") or 5))
                    high = max(low, int(step.get("max") or low))
                    pl = max(0, int(step.get("pause_min") or 5))
                    ph = max(pl, int(step.get("pause_max") or pl))
                    await conn.execute(
                        "insert into salf1_presence_scenario_steps(scenario_id,step_index,action,min_seconds,max_seconds,pause_min_seconds,pause_max_seconds) values($1,$2,$3,$4,$5,$6,$7)",
                        int(row["id"]), idx, str(step.get("action") or "typing"), low, high, pl, ph
                    )
            await conn.execute("delete from salf1_presence_destinations where customer_id=$1", uid)
            for target in config.get("targets") or []:
                await conn.execute(
                    "insert into salf1_presence_destinations(customer_id,peer,title,kind,enabled,scenario_id) values($1,$2,$3,$4,$5,$6)",
                    uid, str(target.get("peer") or ""), str(target.get("title") or "")[:60],
                    str(target.get("kind") or "مقصد"), bool(target.get("enabled", True)),
                    str(target.get("scenario") or config.get("active_scenario") or "preset_normal")
                )
            for engine in ("online", "activity"):
                sid = await conn.fetchval(
                    """insert into salf1_presence_schedules(customer_id,engine,name,timezone,enabled)
                       values($1,$2,$3,$4,$5)
                       on conflict(customer_id,engine) do update set timezone=excluded.timezone,enabled=excluded.enabled
                       returning id""",
                    uid, engine, f"وضعیت حضور · {engine}", str(config.get("timezone") or "UTC"),
                    bool(config.get(f"{engine}_schedule_enabled"))
                )
                await conn.execute("delete from salf1_presence_schedule_windows where schedule_id=$1", int(sid))
                for window in config.get(f"{engine}_windows") or []:
                    if not bool(window.get("enabled", True)):
                        continue
                    try:
                        st=datetime.strptime(str(window.get("start") or "00:00"),"%H:%M").time()
                        en=datetime.strptime(str(window.get("end") or "23:59"),"%H:%M").time()
                    except ValueError:
                        continue
                    for day in window.get("days") or []:
                        if str(day).isdigit() and int(day) in range(7):
                            await conn.execute(
                                "insert into salf1_presence_schedule_windows(schedule_id,weekday,start_time,end_time) values($1,$2,$3,$4)",
                                int(sid), int(day), st, en
                            )
            await conn.execute("delete from salf1_presence_exceptions where customer_id=$1", uid)
            for item in config.get("exceptions") or []:
                try:
                    d=datetime.strptime(str(item.get("date")),"%Y-%m-%d").date()
                except ValueError:
                    continue
                st=datetime.strptime(str(item.get("start")),"%H:%M").time() if item.get("start") else None
                en=datetime.strptime(str(item.get("end")),"%H:%M").time() if item.get("end") else None
                await conn.execute(
                    "insert into salf1_presence_exceptions(customer_id,engine,exception_date,mode,start_time,end_time,note) values($1,$2,$3,$4,$5,$6,$7)",
                    uid, str(item.get("engine") or "all"), d, str(item.get("mode") or "off"), st, en, str(item.get("note") or "")[:120]
                )

async def presence_save_settings(user_id: int, config: dict):
    _presence_settings_cache.pop(int(user_id), None)
    _active_loop_users_cache.pop("presence", None)
    invalidate_panel_cache(user_id)
    if db_pool is None:
        return
    clean = _presence_v2_normalize(config)
    await db_pool.execute(
        """insert into salf1_presence_settings(customer_id,config)
           values($1,$2::jsonb)
           on conflict(customer_id) do update set config=excluded.config,updated_at=now()""",
        int(user_id), json.dumps(clean, ensure_ascii=False)
    )
    try:
        await _presence_v2_sync_relational(user_id, clean)
    except Exception as exc:
        print(f"Presence relational sync error: {type(exc).__name__}: {exc}")

def _presence_v2_time_active(value, start, end):
    """Evaluate a local-time interval with inclusive start and exclusive end."""
    try:
        st = datetime.strptime(str(start), "%H:%M").time()
        en = datetime.strptime(str(end), "%H:%M").time()
    except (TypeError, ValueError):
        return False
    if st == en:
        return False
    return (st <= value < en) if st < en else (value >= st or value < en)


def _presence_v2_window_active(local, window):
    """Evaluate weekly windows, including an overnight interval's next-day tail."""
    try:
        start = datetime.strptime(str(window.get("start") or ""), "%H:%M").time()
        end = datetime.strptime(str(window.get("end") or ""), "%H:%M").time()
    except (TypeError, ValueError):
        return False
    if start == end:
        return False
    days = {
        int(day) for day in (window.get("days") or [])
        if str(day).isdigit() and int(day) in range(7)
    }
    if not days:
        return False
    weekday, current_time = local.weekday(), local.time()
    if start < end:
        return weekday in days and start <= current_time < end
    if weekday in days and current_time >= start:
        return True
    return ((weekday - 1) % 7) in days and current_time < end


def _presence_v2_engine_active(config, engine, local):
    """Resolve date exceptions before always/manual and weekly schedule modes."""
    enabled = bool(config.get("online_enabled" if engine == "online" else "activity_enabled"))
    if not enabled:
        return False
    exception = next(
        (
            item for item in (config.get("exceptions") or [])
            if str(item.get("date")) == local.date().isoformat()
            and str(item.get("engine") or "all") in {"all", engine}
        ),
        None,
    )
    if exception:
        mode = str(exception.get("mode") or "off")
        if mode == "off":
            return False
        if mode == "on":
            return True
        if mode == "window":
            return _presence_v2_time_active(local.time(), exception.get("start", "00:00"), exception.get("end", "23:59"))
    if engine == "online":
        mode = str(config.get("online_mode") or "always")
        if mode in {"always", "manual"}:
            return True
        if mode != "schedule":
            return False
    schedule_enabled = bool(
        config.get("online_schedule_enabled" if engine == "online" else "activity_schedule_enabled")
    )
    if not schedule_enabled:
        return engine != "online"
    windows = config.get("online_windows" if engine == "online" else "activity_windows") or []
    return any(
        bool(window.get("enabled", True)) and _presence_v2_window_active(local, window)
        for window in windows
    )

def _presence_v2_scenario(config, target=None):
    sid=str((target or {}).get("scenario") or config.get("active_scenario") or "preset_normal")
    return next((x for x in config.get("scenarios") or [] if str(x.get("id"))==sid), None) or \
           next((x for x in config.get("scenarios") or [] if str(x.get("id"))=="preset_normal"), None)

async def presence_log(user_id, event_type, peer="", action="", meta=None):
    if not db_pool or not bool((await presence_get_settings(user_id)).get("logging",True)):
        return
    if event_type not in {
        "presence.started","presence.stopped","presence.schedule_started","presence.schedule_finished",
        "activity.started","activity.heartbeat","activity.stopped","activity.cancelled",
        "activity.destination_failed","activity.telegram_error"
    }:
        return
    safe={}
    for k,v in (meta or {}).items():
        if str(k).lower() in {"phone","code","password","session","session_string","token"}:
            continue
        if isinstance(v,(str,int,float,bool)) or v is None: safe[str(k)]=v
    await db_pool.execute(
        "insert into salf1_presence_activity_logs(customer_id,event_type,destination_peer,action,meta) values($1,$2,$3,$4,$5::jsonb)",
        int(user_id),event_type,str(peer or "")[:180],str(action or "")[:80],json.dumps(safe,ensure_ascii=False)
    )

async def _presence_v2_runtime_save(user_id):
    if not db_pool: return
    r=presence_runtime_stats.setdefault(str(user_id),{})
    await db_pool.execute(
        """insert into salf1_presence_runtime_state(customer_id,online_state,activity_state,active_action,destination_peer,heartbeat_at,last_update_at,last_error_code)
           values($1,$2,$3,$4,$5,$6,$7,$8)
           on conflict(customer_id) do update set
             online_state=excluded.online_state,activity_state=excluded.activity_state,
             active_action=excluded.active_action,destination_peer=excluded.destination_peer,
             heartbeat_at=excluded.heartbeat_at,last_update_at=excluded.last_update_at,
             last_error_code=excluded.last_error_code,updated_at=now()""",
        int(user_id),str(r.get("online_state") or "offline"),str(r.get("activity_state") or "idle"),
        str(r.get("active_action") or ""),str(r.get("destination_peer") or ""),
        r.get("heartbeat_at"),r.get("last_update_at"),str(r.get("last_error_code") or "")
    )

def _presence_v2_error_code(exc):
    name=type(exc).__name__.lower()
    msg=str(exc).lower()
    if definitive_session_failure(exc): return "SESSION_DISCONNECTED"
    if "peeridinvalid" in name or "usernameinvalid" in name: return "DESTINATION_INVALID"
    if any(x in name for x in ("chatadminrequired","channelprivate","userisblocked")): return "DESTINATION_FORBIDDEN"
    if isinstance(exc,FloodWaitError) or "flood" in name: return "TELEGRAM_FLOOD_WAIT"
    if "timeout" in msg or "connection" in msg: return "TELEGRAM_CONNECTION_ERROR"
    return "ACTION_FAILED"

def _presence_v2_error_text(code):
    return {
        "SESSION_DISCONNECTED":"اتصال حساب تلگرام قطع شده است.",
        "ACCOUNT_NOT_AUTHORIZED":"احراز هویت حساب معتبر نیست.",
        "DESTINATION_INVALID":"مقصد معتبر نیست.",
        "DESTINATION_FORBIDDEN":"دسترسی به مقصد مجاز نیست.",
        "TELEGRAM_FLOOD_WAIT":"تلگرام موقتاً نرخ درخواست را محدود کرده است.",
        "TELEGRAM_CONNECTION_ERROR":"اتصال به تلگرام ناپایدار است.",
        "HEARTBEAT_FAILED":"بررسی خودکار فعالیت انجام نشد.",
        "ACTION_FAILED":"اجرای فعالیت ناموفق بود.",
    }.get(code or "","بدون خطا")

async def _presence_v2_cancel_peer(client, peer):
    try:
        entity=await client.get_input_entity(peer)
        await client.action(entity,"cancel")
    except Exception:
        pass

async def _presence_v2_stop_task(user_id,key):
    event=presence_activity_stop_events.get(key)
    task=presence_activity_tasks.get(key)
    if event: event.set()
    state=presence_current_actions.get(key) or {}
    client=clients.get(str(user_id))
    if client and client.is_connected() and state.get("peer"):
        await _presence_v2_cancel_peer(client,str(state["peer"]))
    if task and task is not asyncio.current_task():
        task.cancel()
        try: await task
        except asyncio.CancelledError: pass
        except Exception: pass
    presence_activity_tasks.pop(key,None)
    presence_activity_stop_events.pop(key,None)
    presence_current_actions.pop(key,None)
    presence_destination_locks.pop(key,None)

async def presence_mark_offline(user_id: int):
    client = clients.get(str(user_id))
    if not client or not client.is_connected():
        return
    try:
        if await client.is_user_authorized():
            await client(functions.account.UpdateStatusRequest(offline=True))
        presence_last_online_state[str(user_id)] = False
        r = presence_runtime_stats.setdefault(str(user_id), {})
        r.update({"online_state": "offline", "last_update_at": datetime.now(timezone.utc)})
        await _presence_v2_runtime_save(user_id)
    except Exception as exc:
        r = presence_runtime_stats.setdefault(str(user_id), {})
        r["last_error_code"] = _presence_v2_error_code(exc)
        await _presence_v2_runtime_save(user_id)


async def presence_stop_all(user_id, mark_offline=True):
    """Stop all presence activities and optionally request Telegram offline."""
    prefix = f"{int(user_id)}:"
    for key in [key for key in list(presence_activity_tasks) if key.startswith(prefix)]:
        await _presence_v2_stop_task(user_id, key)
    client = clients.get(str(user_id))
    runtime = presence_runtime_stats.setdefault(str(user_id), {})
    runtime.update({
        "activity_state": "idle",
        "active_action": "",
        "destination_peer": "",
        "heartbeat_at": None,
        "last_update_at": datetime.now(timezone.utc),
    })
    if mark_offline:
        if client and client.is_connected():
            try:
                if await client.is_user_authorized():
                    await client(functions.account.UpdateStatusRequest(offline=True))
                    presence_last_online_state[str(user_id)] = False
                    runtime["online_state"] = "offline"
                else:
                    runtime["online_state"] = "unknown"
            except Exception as exc:
                runtime["last_error_code"] = _presence_v2_error_code(exc)
                runtime["online_state"] = "unknown"
        else:
            runtime["online_state"] = "unknown"
    await _presence_v2_runtime_save(user_id)

async def _presence_v2_heartbeat(user_id,key,peer,label,stop_event):
    r=presence_runtime_stats.setdefault(str(user_id),{})
    while not stop_event.is_set():
        now=datetime.now(timezone.utc)
        r["heartbeat_at"]=now
        r["last_update_at"]=now
        state=presence_current_actions.get(key)
        if state: state["heartbeat_at"]=now
        await _presence_v2_runtime_save(user_id)
        if time.monotonic()-float(r.get("_last_hb_log") or 0)>=30:
            r["_last_hb_log"]=time.monotonic()
            await presence_log(user_id,"activity.heartbeat",peer=peer,action=label)
        try:
            await asyncio.wait_for(stop_event.wait(),timeout=4)
        except asyncio.TimeoutError:
            pass

async def _presence_v2_activity_task(user_id,target,stop_event):
    peer=str(target.get("peer") or "").strip()
    key=f"{int(user_id)}:{peer}"
    client=clients.get(str(user_id))
    step_index=0
    last_action=""
    try:
        while not stop_event.is_set():
            config=await presence_get_settings(user_id)
            row=await db_user(str(user_id))
            if not client or not client.is_connected() or not row or not row["account_connected"] or not row["salf_enabled"]:
                break
            _,local=_presence_v2_now_local(config)
            if not _presence_v2_engine_active(config,"activity",local):
                try: await asyncio.wait_for(stop_event.wait(),timeout=2)
                except asyncio.TimeoutError: pass
                continue
            scenario=_presence_v2_scenario(config,target)
            steps=[s for s in (scenario or {}).get("steps",[]) if str(s.get("action")) in PRESENCE_V2_ACTIONS]
            if not steps:
                try: await asyncio.wait_for(stop_event.wait(),timeout=5)
                except asyncio.TimeoutError: pass
                continue
            if str(config.get("activity_mode") or "dynamic")=="dynamic":
                choices=[s for s in steps if str(s.get("action"))!=last_action] or steps
                step=random.choice(choices)
            else:
                step=steps[step_index%len(steps)]
                step_index+=1
            action_key=str(step.get("action"))
            telegram_action,label=PRESENCE_V2_ACTIONS[action_key]
            low=max(5,min(60,int(step.get("min") or 8)))
            high=max(low,min(120,int(step.get("max") or low)))
            pause_low=max(0,int(step.get("pause_min") or 5))
            pause_high=max(pause_low,int(step.get("pause_max") or pause_low))
            duration=random.uniform(low,high)
            pause=random.uniform(pause_low,pause_high)

            if config.get("rate_limit_guard",True):
                due=float(presence_rate_next.get(key,0) or 0)
                now_m=time.monotonic()
                if due>now_m:
                    try: await asyncio.wait_for(stop_event.wait(),timeout=due-now_m)
                    except asyncio.TimeoutError: pass
                if stop_event.is_set(): break
                presence_rate_next[key]=time.monotonic()+max(3.0,float(config.get("min_action_gap_seconds") or 3))

            try:
                entity=await client.get_input_entity(peer)
                lock=presence_destination_locks.setdefault(key,asyncio.Lock())
                async with lock:
                    now=datetime.now(timezone.utc)
                    r=presence_runtime_stats.setdefault(str(user_id),{})
                    r.update({"activity_state":"active","active_action":label,"destination_peer":peer,"heartbeat_at":now,"last_update_at":now,"last_error_code":""})
                    presence_current_actions[key]={"peer":peer,"action":action_key,"label":label,"started_at":now,"heartbeat_at":now}
                    await _presence_v2_runtime_save(user_id)
                    await presence_log(user_id,"activity.started",peer=peer,action=action_key,meta={"duration":round(duration,1)})
                    hb=asyncio.create_task(_presence_v2_heartbeat(user_id,key,peer,label,stop_event))
                    try:
                        async with client.action(entity,telegram_action,delay=4.0,auto_cancel=True):
                            try: await asyncio.wait_for(stop_event.wait(),timeout=duration)
                            except asyncio.TimeoutError: pass
                    finally:
                        hb.cancel()
                        try: await hb
                        except asyncio.CancelledError: pass
                        except Exception: pass
                    last_action=action_key
                    if not stop_event.is_set():
                        r["activity_success"]=int(r.get("activity_success") or 0)+1
                    r.update({"activity_state":"idle","active_action":"","heartbeat_at":None,"last_update_at":datetime.now(timezone.utc)})
                    presence_current_actions.pop(key,None)
                    await _presence_v2_runtime_save(user_id)
                    await presence_log(user_id,"activity.stopped" if not stop_event.is_set() else "activity.cancelled",peer=peer,action=action_key)
            except FloodWaitError as exc:
                r=presence_runtime_stats.setdefault(str(user_id),{})
                r["activity_failed"]=int(r.get("activity_failed") or 0)+1
                r["last_error_code"]="TELEGRAM_FLOOD_WAIT"
                presence_rate_next[key]=time.monotonic()+max(1,int(exc.seconds))
                await _presence_v2_runtime_save(user_id)
                await presence_log(user_id,"activity.telegram_error",peer=peer,action=action_key,meta={"code":"TELEGRAM_FLOOD_WAIT","seconds":int(exc.seconds)})
                try: await asyncio.wait_for(stop_event.wait(),timeout=min(300,max(1,int(exc.seconds))))
                except asyncio.TimeoutError: pass
            except Exception as exc:
                code=_presence_v2_error_code(exc)
                r=presence_runtime_stats.setdefault(str(user_id),{})
                r["activity_failed"]=int(r.get("activity_failed") or 0)+1
                r["last_error_code"]=code
                await _presence_v2_runtime_save(user_id)
                await presence_log(user_id,"activity.destination_failed" if code.startswith("DESTINATION") else "activity.telegram_error",peer=peer,action=action_key,meta={"code":code})
                if code=="SESSION_DISCONNECTED": break
                try: await asyncio.wait_for(stop_event.wait(),timeout=45 if code.startswith("DESTINATION") else 15)
                except asyncio.TimeoutError: pass

            if not stop_event.is_set():
                try: await asyncio.wait_for(stop_event.wait(),timeout=pause)
                except asyncio.TimeoutError: pass
    except asyncio.CancelledError:
        await presence_log(user_id,"activity.cancelled",peer=peer,action=last_action)
        raise
    finally:
        presence_current_actions.pop(key,None)
        presence_activity_tasks.pop(key,None)
        presence_activity_stop_events.pop(key,None)
        presence_destination_locks.pop(key,None)
        r=presence_runtime_stats.setdefault(str(user_id),{})
        if r.get("destination_peer")==peer:
            r.update({"activity_state":"idle","active_action":"","destination_peer":"","heartbeat_at":None,"last_update_at":datetime.now(timezone.utc)})
        await _presence_v2_runtime_save(user_id)

def _presence_v2_now_local(config):
    now=datetime.now(timezone.utc)
    return now,now.astimezone(_clock_safe_timezone(str(config.get("timezone") or "UTC")))

async def _presence_v2_sync_activity(user_id,config,active):
    desired={}
    if active:
        for target in (config.get("targets") or [])[:int(config.get("max_targets_per_cycle") or 8)]:
            if not bool(target.get("enabled",True)) or not str(target.get("peer") or "").strip():
                continue
            peer=str(target["peer"]).strip()
            desired[f"{int(user_id)}:{peer}"]=target
    prefix=f"{int(user_id)}:"
    for key in [k for k in list(presence_activity_tasks) if k.startswith(prefix) and k not in desired]:
        await _presence_v2_stop_task(user_id,key)
    for key,target in desired.items():
        task=presence_activity_tasks.get(key)
        if task is None or task.done():
            ev=asyncio.Event()
            presence_activity_stop_events[key]=ev
            presence_activity_tasks[key]=asyncio.create_task(_presence_v2_activity_task(user_id,target,ev))

async def _presence_v2_watchdog(user_id):
    config=await presence_get_settings(user_id)
    if not bool(config.get("watchdog",True)): return
    now=datetime.now(timezone.utc)
    prefix=f"{int(user_id)}:"
    for key,state in list(presence_current_actions.items()):
        if not key.startswith(prefix): continue
        task=presence_activity_tasks.get(key)
        hb=state.get("heartbeat_at")
        if task and not task.done() and hb and (now-hb).total_seconds()>12:
            r=presence_runtime_stats.setdefault(str(user_id),{})
            r["last_error_code"]="HEARTBEAT_FAILED"
            await _presence_v2_runtime_save(user_id)
            await presence_log(user_id,"activity.telegram_error",peer=str(state.get("peer") or ""),action=str(state.get("action") or ""),meta={"code":"HEARTBEAT_FAILED"})
            await _presence_v2_stop_task(user_id,key)

async def _presence_apply_now_unlocked(user_id: int, force: bool = False):
    config = await presence_get_settings(user_id)
    row = await db_user(str(user_id))
    client = clients.get(str(user_id))
    if not client or not client.is_connected():
        now_m = time.monotonic()
        if not force and now_m < float(presence_unavailable_until.get(str(user_id), 0.0)):
            return {"ok": False, "reason": "account_unavailable"}
        presence_unavailable_until[str(user_id)] = now_m + 15.0
        await presence_stop_all(user_id, mark_offline=False)
        runtime = presence_runtime_stats.setdefault(str(user_id), {})
        runtime.update({"online_state": "unknown", "last_error_code": "ACCOUNT_UNAVAILABLE", "last_update_at": datetime.now(timezone.utc)})
        await _presence_v2_runtime_save(user_id)
        return {"ok": False, "reason": "account_unavailable"}
    if not row or not row["account_connected"]:
        await presence_stop_all(user_id, mark_offline=False)
        return {"ok": False, "reason": "account_unavailable"}
    presence_unavailable_until.pop(str(user_id), None)
    if not row["salf_enabled"]:
        await presence_stop_all(user_id, mark_offline=True)
        return {"ok": False, "reason": "salf_disabled"}

    try:
        if not await client.is_user_authorized():
            await presence_stop_all(user_id, mark_offline=False)
            runtime = presence_runtime_stats.setdefault(str(user_id), {})
            runtime.update({"online_state": "unknown", "last_error_code": "ACCOUNT_NOT_AUTHORIZED", "last_update_at": datetime.now(timezone.utc)})
            await _presence_v2_runtime_save(user_id)
            return {"ok": False, "reason": "ACCOUNT_NOT_AUTHORIZED"}
        _, local = _presence_v2_now_local(config)
        online_active = _presence_v2_engine_active(config, "online", local)
        if online_active:
            due = force or time.monotonic() >= float(presence_next_online.get(str(user_id), 0.0) or 0.0)
            if due:
                await client(functions.account.UpdateStatusRequest(offline=False))
                # Keep Telegram's online status refreshed without excessive API traffic.
                refresh_seconds = max(15, min(30, int(config.get("online_refresh_seconds") or 20)))
                presence_next_online[str(user_id)] = time.monotonic() + refresh_seconds
                presence_last_online_state[str(user_id)] = True
                runtime = presence_runtime_stats.setdefault(str(user_id), {})
                runtime.update({"online_state": "online", "last_update_at": datetime.now(timezone.utc), "last_error_code": ""})
                runtime["online_success"] = int(runtime.get("online_success") or 0) + 1
                await _presence_v2_runtime_save(user_id)
                await presence_log(user_id, "presence.started")
        elif presence_last_online_state.get(str(user_id)):
            await presence_mark_offline(user_id)

        activity_active = _presence_v2_engine_active(config, "activity", local)
        await _presence_v2_sync_activity(user_id, config, activity_active)
        await _presence_v2_watchdog(user_id)
        return {"ok": True, "online": bool(online_active), "activity": bool(activity_active)}
    except FloodWaitError as exc:
        runtime = presence_runtime_stats.setdefault(str(user_id), {})
        runtime.update({"online_state": "unknown", "last_error_code": "TELEGRAM_FLOOD_WAIT", "last_update_at": datetime.now(timezone.utc)})
        await _presence_v2_runtime_save(user_id)
        presence_next_online[str(user_id)] = time.monotonic() + max(1, int(exc.seconds))
        return {"ok": False, "reason": "TELEGRAM_FLOOD_WAIT"}
    except Exception as exc:
        code = _presence_v2_error_code(exc)
        runtime = presence_runtime_stats.setdefault(str(user_id), {})
        runtime.update({"online_state": "unknown", "last_error_code": code, "last_update_at": datetime.now(timezone.utc)})
        runtime["online_failed"] = int(runtime.get("online_failed") or 0) + 1
        await _presence_v2_runtime_save(user_id)
        await presence_log(user_id, "activity.telegram_error", meta={"code": code})
        if code == "SESSION_DISCONNECTED":
            try:
                await invalidate_customer_session(str(user_id), exc)
            except Exception:
                pass
        return {"ok": False, "reason": code}


async def presence_restore_runtime_state():
    """Restore last confirmed presence after a process restart."""
    if db_pool is None:
        return
    rows = await db_pool.fetch(
        """select customer_id,online_state,activity_state,active_action,
                  destination_peer,heartbeat_at,last_update_at,last_error_code
           from salf1_presence_runtime_state"""
    )
    for row in rows:
        uid = str(int(row["customer_id"]))
        online_state = str(row["online_state"] or "unknown")
        presence_last_online_state[uid] = online_state == "online"
        presence_runtime_stats[uid] = {
            "online_state": online_state,
            "activity_state": str(row["activity_state"] or "idle"),
            "active_action": str(row["active_action"] or ""),
            "destination_peer": str(row["destination_peer"] or ""),
            "heartbeat_at": row["heartbeat_at"],
            "last_update_at": row["last_update_at"],
            "last_error_code": str(row["last_error_code"] or ""),
        }
        presence_next_online[uid] = 0.0
    print(f"Presence runtime restored: {len(rows)} account(s).")


async def presence_apply_now(user_id: int, force: bool = False):
    """Serialize state mutations per account so callbacks and scheduler cannot race."""
    customer_id = str(int(user_id))
    lock = presence_apply_locks.setdefault(customer_id, asyncio.Lock())
    async with lock:
        return await _presence_apply_now_unlocked(int(user_id), force=force)


async def presence_loop():
    while True:
        try:
            if db_pool is not None:
                users = await _active_loop_users(
                    "presence",
                    """select p.customer_id
                       from salf1_presence_settings p
                       join salf1_bot_users u on u.telegram_user_id=p.customer_id
                       left join salf1_presence_runtime_state r on r.customer_id=p.customer_id
                       where (
                           coalesce((p.config->>'online_enabled')::boolean,false)=true
                           or coalesce((p.config->>'activity_enabled')::boolean,false)=true
                           or coalesce((p.config->>'typing_enabled')::boolean,false)=true
                           or coalesce(r.online_state,'offline')='online'
                       )
                       and u.account_connected=true
                       and (u.salf_enabled=true or coalesce(r.online_state,'offline')='online')""",
                    ttl=3.0)
                semaphore = asyncio.Semaphore(4)

                async def _apply(user_id):
                    async with semaphore:
                        await presence_apply_now(user_id)

                await asyncio.gather(
                    *(_apply(user_id) for user_id in users),
                    return_exceptions=True)
        except Exception as exc:
            print(f"Presence loop error: {type(exc).__name__}: {exc}")
        await asyncio.sleep(3)

async def presence_online_page(user_id):
    """Compatibility alias: old online routes open the unified Presence Center."""
    return await presence_page(user_id)

def _presence_v2_windows_text(windows,limit=8):
    lines=[]
    for i,w in enumerate((windows or [])[:limit],1):
        days="، ".join(PRESENCE_V2_DAYS.get(int(d),str(d)) for d in w.get("days") or [] if str(d).isdigit())
        lines.append(f"{i}. {days or 'همه روزها'} · {w.get('start','00:00')} → {w.get('end','23:59')}")
    return "\n".join(lines) if lines else "بدون بازه"


async def presence_activity_page(user_id):
    cfg = await presence_get_settings(user_id)
    r = presence_runtime_stats.setdefault(str(user_id), {})
    current = [v for k, v in presence_current_actions.items() if k.startswith(f"{int(user_id)}:")]
    item = current[0] if current else None
    scenario = _presence_v2_scenario(cfg, item or {}) or {}
    hb = r.get("heartbeat_at")
    hb_ok = bool(hb and (datetime.now(timezone.utc) - hb).total_seconds() <= 12)
    buttons = [
        rich_button_row(rich_button("› فعال" if cfg.get("activity_enabled") else "› غیرفعال", "prs_activity_toggle", "success" if cfg.get("activity_enabled") else "danger")),
        rich_button_row(rich_button("› پویا", "prs_activity_dynamic", "primary"), rich_button("› سناریو", "prs_activity_scenario", "primary")),
        rich_button_row(rich_button("› سناریوها", "prs_scenarios", "primary")),
        rich_button_row(rich_button("› مقصدها", "prs_destinations", "primary")),
        rich_button_row(rich_button("› زمان‌بندی فعالیت", "prs_schedule_activity", "primary")),
        rich_button_row(rich_button("› بروزرسانی", "prs_activity_refresh", "primary")),
        rich_button_row(rich_button("‹ بازگشت", "presence", "primary")),
    ]
    return capability_page(
        "فعالیت داخل چت",
        "حضور حساب را داخل گفتگو نشان می‌دهد.",
        [("فعالیت", "روشن" if cfg.get("activity_enabled") else "خاموش"),
         ("حالت", "پویا" if cfg.get("activity_mode") == "dynamic" else "سناریو"),
         ("سناریو", html.escape(str(scenario.get("name") or "انتخاب نشده است"))),
         ("مقصدهای فعال", sum(1 for t in cfg.get("targets") or [] if t.get("enabled", True))),
         ("فعالیت اکنون", html.escape(str(item.get("label"))) if item else "بدون فعالیت"),
         ("مقصد اکنون", html.escape(str(item.get("peer"))) if item else "ندارد"),
         ("بررسی خودکار", "سالم" if hb_ok else "در انتظار")],
        "برای هر مقصد یک فعالیت اجرا می‌شود. بیرون از برنامه فعالیت متوقف است و هیچ پیام واقعی ارسال نمی‌شود.",
        buttons)


async def presence_timezone_page(user_id):
    cfg = await presence_get_settings(user_id)
    buttons = selection_button_rows(
        (tz, f"prs_tz_{tz.replace('/', '_')}",
         "success" if str(cfg.get("timezone")) == tz else "primary")
        for tz in PRESENCE_V2_TZ)
    buttons.append(rich_button_row(rich_button("› ورود منطقه زمانی", "prs_tz_custom", "primary")))
    buttons.append(rich_button_row(rich_button("‹ بازگشت", "prs_online", "primary")))
    return capability_page(
        "منطقه زمانی",
        "برنامه حضور با این منطقه زمانی اجرا می‌شود.",
        [("منطقه فعلی", f"<code>{html.escape(str(cfg.get('timezone') or 'UTC'))}</code>")],
        "منطقه مورد نظر را انتخاب کنید. برای ورود دستی نام منطقه را مثل Asia/Tehran بنویسید.",
        buttons)


async def presence_schedule_page(user_id, engine):
    config = await presence_get_settings(user_id)
    engine = "activity" if engine == "activity" else "online"
    if engine == "online":
        _, local = _presence_v2_now_local(config)
        windows = _presence_v2_windows_text(config.get("online_windows") or [], 10)
        if not config.get("online_schedule_enabled") or not config.get("online_windows"):
            windows = "برنامه‌ای ثبت نشده است."
        active = _presence_v2_engine_active(config, "online", local)
        return capability_page(
            "برنامه هفتگی حضور",
            "حساب فقط در ساعت‌های انتخاب شده آنلاین می‌شود.",
            [("برنامه", "روشن" if config.get("online_enabled") and config.get("online_schedule_enabled") else "خاموش"),
             ("منطقه زمانی", f"<code>{html.escape(str(config.get('timezone') or 'UTC'))}</code>"),
             ("وضعیت اکنون", "داخل بازه" if active else "خارج از بازه")],
            "برای تغییر ساعت‌ها تنظیم برنامه هفتگی را بزنید.",
            [rich_button_row(rich_button("› تنظیم برنامه هفتگی", "prs_online_schedule", "success")),
             rich_button_row(rich_button("› توقف برنامه", "prs_schedule_clear_online", "danger")),
             rich_button_row(rich_button("‹ بازگشت", "presence", "primary"))],
            extra=html.escape(windows))
    windows = _presence_v2_windows_text(config.get("activity_windows") or [], 10)
    return capability_page(
        "زمان‌بندی فعالیت",
        "فعالیت داخل چت در این ساعت‌ها اجرا می‌شود.",
        [("فعالیت", "روشن" if config.get("activity_enabled") else "خاموش"),
         ("زمان‌بندی", "روشن" if config.get("activity_schedule_enabled") else "خاموش"),
         ("منطقه زمانی", f"<code>{html.escape(str(config.get('timezone') or 'UTC'))}</code>")],
        "بازه تازه را اضافه کنید یا برنامه را پاک کنید.",
        [rich_button_row(rich_button("› افزودن بازه", "prs_schedule_add_activity", "primary")),
         rich_button_row(rich_button("› پاک‌سازی برنامه", "prs_schedule_clear_activity", "danger")),
         rich_button_row(rich_button("‹ بازگشت", "prs_activity", "primary"))],
        extra=html.escape(windows if config.get("activity_windows") else "برنامه‌ای ثبت نشده است."))


async def presence_exceptions_page(user_id):
    cfg = await presence_get_settings(user_id)
    lines = []
    for item in (cfg.get("exceptions") or [])[:12]:
        mode = {"off": "خاموش", "on": "روشن", "window": f"{item.get('start', '00:00')} تا {item.get('end', '23:59')}"}.get(str(item.get("mode")), "خاموش")
        engine = {"all": "همه", "online": "آنلاین", "activity": "فعالیت"}.get(str(item.get("engine") or "all"), "همه")
        lines.append(f"{item.get('date')} {engine} {mode}")
    return capability_page(
        "استثناهای حضور",
        "برای روزهای خاص قانون جدا بگذارید.",
        [("تعداد استثنا", len(cfg.get("exceptions") or []))],
        "استثنا همیشه بر برنامه عادی اولویت دارد.",
        [rich_button_row(rich_button("› افزودن استثنا", "prs_exception_add", "primary")),
         rich_button_row(rich_button("› پاک‌سازی", "prs_exception_clear", "danger")),
         rich_button_row(rich_button("› بروزرسانی", "prs_exception_refresh", "primary")),
         rich_button_row(rich_button("‹ بازگشت", "presence", "primary"))],
        extra=html.escape("\n".join(lines) if lines else "استثنایی ثبت نشده است."))


async def presence_targets_page(user_id, page: int = 0):
    cfg = await presence_get_settings(user_id)
    targets = cfg.get("targets") or []
    page_size = 6
    pages = max(1, (len(targets) + page_size - 1) // page_size)
    page = max(0, min(int(page), pages - 1))
    blocks = []
    buttons = []
    for i, t in enumerate(
            targets[page * page_size:(page + 1) * page_size],
            page * page_size):
        blocks.append(f"{i + 1}. {html.escape(str(t.get('title') or t.get('peer')))} {'روشن' if t.get('enabled', True) else 'خاموش'}")
        buttons.append(rich_button_row(
            rich_button("› روشن" if t.get("enabled", True) else "› خاموش", f"prs_destination_toggle_{i}", "success" if t.get("enabled", True) else "danger"),
            rich_button("› حذف", f"prs_destination_remove_{i}", "danger")))
    nav = []
    if page > 0:
        nav.append(rich_button("‹ صفحه قبل", f"prs_destinations:{page - 1}", "primary"))
    if page < pages - 1:
        nav.append(rich_button("› صفحه بعد", f"prs_destinations:{page + 1}", "primary"))
    if nav:
        buttons.append(rich_button_row(*nav))
    buttons.extend([
        rich_button_row(rich_button("› افزودن مقصد", "prs_destination_add", "primary"),
                        rich_button("› بروزرسانی", "prs_destinations_refresh", "primary")),
        rich_button_row(rich_button("‹ بازگشت", "prs_activity", "primary")),
    ])
    if not blocks:
        return capability_page(
            "مقصدهای فعالیت",
            "فعالیت داخل این گفتگوها نشان داده می‌شود و هر مقصد تنظیم جدا دارد.",
            [("تعداد مقصد", 0)],
            "مقصدی ثبت نشده است. افزودن مقصد را بزنید و گفتگوی مورد نظر را انتخاب کنید.",
            buttons)
    page_text = selection_page(
        "مقصدهای فعالیت",
        "فعالیت داخل این گفتگوها نشان داده می‌شود و هر مقصد تنظیم جدا دارد.",
        page, pages, len(targets), page_size, "تعداد مقصد",
        "هر مقصد را جدا روشن یا خاموش کنید. برای دیدن مقصدهای دیگر صفحه بعد را بزنید.",
        buttons)
    return page_text.replace(
        "[[RICH_DIVIDER]]",
        "\n".join(blocks) + "\n\n[[RICH_DIVIDER]]", 1)


async def presence_scenarios_page(user_id, page: int = 0):
    cfg = await presence_get_settings(user_id)
    scenarios = cfg.get("scenarios") or []
    page_size = 6
    pages = max(1, (len(scenarios) + page_size - 1) // page_size)
    page = max(0, min(int(page), pages - 1))
    blocks = []
    buttons = []
    for i, sc in enumerate(
            scenarios[page * page_size:(page + 1) * page_size],
            page * page_size):
        sid = str(sc.get("id") or "")
        active = sid == str(cfg.get("active_scenario") or "")
        blocks.append(f"{i + 1}. {html.escape(str(sc.get('name') or 'سناریو'))} {'فعال' if active else 'آماده'}")
        row = [rich_button("› فعال" if active else "› فعال‌سازی", f"prs_scenario_apply_{i}", "success" if active else "primary")]
        if sid.startswith("custom_"):
            row.append(rich_button("› حذف", f"prs_scenario_delete_{i}", "danger"))
        buttons.append(rich_button_row(*row))
    nav = []
    if page > 0:
        nav.append(rich_button("‹ صفحه قبل", f"prs_scenarios:{page - 1}", "primary"))
    if page < pages - 1:
        nav.append(rich_button("› صفحه بعد", f"prs_scenarios:{page + 1}", "primary"))
    if nav:
        buttons.append(rich_button_row(*nav))
    buttons.extend([
        rich_button_row(rich_button("› ساخت سناریو", "prs_scenario_new", "primary"),
                        rich_button("› بروزرسانی", "prs_scenarios_refresh", "primary")),
        rich_button_row(rich_button("‹ بازگشت", "prs_activity", "primary")),
    ])
    if not blocks:
        return capability_page(
            "سناریوهای حضور",
            "ترتیب فعالیت داخل چت را از این فهرست انتخاب کنید.",
            [("تعداد سناریو", 0)],
            "سناریویی ثبت نشده است. ساخت سناریو را بزنید تا ترتیب دلخواه را بسازید.",
            buttons)
    page_text = selection_page(
        "سناریوهای حضور",
        "ترتیب فعالیت داخل چت را از این فهرست انتخاب کنید.",
        page, pages, len(scenarios), page_size, "تعداد سناریو",
        "حالت پویا فعالیت قبلی را پشت سر هم تکرار نمی‌کند. برای دیدن سناریوهای دیگر صفحه بعد را بزنید.",
        buttons)
    return page_text.replace(
        "[[RICH_DIVIDER]]",
        "\n".join(blocks) + "\n\n[[RICH_DIVIDER]]", 1)


async def presence_profiles_page(user_id, page: int = 0):
    cfg = await presence_get_settings(user_id)
    profiles = cfg.get("profiles") or []
    page_size = 6
    pages = max(1, (len(profiles) + page_size - 1) // page_size)
    page = max(0, min(int(page), pages - 1))
    blocks = []
    buttons = []
    for i, pr in enumerate(
            profiles[page * page_size:(page + 1) * page_size],
            page * page_size):
        active = str(pr.get("id")) == str(cfg.get("active_profile") or "")
        blocks.append(f"{i + 1}. {html.escape(str(pr.get('name') or 'پروفایل'))} {'فعال' if active else 'ذخیره‌شده'}")
        buttons.append(rich_button_row(
            rich_button("› فعال‌سازی", f"prs_profile_apply_{i}", "success" if active else "primary"),
            rich_button("› حذف", f"prs_profile_delete_{i}", "danger")))
    nav = []
    if page > 0:
        nav.append(rich_button("‹ صفحه قبل", f"prs_profiles:{page - 1}", "primary"))
    if page < pages - 1:
        nav.append(rich_button("› صفحه بعد", f"prs_profiles:{page + 1}", "primary"))
    if nav:
        buttons.append(rich_button_row(*nav))
    buttons.extend([
        rich_button_row(rich_button("› ذخیره وضعیت فعلی", "prs_profile_save", "primary"),
                        rich_button("› بروزرسانی", "prs_profiles_refresh", "primary")),
        rich_button_row(rich_button("› پاک‌سازی", "prs_profile_clear", "danger")),
        rich_button_row(rich_button("‹ بازگشت", "presence", "primary")),
    ])
    if not blocks:
        return capability_page(
            "پروفایل‌های حضور",
            "تنظیمات حضور را ذخیره و دوباره اجرا کنید.",
            [("تعداد پروفایل", 0)],
            "پروفایلی ذخیره نشده است. ذخیره وضعیت فعلی را بزنید تا تنظیم امروز نگه داشته شود.",
            buttons)
    page_text = selection_page(
        "پروفایل‌های حضور",
        "تنظیمات حضور را ذخیره و دوباره اجرا کنید.",
        page, pages, len(profiles), page_size, "تعداد پروفایل",
        "پروفایل وضعیت آنلاین و فعالیت و برنامه و مقصدها را نگه می‌دارد. برای دیدن پروفایل‌های دیگر صفحه بعد را بزنید.",
        buttons)
    return page_text.replace(
        "[[RICH_DIVIDER]]",
        "\n".join(blocks) + "\n\n[[RICH_DIVIDER]]", 1)


async def presence_advanced_page(user_id):
    cfg = await presence_get_settings(user_id)
    def state(key):
        return "روشن" if cfg.get(key) else "خاموش"
    buttons = [
        rich_button_row(rich_button("› محافظ محدودیت", "prs_adv_rate", "success" if cfg.get("rate_limit_guard") else "danger")),
        rich_button_row(rich_button("› تلاش دوباره", "prs_adv_retry", "success" if cfg.get("retry") else "danger")),
        rich_button_row(rich_button("› ثبت گزارش", "prs_adv_log", "success" if cfg.get("logging") else "danger")),
        rich_button_row(rich_button("› نگهبان اجرا", "prs_adv_watchdog", "success" if cfg.get("watchdog") else "danger")),
        rich_button_row(rich_button("› وضعیت اجرا", "prs_stats", "primary")),
        rich_button_row(rich_button("› بروزرسانی", "prs_advanced_refresh", "primary")),
        rich_button_row(rich_button("‹ بازگشت", "presence", "primary")),
    ]
    return capability_page(
        "تنظیمات پیشرفته حضور",
        "حفاظت اجرای وضعیت حضور را تنظیم کنید.",
        [("محافظ محدودیت", state("rate_limit_guard")),
         ("تلاش دوباره", state("retry")),
         ("ثبت گزارش", state("logging")),
         ("نگهبان اجرا", state("watchdog")),
         ("فاصله امن فعالیت", "حداقل 3 ثانیه"),
         ("بررسی خودکار", "هر 4 ثانیه"),
         ("مقصد هم‌زمان", int(cfg.get("max_targets_per_cycle") or 8))],
        "هیچ پیام واقعی با فعالیت داخل چت ارسال نمی‌شود.",
        buttons)


async def presence_stats_page(user_id):
    r = presence_runtime_stats.setdefault(str(user_id), {})
    hb = r.get("heartbeat_at")
    hb_ok = bool(hb and (datetime.now(timezone.utc) - hb).total_seconds() <= 12)
    online = {"online": "آنلاین", "offline": "آفلاین"}.get(str(r.get("online_state") or "offline"), "در انتظار")
    activity = {"idle": "بدون فعالیت", "running": "در حال اجرا"}.get(str(r.get("activity_state") or "idle"), "در حال اجرا")
    return capability_page(
        "وضعیت اجرای حضور",
        "سلامت وضعیت حضور را اینجا ببینید.",
        [("آنلاین بودن", online),
         ("فعالیت داخل چت", activity),
         ("فعالیت اکنون", html.escape(str(r.get("active_action") or "بدون فعالیت"))),
         ("مقصد اکنون", html.escape(str(r.get("destination_peer") or "ندارد"))),
         ("بررسی خودکار", "سالم" if hb_ok else "در انتظار"),
         ("خطا", html.escape(_presence_v2_error_text(str(r.get("last_error_code") or ""))))],
        "اگر خطایی باشد همین‌جا نوشته می‌شود.",
        [rich_button_row(rich_button("› بروزرسانی", "prs_stats_refresh", "primary")),
         rich_button_row(rich_button("‹ بازگشت", "presence", "primary"))])

async def presence_profile_save(user_id,name):
    cfg=await presence_get_settings(user_id)
    profiles=list(cfg.get("profiles") or [])
    snapshot={k:json.loads(json.dumps(cfg.get(k))) for k in (
        "online_enabled","activity_enabled","timezone","online_mode","activity_mode",
        "online_schedule_enabled","activity_schedule_enabled","online_windows",
        "activity_windows","exceptions","targets","scenarios","active_scenario"
    )}
    pid=f"profile_{secrets.token_hex(4)}"
    profiles.append({"id":pid,"name":str(name)[:50],"config":snapshot})
    cfg["profiles"]=profiles[-12:]
    cfg["active_profile"]=pid
    await presence_save_settings(user_id,cfg)

async def presence_apply_profile(user_id,index):
    cfg=await presence_get_settings(user_id)
    profiles=list(cfg.get("profiles") or [])
    if 0<=index<len(profiles):
        merged=dict(cfg)
        merged.update(json.loads(json.dumps(profiles[index].get("config") or {})))
        merged["profiles"]=profiles
        merged["active_profile"]=str(profiles[index].get("id") or "")
        await presence_save_settings(user_id,merged)
        await presence_apply_now(user_id,True)

async def presence_profile_delete(user_id,index):
    cfg=await presence_get_settings(user_id)
    profiles=list(cfg.get("profiles") or [])
    if 0<=index<len(profiles):
        deleted=profiles.pop(index)
        if str(deleted.get("id"))==str(cfg.get("active_profile")):
            cfg["active_profile"]=""
        cfg["profiles"]=profiles
        await presence_save_settings(user_id,cfg)

async def presence_profile_clear(user_id):
    cfg=await presence_get_settings(user_id)
    cfg["profiles"]=[]
    cfg["active_profile"]=""
    await presence_save_settings(user_id,cfg)

async def presence_set_timezone(user_id,tz_name):
    ZoneInfo(str(tz_name).strip())
    cfg=await presence_get_settings(user_id)
    cfg["timezone"]=str(tz_name).strip()
    await presence_save_settings(user_id,cfg)
    await presence_apply_now(user_id,True)

async def presence_add_schedule_window(user_id,engine,day_token,start,end):
    import re
    days = list(range(7)) if day_token.casefold() in {"همه","all","*"} else None
    if days is None:
        if day_token.casefold() in PRESENCE_V2_DAY_ALIASES:
            days=[PRESENCE_V2_DAY_ALIASES[day_token.casefold()]]
        else:
            try:
                day=int(day_token)
                if day not in range(7): raise ValueError
                days=[day]
            except Exception:
                raise ValueError("روز معتبر نیست.")
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",start) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",end):
        raise ValueError("زمان باید با فرمت HH:MM باشد.")
    if start == end:
        raise ValueError("ساعت شروع و پایان نمی‌توانند یکسان باشند.")
    cfg=await presence_get_settings(user_id)
    key=f"{engine}_windows"
    cfg[key]=(cfg.get(key) or [])+[{"days":days,"start":start,"end":end,"enabled":True}]
    cfg[f"{engine}_schedule_enabled"]=True
    if engine=="online": cfg["online_mode"]="schedule"
    await presence_save_settings(user_id,cfg)
    await presence_apply_now(user_id,True)

async def presence_clear_schedule(user_id,engine):
    config = await presence_get_settings(user_id)
    if engine == "online":
        config["online_windows"] = []
        config["online_schedule_enabled"] = False
        config["online_mode"] = "schedule"
        config["online_enabled"] = False
    else:
        config["activity_windows"] = []
        config["activity_schedule_enabled"] = False
    await presence_save_settings(user_id, config)
    presence_next_online[str(user_id)] = 0.0
    await presence_apply_now(user_id, True)

async def presence_add_exception(user_id,raw):
    import re
    parts=str(raw or "").strip().split()
    if len(parts)<2: raise ValueError("فرمت: 2026-10-06 off یا 2026-10-07 18:00-23:00")
    date_raw=parts[0]
    datetime.strptime(date_raw,"%Y-%m-%d")
    rule=parts[1]
    item={"date":date_raw,"engine":"all","mode":"off"}
    if rule.casefold() in {"off","خاموش"}:
        pass
    elif rule.casefold() in {"on","فعال"}:
        item["mode"]="on"
    elif re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d-(?:[01]\d|2[0-3]):[0-5]\d",rule):
        item["mode"]="window"
        item["start"],item["end"]=rule.split("-",1)
    else:
        raise ValueError("قانون استثناء معتبر نیست.")
    if len(parts)>=3 and parts[2].casefold() in {"online","activity","all"}:
        item["engine"]=parts[2].casefold()
    cfg=await presence_get_settings(user_id)
    cfg["exceptions"]=[x for x in (cfg.get("exceptions") or []) if str(x.get("date"))!=date_raw]
    cfg["exceptions"].append(item)
    await presence_save_settings(user_id,cfg)
    await presence_apply_now(user_id,True)

async def presence_target_add(user_id,peer_ref):
    client=clients.get(str(user_id))
    if not client or not client.is_connected(): raise ValueError("حساب متصل نیست.")
    entity=await client.get_entity(str(peer_ref).strip())
    if getattr(entity,"bot",False): raise ValueError("مقصد ربات پشتیبانی نمی‌شود.")
    class_name=entity.__class__.__name__
    if class_name=="User":
        kind="PV"
    elif getattr(entity,"megagroup",False) or class_name=="Chat":
        kind="گروه"
    else:
        raise ValueError("فقط PV و گروه پشتیبانی می‌شوند.")
    title=getattr(entity,"title",None) or getattr(entity,"first_name",None) or getattr(entity,"username",None) or str(entity.id)
    cfg=await presence_get_settings(user_id)
    targets=list(cfg.get("targets") or [])
    if not any(str(x.get("peer")).casefold()==str(peer_ref).strip().casefold() for x in targets):
        targets.append({"peer":str(peer_ref).strip(),"title":str(title)[:60],"kind":kind,"enabled":True,"scenario":cfg.get("active_scenario","preset_normal")})
    cfg["targets"]=targets[-20:]
    await presence_save_settings(user_id,cfg)
    await presence_apply_now(user_id,True)

async def presence_create_custom_scenario(user_id,name,raw_steps):
    steps=[]
    for token in [x.strip() for x in str(raw_steps or "").split(",") if x.strip()][:20]:
        action,bounds=(token.split(":",1) if ":" in token else (token,"8-15"))
        action=action.strip().lower()
        if action not in PRESENCE_V2_ACTIONS: raise ValueError(f"Action «{action}» معتبر نیست.")
        low,high=(int(x) for x in bounds.split("-",1))
        low=max(5,min(60,low)); high=max(low,min(120,high))
        steps.append({"action":action,"min":low,"max":high,"pause_min":5,"pause_max":15})
    if not steps: raise ValueError("حداقل یک Action لازم است.")
    cfg=await presence_get_settings(user_id)
    sid=f"custom_{secrets.token_hex(4)}"
    scenarios=list(cfg.get("scenarios") or [])
    scenarios.append({"id":sid,"name":str(name)[:50],"steps":steps,"enabled":True})
    cfg["scenarios"]=scenarios[-30:]; cfg["active_scenario"]=sid
    for t in cfg.get("targets") or []: t["scenario"]=sid
    await presence_save_settings(user_id,cfg)
    await presence_apply_now(user_id,True)


def _presence_v2_parse_clock(raw: str) -> str:
    value = str(raw or "").strip().translate(str.maketrans(
        "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"
    ))
    import re
    match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", value)
    if not match:
        raise ValueError("ساعت معتبر نیست. نمونه: 06:00")
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def _presence_v2_weekday_order():
    return [5, 6, 0, 1, 2, 3, 4]



def presence_wizard_days_page(selected_days):
    selected = {int(d) for d in (selected_days or []) if str(d).isdigit() and int(d) in range(7)}
    buttons = [
        rich_button(
            PRESENCE_V2_DAYS[day] + (" انتخاب‌شده" if day in selected else ""),
            f"prs_wiz_day_{day}",
            "success" if day in selected else None,
        )
        for day in _presence_v2_weekday_order()
    ]
    rows = [rich_button_row(*buttons[i:i + 2]) for i in range(0, len(buttons), 2)]
    rows.extend([
        rich_button_row(rich_button("› انتخاب همه روزها", "prs_wiz_all", "success" if len(selected) == 7 else None)),
        rich_button_row(rich_button("› ادامه", "prs_wiz_continue", "success")),
        rich_button_row(rich_button("‹ بازگشت", "prs_wiz_cancel", "primary")),
    ])
    return capability_page(
        "برنامه هفتگی حضور",
        "روزهای آنلاین بودن را انتخاب کنید.",
        [("مرحله", "1 از 4"), ("روزهای انتخاب‌شده", f"{len(selected)} از 7")],
        "روزهایی را انتخاب کنید که حساب باید آنلاین بماند.",
        rows)


def presence_wizard_time_page(stage, start_time="", error=""):
    if stage == "presence_wizard_start":
        heading = "ساعت شروع"
        instruction = "ساعت شروع آنلاین بودن را وارد کنید."
        progress = "2 از 4"
        back = "prs_wiz_edit_days"
    else:
        heading = "ساعت پایان"
        instruction = "ساعت پایان را وارد کنید. پایان می‌تواند در روز بعد باشد."
        progress = "3 از 4"
        back = "prs_wiz_back_start"
    rows = [("مرحله", progress), ("بخش", heading), ("نمونه", "<code>06:00</code>")]
    if start_time:
        rows.append(("ساعت شروع", f"<code>{html.escape(start_time)}</code>"))
    guide = instruction + " ساعت را با قالب 24 ساعته بنویسید."
    if error:
        guide += " " + html.escape(error)
    return capability_page(
        "برنامه هفتگی حضور", instruction, rows, guide,
        [rich_button_row(rich_button("‹ بازگشت", back, "primary"),
                         rich_button("› لغو", "prs_wiz_cancel", "danger"))])


def presence_wizard_confirm_page(days, start_time, end_time, timezone_name):
    selected = {int(d) for d in (days or [])}
    names = " و ".join(PRESENCE_V2_DAYS[d] for d in _presence_v2_weekday_order() if d in selected)
    start_m = int(start_time[:2]) * 60 + int(start_time[3:])
    end_m = int(end_time[:2]) * 60 + int(end_time[3:])
    duration = (end_m - start_m) % 1440
    hours, minutes = divmod(duration, 60)
    duration_text = f"{hours} ساعت" + (f" و {minutes} دقیقه" if minutes else "")
    end_note = "روز بعد" if end_m < start_m else "همان روز"
    return capability_page(
        "تأیید برنامه حضور",
        "برنامه را بررسی و ثبت کنید.",
        [("مرحله", "4 از 4"),
         ("روزها", html.escape(names)),
         ("ساعت شروع", f"<code>{start_time}</code>"),
         ("ساعت پایان", f"<code>{end_time}</code>"),
         ("پایان بازه", end_note),
         ("مدت بازه", duration_text),
         ("منطقه زمانی", f"<code>{html.escape(str(timezone_name))}</code>")],
        "اگر ساعت‌ها درست است ثبت برنامه را بزنید.",
        [rich_button_row(rich_button("‹ بازگشت", "prs_wiz_back_end", "primary"),
                         rich_button("› ثبت برنامه", "prs_wiz_confirm", "success")),
         rich_button_row(rich_button("› لغو", "prs_wiz_cancel", "danger"))])

async def _presence_wizard_edit(user_id, text, fallback_chat_id=None):
    state = bot_states.get(int(user_id))
    if isinstance(state, dict):
        chat_id = state.get("panel_chat_id") or fallback_chat_id
        message_id = state.get("panel_message_id")
        if chat_id and message_id:
            result = await bot_edit(int(chat_id), int(message_id), text)
            if isinstance(result, dict) and result.get("ok"):
                return result
        if chat_id:
            return await bot_send(int(chat_id), text)
    if fallback_chat_id:
        return await bot_send(int(fallback_chat_id), text)
    return None


async def handle_presence_input_state(user_id: int, chat_id: int, text: str) -> bool:
    state_obj = bot_states.get(int(user_id))
    if not isinstance(state_obj, dict):
        return False
    state = str(state_obj.get("state") or "")
    if not state.startswith("presence_"):
        return False

    if normalize_text(text) in {"لغو", "cancel", "انصراف"}:
        bot_states.pop(int(user_id), None)
        if state.startswith("presence_wizard_"):
            await _presence_wizard_edit(user_id, await presence_page(user_id), chat_id)
        else:
            await bot_send(chat_id, await presence_page(user_id))
        return True

    try:
        if state == "presence_wizard_start":
            start_time = _presence_v2_parse_clock(text)
            state_obj["start"] = start_time
            state_obj["state"] = "presence_wizard_end"
            bot_states[int(user_id)] = state_obj
            await _presence_wizard_edit(user_id, presence_wizard_time_page("presence_wizard_end", start_time), chat_id)
            return True

        if state == "presence_wizard_end":
            end_time = _presence_v2_parse_clock(text)
            start_time = str(state_obj.get("start") or "")
            if end_time == start_time:
                raise ValueError("ساعت شروع و پایان یکسان معتبر نیست. برای حضور ۲۴ ساعته حالت همیشه آنلاین را انتخاب کنید.")
            state_obj["end"] = end_time
            state_obj["state"] = "presence_wizard_confirm"
            bot_states[int(user_id)] = state_obj
            config = await presence_get_settings(user_id)
            await _presence_wizard_edit(
                user_id,
                presence_wizard_confirm_page(state_obj.get("days") or [], start_time, end_time, config.get("timezone") or "UTC"),
                chat_id,
            )
            return True

        if state == "presence_target_add":
            await presence_target_add(user_id, text)
            bot_states.pop(int(user_id), None)
            await bot_send(chat_id, await presence_targets_page(user_id))
            return True

        if state in {"presence_schedule_add_online", "presence_schedule_add_activity"}:
            parts = str(text).strip().split()
            if len(parts) != 2 or "-" not in parts[1]:
                raise ValueError("فرمت: شنبه 08:00-12:00")
            start_time, end_time = parts[1].split("-", 1)
            engine = "online" if state.endswith("_online") else "activity"
            await presence_add_schedule_window(user_id, engine, parts[0], _presence_v2_parse_clock(start_time), _presence_v2_parse_clock(end_time))
            bot_states.pop(int(user_id), None)
            await bot_send(chat_id, await presence_schedule_page(user_id, engine))
            return True

        if state == "presence_exception_add":
            await presence_add_exception(user_id, text)
            bot_states.pop(int(user_id), None)
            await bot_send(chat_id, await presence_exceptions_page(user_id))
            return True

        if state == "presence_timezone_custom":
            await presence_set_timezone(user_id, text)
            bot_states.pop(int(user_id), None)
            await bot_send(chat_id, await presence_timezone_page(user_id))
            return True

        if state == "presence_profile_save":
            await presence_profile_save(user_id, str(text).strip())
            bot_states.pop(int(user_id), None)
            await bot_send(chat_id, await presence_profiles_page(user_id))
            return True

        if state == "presence_scenario_name":
            name = str(text).strip()
            if not name:
                raise ValueError("نام سناریو را ارسال کنید.")
            bot_states[int(user_id)] = {"state": "presence_scenario_steps", "name": name}
            await bot_send(chat_id, """<b>Sᴀʟғ1 · ساخت سناریو</b>

ترتیب Actionها را بفرستید:
<code>typing:8-15,record_audio:10-20,typing:5-10</code>""")
            return True

        if state == "presence_scenario_steps":
            await presence_create_custom_scenario(user_id, str(state_obj.get("name") or "سناریو"), text)
            bot_states.pop(int(user_id), None)
            await bot_send(chat_id, await presence_scenarios_page(user_id))
            return True
    except ValueError as exc:
        if state.startswith("presence_wizard_"):
            await _presence_wizard_edit(
                user_id,
                presence_wizard_time_page(state, str(state_obj.get("start") or ""), error=str(exc)),
                chat_id,
            )
        else:
            await bot_send(chat_id, f"<b>Sᴀʟғ1 · وضعیت حضور</b>\n\n<blockquote>{html.escape(str(exc))}</blockquote>")
        return True
    except Exception as exc:
        error = _presence_v2_error_text(_presence_v2_error_code(exc))
        message = f"<b>Sᴀʟғ1 · وضعیت حضور</b>\n\n<blockquote>{html.escape(error)}</blockquote>"
        if state.startswith("presence_wizard_"):
            await _presence_wizard_edit(user_id, message, chat_id)
        else:
            await bot_send(chat_id, message)
        return True
    return False

async def presence_page(user_id):
    config = await presence_get_settings(user_id)
    row = await db_user(str(user_id))
    runtime = presence_runtime_stats.setdefault(str(user_id), {})
    _, local = _presence_v2_now_local(config)
    connected = bool(row and row["account_connected"])
    salf_enabled = bool(row and row["salf_enabled"])
    enabled = bool(config.get("online_enabled"))
    mode = str(config.get("online_mode") or "always")
    active = _presence_v2_engine_active(config, "online", local)
    mode_text = {"always": "همیشه آنلاین", "schedule": "برنامه هفتگی", "manual": "دستی"}.get(mode, "همیشه آنلاین")

    if not connected:
        live_text = "حساب متصل نیست"
    elif not salf_enabled:
        live_text = "سلف خاموش است"
    elif not enabled:
        live_text = "متوقف"
    elif active and runtime.get("online_state") == "online":
        live_text = "آنلاین"
    elif active:
        live_text = "در حال آماده‌سازی"
    else:
        live_text = "خارج از بازه برنامه"

    windows = _presence_v2_windows_text(config.get("online_windows") or [], 8)
    if mode != "schedule" or not config.get("online_schedule_enabled"):
        windows = "برنامه هفتگی انتخاب نشده است."
    actions = [
        value for key, value in presence_current_actions.items()
        if key.startswith(f"{int(user_id)}:")
    ]
    action = actions[0] if actions else None
    heartbeat = runtime.get("heartbeat_at")
    heartbeat_ok = bool(
        heartbeat and (datetime.now(timezone.utc) - heartbeat).total_seconds() <= 12
    )
    error_code = str(runtime.get("last_error_code") or "")
    health = _presence_v2_error_text(error_code) if error_code else "بدون خطای ثبت‌شده"

    stop_button = (
        rich_button_row(rich_button("› توقف وضعیت آنلاین", "prs_online_stop", "danger"))
        if enabled else ""
    )
    always_style = "success" if enabled and mode in {"always", "manual"} else "primary"
    schedule_style = "success" if enabled and mode == "schedule" else "primary"

    buttons = [
        rich_button_row(rich_button("› همیشه آنلاین", "prs_online_always", always_style)),
        rich_button_row(rich_button("› تنظیم برنامه هفتگی", "prs_online_schedule", schedule_style)),
    ]
    if stop_button:
        buttons.append(stop_button)
    buttons.extend([
        rich_button_row(rich_button("› فعالیت داخل چت", "prs_activity"), rich_button("› برنامه و استثناها", "prs_schedule")),
        rich_button_row(rich_button("› مقصدها", "prs_destinations"), rich_button("› پروفایل‌ها", "prs_profiles")),
        rich_button_row(rich_button("› منطقه زمانی", "prs_timezone"), rich_button("› تنظیمات پیشرفته", "prs_advanced")),
        rich_button_row(rich_button("› بروزرسانی", "prs_refresh")),
        rich_button_row(rich_button("‹ بازگشت", "self_features", "primary"), rich_button("› بستن پنل", "panel_close", "primary")),
    ])
    return capability_page(
        "وضعیت حضور",
        "حساب شما را آنلاین نگه می‌دارد.",
        [("حساب تلگرام", "متصل" if connected else "متصل نیست"),
         ("سلف", "روشن" if salf_enabled else "خاموش"),
         ("آنلاین بودن", "روشن" if enabled else "خاموش"),
         ("وضعیت اکنون", html.escape(live_text)),
         ("حالت اجرا", html.escape(mode_text)),
         ("منطقه زمانی", html.escape(str(config.get("timezone") or "UTC"))),
         ("برنامه هفتگی", html.escape(windows)),
         ("فعالیت جاری", html.escape(str(action.get("label") or "بدون فعالیت")) if action else "بدون فعالیت")],
        "حالت اجرا را انتخاب کنید. همیشه آنلاین حساب را آنلاین نگه می‌دارد. برنامه هفتگی فقط در ساعت‌های انتخاب شده آنلاین می‌کند.",
        buttons)


async def _salf_settings_text_fresh(user_id: int):
    row, clock_config, presence_config = await asyncio.gather(
        db_user_cached(str(user_id)),
        clock_get_settings(user_id),
        presence_get_settings(user_id),
    )
    connected = bool(row["account_connected"]) if row else False
    enabled = bool(row["salf_enabled"]) if row else False
    clock_enabled = bool(clock_config.get("enabled"))
    presence_enabled = bool(
        presence_config.get("online_enabled") or presence_config.get("typing_enabled")
    )
    return f"""<b>Sᴀʟғ1 · تنظیمات سلف</b>

قابلیت‌های سلف داخل همین بخش است.

[[RICH_DIVIDER]]

حساب تلگرام : {"متصل" if connected else "متصل نیست"}
سلف : {"روشن" if enabled else "خاموش"}
ساعت پروفایل : {"روشن" if clock_enabled else "خاموش"}
وضعیت حضور : {"روشن" if presence_enabled else "خاموش"}

[[RICH_DIVIDER]]

<blockquote>برای تغییر هر قابلیت وارد بخش قابلیت‌های سلف شوید.</blockquote>
"""


def salf_settings_markup():
    # Capabilities live inside the self settings page. The main panel
    # never lists capability names.
    return {"inline_keyboard": [
        [custom_emoji_button("› قابلیت‌های سلف", "self_features", "self")],
        [custom_emoji_button("› دعوت دوستان", "referral", "self")],
        [custom_emoji_button("‹ بازگشت", "panel", "self"),
         custom_emoji_button("› بستن پنل", "panel_close", "self")],
    ]}




async def auto_reply_groups_view(user_id: int, page: int = 0):
    client = clients.get(str(user_id))
    back = [rich_button_row(rich_button("‹ بازگشت", "self_features", "primary"))]
    if client is None or not client.is_connected():
        return capability_page("پاسخ خودکار گروه", "به عبارت‌های انتخاب شده در گروه پاسخ می‌دهد.",
            [("حساب تلگرام", "متصل نیست")],
            "برای انتخاب گروه اول حساب تلگرام را متصل کنید.", back)
    groups = []
    try:
        for dialog in await cached_dialogs(user_id, client, 100):
            if not getattr(dialog, "is_group", False):
                continue
            groups.append((int(dialog.id), str(getattr(dialog, "name", "") or dialog.id).strip()[:48]))
    except Exception as exc:
        print(f"Auto-reply group listing failed for {customer_key(str(user_id))}: {type(exc).__name__}")
        return capability_page("انتخاب گروه", "گروه پاسخ خودکار را از فهرست گروه‌های حساب انتخاب کنید.",
            [("فهرست گروه‌ها", "در دسترس نیست"), ("تنظیمات هر گروه", "جدا ذخیره می‌شود")],
            "اتصال حساب را بررسی کنید و دوباره تلاش کنید. تنظیمات قبلی گروه‌ها پاک نشده است.",
            [rich_button_row(rich_button("› تلاش دوباره", "ar_groups", "success"),
                             rich_button("‹ بازگشت", "self_features", "primary"))])
    if not groups:
        return capability_page("انتخاب گروه", "گروه پاسخ خودکار را از فهرست گروه‌های حساب انتخاب کنید.",
            [("تعداد گروه", 0), ("تنظیمات هر گروه", "جدا ذخیره می‌شود")], "گروهی در گفتگوهای حساب پیدا نشد. بعد از عضو شدن در گروه تازه‌سازی را بزنید.",
            [rich_button_row(rich_button("› تازه‌سازی", "ar_groups", "success"),
                             rich_button("‹ بازگشت", "self_features", "primary"))])
    shown, start, pages, page = selection_page_slice(
        [("› " + title, f"ar_group:{group_id}")
         for group_id, title in groups], page)
    rows = selection_button_rows(shown)
    navigation = []
    if page > 0:
        navigation.append(rich_button("‹ صفحه قبل", f"ar_groups:{page - 1}", "primary"))
    if page < pages - 1:
        navigation.append(rich_button("› صفحه بعد", f"ar_groups:{page + 1}", "primary"))
    if navigation:
        rows.append(rich_button_row(*navigation))
    rows.append(rich_button_row(rich_button("‹ بازگشت", "self_features", "primary")))
    return selection_page(
        "انتخاب گروه",
        "قانون‌های پاسخ هر گروه جدا تنظیم می‌شود و تغییر یک گروه روی گروه‌های دیگر اثر ندارد.",
        page, pages, len(groups), len(shown), "تعداد گروه",
        "گروه مورد نظر را از دکمه‌های زیر انتخاب کنید. برای دیدن گروه‌های دیگر صفحه بعد را بزنید.",
        rows, start_index=start)


async def auto_reply_group_view(user_id: int, chat_id: int, note: str = ""):
    client = clients.get(str(user_id))
    title = cached_group_title(user_id, chat_id) or str(chat_id)
    if title == str(chat_id) and client is not None and client.is_connected():
        try:
            entity = await asyncio.wait_for(
                client.get_entity(int(chat_id)), timeout=4)
            title = remember_group_title(user_id, chat_id, str(
                getattr(entity, "title", None)
                or getattr(entity, "username", None) or title)[:64])
        except Exception:
            pass
    rules = await list_auto_reply_rules(db_pool, int(user_id), int(chat_id)) if db_pool is not None else []
    extra_lines = []
    buttons = []
    if not rules:
        extra_lines.append("هنوز قانونی برای این گروه ثبت نشده است.")
    for rule in rules:
        status = "روشن" if rule["enabled"] else "خاموش"
        mode = "عبارت دقیق" if rule["match_mode"] == "exact" else "شامل عبارت"
        extra_lines.extend([
            f"قانون {int(rule['id'])} {status}",
            f"عبارت {html.escape(str(rule['trigger_text']))}",
            f"نوع تشخیص {mode}",
            f"پاسخ {html.escape(str(rule['response_text'])[:220])}",
            "محدودیت روزی یک پاسخ برای هر کاربر",
            "",
        ])
        buttons.append(rich_button_row(
            rich_button("› ویرایش", f"ar_edit:{int(chat_id)}:{int(rule['id'])}"),
            rich_button("› خاموش کردن" if rule["enabled"] else "› روشن کردن",
                        f"ar_toggle:{int(chat_id)}:{int(rule['id'])}",
                        "danger" if rule["enabled"] else "success"),
            rich_button("› حذف", f"ar_delete:{int(chat_id)}:{int(rule['id'])}", "danger")))
    buttons.insert(0, rich_button_row(rich_button("› افزودن قانون", f"ar_add:{int(chat_id)}", "success")))
    buttons.append(rich_button_row(
        rich_button("‹ بازگشت به گروه‌ها", "ar_groups", "primary"),
        rich_button("‹ بازگشت", "self_features", "primary")))
    guide = "قانون تازه اضافه کنید یا قانون‌های این گروه را ویرایش کنید."
    if note:
        guide += " " + html.escape(note)
    return capability_page(
        "پاسخ خودکار گروه", "به عبارت‌های انتخاب شده در این گروه پاسخ می‌دهد.",
        [("گروه", html.escape(title)), ("شناسه گروه", int(chat_id)),
         ("قانون‌های ثبت‌شده", len(rules))],
        guide, buttons, extra=chr(10).join(extra_lines).strip())

def member_automation_is_group(entity) -> bool:
    if entity is None or bool(getattr(entity, "broadcast", False)):
        return False
    return bool(
        getattr(entity, "megagroup", False)
        or getattr(entity, "gigagroup", False)
        or getattr(entity, "title", None)
    )


async def member_automation_resolve_group(user_id: int, chat_id: int,
                                          require_entity: bool = False):
    client = clients.get(str(user_id))
    if client is None or not client.is_connected():
        raise RuntimeError("ابتدا حساب تلگرام را متصل کنید.")
    cached_title = cached_group_title(user_id, chat_id)
    if cached_title and not require_entity:
        # The group was just listed from the account dialogs. Opening
        # its page must not wait for another Telegram entity lookup.
        return client, None, cached_title
    try:
        entity = await asyncio.wait_for(
            client.get_entity(int(chat_id)), timeout=4)
    except Exception:
        if cached_title and not require_entity:
            return client, None, cached_title
        raise
    if not member_automation_is_group(entity):
        raise ValueError("این مقصد یک گروه خصوصی یا عمومی معتبر نیست.")
    title = remember_group_title(user_id, chat_id, str(
        getattr(entity, "title", None)
        or getattr(entity, "username", None)
        or chat_id
    ).strip()[:100])
    return client, entity, title


def invalidate_group_settings_cache(user_id: int, chat_id: int):
    key = (int(user_id), int(chat_id))
    _member_settings_cache.pop(key, None)
    _pinned_settings_cache.pop(key, None)


async def cached_member_settings(user_id: int, chat_id: int):
    key = (int(user_id), int(chat_id))
    entry = _member_settings_cache.get(key)
    if entry and time.monotonic() - entry[0] < 30.0:
        return dict(entry[1])
    settings = await get_member_automation_settings(db_pool, user_id, chat_id)
    if len(_member_settings_cache) > 1024:
        _member_settings_cache.clear()
    _member_settings_cache[key] = (time.monotonic(), dict(settings))
    if settings.get("chat_title"):
        remember_group_title(user_id, chat_id, settings["chat_title"])
    return settings


async def cached_pinned_settings(user_id: int, chat_id: int):
    key = (int(user_id), int(chat_id))
    entry = _pinned_settings_cache.get(key)
    if entry and time.monotonic() - entry[0] < 30.0:
        return dict(entry[1])
    settings = await get_pinned_tag_settings(db_pool, user_id, chat_id)
    if len(_pinned_settings_cache) > 1024:
        _pinned_settings_cache.clear()
    _pinned_settings_cache[key] = (time.monotonic(), dict(settings))
    return settings



async def member_automation_groups_view(user_id: int, page: int = 0):
    client = clients.get(str(user_id))
    back = [rich_button_row(rich_button("‹ بازگشت", "self_features", "primary"))]
    if client is None or not client.is_connected():
        return capability_page("خوشامدگویی گروه", "به عضو تازه گروه خوشامد می‌گوید.",
            [("حساب تلگرام", "متصل نیست")],
            "برای انتخاب گروه اول حساب تلگرام را متصل کنید.", back)
    groups = []
    try:
        for dialog in await cached_dialogs(user_id, client, 300):
            entity = getattr(dialog, "entity", None)
            if not (getattr(dialog, "is_group", False) or getattr(entity, "megagroup", False)
                    or getattr(entity, "gigagroup", False)):
                continue
            if not member_automation_is_group(entity):
                continue
            groups.append((int(dialog.id), str(getattr(dialog, "name", "") or dialog.id).strip()[:52]))
    except Exception as exc:
        print(f"Member automation group listing failed for {customer_key(str(user_id))}: {type(exc).__name__}")
        return capability_page("انتخاب گروه", "گروه خوشامدگویی را از فهرست گروه‌های حساب انتخاب کنید.",
            [("فهرست گروه‌ها", "در دسترس نیست"), ("تنظیمات هر گروه", "جدا ذخیره می‌شود")],
            "اتصال حساب را بررسی کنید و دوباره تلاش کنید. تنظیمات قبلی گروه‌ها پاک نشده است.",
            [rich_button_row(rich_button("› تلاش دوباره", "ma_groups:0", "success"),
                             rich_button("‹ بازگشت", "self_features", "primary"))])
    if not groups:
        return capability_page("انتخاب گروه", "گروه خوشامدگویی را از فهرست گروه‌های حساب انتخاب کنید.",
            [("تعداد گروه", 0), ("تنظیمات هر گروه", "جدا ذخیره می‌شود")], "گروهی در گفتگوهای حساب پیدا نشد. بعد از عضو شدن در گروه تازه‌سازی را بزنید.",
            [rich_button_row(rich_button("› تازه‌سازی", "ma_groups:0", "success"),
                             rich_button("‹ بازگشت", "self_features", "primary"))])
    shown, start, pages, page = selection_page_slice(
        [("› " + title, f"ma_group:{group_id}")
         for group_id, title in groups], page)
    max_page = pages - 1
    buttons = selection_button_rows(shown)
    navigation = []
    if page > 0:
        navigation.append(rich_button("‹ صفحه قبل", f"ma_groups:{page - 1}", "primary"))
    if page < max_page:
        navigation.append(rich_button("› صفحه بعد", f"ma_groups:{page + 1}", "primary"))
    if navigation:
        buttons.append(rich_button_row(*navigation))
    buttons.append(rich_button_row(rich_button("‹ بازگشت", "self_features", "primary")))
    return selection_page(
        "انتخاب گروه",
        "تنظیمات خوشامدگویی هر گروه جدا ذخیره می‌شود و تغییر یک گروه روی گروه‌های دیگر اثر ندارد.",
        page, pages, len(groups), len(shown), "تعداد گروه",
        "گروه مورد نظر را از دکمه‌های زیر انتخاب کنید. برای دیدن گروه‌های دیگر صفحه بعد را بزنید.",
        buttons, start_index=start)


async def member_automation_group_view(user_id: int, chat_id: int, note: str = ""):
    try:
        client = clients.get(str(user_id))
        if client is None or not client.is_connected():
            raise RuntimeError("ابتدا حساب تلگرام را متصل کنید.")
        settings, pinned_settings = await asyncio.gather(
            cached_member_settings(user_id, chat_id),
            cached_pinned_settings(user_id, chat_id),
            return_exceptions=True,
        )
        if isinstance(settings, Exception):
            raise settings
        if isinstance(pinned_settings, Exception):
            pinned_settings = {}
        title = (cached_group_title(user_id, chat_id)
                 or str(settings.get("chat_title") or "").strip()
                 or str(chat_id))
        remember_group_title(user_id, chat_id, title)
    except Exception as exc:
        return capability_page("خوشامدگویی گروه", "به عضو تازه این گروه خوشامد می‌گوید و یادآوری پیام پین‌شده را برای عضو تازه می‌فرستد.",
            [("وضعیت", "در دسترس نیست"), ("تنظیمات گروه", "پاک نشده است")], html.escape(str(exc)),
            [rich_button_row(rich_button("‹ بازگشت به گروه‌ها", "ma_groups:0", "primary"),
                             rich_button("‹ بازگشت", "self_features", "primary"))])
    enabled = bool(settings.get("enabled"))
    welcome_enabled = bool(settings.get("welcome_enabled"))
    pin_enabled = bool(settings.get("pin_enabled"))
    pinned_ready = pinned_tag_is_configured(pinned_settings)
    guide = ("متن خوشامدگویی و یادآوری پیام پین‌شده را اینجا تنظیم کنید. "
             "تغییرها فقط برای همین گروه ذخیره می‌شود و روی گروه‌های دیگر اثر ندارد.")
    if note:
        guide += " " + html.escape(note)
    buttons = [
        rich_button_row(
            rich_button("› خاموش کردن همه" if enabled else "› روشن کردن همه",
                        f"ma_toggle:{int(chat_id)}",
                        "danger" if enabled else "success"),
            rich_button("› تگ پیام پین‌شده", f"ma_pin_tag:{int(chat_id)}",
                        "success" if pinned_ready else None)),
        rich_button_row(
            rich_button("› خوشامدگویی روشن" if welcome_enabled else "› خوشامدگویی خاموش",
                        f"ma_welcome_toggle:{int(chat_id)}",
                        "success" if welcome_enabled else "danger"),
            rich_button("› یادآوری پین روشن" if pin_enabled else "› یادآوری پین خاموش",
                        f"ma_pin_toggle:{int(chat_id)}",
                        "success" if pin_enabled else "danger")),
        rich_button_row(
            rich_button("› تنظیم متن خوشامدگویی", f"ma_edit_welcome:{int(chat_id)}"),
            rich_button("› تنظیم متن یادآوری", f"ma_edit_pin:{int(chat_id)}")),
        rich_button_row(
            rich_button("‹ بازگشت به گروه‌ها", "ma_groups:0", "primary"),
            rich_button("‹ بازگشت", "self_features", "primary")),
    ]
    return capability_page(
        "خوشامدگویی گروه",
        "به عضو تازه این گروه خوشامد می‌گوید و یادآوری پیام پین‌شده را برای او می‌فرستد.",
        [("گروه", html.escape(title)), ("شناسه گروه", int(chat_id)),
         ("وضعیت کلی", "روشن" if enabled else "خاموش"),
         ("خوشامدگویی", "روشن" if welcome_enabled else "خاموش"),
         ("یادآوری پیام پین‌شده", "روشن" if pin_enabled else "خاموش"),
         ("تگ پیام پین‌شده", "آماده" if pinned_ready else "تنظیم نشده است"),
         ("متن خوشامدگویی",
          html.escape(str(settings.get("welcome_text") or "تنظیم نشده است")[:260])),
         ("متن یادآوری پیام پین‌شده",
          html.escape(str(settings.get("pin_text") or "تنظیم نشده است")[:260]))],
        guide, buttons)

async def find_member_automation_pinned_message(client, entity):
    from telethon.tl.types import InputMessagesFilterPinned

    async for pinned_message in client.iter_messages(
        entity, limit=1, filter=InputMessagesFilterPinned
    ):
        return pinned_message
    return None


# ---------------------------------------------------------------------------
# Pinned-message reply tagging (inside the welcome section).
# Campaign: tag a configured number of currently-online members, one per
# interval (hard minimum 2 minutes), each as a reply to the configured
# pinned message. New joiners: optionally tag every future valid joiner
# the same way, ongoing and separate from the campaign target. Both share
# one persistent queue so tags never burst.
# ---------------------------------------------------------------------------
_pinned_tag_wakeup = asyncio.Event()


def _pinned_tag_status_text(settings) -> str:
    return {
        CAMPAIGN_RUNNING: "در حال انجام",
        CAMPAIGN_WAITING_ONLINE: "منتظر عضو آنلاین یا فعال",
        CAMPAIGN_PAUSED_ERROR: "متوقف به علت خطا",
        CAMPAIGN_COMPLETED: "تمام شده",
        CAMPAIGN_STOPPED: "متوقف شده",
    }.get(str(settings.get("campaign_status") or CAMPAIGN_OFF), "خاموش")


def _pinned_tag_interval_text(seconds) -> str:
    seconds = max(MIN_INTERVAL_SECONDS, int(seconds or 0))
    if seconds % 60 == 0:
        return f"{seconds // 60} دقیقه"
    return f"{seconds // 60} دقیقه و {seconds % 60} ثانیه"


def _pinned_tag_time_text(value) -> str:
    if not value:
        return "—"
    try:
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(ZoneInfo("Asia/Tehran")).strftime("%H:%M")
    except Exception:
        return "—"




PIN_TAG_INPUT_STATES = {
    "member_auto_pin_tag_link", "member_auto_pin_tag_text",
    "member_auto_pin_tag_count", "member_auto_pin_tag_interval",
}


async def apply_pin_tag_input(user_id: int, current_state: dict, text: str) -> str:
    """Save one pinned-tag setting sent by the owner; return the note.

    Shared by the bot private chat and the self account: the owner may
    send the link / mention text in the chat where the panel is open,
    in Saved Messages, or in the bot. Raises ValueError with a Persian
    message when nothing was saved.
    """
    state = str(current_state.get("state") or "")
    target_group = int(current_state.get("chat_id") or 0)
    group_title = str(current_state.get("chat_title") or target_group)
    settings = await get_pinned_tag_settings(db_pool, user_id, target_group)
    previous_target = int(settings.get("target_message_id") or 0)
    if state == "member_auto_pin_tag_link":
        client, entity, group_title = await member_automation_resolve_group(
            user_id, target_group, require_entity=True)
        parsed = await pinned_tag_validate_target(
            client, entity, target_group, text.strip())
        settings["link"] = parsed["url"]
        settings["target_message_id"] = int(parsed["message_id"])
        if previous_target and previous_target != int(parsed["message_id"]):
            note = ("لینک پیام پین‌شده جدید ذخیره شد. "
                    "تگ‌های در صف پین قبلی لغو شدند و اعضایی که "
                    "روی پین قبلی تگ شده‌اند برای این پین جدید "
                    "دوباره قابل تگ‌اند.")
        elif previous_target:
            note = ("لینک همان پیام پین‌شده ذخیره شد؛ روی همین "
                    "پین کسی دوبار تگ نمی‌شود.")
        else:
            note = "لینک پیام پین‌شده ذخیره شد."
    elif state == "member_auto_pin_tag_text":
        settings["tag_text"] = validate_tag_text(text)
        note = "متن منشن ذخیره شد."
    elif state == "member_auto_pin_tag_count":
        settings["target_count"] = parse_target_count(text)
        if int(settings.get("tagged_count") or 0) >= settings["target_count"] and str(settings.get("campaign_status")) in {CAMPAIGN_RUNNING, CAMPAIGN_WAITING_ONLINE}:
            settings["campaign_status"] = CAMPAIGN_COMPLETED
        note = "تعداد تگ ذخیره شد."
    else:
        settings["interval_seconds"] = parse_interval_seconds(text)
        note = "فاصله تگ ذخیره شد."
    await save_pinned_tag_settings(
        db_pool, user_id, target_group, group_title, settings)
    invalidate_group_settings_cache(user_id, target_group)
    _pinned_tag_wakeup.set()
    return note


async def confirm_pin_tag_in_panel(user_id: int, current_state: dict,
                                   view: str) -> bool:
    """Edit the main panel message itself with the confirmation view."""
    inline_id = current_state.get("panel_inline_message_id")
    if inline_id:
        result = await bot_edit_inline(str(inline_id), int(user_id), view)
        if isinstance(result, dict) and result.get("ok"):
            return True
    panel_chat = int(current_state.get("panel_chat_id") or 0)
    panel_message = int(current_state.get("panel_message_id") or 0)
    if panel_chat and panel_message:
        result = await bot_edit(panel_chat, panel_message, view,
                                owner_id=int(user_id))
        if isinstance(result, dict) and result.get("ok"):
            return True
    return False


async def handle_pin_tag_input(user_id: int, current_state: dict,
                               text: str) -> bool:
    """Consume a pinned-tag input and confirm it in the main panel.

    Returns True when the input was consumed (saved or rejected with a
    panel confirmation). Falls back to a bot private message only when
    the panel message itself can no longer be edited.
    """
    target_group = int(current_state.get("chat_id") or 0)
    if normalize_text(text) == normalize_text("لغو"):
        bot_states.pop(user_id, None)
        view = await pinned_tag_view(user_id, target_group, "لغو شد.")
        if not await confirm_pin_tag_in_panel(user_id, current_state, view):
            await bot_send(user_id, view)
        return True
    try:
        note = await apply_pin_tag_input(user_id, current_state, text)
    except Exception as exc:
        # Keep the state so the owner can send a corrected value.
        view = await pinned_tag_view(
            user_id, target_group,
            f"{exc} دوباره ارسال کنید یا بنویسید لغو.")
        if not await confirm_pin_tag_in_panel(user_id, current_state, view):
            await bot_send(user_id, view)
        return True
    bot_states.pop(user_id, None)
    view = await pinned_tag_view(user_id, target_group, note)
    if not await confirm_pin_tag_in_panel(user_id, current_state, view):
        await bot_send(user_id, view)
    return True

async def pinned_tag_view(user_id: int, chat_id: int, note: str = ""):
    try:
        _client, _entity, title = await member_automation_resolve_group(user_id, chat_id)
        settings = await cached_pinned_settings(user_id, chat_id)
        pending = await pinned_tag_pending_counts(
            db_pool, user_id, chat_id, int(settings.get("target_message_id") or 0))
    except Exception as exc:
        return capability_page("تگ پیام پین‌شده", "اعضا را روی پیام پین‌شده منشن می‌کند.",
            [("وضعیت", "در دسترس نیست")], html.escape(str(exc)),
            [rich_button_row(rich_button("‹ بازگشت به گروه‌ها", "ma_groups:0", "primary"))])
    ready = pinned_tag_is_configured(settings)
    status = str(settings.get("campaign_status") or CAMPAIGN_OFF)
    running = status in {CAMPAIGN_RUNNING, CAMPAIGN_WAITING_ONLINE}
    count = int(settings.get("target_count") or 50)
    guide = "هر منشن روی همان پیام پین‌شده پاسخ داده می‌شود. فقط عضو آنلاین یا فعال در 5 دقیقه اخیر انتخاب می‌شود. روی همین پیام کسی دوبار منشن نمی‌شود. فاصله کمتر از 2 دقیقه قبول نمی‌شود."
    if not ready:
        guide = "اول لینک پیام پین‌شده و متن منشن را تنظیم کنید. تا وقتی هر دو آماده نباشد منشنی ارسال نمی‌شود."
    if note:
        guide += " " + html.escape(note)
    extra = ""
    if settings.get("last_error"):
        extra = "آخرین خطا : " + html.escape(str(settings["last_error"])[:160])
    buttons = [
        rich_button_row(
            rich_button("› تنظیم لینک پیام", f"ma_pin_tag_link:{int(chat_id)}"),
            rich_button("› تنظیم متن منشن", f"ma_pin_tag_text:{int(chat_id)}")),
        rich_button_row(
            rich_button(f"› تعداد {count} نفر", f"ma_pin_tag_count:{int(chat_id)}"),
            rich_button("› فاصله " + _pinned_tag_interval_text(settings.get("interval_seconds")),
                        f"ma_pin_tag_interval:{int(chat_id)}")),
    ]
    buttons.append(rich_button_row(
        rich_button(
            "› تازه‌واردها همیشه روشن" if settings.get("new_joiner_enabled") else "› تازه‌واردها خاموش",
            f"ma_pin_tag_new:{int(chat_id)}",
            "success" if settings.get("new_joiner_enabled") else "danger"),
        rich_button("› توقف منشن", f"ma_pin_tag_stop:{int(chat_id)}", "danger")
        if running else
        rich_button(f"› شروع منشن {count} نفر",
                    f"ma_pin_tag_confirm:{int(chat_id)}", "success")))
    buttons.append(rich_button_row(
        rich_button("› بروزرسانی وضعیت", f"ma_pin_tag:{int(chat_id)}", "primary"),
        rich_button("‹ بازگشت", f"ma_group:{int(chat_id)}", "primary")))
    return capability_page(
        "تگ پیام پین‌شده", "اعضا را روی پیام پین‌شده منشن می‌کند.",
        [("گروه", html.escape(title)),
         ("آمادگی تنظیم", "آماده" if ready else "ناقص"),
         ("وضعیت منشن", _pinned_tag_status_text(settings)),
         ("پیشرفت", f"{int(settings.get('tagged_count') or 0)} از {count}"),
         ("تازه‌واردها", "همیشه روشن" if settings.get("new_joiner_enabled") else "خاموش"),
         ("فاصله هر منشن", _pinned_tag_interval_text(settings.get("interval_seconds"))),
         ("در صف", pending["campaign"] + pending["new_joiner"]),
         ("منشن بعدی", _pinned_tag_time_text(settings.get("next_attempt_at"))),
         ("لینک پیام پین‌شده",
          html.escape(str(settings.get("link") or "تنظیم نشده است"))),
         ("متن منشن",
          html.escape(str(settings.get("tag_text") or "تنظیم نشده است")[:260]))],
        guide, buttons, extra=extra)


async def pinned_tag_confirm_view(user_id: int, chat_id: int):
    try:
        _client, _entity, title = await member_automation_resolve_group(user_id, chat_id)
        settings = await get_pinned_tag_settings(db_pool, user_id, chat_id)
    except Exception as exc:
        return await pinned_tag_view(user_id, chat_id, str(exc))
    if not pinned_tag_is_configured(settings):
        return await pinned_tag_view(user_id, chat_id,
                                     "اول لینک پیام پین‌شده و متن منشن را تنظیم کنید.")
    count = int(settings.get("target_count") or 50)
    interval = int(settings.get("interval_seconds") or MIN_INTERVAL_SECONDS)
    duration = estimated_duration_seconds(count, interval)
    return capability_page(
        "تأیید شروع منشن", "منشن اعضا روی پیام پین‌شده شروع می‌شود.",
        [("گروه", html.escape(title)),
         ("لینک پیام", html.escape(str(settings.get("link") or ""))),
         ("تعداد", f"{count} نفر آنلاین"),
         ("فاصله هر منشن", _pinned_tag_interval_text(interval)),
         ("مدت تقریبی", _pinned_tag_interval_text(max(duration, MIN_INTERVAL_SECONDS)))],
        "هر منشن روی پیام پین‌شده پاسخ داده می‌شود. فقط عضو آنلاین یا فعال در 5 دقیقه اخیر انتخاب می‌شود. اگر عضو تازه‌ای نباشد کار منتظر می‌ماند.",
        [rich_button_row(rich_button("› تأیید شروع", f"ma_pin_tag_start:{int(chat_id)}", "success")),
         rich_button_row(rich_button("‹ بازگشت", f"ma_pin_tag:{int(chat_id)}", "primary"))],
        extra="متن دقیق منشن" + chr(10) + html.escape(str(settings.get("tag_text") or "")[:500]))

async def pinned_tag_validate_target(client, entity, chat_id: int, link: str):
    """Validate format, group ownership and that the message exists."""
    parsed = parse_pinned_link(link)
    username = str(getattr(entity, "username", "") or "")
    if not link_matches_group(parsed, chat_id, username):
        raise ValueError("این لینک برای گروه انتخاب‌شده نیست.")
    message = await client.get_messages(
        entity, ids=int(parsed["message_id"]))
    if isinstance(message, (list, tuple)):
        message = message[0] if message else None
    if message is None:
        raise ValueError("پیام این لینک در گروه پیدا نشد.")
    return parsed


def _pinned_tag_log(kind, customer_id, chat_id=0, **extra):
    print({"type": f"pinned_tag.{kind}",
           "customer": customer_key(str(customer_id)),
           "chat_id": int(chat_id or 0), **extra}, flush=True)


async def _pinned_tag_reserve_slot(customer_id: int, chat_id: int,
                                   interval: int) -> bool:
    """Atomically reserve the next send slot; prevents any burst."""
    row = await db_pool.fetchval("""
        update salf1_pinned_tag_settings
        set next_attempt_at = now() + ($3 * interval '1 second'),
            updated_at = now()
        where customer_id=$1 and chat_id=$2
          and (next_attempt_at is null or next_attempt_at <= now())
        returning true
    """, int(customer_id), int(chat_id),
        max(MIN_INTERVAL_SECONDS, int(interval or 0)))
    return bool(row)


async def _pinned_tag_process_one() -> bool:
    """Send at most one due pinned tag. Returns True if work was done."""
    if db_pool is None:
        return False
    # Recover a delivery stuck in processing (restart mid-send) without
    # bursting: it becomes pending again and still waits for its slot.
    await db_pool.execute("""
        update salf1_pinned_tag_deliveries
        set status='pending', updated_at=now()
        where status='processing'
          and updated_at < now() - interval '5 minutes'
    """)
    # Pending tags belong to the pin they were queued for.  If the owner
    # changed the link, supersede old-target rows instead of replying to
    # the new pin with an old queue entry.
    await db_pool.execute("""
        update salf1_pinned_tag_deliveries d
        set status='cancelled', last_error='pinned_target_changed',
            updated_at=now()
        from salf1_pinned_tag_settings s
        where s.customer_id=d.customer_id and s.chat_id=d.chat_id
          and d.status='pending'
          and d.target_message_id <> s.target_message_id
    """)
    row = await db_pool.fetchrow("""
        select d.*, s.link, s.target_message_id as current_target_message_id,
               s.tag_text, s.interval_seconds, s.campaign_status,
               s.tagged_count, s.target_count, s.new_joiner_enabled
        from salf1_pinned_tag_deliveries d
        join salf1_pinned_tag_settings s
          on s.customer_id=d.customer_id and s.chat_id=d.chat_id
        where d.status='pending' and d.next_attempt_at <= now()
          and d.target_message_id = s.target_message_id
          and d.target_message_id > 0
          and (s.next_attempt_at is null or s.next_attempt_at <= now())
          and s.link <> '' and s.tag_text <> ''
          and s.target_message_id > 0
          and (
            (d.source='campaign'
             and s.campaign_status in ('running', 'waiting_online'))
            or (d.source='new_joiner' and s.new_joiner_enabled=true)
          )
        order by d.id
        limit 1
    """)
    if not row:
        return False
    row = dict(row)
    customer_id = int(row["customer_id"])
    chat_id = int(row["chat_id"])
    if not enabled_cache.get(str(customer_id), False):
        return False
    client = clients.get(str(customer_id))
    if client is None or not client.is_connected():
        return False
    interval = max(MIN_INTERVAL_SECONDS, int(row["interval_seconds"] or 0))
    if not await _pinned_tag_reserve_slot(customer_id, chat_id, interval):
        return False
    claimed = await db_pool.fetchval("""
        update salf1_pinned_tag_deliveries
        set status='processing', attempts=attempts+1, updated_at=now()
        where id=$1 and status='pending'
        returning id
    """, int(row["id"]))
    if not claimed:
        return True
    current_target = await db_pool.fetchval("""
        select target_message_id from salf1_pinned_tag_settings
        where customer_id=$1 and chat_id=$2
    """, customer_id, chat_id)
    if int(current_target or 0) != int(row["target_message_id"] or 0):
        await db_pool.execute("""
            update salf1_pinned_tag_deliveries
            set status='cancelled', last_error='pinned_target_changed',
                updated_at=now()
            where id=$1 and status='processing'
        """, int(row["id"]))
        _pinned_tag_log("superseded", customer_id, chat_id,
                        source=row["source"])
        return True
    try:
        entity = await client.get_entity(chat_id)
        if not member_automation_is_group(entity):
            raise ValueError("not_group")
        sent = await client.send_message(
            entity, str(row["rendered_text"]), parse_mode="html",
            link_preview=False, reply_to=int(row["target_message_id"]))
        await db_pool.execute("""
            update salf1_pinned_tag_deliveries
            set status='sent', sent_message_id=$2, last_error='',
                updated_at=now()
            where id=$1
        """, int(row["id"]), int(getattr(sent, "id", 0) or 0) or None)
        if row["source"] == "campaign":
            await db_pool.execute("""
                update salf1_pinned_tag_settings
                set tagged_count = tagged_count + 1,
                    last_sent_at = now(), last_error = '',
                    campaign_status = case
                        when tagged_count + 1 >= target_count
                        then 'completed' else 'running' end,
                    updated_at = now()
                where customer_id=$1 and chat_id=$2
            """, customer_id, chat_id)
        else:
            await db_pool.execute("""
                update salf1_pinned_tag_settings
                set last_sent_at=now(), last_error='', updated_at=now()
                where customer_id=$1 and chat_id=$2
            """, customer_id, chat_id)
        _pinned_tag_log("sent", customer_id, chat_id,
                        source=row["source"],
                        attempts=int(row.get("attempts") or 0) + 1)
    except FloodWaitError as exc:
        delay = max(interval, int(getattr(exc, "seconds", 0) or 0) + 1)
        await db_pool.execute("""
            update salf1_pinned_tag_deliveries
            set status='pending', last_error='flood_wait',
                next_attempt_at = now() + ($2 * interval '1 second'),
                updated_at=now()
            where id=$1
        """, int(row["id"]), delay)
        await db_pool.execute("""
            update salf1_pinned_tag_settings
            set next_attempt_at = greatest(
                    coalesce(next_attempt_at, now()),
                    now() + ($3 * interval '1 second')),
                last_error='محدودیت موقت تلگرام؛ تگ با فاصله ادامه پیدا می‌کند.',
                updated_at=now()
            where customer_id=$1 and chat_id=$2
        """, customer_id, chat_id, delay)
        _pinned_tag_log("flood_wait", customer_id, chat_id, delay=delay)
    except Exception as exc:
        attempts = int(row.get("attempts") or 0) + 1
        permanent = type(exc).__name__ in {
            "MessageIdInvalidError", "ReplyToMessageNotFoundError",
            "ChatWriteForbiddenError", "UserBannedInChannelError",
        } or str(exc) == "not_group"
        status = "failed" if permanent or attempts >= 5 else "pending"
        delay = max(interval, min(3600, 60 * (2 ** min(attempts, 6))))
        await db_pool.execute("""
            update salf1_pinned_tag_deliveries
            set status=$2, last_error=$3,
                next_attempt_at = now() + ($4 * interval '1 second'),
                updated_at=now()
            where id=$1
        """, int(row["id"]), status, type(exc).__name__, delay)
        if permanent and row["source"] == "campaign":
            await db_pool.execute("""
                update salf1_pinned_tag_settings
                set campaign_status='paused_error',
                    last_error='پیام پین‌شده یا اجازه ارسال در گروه در دسترس نیست.',
                    updated_at=now()
                where customer_id=$1 and chat_id=$2
            """, customer_id, chat_id)
        _pinned_tag_log("failed", customer_id, chat_id,
                        source=row["source"], error=type(exc).__name__,
                        status=status)
    return True


async def _pinned_tag_campaign_step() -> bool:
    """Queue the next online campaign member, or wait for one."""
    if db_pool is None:
        return False
    rows = await db_pool.fetch("""
        select * from salf1_pinned_tag_settings
        where campaign_status in ('running', 'waiting_online')
          and link <> '' and tag_text <> '' and target_message_id > 0
          and tagged_count < target_count
          and (next_attempt_at is null or next_attempt_at <= now())
        order by updated_at
        limit 5
    """)
    worked = False
    for raw in rows:
        settings = dict(raw)
        customer_id = int(settings["customer_id"])
        chat_id = int(settings["chat_id"])
        if not enabled_cache.get(str(customer_id), False):
            continue
        client = clients.get(str(customer_id))
        if client is None or not client.is_connected():
            continue
        pending = await pinned_tag_pending_counts(
            db_pool, customer_id, chat_id,
            int(settings.get("target_message_id") or 0))
        if pending["campaign"] or pending["new_joiner"]:
            continue
        worked = True
        try:
            entity = await client.get_entity(chat_id)
            if not member_automation_is_group(entity):
                raise ValueError("not_group")
            excluded = await pinned_tag_excluded_user_ids(
                db_pool, customer_id, chat_id,
                int(settings.get("target_message_id") or 0))
            owner_id = int(me_cache.get(str(customer_id)) or customer_id)
            # Telegram hides exact online status for many members, so a
            # busy group can show nobody as UserStatusOnline.  Members
            # who sent a message here in the last few minutes are
            # demonstrably active now; use them first, then fall back to
            # confirmed-online participants.  Sleeping/offline members
            # are still never selected.
            recent_messages = []
            async for recent_message in client.iter_messages(
                    entity, limit=300):
                recent_messages.append(recent_message)
                sent_at = getattr(recent_message, "date", None)
                if sent_at is not None:
                    if sent_at.tzinfo is None:
                        sent_at = sent_at.replace(tzinfo=timezone.utc)
                    if (datetime.now(timezone.utc) - sent_at).total_seconds() > 300:
                        break
            recent_ids = recent_active_sender_ids(
                recent_messages, owner_id=owner_id, excluded_ids=excluded)
            candidate = None
            candidate_source = ""
            for sender_id in recent_ids:
                sender = await client.get_entity(sender_id)
                if getattr(sender, "bot", False) \
                        or getattr(sender, "deleted", False):
                    continue
                candidate = sender
                candidate_source = "recent_activity"
                break
            participants_count = 0
            status_counts = {}
            if candidate is None:
                users = list(await client.get_participants(
                    entity, limit=10000))
                participants_count = len(users)
                for participant in users:
                    status_name = type(
                        getattr(participant, "status", None)).__name__
                    status_counts[status_name] = \
                        status_counts.get(status_name, 0) + 1
                candidate = select_online_candidate(
                    users, owner_id=owner_id, excluded_ids=excluded)
                if candidate is not None:
                    candidate_source = "confirmed_online"
            if candidate is None:
                await db_pool.execute("""
                    update salf1_pinned_tag_settings
                    set campaign_status='waiting_online',
                        next_attempt_at = now() + ($3 * interval '1 second'),
                        updated_at=now()
                    where customer_id=$1 and chat_id=$2
                      and campaign_status in ('running', 'waiting_online')
                """, customer_id, chat_id, WAITING_RECHECK_SECONDS)
                _pinned_tag_log(
                    "waiting_online", customer_id, chat_id,
                    recent_active=len(recent_ids),
                    participants=participants_count,
                    status_counts=status_counts)
                continue
            rendered = render_pinned_tag(settings["tag_text"], candidate)
            inserted = await enqueue_pinned_tag(
                db_pool, customer_id, chat_id, int(candidate.id),
                "campaign", rendered,
                campaign_id=int(settings.get("campaign_id") or 1),
                target_message_id=int(
                    settings.get("target_message_id") or 0),
                target_link=str(settings.get("link") or ""))
            if inserted:
                await db_pool.execute("""
                    update salf1_pinned_tag_settings
                    set campaign_status='running', updated_at=now()
                    where customer_id=$1 and chat_id=$2
                """, customer_id, chat_id)
                _pinned_tag_log("queued", customer_id, chat_id,
                                source="campaign",
                                candidate_source=candidate_source)
        except FloodWaitError as exc:
            delay = max(WAITING_RECHECK_SECONDS,
                        int(getattr(exc, "seconds", 0) or 0) + 1)
            await db_pool.execute("""
                update salf1_pinned_tag_settings
                set next_attempt_at = now() + ($3 * interval '1 second'),
                    last_error='محدودیت موقت تلگرام؛ تگ با فاصله ادامه پیدا می‌کند.',
                    updated_at=now()
                where customer_id=$1 and chat_id=$2
            """, customer_id, chat_id, delay)
        except Exception as exc:
            await db_pool.execute("""
                update salf1_pinned_tag_settings
                set campaign_status='paused_error',
                    last_error='فهرست اعضای گروه در دسترس نیست.',
                    updated_at=now()
                where customer_id=$1 and chat_id=$2
            """, customer_id, chat_id)
            _pinned_tag_log("campaign_failed", customer_id, chat_id,
                            error=type(exc).__name__)
    return worked


async def pinned_tag_loop():
    while True:
        try:
            if db_pool is not None:
                if await _pinned_tag_process_one():
                    continue
                if await _pinned_tag_campaign_step():
                    # A freshly queued campaign tag is due immediately;
                    # its slot reservation still enforces the spacing.
                    continue
        except Exception as exc:
            print(f"Pinned tag loop error: {type(exc).__name__}",
                  flush=True)
        try:
            await asyncio.wait_for(_pinned_tag_wakeup.wait(), timeout=15)
        except asyncio.TimeoutError:
            pass
        _pinned_tag_wakeup.clear()



_member_outbox_wakeup = asyncio.Event()

def _ma_log(kind, customer_id, chat_id=0, user_id=0, **extra):
    print({"type": f"member_automation.{kind}", "customer": customer_key(str(customer_id)),
           "chat_id": int(chat_id or 0), "user_id": int(user_id or 0), **extra}, flush=True)


def _ma_user_field(user, key):
    if isinstance(user, dict):
        return str(user.get(key) or "").strip()
    return str(getattr(user, key, "") or "").strip()

def _ma_profile_dict(user, uid):
    return {
        "id": int(uid),
        "username": _ma_user_field(user, "username").lstrip("@"),
        "first_name": _ma_user_field(user, "first_name"),
        "last_name": _ma_user_field(user, "last_name"),
        # Telethon User.ref carries the access hash; tg://user?id= alone
        # can render as plain untagged text when the hash is not cached.
        "mention_ref": _ma_user_field(user, "ref"),
    }

def _ma_profile_complete(profile):
    return bool(profile.get("username")) or (
        bool(profile.get("first_name")) and profile["first_name"] != "کاربر"
        and bool(profile.get("mention_ref"))
    )

async def member_automation_resolve_profile(client, entity, uid, known=None):
    """Targeted profile lookup for one joining member; never scans members.

    Join updates often carry only the numeric id (or a min user), which
    used to render the fallback name «کاربر» with an untagged link.
    Resolve the real name/username/ref via the participant endpoint.
    """
    uid = int(uid)
    profile = _ma_profile_dict(known, uid) if known is not None else {
        "id": uid, "username": "", "first_name": "", "last_name": "", "mention_ref": ""}
    if _ma_profile_complete(profile):
        return profile
    from telethon.tl.types import PeerUser
    for attempt in range(3):
        candidates = []
        try:
            candidates.append(await asyncio.wait_for(client.get_entity(PeerUser(uid)), timeout=5))
        except Exception:
            pass
        if entity is not None:
            try:
                result = await asyncio.wait_for(
                    client(functions.channels.GetParticipantRequest(entity, PeerUser(uid))),
                    timeout=5)
                candidates.extend(getattr(result, "users", None) or [])
            except Exception:
                pass
        for cand in candidates:
            if int(getattr(cand, "id", 0) or 0) != uid:
                continue
            got = _ma_profile_dict(cand, uid)
            for key, value in got.items():
                if value and not profile.get(key):
                    profile[key] = value
            if _ma_profile_complete(profile):
                return profile
        if attempt < 2:
            await asyncio.sleep(0.7 * (attempt + 1))
    return profile

async def handle_member_automation_chat_action(event, customer_id: str, join_at=None):
    if db_pool is None or not enabled_cache.get(customer_id, False):
        _ma_log("skip", customer_id, getattr(event, "chat_id", 0), reason="db_or_account_disabled")
        return
    if not (bool(getattr(event, "user_joined", False)) or bool(getattr(event, "user_added", False))):
        return
    chat_id = int(getattr(event, "chat_id", 0) or 0)
    action_message = getattr(event, "message", None) or getattr(event, "action_message", None)
    action_message_id = int(getattr(action_message, "id", 0) or getattr(event, "id", 0) or 0)
    if chat_id == 0 or action_message_id <= 0:
        _ma_log("skip", customer_id, chat_id, reason="missing_ids")
        return
    client = clients.get(customer_id)
    if client is None or not client.is_connected():
        _ma_log("skip", customer_id, chat_id, reason="client_disconnected")
        return
    try:
        entity = await event.get_chat()
    except Exception:
        entity = await client.get_entity(chat_id)
    if not member_automation_is_group(entity):
        _ma_log("skip", customer_id, chat_id, reason="not_group")
        return
    settings = await get_member_automation_settings(db_pool, int(customer_id), chat_id)
    try:
        pinned_settings = await get_pinned_tag_settings(
            db_pool, int(customer_id), chat_id)
    except Exception:
        pinned_settings = {}
    pinned_new_joiner = bool(
        pinned_settings.get("new_joiner_enabled")
        and pinned_tag_is_configured(pinned_settings))
    member_enabled = bool(settings.get("enabled"))
    if not member_enabled and not pinned_new_joiner:
        _ma_log("skip", customer_id, chat_id, reason="settings_disabled")
        return
    welcome_enabled = member_enabled and bool(settings.get("welcome_enabled"))
    # The configured pinned-tag flow replaces the legacy pin reminder so a
    # new joiner is never tagged twice on the pinned message. When it is
    # off or unconfigured, the existing reminder behaviour is unchanged.
    pin_enabled = (
        member_enabled and bool(settings.get("pin_enabled"))
        and not pinned_new_joiner)
    if not welcome_enabled and not pin_enabled and not pinned_new_joiner:
        _ma_log("skip", customer_id, chat_id, reason="all_deliveries_disabled")
        return
    users = list(getattr(event, "users", None) or [])
    if not users:
        try: users = list(await event.get_users() or [])
        except Exception: users = []
    if not users:
        try:
            user = await event.get_user()
            users = [user] if user is not None else []
        except Exception: users = []
    if not users:
        _ma_log("skip", customer_id, chat_id, reason="no_users")
        return
    own_user_id = int(me_cache.get(customer_id) or 0)
    title = str(getattr(entity, "title", "") or chat_id)
    async def _enrich(u):
        uid = int((u.get("id") if isinstance(u, dict) else getattr(u, "id", 0)) or 0)
        if uid <= 0 or uid == own_user_id:
            return u
        profile = await member_automation_resolve_profile(client, entity, uid, u)
        _ma_log("profile", customer_id, chat_id, uid,
                resolved=bool(profile.get("username") or profile.get("first_name")),
                has_ref=bool(profile.get("mention_ref")))
        return profile
    users = list(await asyncio.gather(*(_enrich(u) for u in users)))
    async def enqueue_user(user):
        user_id = int((user.get("id") if isinstance(user, dict) else getattr(user, "id", 0)) or 0)
        if user_id <= 0 or user_id == own_user_id:
            _ma_log("skip", customer_id, chat_id, user_id, reason="self_or_invalid")
            return
        for delivery_type, enabled, template in (
            ("welcome", welcome_enabled, settings.get("welcome_text")),
            ("pin", pin_enabled, settings.get("pin_text")),
        ):
            if not enabled: continue
            if await recent_member_automation_delivery(
                    db_pool, int(customer_id), chat_id, user_id, delivery_type,
                    since=join_at):
                _ma_log("duplicate_recent", customer_id, chat_id, user_id,
                        delivery_type=delivery_type,
                        action_message_id=action_message_id)
                continue
            rendered = render_member_automation_message(str(template or ""), user, title)
            # Retry only the DB enqueue briefly; the outbox then owns delivery.
            for attempt in range(3):
                try:
                    inserted = await enqueue_member_automation_delivery(
                        db_pool, int(customer_id), chat_id, action_message_id,
                        user_id, delivery_type, rendered)
                    _ma_log("queued" if inserted else "duplicate", customer_id, chat_id, user_id,
                            delivery_type=delivery_type, action_message_id=action_message_id)
                    break
                except Exception as exc:
                    if attempt == 2: raise
                    await asyncio.sleep(0.5 * (attempt + 1))
        if pinned_new_joiner:
            # Ongoing for every future valid joiner, separate from the
            # campaign target, through the shared anti-spam queue. The
            # join key makes the same join exactly-once across the
            # service-message / participant / admin-log paths, and old
            # joins are never replayed (recovery window stays 5 minutes).
            try:
                if await recent_pinned_tag_delivery(
                        db_pool, int(customer_id), chat_id, user_id,
                        since=join_at,
                        target_message_id=int(
                            pinned_settings.get("target_message_id") or 0)):
                    _pinned_tag_log("duplicate", customer_id, chat_id,
                                    source="new_joiner")
                    return
                rendered = render_pinned_tag(
                    pinned_settings.get("tag_text"), user)
                inserted = await enqueue_pinned_tag(
                    db_pool, int(customer_id), chat_id, user_id,
                    "new_joiner", rendered,
                    join_key=f"{action_message_id}",
                    target_message_id=int(
                        pinned_settings.get("target_message_id") or 0),
                    target_link=str(pinned_settings.get("link") or ""))
                _pinned_tag_log(
                    "queued" if inserted else "duplicate",
                    customer_id, chat_id, source="new_joiner")
                if inserted:
                    _pinned_tag_wakeup.set()
            except Exception as exc:
                _pinned_tag_log("enqueue_failed", customer_id, chat_id,
                                error=type(exc).__name__)
    # No cooldown, no merging: every joining user is enqueued independently.
    await asyncio.gather(*(enqueue_user(u) for u in users))
    _member_outbox_wakeup.set()

async def _deliver_member_outbox_row(row):
    customer_id = str(row["customer_id"]); chat_id = int(row["chat_id"]); user_id = int(row["user_id"])
    try:
        client = clients.get(customer_id)
        if client is None or not client.is_connected():
            raise ConnectionError("client_disconnected")
        entity = await client.get_entity(chat_id)
        rendered_text = str(row["rendered_text"] or "")
        import re as _re
        _m = _re.search(r'tg://user\?id=(\d+)', rendered_text)
        if _m:
            profile = await member_automation_resolve_profile(
                client, entity, int(_m.group(1)))
            if profile.get("mention_ref"):
                # Upgrade to the reliable ref link while keeping the exact
                # rendered name as the clickable profile tag. Never swap
                # the linked name for @username here.
                display = " ".join(
                    x for x in (profile["first_name"], profile["last_name"]) if x)
                def _upgrade_name_link(match):
                    label = match.group(1)
                    if label == "کاربر" and display:
                        label = html.escape(display)
                    return (f'<a href="tg://user?ref={profile["mention_ref"]}">'
                            f"{label}</a>")
                rendered_text = _re.sub(
                    r'<a href="tg://user\?id=\d+">(.*?)</a>',
                    _upgrade_name_link, rendered_text, flags=_re.DOTALL)
            elif profile.get("username") or profile.get("first_name"):
                # Profile is known; keep the tg://user?id= name link as
                # rendered instead of replacing the name with @username.
                pass
            elif int(row.get("attempts") or 1) <= 3:
                raise ConnectionError("mention_profile_unresolved")
        options = {"parse_mode": "html", "link_preview": False}
        if row["delivery_type"] == "pin":
            pinned = await find_member_automation_pinned_message(client, entity)
            if pinned is None:
                await mark_member_automation_sent(db_pool, row, 0)
                _ma_log("skip", customer_id, chat_id, user_id, reason="no_pinned_message")
                return
            options["reply_to"] = int(pinned.id)
        sent = await client.send_message(entity, rendered_text, **options)
        await mark_member_automation_sent(db_pool, row, getattr(sent, "id", 0))
        _ma_log("sent", customer_id, chat_id, user_id, delivery_type=row["delivery_type"],
                message_id=int(getattr(sent, "id", 0) or 0), attempts=int(row.get("attempts") or 0))
    except FloodWaitError as exc:
        delay = max(1, int(getattr(exc, "seconds", 30) or 30))
        status = await mark_member_automation_retry(db_pool, row, f"FloodWait {delay}s", delay)
        _ma_log("retry", customer_id, chat_id, user_id, reason="flood_wait", delay=delay, status=status)
    except Exception as exc:
        attempts = int(row.get("attempts") or 1)
        delay = min(300, 2 ** min(attempts, 8))
        try:
            status = await mark_member_automation_retry(db_pool, row, f"{type(exc).__name__}: {exc}", delay)
        except Exception:
            status = "pending"
        _ma_log("retry", customer_id, chat_id, user_id, reason=type(exc).__name__, delay=delay, status=status)

async def member_automation_outbox_loop():
    while True:
        try:
            if db_pool is not None:
                rows = await claim_due_member_automation_deliveries(db_pool, 20)
                if rows:
                    await asyncio.gather(*(_deliver_member_outbox_row(r) for r in rows))
                    continue
        except Exception as exc:
            print(f"Member automation outbox loop error: {type(exc).__name__}: {exc}", flush=True)
        try:
            await asyncio.wait_for(_member_outbox_wakeup.wait(), timeout=5)
        except asyncio.TimeoutError:
            pass
        _member_outbox_wakeup.clear()

async def handle_member_automation_raw_update(update, customer_id: str):
    """All join paths; ID-based mention, never scan participants.

    A join must never be dropped silently: every join-shaped update is
    logged, and anything this live path misses (sleep, disconnect, a
    participant-only update) is recovered by the reconciliation scan.
    """
    update_name = type(update).__name__
    if update_name == "UpdateChannelParticipant":
        prev = getattr(update, "prev_participant", None)
        new = getattr(update, "new_participant", None)
        if participant_update_is_join(
                type(prev).__name__ if prev is not None else "",
                type(new).__name__ if new is not None else ""):
            channel_id = int(getattr(update, "channel_id", 0) or 0)
            user_id = int(getattr(update, "user_id", 0) or 0)
            chat_id = int(f"-100{channel_id}") if channel_id > 0 else 0
            _ma_log("received", customer_id, chat_id, user_id,
                    action="UpdateChannelParticipant", users=1)
            if chat_id and user_id:
                # Welcome straight from the participant update; do not wait
                # for a service message that may never arrive. The recent
                # delivery check stops a second welcome when the service
                # message or the admin-log scan sees the same join.
                qts = int(getattr(update, "qts", 0) or 0)
                client = clients.get(customer_id)
                if client is not None and client.is_connected():
                    entity = await client.get_entity(chat_id)
                    class ParticipantJoinEvent:
                        user_joined = True; user_added = True
                        def __init__(self):
                            self.chat_id = chat_id
                            self.message = type("M", (), {
                                "id": PARTICIPANT_ACTION_OFFSET + qts})()
                            self.users = [{"id": user_id}]
                        async def get_chat(self): return entity
                    await handle_member_automation_chat_action(
                        ParticipantJoinEvent(), customer_id,
                        join_at=getattr(update, "date", None))
                _spawn_callback_task(
                    member_automation_reconcile_chat_later(
                        customer_id, chat_id, "participant_update"))
        return
    message = getattr(update, "message", None)
    action = getattr(message, "action", None)
    if message is None or action is None:
        return
    action_name = type(action).__name__
    if action_name not in JOIN_ACTION_NAMES:
        return
    peer = getattr(message, "peer_id", None)
    from telethon import utils as telethon_utils
    chat_id = int(telethon_utils.get_peer_id(peer)) if peer is not None else 0
    action_message_id = int(getattr(message, "id", 0) or 0)
    sender_id = int(getattr(getattr(message, "from_id", None), "user_id", 0) or 0)
    user_ids = extract_join_user_ids(
        action_name, getattr(action, "users", None), sender_id)
    _ma_log("received", customer_id, chat_id, action=action_name,
            users=len(user_ids), action_message_id=action_message_id)
    if db_pool is None or not enabled_cache.get(customer_id, False):
        _ma_log("skip", customer_id, chat_id,
                reason="db_or_account_disabled", action=action_name)
        return
    if chat_id == 0 or action_message_id <= 0:
        _ma_log("skip", customer_id, chat_id, reason="missing_ids",
                action=action_name)
        return
    if not user_ids:
        _ma_log("skip", customer_id, chat_id, reason="no_user_ids",
                action=action_name)
        return
    client = clients.get(customer_id)
    if client is None or not client.is_connected():
        _ma_log("skip", customer_id, chat_id, reason="client_disconnected",
                action=action_name)
        return
    entity = await client.get_entity(peer)
    # Profiles already carried by the update are free; otherwise ID mention.
    profiles = {}
    for u in (getattr(update, "users", None) or []):
        uid = int(getattr(u, "id", 0) or 0)
        if uid: profiles[uid] = u
    async def resolve_profile(uid):
        if uid in profiles:
            return profiles[uid]
        # One targeted lookup (never a participant scan) so a member who
        # has a username is not mistaken for one without it.
        try:
            return await asyncio.wait_for(client.get_entity(uid), timeout=5)
        except Exception:
            return {"id": uid, "username": "", "first_name": "", "last_name": ""}
    users = list(await asyncio.gather(*(resolve_profile(uid) for uid in user_ids)))
    class RawMemberJoinEvent:
        user_joined = True; user_added = True
        def __init__(self):
            self.chat_id = chat_id; self.message = message; self.users = users
        async def get_chat(self): return entity
    await handle_member_automation_chat_action(
        RawMemberJoinEvent(), customer_id,
        join_at=getattr(message, "date", None))


_member_reconcile_locks: dict = {}
# History fallback only: a busy group pushes a join out of a small fixed
# window in minutes, so scan deep enough to cover the whole window.
MEMBER_RECONCILE_SCAN_LIMIT = 1500
MEMBER_RECONCILE_DEEP_SCAN_LIMIT = 6000


async def _reconcile_enqueue(customer_id, chat_id, entity, action_id, user_ids, reason, join_at=None):
    _ma_log("reconcile", customer_id, chat_id,
            action_message_id=action_id, users=len(user_ids), reason=reason)
    class ReconcileJoinEvent:
        user_joined = True; user_added = True
        def __init__(self):
            self.chat_id = int(chat_id)
            self.message = type("M", (), {"id": int(action_id)})()
            self.users = [{"id": uid} for uid in user_ids]
        async def get_chat(self): return entity
    await handle_member_automation_chat_action(
        ReconcileJoinEvent(), customer_id, join_at=join_at)


async def _reconcile_admin_log(client, customer_id, chat_id, entity, reason, now):
    """Recover joins from the group admin log; None if unavailable.

    The admin log lists join events directly, so a busy group cannot push
    an accepted join out of the scan window the way message history does.
    """
    from telethon.tl.types import ChannelAdminLogEventsFilter
    try:
        result = await asyncio.wait_for(
            client(functions.channels.GetAdminLogRequest(
                entity, q="", max_id=0, min_id=0, limit=100,
                events_filter=ChannelAdminLogEventsFilter(
                    join=True, invite=True))),
            timeout=20)
    except Exception as exc:
        _ma_log("scan_admin_log_unavailable", customer_id, chat_id,
                reason=type(exc).__name__)
        return None
    events = list(getattr(result, "events", None) or [])
    joins = []
    for event in events:
        action = getattr(event, "action", None)
        participant = getattr(action, "participant", None)
        uid = admin_log_join_user_id(
            type(action).__name__ if action is not None else "",
            getattr(event, "user_id", 0),
            getattr(participant, "user_id", 0))
        if uid <= 0:
            continue
        if not join_message_is_recent(
                getattr(event, "date", None), now,
                MEMBER_RECONCILE_WINDOW_SECONDS):
            continue
        joins.append((int(getattr(event, "id", 0) or 0), uid,
                      getattr(event, "date", None)))
    existing = await existing_member_automation_deliveries(
        db_pool, int(customer_id), int(chat_id),
        [ADMIN_LOG_ACTION_OFFSET + event_id for event_id, _uid, _d in joins])
    try:
        _pinned = await get_pinned_tag_settings(
            db_pool, int(customer_id), int(chat_id))
        _pinned_new = bool(
            _pinned.get("new_joiner_enabled")
            and pinned_tag_is_configured(_pinned))
    except Exception:
        _pinned = {}
        _pinned_new = False
    recovered = 0
    skipped_existing = 0
    for event_id, uid, event_date in reversed(joins):  # oldest first
        if event_id <= 0:
            continue
        if (ADMIN_LOG_ACTION_OFFSET + event_id, uid, "welcome") in existing:
            if not _pinned_new or await recent_pinned_tag_delivery(
                    db_pool, int(customer_id), int(chat_id), uid,
                    since=event_date,
                    target_message_id=int(
                        _pinned.get("target_message_id") or 0)):
                skipped_existing += 1
                continue
        recovered += 1
        try:
            await _reconcile_enqueue(
                customer_id, chat_id, entity,
                ADMIN_LOG_ACTION_OFFSET + event_id, [uid], reason,
                join_at=event_date)
        except Exception as exc:
            _ma_log("reconcile_error", customer_id, chat_id, uid,
                    reason=type(exc).__name__)
    return {"source": "admin_log", "events": len(events),
            "joins": len(joins), "recovered": recovered,
            "skipped_existing": skipped_existing}


async def _reconcile_history(client, customer_id, chat_id, entity, reason,
                             scan_limit, wanted_types, now):
    joins = []
    scanned = 0
    recovered = 0

    async def flush(chunk):
        nonlocal recovered
        if not chunk:
            return
        existing = await existing_member_automation_deliveries(
            db_pool, int(customer_id), int(chat_id),
            [action_id for action_id, _uids, _date in chunk])
        for action_id, user_ids, msg_date in reversed(chunk):
            missing = [
                uid for uid in user_ids
                if any((action_id, uid, kind) not in existing
                       for kind in wanted_types)]
            if not missing:
                continue
            recovered += len(missing)
            await _reconcile_enqueue(
                customer_id, chat_id, entity, action_id, missing, reason,
                join_at=msg_date)

    async for msg in client.iter_messages(entity, limit=int(scan_limit)):
        scanned += 1
        msg_date = getattr(msg, "date", None)
        if msg_date is not None and not join_message_is_recent(
                msg_date, now, MEMBER_RECONCILE_WINDOW_SECONDS):
            if (now - msg_date).total_seconds() > MEMBER_RECONCILE_WINDOW_SECONDS:
                break
            continue
        action = getattr(msg, "action", None)
        action_name = type(action).__name__ if action is not None else ""
        if action_name not in JOIN_ACTION_NAMES:
            continue
        sender_id = int(getattr(
            getattr(msg, "from_id", None), "user_id", 0) or 0)
        user_ids = extract_join_user_ids(
            action_name, getattr(action, "users", None), sender_id)
        if user_ids and int(getattr(msg, "id", 0) or 0) > 0:
            joins.append((int(msg.id), user_ids, msg_date))
            if len(joins) >= 20:
                # Process in chunks so a FloodWait mid-scan cannot lose
                # joins already found.
                await flush(joins); joins = []
    await flush(joins)
    return {"source": "history", "scanned": scanned, "recovered": recovered}


async def member_automation_reconcile_chat(customer_id: str, chat_id: int,
                                           reason: str = "periodic",
                                           scan_limit: int = MEMBER_RECONCILE_SCAN_LIMIT):
    """Recover welcomes whose live join update was missed.

    Admin log first (join events directly, immune to busy-group message
    volume), history scan as fallback. Every pass logs a heartbeat so a
    silent failure can never hide again. Dedup makes reruns harmless.
    """
    if db_pool is None or not enabled_cache.get(customer_id, False):
        _ma_log("scan_skip", customer_id, chat_id,
                reason="db_or_account_disabled", scan_reason=reason)
        return
    lock = _member_reconcile_locks.setdefault(
        (str(customer_id), int(chat_id)), asyncio.Lock())
    if lock.locked():
        _ma_log("scan_skip", customer_id, chat_id,
                reason="scan_in_progress", scan_reason=reason)
        return
    async with lock:
        client = clients.get(customer_id)
        if client is None or not client.is_connected():
            _ma_log("scan_skip", customer_id, chat_id,
                    reason="client_disconnected", scan_reason=reason)
            return
        settings = await get_member_automation_settings(
            db_pool, int(customer_id), int(chat_id))
        try:
            _pinned = await get_pinned_tag_settings(
                db_pool, int(customer_id), int(chat_id))
            _pinned_new = bool(
                _pinned.get("new_joiner_enabled")
                and pinned_tag_is_configured(_pinned))
        except Exception:
            _pinned_new = False
        if not bool(settings.get("enabled")) and not _pinned_new:
            _ma_log("scan_skip", customer_id, chat_id,
                    reason="settings_disabled", scan_reason=reason)
            return
        _member_on = bool(settings.get("enabled"))
        wanted_types = [
            kind for kind, flag in (
                ("welcome", _member_on and settings.get("welcome_enabled")),
                ("pin", _pinned_new or (
                    _member_on and settings.get("pin_enabled")))) if flag]
        if not wanted_types:
            _ma_log("scan_skip", customer_id, chat_id,
                    reason="all_deliveries_disabled", scan_reason=reason)
            return
        entity = await asyncio.wait_for(
            client.get_entity(int(chat_id)), timeout=15)
        if not member_automation_is_group(entity):
            _ma_log("scan_skip", customer_id, chat_id,
                    reason="not_group", scan_reason=reason)
            return
        now = datetime.now(timezone.utc)
        stats = await _reconcile_admin_log(
            client, customer_id, chat_id, entity, reason, now)
        if stats is None:
            stats = await asyncio.wait_for(
                _reconcile_history(
                    client, customer_id, chat_id, entity, reason,
                    scan_limit, wanted_types, now),
                timeout=240)
        _ma_log("scan", customer_id, chat_id, scan_reason=reason, **stats)


async def member_automation_reconcile_chat_later(customer_id, chat_id, reason):
    # Give the live service-message path a head start; the scan then only
    # fills a real gap and dedup prevents a second welcome.
    await asyncio.sleep(8)
    try:
        await member_automation_reconcile_chat(customer_id, chat_id, reason)
    except Exception as exc:
        print(f"Member automation reconcile failed for "
              f"{customer_key(str(customer_id))}: {type(exc).__name__}: {exc}",
              flush=True)


async def member_automation_reconcile_loop():
    """Permanent safety net: no accepted join is ever lost again."""
    await asyncio.sleep(25)  # let sessions finish loading
    deep_scan = True  # first pass recovers joins missed before this deploy
    while True:
        try:
            if db_pool is not None:
                rows = await list_enabled_member_automation_settings(db_pool)
                try:
                    _pinned_rows = await db_pool.fetch(
                        "select customer_id, chat_id "
                        "from salf1_pinned_tag_settings "
                        "where new_joiner_enabled=true and link <> '' "
                        "and tag_text <> '' and target_message_id > 0")
                    _seen = {(int(r["customer_id"]), int(r["chat_id"]))
                             for r in rows}
                    for _r in _pinned_rows:
                        _key = (int(_r["customer_id"]), int(_r["chat_id"]))
                        if _key not in _seen:
                            rows.append(dict(_r))
                except Exception:
                    pass
                for row in rows:
                    customer_id = str(row["customer_id"])
                    if not enabled_cache.get(customer_id, False):
                        continue
                    try:
                        await member_automation_reconcile_chat(
                            customer_id, int(row["chat_id"]),
                            "startup_deep" if deep_scan else "periodic",
                            MEMBER_RECONCILE_DEEP_SCAN_LIMIT if deep_scan
                            else MEMBER_RECONCILE_SCAN_LIMIT)
                    except FloodWaitError as exc:
                        delay = max(30, int(getattr(exc, "seconds", 60) or 60))
                        print(f"Member automation reconcile FloodWait {delay}s",
                              flush=True)
                        await asyncio.sleep(delay)
                    except Exception as exc:
                        print(f"Member automation reconcile error: "
                              f"{type(exc).__name__}: {exc}", flush=True)
        except Exception as exc:
            print(f"Member automation reconcile loop error: "
                  f"{type(exc).__name__}: {exc}", flush=True)
        deep_scan = False
        await asyncio.sleep(60)


async def handle_member_automation_raw_update_safe(update, customer_id: str):
    try:
        await handle_member_automation_raw_update(update, customer_id)
    except Exception as exc:
        if definitive_session_failure(exc):
            await invalidate_customer_session(customer_id, exc)
        print(f"Member automation raw handler failed for {customer_key(customer_id)}: {type(exc).__name__}: {exc}", flush=True)

async def handle_member_automation_event_safe(event, customer_id: str):
    try:
        await handle_member_automation_chat_action(event, customer_id)
    except Exception as exc:
        if definitive_session_failure(exc):
            await invalidate_customer_session(customer_id, exc)
        print(f"Member automation event failed for {customer_key(customer_id)}: {type(exc).__name__}: {exc}", flush=True)



async def _self_features_text_fresh(user_id: int):
    clock_config, presence_config, par_settings = await asyncio.gather(
        clock_get_settings(user_id),
        presence_get_settings(user_id),
        _par_settings(str(user_id)),
    )
    clock_enabled = bool(clock_config.get("enabled"))
    presence_enabled = bool(
        presence_config.get("online_enabled") or presence_config.get("activity_enabled")
    )
    par_enabled = bool(par_settings.get("enabled"))
    return f"""<b>Sᴀʟғ1 · قابلیت‌های سلف</b>

هر قابلیت را از همین‌جا تنظیم کنید.

[[RICH_DIVIDER]]

ساعت پروفایل : {"روشن" if clock_enabled else "خاموش"}
وضعیت حضور : {"روشن" if presence_enabled else "خاموش"}
پاسخ خودکار پیام خصوصی : {"روشن" if par_enabled else "خاموش"}

[[RICH_DIVIDER]]

<blockquote>قابلیت موردنظر را انتخاب کنید. تنظیم هر قابلیت داخل همان بخش انجام می‌شود.</blockquote>

[[RICH_DIVIDER]]

{rich_button_row(rich_button("› ساعت پروفایل", "clock"), rich_button("› وضعیت حضور", "presence"))}
{rich_button_row(rich_button("› پاسخ خودکار گروه", "auto_reply"), rich_button("› پاسخ خودکار پیام خصوصی", "par_main"))}
{rich_button_row(rich_button("› خوشامدگویی گروه", "member_automation"), rich_button("› انیمیشن", "anim"))}
{rich_button_row(rich_button("› ترجمه", "tr_main"), rich_button("› حذف پیام", "delete_reply"))}
{rich_button_row(rich_button("› منشن اعضا", "tag_members"), rich_button("› دانلود رسانه", "download_media"))}
{rich_button_row(rich_button("› جستجوی آهنگ", "music_search"), rich_button("› ویدیوی گرد", "video_note"))}
{rich_button_row(rich_button("› بازی‌های تلگرام", "telegram_games"), rich_button("› حضور در تماس صوتی", "call_presence"))}
{rich_button_row(rich_button("› فونت متن", "text_font"), rich_button("› ساعت کانال", "clock_channel"))}
{rich_button_row(rich_button("‹ بازگشت", "panel", "primary"))}
"""



async def call_presence_page(user_id: int, note: str = ""):
    if call_presence_controller is None:
        return capability_page("حضور در تماس صوتی", "حساب را در تماس صوتی نگه می‌دارد.",
            [("وضعیت", "در دسترس نیست")], "کمی بعد دوباره تلاش کنید.",
            [rich_button_row(rich_button("‹ بازگشت", "self_features", "primary"))])
    records, account = await asyncio.gather(
        call_presence_controller.get_records(user_id), db_user(str(user_id)))
    connected = bool(account and account["account_connected"])
    salf_enabled = bool(account and account["salf_enabled"])
    active = [r for r in records if r.get("enabled")]
    in_call = [r for r in records if r.get("status") == "in_call"]
    extra_lines = []
    buttons = []
    if not records:
        extra_lines.append("هنوز مقصدی انتخاب نشده است.")
    all_stats = await asyncio.gather(*(
        call_presence_controller.get_stats(user_id, int(r["chat_id"]))
        for r in records), return_exceptions=True)
    stop_items = []
    for record, stats in zip(records, all_stats):
        if isinstance(stats, Exception):
            stats = {}
        cid = int(record["chat_id"])
        title = html.escape(str(record.get("chat_title") or cid))
        status = html.escape(CallPresenceController.status_label(record.get("status")))
        total = int(stats.get("total_seconds", 0) or 0) + int(stats.get("current_seconds", 0) or 0)
        extra_lines.extend([title, f"وضعیت {status}",
                            f"زمان حضور {html.escape(format_duration(total))}", ""])
        if record.get("last_error"):
            extra_lines.append("خطا " + html.escape(str(record["last_error"])[:80]))
        if record.get("enabled"):
            stop_items.append((
                f"› توقف {str(record.get('chat_title') or cid)[:24]}",
                f"call_stop:{cid}", "danger"))
    buttons.extend(selection_button_rows(stop_items))
    guide = "میکروفون و دوربین خاموش می‌ماند. هر مقصد وضعیت و آمار جدا دارد."
    if note:
        guide += " " + html.escape(note)
    buttons.insert(0, rich_button_row(rich_button("› افزودن مقصد", "call_groups:0", "success")))
    if records and len(active) < len(records):
        buttons.insert(1, rich_button_row(rich_button("› شروع مقصدهای متوقف", "call_start", "success")))
    if active:
        buttons.append(rich_button_row(rich_button("› توقف همه مقصدها", "call_stop", "danger")))
    buttons.append(rich_button_row(rich_button("› بروزرسانی وضعیت", "call_refresh")))
    buttons.append(rich_button_row(rich_button("‹ بازگشت", "self_features", "primary")))
    return capability_page(
        "حضور در تماس صوتی", "حساب را در تماس صوتی گروه یا کانال نگه می‌دارد.",
        [("حساب تلگرام", "متصل" if connected else "متصل نیست"),
         ("سلف", "روشن" if salf_enabled else "خاموش"),
         ("تعداد مقصد", len(records)),
         ("مقصدهای روشن", len(active)),
         ("حضور تأییدشده", len(in_call)),
         ("میکروفون", "خاموش"),
         ("دوربین", "خاموش")],
        guide, buttons, extra=chr(10).join(extra_lines).strip())

async def call_presence_stats_command(event, user_id: int):
    """Reply with durable call-presence totals, only in the configured group or channel."""
    if call_presence_controller is None:
        await event.reply("آمار تماس صوتی در دسترس نیست. کمی بعد دوباره تلاش کنید.")
        return

    chat_id = getattr(event, "chat_id", None)
    chat_type = classify_chat_type(event)
    # In private chat, show the currently selected destination's statistics.
    # In groups/channels, keep the strict destination match to avoid mixing stats.
    if chat_id is None or chat_type not in {"pm", "group", "channel"}:
        await event.reply("این دستور فقط در پیام خصوصی یا گروه و کانال مقصد کار می‌کند.")
        return

    records = await call_presence_controller.get_records(user_id)
    if not records:
        await event.reply("هنوز مقصدی برای حضور در تماس صوتی انتخاب نشده است.")
        return

    if chat_type in {"group", "channel"}:
        record = next((r for r in records if int(r["chat_id"]) == int(chat_id)), None)
        if record is None:
            await event.reply("این گروه یا کانال در فهرست مقصدهای حضور سلف ثبت نشده است.")
            return
    else:
        record = next((r for r in records if r.get("enabled")), records[0])
    target_chat_id = int(record["chat_id"])

    stats = await call_presence_controller.get_stats(user_id, target_chat_id)
    total_seconds = int(stats.get("total_seconds", 0) or 0)
    current_seconds = int(stats.get("current_seconds", 0) or 0)
    total_with_current = total_seconds + current_seconds
    enabled = bool(record.get("enabled"))
    status = str(record.get("status") or "unconfigured")
    status_labels = {
        "in_call": "داخل تماس صوتی و میکروفون خاموش",
        "waiting": "بیرون تماس و در انتظار شروع",
        "joining": "در حال ورود به تماس صوتی",
        "starting": "در حال راه‌اندازی پایش",
        "reconnecting": "در حال بازیابی اتصال",
        "self_disabled": "سرویس سلف خاموش است",
        "access_lost": "دسترسی به گروه از دست رفته است",
        "rate_limited": "محدودیت موقت تلگرام",
        "error": "خطای موقت در اتصال",
        "stopped": "فعالیت متوقف است",
        "selected": "گروه انتخاب شده؛ هنوز شروع نشده",
        "unconfigured": "گروهی انتخاب نشده است",
    }
    call_now = format_duration(current_seconds) if stats.get("call_started_at") else "اکنون داخل تماس صوتی نیست"
    payload = capability_page(
        "آمار تماس صوتی", "زمان حضور حساب در تماس صوتی اینجاست.",
        [("مقصد", html.escape(str(record.get("chat_title") or "بدون نام"))),
         ("شناسه مقصد", target_chat_id),
         ("مجموع زمان حضور", format_duration(total_with_current)),
         ("زمان تماس جاری", call_now),
         ("وضعیت اکنون", html.escape(status_labels.get(status, "در حال بررسی"))),
         ("حضور خودکار", "روشن" if enabled else "خاموش")],
        "فقط زمان حضور واقعی در تماس حساب می‌شود. برای تازه شدن گزارش دوباره بنویسید آمار تماس صوتی.")
    await event.reply(payload)



async def call_presence_groups_page(user_id: int, page: int = 0):
    client = clients.get(str(user_id))
    if client is None or not client.is_connected():
        return capability_page("انتخاب مقصد تماس", "گروه یا کانال تماس صوتی را انتخاب کنید.",
            [("حساب تلگرام", "متصل نیست")],
            "برای دیدن گروه‌ها اول حساب تلگرام را متصل کنید.",
            [rich_button_row(rich_button("‹ بازگشت", "call_presence", "primary"))])
    groups = []
    try:
        for dialog in await cached_dialogs(user_id, client, 200):
            is_group = bool(getattr(dialog, "is_group", False))
            is_channel = bool(getattr(dialog, "is_channel", False))
            if not (is_group or is_channel):
                continue
            kind = "کانال" if is_channel and not is_group else "گروه"
            groups.append((int(dialog.id),
                           f"{kind} {str(getattr(dialog, 'name', '') or dialog.id).strip()[:52]}"))
    except Exception as exc:
        print(f"Call presence group listing failed for {customer_key(str(user_id))}: {type(exc).__name__}")
        return capability_page("انتخاب مقصد تماس", "گروه یا کانال تماس صوتی را از فهرست گفتگوهای حساب انتخاب کنید.",
            [("فهرست مقصدها", "در دسترس نیست"), ("حضور در تماس", "فقط در مقصد انتخاب شده")],
            "اتصال حساب را بررسی کنید و دوباره تلاش کنید. مقصد قبلی پاک نشده است.",
            [rich_button_row(rich_button("› تلاش دوباره", "call_groups:0"),
                             rich_button("‹ بازگشت", "call_presence", "primary"))])
    if not groups:
        return capability_page("انتخاب مقصد تماس", "گروه یا کانال تماس صوتی را از فهرست گفتگوهای حساب انتخاب کنید.",
            [("تعداد مقصد", 0), ("حضور در تماس", "فقط در مقصد انتخاب شده")], "گروه یا کانالی در گفتگوهای حساب پیدا نشد. بعد از عضو شدن تازه‌سازی را بزنید.",
            [rich_button_row(rich_button("› تازه‌سازی", "call_groups:0"),
                             rich_button("‹ بازگشت", "call_presence", "primary"))])
    shown, start, pages, page = selection_page_slice(
        [("› " + title, f"call_select:{group_id}")
         for group_id, title in groups], page)
    max_page = pages - 1
    buttons = selection_button_rows(shown)
    navigation = []
    if page > 0:
        navigation.append(rich_button("‹ صفحه قبل", f"call_groups:{page - 1}"))
    if page < max_page:
        navigation.append(rich_button("› صفحه بعد", f"call_groups:{page + 1}"))
    if navigation:
        buttons.append(rich_button_row(*navigation))
    buttons.append(rich_button_row(rich_button("‹ بازگشت", "call_presence", "primary")))
    return selection_page(
        "انتخاب مقصد تماس",
        "حساب هنگام تماس صوتی در مقصد انتخاب شده می‌ماند و میکروفون آن خاموش است.",
        page, pages, len(groups), len(shown), "تعداد مقصد",
        "گروه یا کانال مورد نظر را از دکمه‌های زیر انتخاب کنید. برای کانال خصوصی اول با همین حساب عضو شوید.",
        buttons, start_index=start)

async def call_presence_start_background(user_id: int, chat_id: int, message_id: int):
    try:
        if call_presence_controller is not None:
            await call_presence_controller.try_now(user_id)
    except Exception as exc:
        print(f"Call presence start task failed for {user_id}: {type(exc).__name__}: {exc}")
    await bot_edit(chat_id, message_id, await call_presence_page(user_id))


async def call_presence_stop_background(user_id: int, chat_id: int, message_id: int):
    try:
        if call_presence_controller is not None:
            await call_presence_controller.deactivate(user_id)
    except Exception as exc:
        print(f"Call presence stop task failed for {user_id}: {type(exc).__name__}: {exc}")
    await bot_edit(chat_id, message_id, await call_presence_page(user_id))


async def clock_settings_text(user_id: int):
    config = await clock_get_settings(user_id)
    row = await clock_record(user_id)
    stats = _clock_json(row["stats"], {}) if row else {}
    account_row = await db_user(str(user_id))
    client = clients.get(str(user_id))
    account_connected = bool(account_row and account_row["account_connected"])
    salf_enabled = bool(account_row and account_row["salf_enabled"])
    client_connected = bool(client and client.is_connected())
    blocker = clock_runtime_blocker(
        config,
        account_connected=account_connected,
        salf_enabled=salf_enabled,
        client_connected=client_connected,
    )
    readiness = {
        "account_disconnected": "نشست تلگرام متصل نیست",
        "salf_disabled": "سلف خاموش است",
        "destination_missing": "مقصد ساعت انتخاب نشده است",
    }.get(blocker, "آماده اجرا")
    time_text, _ = clock_format_time(datetime.now(timezone.utc), config)
    destinations = len(clock_destination_keys(config))
    effective_interval = max(1, int(config.get("update_interval_seconds") or 1))
    return capability_page(
        "ساعت پروفایل",
        "ساعت را کنار نام و در پروفایل نشان می‌دهد.",
        [("ساعت پروفایل", "روشن" if config.get("enabled") else "خاموش"),
         ("منطقه زمانی", html.escape(str(config.get("timezone") or "UTC"))),
         ("شهر", html.escape(str(config.get("city") or "UTC"))),
         ("زمان محلی", html.escape(time_text)),
         ("قالب ساعت", CLOCK_FORMAT_NAMES.get(str(config.get("format")), "24 ساعته با ثانیه")),
         ("فونت", CLOCK_FONT_NAMES.get(str(config.get("font")), "ساده")),
         ("فاصله بروزرسانی", f"{effective_interval} ثانیه"),
         ("تعداد مقصد", destinations),
         ("کنار نام", "روشن" if config.get("destination_name") else "خاموش"),
         ("بیوگرافی", "روشن" if config.get("destination_bio") else "خاموش"),
         ("نام خانوادگی", "روشن" if config.get("destination_last_name") else "خاموش"),
         ("حساب تلگرام", "متصل" if client_connected and account_connected else "متصل نیست"),
         ("سلف", "روشن" if salf_enabled else "خاموش"),
         ("آمادگی اجرا", readiness),
         ("بروزرسانی موفق", int(stats.get("success", 0) or 0)),
         ("بروزرسانی ناموفق", int(stats.get("failed", 0) or 0))],
        "اول منطقه زمانی را انتخاب کنید. بعد قالب و فونت و مقصد نمایش ساعت را تنظیم کنید.")
async def clock_page_text(user_id: int, page: str):
    config = await clock_get_settings(user_id)
    row = await clock_record(user_id)
    stats = _clock_json(row["stats"], {}) if row else {}
    now = datetime.now(timezone.utc)
    time_text, local = clock_format_time(now, config)
    tz_name = str(config.get("timezone") or "UTC")
    client = clients.get(str(user_id))
    base = await clock_base_profile(user_id, client) if client and client.is_connected() else {}

    def on(key):
        return "روشن" if config.get(key) else "خاموش"

    if page == "destinations":
        return capability_page(
            "مقصدهای ساعت", "ساعت در این قسمت‌ها نشان داده می‌شود.",
            [("کنار نام", on("destination_name")),
             ("بیوگرافی", on("destination_bio")),
             ("نام خانوادگی", on("destination_last_name")),
             ("قالب نام", f"<code>{html.escape(str(config.get('name_template') or ''))}</code>"),
             ("قالب بیوگرافی", f"<code>{html.escape(str(config.get('bio_template') or ''))}</code>"),
             ("قالب نام خانوادگی", f"<code>{html.escape(str(config.get('last_name_template') or ''))}</code>")],
            "مقصد مورد نظر را روشن کنید تا ساعت در همان قسمت قرار بگیرد.")
    if page == "timezone":
        return capability_page(
            "منطقه زمانی ساعت", "ساعت با این منطقه زمانی نمایش داده می‌شود.",
            [("منطقه فعلی", html.escape(tz_name)),
             ("شهر", html.escape(str(config.get("city") or tz_name))),
             ("زمان محلی", html.escape(time_text))],
            "منطقه مورد نظر را انتخاب کنید. برای ورود دستی نام منطقه را مثل Asia/Tehran بنویسید.")
    if page == "format":
        return capability_page(
            "قالب ساعت", "شکل نمایش ساعت را انتخاب کنید.",
            [("قالب فعلی", CLOCK_FORMAT_NAMES.get(str(config.get("format")), "24 ساعته با ثانیه")),
             ("اعداد", CLOCK_DIGIT_NAMES.get(str(config.get("digits")), "انگلیسی")),
             ("جداکننده", html.escape(str(config.get("separator") or ":")))],
            "قالب نمایش و نوع اعداد و جداکننده را انتخاب کنید.")
    if page == "font":
        return capability_page(
            "فونت ساعت", "سبک نوشته ساعت را انتخاب کنید.",
            [("فونت فعلی", CLOCK_FONT_NAMES.get(str(config.get("font")), "ساده")),
             ("پیش‌نمایش", html.escape(time_text))],
            "سبک مورد نظر را انتخاب کنید و نتیجه را در پیش‌نمایش ببینید.")
    if page == "appearance":
        return capability_page(
            "ظاهر ساعت", "موارد کنار ساعت را انتخاب کنید.",
            [("نمایش شهر", on("show_city")),
             ("نمایش منطقه زمانی", on("show_timezone")),
             ("نمایش تاریخ", on("show_date")),
             ("نمایش روز هفته", on("show_day")),
             ("نمایش ثانیه", on("show_seconds"))],
            "مواردی را که می‌خواهید کنار ساعت دیده شوند روشن کنید.")
    if page == "template":
        variables = chr(10).join(f"<code>{{{{{name}}}}}</code>" for name in
                              ("BASE_NAME", "HH", "MM", "SS", "TIME", "DATE", "DAY", "CITY", "TZ", "UTC"))
        return capability_page(
            "قالب متن ساعت", "متن ساعت را با قالب دلخواه بسازید.",
            [("قالب نام", f"<code>{html.escape(str(config.get('name_template') or ''))}</code>"),
             ("قالب بیوگرافی", f"<code>{html.escape(str(config.get('bio_template') or ''))}</code>")],
            "متغیر مورد نظر را داخل قالب بگذارید. هنگام اجرا مقدار واقعی آن جایگزین می‌شود.",
            extra=variables)
    if page == "schedule":
        return capability_page(
            "زمان‌بندی ساعت", "ساعت فقط در این بازه اجرا می‌شود.",
            [("زمان‌بندی", "روشن" if config.get("schedule_enabled") else "همیشه فعال"),
             ("ساعت شروع", html.escape(str(config.get("schedule_start") or "تنظیم نشده است"))),
             ("ساعت پایان", html.escape(str(config.get("schedule_end") or "تنظیم نشده است"))),
             ("روزهای فعال", f"{len(config.get('schedule_days') or [])} روز")],
            "ساعت شروع و پایان و روزهای فعال را انتخاب کنید.")
    if page == "engine":
        effective_interval = max(1, int(config.get("update_interval_seconds") or 1))
        return capability_page(
            "فاصله بروزرسانی ساعت", "سرعت تازه شدن ساعت را تنظیم کنید.",
            [("فاصله بروزرسانی", f"هر {effective_interval} ثانیه"),
             ("تشخیص تغییر", on("smart_update")),
             ("تلاش دوباره", on("retry")),
             ("صف بروزرسانی", on("queue")),
             ("محافظ محدودیت", on("rate_limit_guard"))],
            "برای نمایش ثانیه فاصله 1 ثانیه را انتخاب کنید.")
    if page == "preview":
        preview_name, _ = clock_render_value(
            config.get("name_template") or "{BASE_NAME} | {TIME}", now, config,
            str(base.get("first_name") or "Javad"))
        preview_bio, _ = clock_render_value(
            config.get("bio_template") or "{TIME}", now, config,
            str(base.get("first_name") or "Javad"))
        return capability_page(
            "پیش‌نمایش ساعت", "نتیجه ساعت را قبل از اجرا ببینید.",
            [("زمان فعلی", html.escape(time_text)),
             ("قالب نام", html.escape(preview_name)),
             ("قالب بیوگرافی", html.escape(preview_bio)),
             ("منطقه زمانی", html.escape(tz_name))],
            "پیش‌نمایش تغییری روی حساب شما ایجاد نمی‌کند.")
    if page == "stats":
        return capability_page(
            "گزارش ساعت", "نتیجه بروزرسانی‌های ساعت را ببینید.",
            [("بروزرسانی موفق", int(stats.get("success", 0) or 0)),
             ("بروزرسانی ناموفق", int(stats.get("failed", 0) or 0)),
             ("تلاش دوباره", int(stats.get("retry", 0) or 0)),
             ("توقف محافظ", int(stats.get("skipped", 0) or 0)),
             ("زمان محلی", html.escape(time_text)),
             ("منطقه زمانی", html.escape(tz_name))],
            "تعداد بروزرسانی موفق و ناموفق همین‌جا نوشته می‌شود.")
    if page == "advanced":
        return capability_page(
            "تنظیمات پیشرفته ساعت", "رفتار اجرای ساعت را تنظیم کنید.",
            [("ثبت گزارش", on("logging")),
             ("بررسی خطا", on("debug")),
             ("حافظه موقت", on("cache")),
             ("محافظ محدودیت", on("rate_limit_guard"))],
            "بررسی خطا را فقط هنگام پیدا کردن مشکل روشن کنید.")
    if page == "channel":
        return cch_main_text(config)
    if page == "profiles":
        profiles = config.get("profiles") or []
        profile_text = "هنوز پروفایلی ذخیره نشده است." if not profiles else chr(10).join(
            f"{idx + 1}. {html.escape(str(item.get('name') or f'پروفایل {idx + 1}'))}"
            for idx, item in enumerate(profiles[:10]))
        return capability_page(
            "پروفایل‌های ساعت", "تنظیمات ساعت را ذخیره و دوباره اجرا کنید.",
            [("تعداد پروفایل", len(profiles))],
            "برای نگه داشتن تنظیم فعلی ذخیره تنظیم فعلی را بزنید.",
            extra=profile_text)
    return capability_page("ساعت پروفایل", "ساعت را کنار نام و در پروفایل نشان می‌دهد.",
                           [("زمان محلی", html.escape(time_text))],
                           "بخش مورد نظر را انتخاب کنید.")

def clock_page_markup(page: str, config: dict):
    rows = []
    if page == "destinations":
        rows = [
            [{"text":"نام : فعال" if config.get("destination_name") else "نام : خاموش","callback_data":"clock_dest_name"},
             {"text":"بیوگرافی : فعال" if config.get("destination_bio") else "بیوگرافی : خاموش","callback_data":"clock_dest_bio"}],
            [{"text":"نام خانوادگی : فعال" if config.get("destination_last_name") else "نام خانوادگی : خاموش","callback_data":"clock_dest_last"},
             {"text":"تصویر پروفایل : فعلاً غیرفعال","callback_data":"clock_profile_info"}],
        ]
    elif page == "timezone":
        rows = selection_keyboard_rows(
            (city, f"clock_tz_{tz}") for tz, city in CLOCK_TIMEZONE_PRESETS)
        rows.append([{"text":"› ورود منطقه زمانی","callback_data":"clock_tz_custom"}])
    elif page == "format":
        rows = [
            [{"text":"24 ساعته","callback_data":"clock_fmt_24"},{"text":"12 ساعته","callback_data":"clock_fmt_12"}],
            [{"text":"24 ساعته + ثانیه","callback_data":"clock_fmt_24_seconds"},{"text":"12 ساعته + ثانیه","callback_data":"clock_fmt_12_seconds"}],
            [{"text":"اعداد انگلیسی","callback_data":"clock_digits_latin"},{"text":"اعداد فارسی","callback_data":"clock_digits_persian"}],
            [{"text":"اعداد عربی","callback_data":"clock_digits_arabic"}],
            [{"text":"جداکننده :","callback_data":"clock_sep_colon"},{"text":"جداکننده ·","callback_data":"clock_sep_dot"}],
            [{"text":"جداکننده -","callback_data":"clock_sep_dash"},{"text":"جداکننده |","callback_data":"clock_sep_pipe"}],
        ]
    elif page == "font":
        rows = [
            [{"text":"ساده","callback_data":"clock_font_simple"},{"text":"Bold","callback_data":"clock_font_bold"}],
            [{"text":"Light","callback_data":"clock_font_light"},{"text":"سن ضخیم","callback_data":"clock_font_sans_bold"}],
            [{"text":"Monospace","callback_data":"clock_font_monospace"},{"text":"Digital","callback_data":"clock_font_digital"}],
            [{"text":"Elegant","callback_data":"clock_font_elegant"},{"text":"Compact","callback_data":"clock_font_compact"}],
            [{"text":"Minimal","callback_data":"clock_font_minimal"},{"text":"Custom","callback_data":"clock_font_custom"}],
        ]
    elif page == "appearance":
        rows = [
            [{"text":"شهر : فعال" if config.get("show_city") else "شهر : خاموش","callback_data":"clock_show_city"},
             {"text":"منطقه زمانی : فعال" if config.get("show_timezone") else "منطقه زمانی : خاموش","callback_data":"clock_show_tz"}],
            [{"text":"تاریخ : فعال" if config.get("show_date") else "تاریخ : خاموش","callback_data":"clock_show_date"},
             {"text":"روز هفته : فعال" if config.get("show_day") else "روز هفته : خاموش","callback_data":"clock_show_day"}],
            [{"text":"ثانیه : فعال" if config.get("show_seconds") else "ثانیه : خاموش","callback_data":"clock_show_seconds"}],
        ]
    elif page == "template":
        rows = [
            [{"text":"› ویرایش قالب نام","callback_data":"clock_template_name"}],
            [{"text":"› ویرایش قالب بیوگرافی","callback_data":"clock_template_bio"}],
            [{"text":"بازنشانی قالب‌ها","callback_data":"clock_template_reset"}],
        ]
    elif page == "schedule":
        rows = [
            [{"text":"زمان‌بندی : فعال" if config.get("schedule_enabled") else "زمان‌بندی : خاموش","callback_data":"clock_schedule_toggle"}],
            [{"text":"› ویرایش زمان شروع","callback_data":"clock_schedule_start"},{"text":"› ویرایش زمان پایان","callback_data":"clock_schedule_end"}],
            [{"text":"روز","callback_data":"clock_schedule_weekdays"},{"text":"همه روزها","callback_data":"clock_schedule_all_days"}],
            [{"text":"فعالیت شبانه","callback_data":"clock_schedule_night"}],
            [{"text":"فعالیت کامل","callback_data":"clock_schedule_all"}],
        ]
    elif page == "engine":
        rows = [
            [{"text":"فاصله ۱ ثانیه","callback_data":"clock_interval_1"},{"text":"فاصله ۵ ثانیه","callback_data":"clock_interval_5"}],
            [{"text":"فاصله ۱۰ ثانیه","callback_data":"clock_interval_10"},{"text":"فاصله ۳۰ ثانیه","callback_data":"clock_interval_30"}],
            [{"text":"فاصله ۶۰ ثانیه","callback_data":"clock_interval_60"}],
            [{"text":"تشخیص تغییر","callback_data":"clock_engine_smart"},
             {"text":"تلاش مجدد","callback_data":"clock_engine_retry"}],
            [{"text":"صف بروزرسانی","callback_data":"clock_engine_queue"},
             {"text":"محافظ محدودیت","callback_data":"clock_engine_rate"}],
            [{"text":"› بروزرسانی فوری","callback_data":"clock_force_sync"}],
        ]
    elif page == "stats":
        rows = [[{"text":"پاک‌کردن آمار","callback_data":"clock_stats_reset"}]]
    elif page == "advanced":
        rows = [
            [{"text":"ثبت گزارش","callback_data":"clock_adv_logging"},
             {"text":"بررسی خطا","callback_data":"clock_adv_debug"}],
            [{"text":"حافظه موقت","callback_data":"clock_adv_cache"},
             {"text":"بازنشانی تنظیمات ساعت","callback_data":"clock_reset"}],
        ]
    elif page == "profiles":
        rows = [[{"text":"› ذخیره تنظیم فعلی","callback_data":"clock_profile_save"}]]
        for idx, item in enumerate((config.get("profiles") or [])[:10]):
            name = str(item.get("name") or f"پروفایل {idx + 1:02d}")
            rows.append([
                {"text":f"› فعال‌سازی {name}","callback_data":f"clock_profile_apply_{idx}"},
                {"text":f"حذف {name}","callback_data":f"clock_profile_delete_{idx}"},
            ])
    elif page == "channel":
        return cch_main_markup(config)
    elif page == "preview":
        rows = [[{"text":"› اعمال آزمایشی","callback_data":"clock_force_sync"}]]
    rows.append([{"text":"‹ بازگشت","callback_data":"clock"}])
    return {"inline_keyboard": rows}

async def clock_main_markup_async(user_id: int):
    config = await clock_get_settings(user_id)
    return {"inline_keyboard": [
        [{"text":"› وضعیت ساعت","callback_data":"clock_status"},{"text":"› مقصدها","callback_data":"clock_destinations"}],
        [{"text":"› منطقه زمانی","callback_data":"clock_timezone"},{"text":"› قالب ساعت","callback_data":"clock_format"}],
        [{"text":"› فونت ساعت","callback_data":"clock_font"},{"text":"› ظاهر و فرمت","callback_data":"clock_appearance"}],
        [{"text":"› قالب متن ساعت","callback_data":"clock_template"},{"text":"› زمان‌بندی","callback_data":"clock_schedule"}],
        [{"text":"› فاصله بروزرسانی","callback_data":"clock_engine"},{"text":"› پیش‌نمایش","callback_data":"clock_preview"}],
        [{"text":"› آمار و گزارش","callback_data":"clock_stats"},{"text":"› پروفایل‌های ساعت","callback_data":"clock_profiles"}],
        [{"text":"› ساعت کانال","callback_data":"clock_channel"},{"text":"› تنظیمات پیشرفته","callback_data":"clock_advanced"}],
        [{"text":"› خاموش‌کردن ساعت" if config.get("enabled") else "› فعال‌سازی ساعت","callback_data":"clock_toggle"}],
        [{"text":"‹ بازگشت","callback_data":"self_features"}],
    ]}

async def clock_save_profile(user_id: int):
    config = await clock_get_settings(user_id)
    profiles = list(config.get("profiles") or [])
    snapshot = dict(config)
    snapshot.pop("profiles", None)
    snapshot.pop("channels", None)
    snapshot.pop("channel_clock", None)
    profiles.append({"name": f"پروفایل {len(profiles) + 1:02d}", "config": snapshot})
    config["profiles"] = profiles[-10:]
    await clock_save_settings(user_id, config)


async def salf_panel_text(user_id: int):
    row = await db_user_cached(str(user_id))
    needs_reconcile = bool(
        row and (not row["account_connected"] or not row["salf_enabled"]))
    cached = _panel_text_cache.get(int(user_id))
    if cached and time.monotonic() - cached[0] < 5.0 and not needs_reconcile:
        return cached[1]
    if needs_reconcile:
        await reconcile_account_activation(str(user_id))
        row = await db_user(str(user_id)) or row
    health = account_health_cache.get(str(user_id)) or {
        "account_connected": bool(row and row["account_connected"]),
        "bot_presence": "unknown",
        "state": "checking",
        "username": row["username"] if row and "username" in row.keys() else None,
    }
    # Refresh health behind the render. The panel never waits for a
    # Telegram probe to open.
    _spawn_callback_task(
        account_health_snapshot(str(user_id), force=False))
    connected = bool(row and row["account_connected"])
    enabled = bool(row["salf_enabled"]) if row else False
    unlimited = bool(row and row["unlimited"]) or await is_owner_account(
        str(user_id), health.get("username"),
    )
    balance_text = gem_balance_text(row, unlimited)
    name = row["first_name"] if row else health.get("username") or "کاربر"
    if not connected:
        guide = "حساب تلگرام شما متصل نیست. تنظیمات و موجودی شما حفظ شده است. برای اتصال دوباره وارد مدیریت سلف شوید."
    elif not enabled:
        guide = "حساب شما متصل است. سلف خاموش است. برای روشن کردن سلف وارد مدیریت سلف شوید."
    else:
        guide = "سلف روشن است. بخش موردنظر را از دکمه‌های زیر انتخاب کنید."
    page = capability_page(
        "پنل سلف", "همه بخش‌های سلف از اینجا باز می‌شود.",
        [("نام", html.escape(str(name))), ("شناسه", user_id),
         ("حساب تلگرام", "متصل" if connected else "متصل نیست"),
         ("سلف", "روشن" if enabled else "خاموش"),
         ("طرح", "نامحدود" if unlimited else "رایگان"),
         ("زمان باقی‌مانده", "∞" if unlimited or has_infinite_gems(row) else trial_remaining_text(row)),
         ("موجودی", balance_text)], guide)
    _panel_text_cache[int(user_id)] = (time.monotonic(), page)
    return page


def _strip_invalid_button_emojis(reply_markup: dict) -> dict:
    markup = json.loads(json.dumps(reply_markup))
    for row in markup.get("inline_keyboard", []):
        for button in row:
            button.pop("icon_custom_emoji_id", None)
    return markup


async def validate_custom_emoji_config():
    global VALID_CUSTOM_EMOJI_IDS, VALID_CUSTOM_EMOJI_ALTS
    configured = []
    for name, (raw_id, _) in CUSTOM_EMOJI.items():
        emoji_id = _emoji_id(raw_id)
        if emoji_id:
            configured.append((name, emoji_id))

    if not configured:
        VALID_CUSTOM_EMOJI_IDS = set()
        VALID_CUSTOM_EMOJI_ALTS = {}
        print("Custom Emoji: no numeric IDs configured.")
        return

    response = await bot_api(
        "getCustomEmojiStickers",
        {"custom_emoji_ids": [emoji_id for _, emoji_id in configured]},
        timeout=15,
    )
    if not response or not response.get("ok"):
        VALID_CUSTOM_EMOJI_IDS = set()
        VALID_CUSTOM_EMOJI_ALTS = {}
        print(f"Custom Emoji validation failed: {response}")
        return

    returned = {
        str(sticker.get("custom_emoji_id"))
        for sticker in response.get("result", [])
        if sticker.get("custom_emoji_id")
    }
    VALID_CUSTOM_EMOJI_IDS = returned
    VALID_CUSTOM_EMOJI_ALTS = {
        str(sticker.get("custom_emoji_id")): str(sticker.get("emoji") or "").strip()
        for sticker in response.get("result", [])
        if sticker.get("custom_emoji_id") and sticker.get("emoji")
    }
    missing = [(name, emoji_id) for name, emoji_id in configured if emoji_id not in returned]
    print(
        f"Custom Emoji: configured={len(configured)}, valid={len(returned)}, "
        f"missing={len(missing)}"
    )
    if missing:
        print(
            "Custom Emoji missing IDs: "
            + ", ".join(f"{name}={emoji_id}" for name, emoji_id in missing)
        )


def custom_emoji_button(text: str, callback_data: str, emoji_key: str | None = None):
    button = {"text": text, "callback_data": callback_data}
    if emoji_key:
        emoji_id = _emoji_id(CUSTOM_EMOJI.get(emoji_key, ("", ""))[0])
        if emoji_id and emoji_id in VALID_CUSTOM_EMOJI_IDS:
            button["icon_custom_emoji_id"] = emoji_id
    return button


def salf_panel_markup():
    # Single unified screen: panel sections plus the main-menu entries
    # (manage, referral, shop, support, channel). No back button: this
    # is the main menu itself.
    return unified_panel_markup(custom_emoji_button)


async def referral_text(user_id: int):
    row = await db_user_cached(str(user_id))
    if not row:
        return "اطلاعات حساب شما آماده نیست. دوباره شروع را بزنید.", None
    summary = await referral_summary(user_id)
    invite = (
        f"https://t.me/{bot_username}?start=ref_{user_id}"
        if bot_username
        else "پیوند دعوت پس از آماده شدن نام کاربری ربات فعال می‌شود."
    )
    text = capability_page(
        "دعوت دوستان", "با دعوت دوست جم بگیرید.",
        [("دعوت معتبر", summary["count"]),
         ("پاداش دعوت 1 تا 5", "20 جم"),
         ("پاداش دعوت 6 تا 10", "30 جم"),
         ("پاداش دعوت 11 تا 20", "40 جم"),
         ("پاداش دعوت 21 به بالا", "50 جم")],
        "دوست شما باید از پیوند دعوت وارد شود و حساب تلگرام خود را متصل کند. هر 1 جم برابر 1 دقیقه استفاده از سلف است.",
        extra="پیوند دعوت شما" + chr(10) + html.escape(invite))
    return text, {"inline_keyboard": [[{"text": "‹ بازگشت", "callback_data": "home"}]]}




async def is_admin_user(user_id: int, username: str | None = None) -> bool:
    if str(int(user_id)) in ADMIN_USER_IDS:
        return True
    return bool(CREATOR_USERNAME and username and username.lstrip("@").casefold() == CREATOR_USERNAME.casefold())


async def ensure_admin_ledger_table():
    if db_pool is None:
        return
    await db_pool.execute(
        """
        create table if not exists salf1_balance_ledger (
            id bigserial primary key,
            admin_user_id bigint not null,
            target_user_id bigint not null,
            amount bigint not null,
            balance_after bigint not null,
            action text not null,
            created_at timestamptz not null default now()
        )
        """
    )


async def admin_credit_balance(admin_user_id: int, target_user_id: int, amount: int):
    if db_pool is None:
        raise RuntimeError("DATABASE_URL is not configured")
    if amount < 1 or amount > 1000000:
        raise ValueError("مقدار شارژ باید بین 1 تا 1,000,000 جم باشد.")
    await ensure_admin_ledger_table()
    async with db_pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "select unlimited, tron_balance from salf1_bot_users where telegram_user_id = $1 for update",
                target_user_id,
            )
            if not row:
                raise LookupError("کاربر موردنظر در دیتابیس پیدا نشد.")
            if bool(row["unlimited"]) or has_infinite_gems(row):
                new_balance = 9223372036854775807
            else:
                new_balance = int(row["tron_balance"]) + amount
                if new_balance > 9223372036854775807:
                    raise OverflowError("tron_balance exceeds BIGINT maximum")
            await conn.execute(
                "update salf1_bot_users set tron_balance = $2, updated_at = now() where telegram_user_id = $1",
                target_user_id, new_balance,
            )
            await conn.execute(
                """
                insert into salf1_balance_ledger
                    (admin_user_id, target_user_id, amount, balance_after, action)
                values ($1, $2, $3, $4, 'admin_credit')
                """,
                admin_user_id, target_user_id, amount, new_balance,
            )
            return new_balance


def admin_panel_markup():
    return {"inline_keyboard": [
        [{"text": "› شارژ جم", "callback_data": "admin_charge"}],
        [{"text": "› بررسی موجودی", "callback_data": "admin_balance"}],
        [{"text": "‹ بستن پنل", "callback_data": "admin_close"}],
    ]}


async def admin_panel_text():
    return capability_page(
        "مدیریت موجودی", "شارژ جم کاربران از این بخش است.",
        [("ثبت شارژ", "همه شارژها ثبت می‌شود")],
        "برای شارژ مستقیم بنویسید شارژ و شناسه و مقدار را بیاورید.",
        extra="<code>شارژ 7253338062 1000</code>")


def parse_admin_charge(text: str):
    raw = str(text or "").strip()
    parts = raw.split()
    if not parts:
        return None
    command = parts[0].lstrip("/").casefold()
    if command not in {"شارژ", "charge", "credit", "افزایش"}:
        return None
    if len(parts) != 3:
        raise ValueError("فرمت صحیح: شارژ شناسه مقدار")
    try:
        target_id = int(parts[1])
        amount = int(parts[2].replace(",", "").replace("٬", ""))
    except ValueError:
        raise ValueError("شناسه و مقدار باید عددی باشند.")
    if target_id <= 0:
        raise ValueError("شناسه کاربر معتبر نیست.")
    if amount < 1 or amount > 1000000:
        raise ValueError("مقدار شارژ باید بین 1 تا 1,000,000 جم باشد.")
    return target_id, amount


async def process_bot_message(message: dict, edited: bool = False):
    user = message.get("from") or {}
    chat = message.get("chat") or {}
    if not user.get("id") or not chat.get("id"):
        return

    user_id = int(user["id"])
    username = user.get("username")
    first_name = user.get("first_name") or "کاربر"
    text = str(message.get("text") or "").strip()

    payload = ""
    if text.lower().startswith("/start"):
        parts = text.split(maxsplit=1)
        if len(parts) == 2:
            payload = parts[1].strip()

        referrer = None
        if payload.startswith("ref_"):
            try:
                referrer = int(payload[4:])
            except ValueError:
                referrer = None

        await ensure_bot_user(user_id, username, first_name, referrer)
        _ensured_user_cache[user_id] = (
            time.monotonic(), str(username or ""), str(first_name or ""))
        bot_states.pop(user_id, None)
        # /start, /start panel (deep link from the redirect notice) and
        # the main menu all open the same panel screen.
        await bot_send(chat["id"], await mini_main_text(user_id, first_name), main_menu_markup())
        return

    ensured = _ensured_user_cache.get(user_id)
    if not (
        ensured
        and time.monotonic() - ensured[0] < 300
        and ensured[1] == str(username or "")
        and ensured[2] == str(first_name or "")
    ):
        await ensure_bot_user(user_id, username, first_name)
        _ensured_user_cache[user_id] = (
            time.monotonic(), str(username or ""), str(first_name or ""))

    # Dual-entry panel architecture:
    # - connected self account: ANYWHERE
    # - Bot API: only this bot's own private chat
    # A live self worker has priority so a self-authored پنل is not executed
    # twice by the webhook. The shared message claim also closes the race.
    normalized = normalize_text(text)
    if is_panel_command_text(text or str(message.get("caption") or "")):
        message_id = int(message.get("message_id") or 0) or None
        claim_suffix = (
            f"edit:{int(message.get('edit_date') or 0)}"
            if edited and message.get("edit_date") else ""
        )
        # A forwarded «پنل» is not the writer issuing the command.
        if message.get("forward_origin") or message.get("forward_from") \
                or message.get("forward_from_chat"):
            return
        self_client = clients.get(str(user_id))

        if self_client is not None and self_client.is_connected():
            await command_audit(
                str(user_id),
                PANEL_COMMAND_NAME,
                "ignored",
                reason="self_worker_route",
                source="bot",
                scope="BOT_PRIVATE_ONLY",
                chat_id=int(chat["id"]),
                chat_type=str(chat.get("type") or ""),
                message_id=message_id,
            )
            return

        chat_type = str(chat.get("type") or "").lower()
        if chat_type != "private":
            # Outside the bot's private chat, «پنل» belongs to an
            # activated self account. Its live Telethon worker handled
            # it above; this direct route is only the fallback for an
            # activated account whose session is momentarily down. An
            # ordinary member writing «پنل» here gets no panel at all,
            # and never the owner's.
            row = await db_user(str(user_id))
            activated = bool(
                (row and row["account_connected"])
                or str(user_id) in clients
            )
            if not activated:
                await command_audit(
                    str(user_id),
                    PANEL_COMMAND_NAME,
                    "ignored",
                    reason="not_activated_self",
                    source="bot",
                    scope="BOT_PRIVATE_ONLY",
                    chat_id=int(chat["id"]),
                    chat_type=chat_type,
                    message_id=message_id,
                )
                return
            if not claim_command(PANEL_COMMAND_NAME, str(user_id), int(chat["id"]), message_id, suffix=claim_suffix):
                return
            thread_id = int(message.get("message_thread_id") or 0) or None
            result = await bot_send(
                int(chat["id"]),
                await salf_panel_text(user_id),
                bind_markup(salf_panel_markup(), user_id),
                message_thread_id=thread_id if message.get("is_topic_message") else None,
                reply_to_message_id=(
                    int((message.get("reply_to_message") or {}).get("message_id") or 0) or None
                ) if thread_id and not message.get("is_topic_message") else None,
            )
            delivered = bool(isinstance(result, dict) and result.get("ok"))
            if delivered and message_id:
                # Clean the command away when the bot may delete in
                # this chat; without delete permission it stays, which
                # Telegram decides, not us.
                _spawn_callback_task(bot_api(
                    "deleteMessage",
                    {"chat_id": int(chat["id"]), "message_id": message_id},
                ))
            await command_audit(
                str(user_id),
                PANEL_COMMAND_NAME,
                "executed" if delivered else "error",
                reason="" if delivered else "bot_send_rejected",
                source="bot",
                scope="BOT_PRIVATE_ONLY",
                chat_id=int(chat["id"]),
                chat_type=chat_type,
                message_id=message_id,
                delivery="bot_api_direct" if delivered else "not_delivered",
            )
            return

        if not claim_command(PANEL_COMMAND_NAME, str(user_id), int(chat["id"]), message_id, suffix=claim_suffix):
            await command_audit(
                str(user_id),
                PANEL_COMMAND_NAME,
                "duplicate",
                reason="message_already_claimed",
                source="bot",
                scope="BOT_PRIVATE_ONLY",
                chat_id=int(chat["id"]),
                chat_type=chat_type,
                message_id=message_id,
            )
            return

        panel_text = await salf_panel_text(user_id)
        panel_markup = salf_panel_markup()
        lock = command_locks.setdefault(
            f"bot:{user_id}:{int(chat['id'])}",
            asyncio.Lock(),
        )

        async with lock:
            try:
                result = await bot_send(int(chat["id"]), panel_text, panel_markup)
                if isinstance(result, dict) and result.get("ok"):
                    sent = result.get("result") or {}
                    sent_message_id = int(sent.get("message_id") or 0) or None
                    await panel_session_upsert(
                        str(user_id),
                        int(chat["id"]),
                        sent_message_id,
                        section="main",
                        delivery="bot_api_direct",
                    )
                    await command_audit(
                        str(user_id),
                        PANEL_COMMAND_NAME,
                        "executed",
                        source="bot",
                        scope="BOT_PRIVATE_ONLY",
                        chat_id=int(chat["id"]),
                        chat_type=chat_type,
                        message_id=message_id,
                        delivery="bot_api_direct",
                    )
                    return

                await command_audit(
                    str(user_id),
                    PANEL_COMMAND_NAME,
                    "error",
                    reason="bot_send_rejected",
                    source="bot",
                    scope="BOT_PRIVATE_ONLY",
                    chat_id=int(chat["id"]),
                    chat_type=chat_type,
                    message_id=message_id,
                )
            except Exception as exc:
                await command_audit(
                    str(user_id),
                    PANEL_COMMAND_NAME,
                    "error",
                    reason=f"bot_send:{type(exc).__name__}",
                    source="bot",
                    scope="BOT_PRIVATE_ONLY",
                    chat_id=int(chat["id"]),
                    chat_type=chat_type,
                    message_id=message_id,
                )
            return

    par_parsed = parse_par_command(text)
    if par_parsed is not None:
        par_action, par_arg = par_parsed
        if par_action == "set_text":
            bot_states[user_id] = {"state": "par_set_text"}
            await bot_send(chat["id"], await private_auto_reply_view(
                user_id,
                "متن پاسخ خودکار را بفرستید. برای نام فرستنده "
                "{first_name} بنویسید. برای لغو بنویسید لغو."))
            return
        par_reply, _ = await _par_apply_action(str(user_id), par_action, par_arg)
        par_note = __import__("re").sub(
            r"<[^>]+>", "", plain_panel_html(par_reply or ""))
        await bot_send(chat["id"], await private_auto_reply_view(
            user_id, par_note))
        return

    try:
        tr_parsed = parse_tr_command(text or str(message.get("caption") or ""))
    except ValueError as exc:
        await bot_send(chat["id"],
                       await translation_home_view(user_id, str(exc)))
        return
    if tr_parsed is not None:
        tr_action, tr_payload = tr_parsed
        if tr_action == "translate":
            tr_body = str(tr_payload.get("text") or "").strip()
            if not tr_body:
                reply_msg = message.get("reply_to_message") or {}
                tr_body = str(reply_msg.get("text")
                              or reply_msg.get("caption") or "").strip()
            if not tr_body:
                bot_states[user_id] = {"state": "tr_input",
                                       "target": tr_payload.get("target")}
                await bot_send(chat["id"], await translation_home_view(
                    user_id,
                    "متن ترجمه را بفرستید. برای لغو بنویسید لغو."))
                return
            try:
                tr_original, tr_result = await _tr_do(
                    user_id, tr_body, tr_payload.get("target"))
            except (ValueError, TranslationError) as exc:
                await bot_send(chat["id"],
                               await translation_home_view(user_id, str(exc)))
                return
            await bot_send(chat["id"], await translation_result_view(
                user_id, tr_original, tr_result))
            return
        if tr_action == "set_default":
            tr_settings = await _tr_settings(str(user_id))
            tr_settings["default_target"] = tr_payload
            await tr_save_settings(db_pool, user_id, tr_settings)
            await bot_send(chat["id"], await translation_home_view(
                user_id,
                f"زبان پیش فرض ترجمه {tr_language_name(tr_payload)} شد."))
            return
        if tr_action == "toggle_original":
            tr_settings = await _tr_settings(str(user_id))
            tr_settings["show_original"] = not bool(
                tr_settings.get("show_original"))
            await tr_save_settings(db_pool, user_id, tr_settings)
            await bot_send(chat["id"], await translation_home_view(
                user_id, "نمایش متن اصلی "
                + ("روشن شد." if tr_settings["show_original"]
                   else "خاموش شد.")))
            return
        if tr_action == "delete_ask":
            _translation_delete_pending.add(str(user_id))
            await bot_send(chat["id"], await translation_home_view(
                user_id,
                "برای حذف داده ترجمه بنویسید تأیید حذف داده ترجمه."))
            return
        if tr_action == "delete_confirm":
            if str(user_id) in _translation_delete_pending:
                _translation_delete_pending.discard(str(user_id))
                await tr_delete_data(db_pool, user_id)
                _translation_last.pop(user_id, None)
                tr_note = "داده ترجمه پاک شد."
            else:
                tr_note = "نخست بنویسید حذف داده ترجمه."
            await bot_send(chat["id"],
                           await translation_home_view(user_id, tr_note))
            return
        await bot_send(chat["id"], await translation_home_view(user_id))
        return

    if await handle_presence_input_state(user_id, int(chat["id"]), text):
        return

    current_state = bot_states.get(user_id)
    if isinstance(current_state, dict):
        state = str(current_state.get("state") or "")

        if normalize_text(text) in {"لغو", "cancel", "انصراف"}:
            previous_state = state
            bot_states.pop(user_id, None)
            if previous_state.startswith("presence_"):
                await bot_send(chat["id"], await presence_page(user_id))
            elif previous_state.startswith("par_"):
                await bot_send(chat["id"], await private_auto_reply_view(
                    user_id, "عملیات لغو شد."))
            elif previous_state.startswith("tr_"):
                await bot_send(chat["id"], await translation_home_view(
                    user_id, "عملیات لغو شد."))
            elif previous_state.startswith("auto_reply_"):
                target_group = int(current_state.get("chat_id") or 0) if isinstance(current_state, dict) else 0
                await bot_send(chat["id"], await auto_reply_group_view(user_id, target_group, "عملیات لغو شد.") if target_group else await auto_reply_groups_view(user_id))
            elif previous_state.startswith("member_auto_pin_tag"):
                target_group = int(current_state.get("chat_id") or 0) if isinstance(current_state, dict) else 0
                await bot_send(
                    chat["id"],
                    await pinned_tag_view(user_id, target_group, "عملیات لغو شد.")
                    if target_group else await member_automation_groups_view(user_id),
                )
            elif previous_state.startswith("member_auto_"):
                target_group = int(current_state.get("chat_id") or 0) if isinstance(current_state, dict) else 0
                await bot_send(
                    chat["id"],
                    await member_automation_group_view(user_id, target_group, "عملیات لغو شد.")
                    if target_group else await member_automation_groups_view(user_id),
                )
            else:
                await bot_send(
                    chat["id"],
                    await clock_settings_text(user_id),
                    await clock_main_markup_async(user_id),
                )
            return

        if state == "tr_input":
            tr_target = current_state.get("target")
            bot_states.pop(user_id, None)
            try:
                tr_original, tr_result = await _tr_do(
                    user_id, text or str(message.get("caption") or ""),
                    tr_target)
            except (ValueError, TranslationError) as exc:
                await bot_send(chat["id"],
                               await translation_home_view(user_id, str(exc)))
                return
            await bot_send(chat["id"], await translation_result_view(
                user_id, tr_original, tr_result))
            return

        if state == "par_set_text":
            try:
                reply_text = par_validate_reply_text(text)
            except ValueError as exc:
                await bot_send(chat["id"], await private_auto_reply_view(
                    user_id,
                    str(exc) + " متن درست را بفرستید یا بنویسید لغو."))
                return
            par_settings = await _par_settings(str(user_id))
            par_settings["reply_text"] = reply_text
            await _par_save(str(user_id), par_settings)
            bot_states.pop(user_id, None)
            await bot_send(chat["id"], await private_auto_reply_view(
                user_id,
                "متن پاسخ خودکار ثبت شد. "
                + ("قابلیت روشن است و فقط هنگام آفلاین بودن ارسال می‌شود."
                   if par_settings.get("enabled") else
                   "برای روشن کردن دکمه فعال کردن را بزنید.")))
            return

        if state in {"par_exception_add", "par_exception_remove"}:
            key = par_exception_key(text)
            if not key:
                await bot_send(
                    chat["id"],
                    await private_auto_reply_exceptions_view(
                        user_id,
                        "نام کاربری یا شناسه عددی درست نیست. "
                        "دوباره بفرستید یا بنویسید لغو."))
                return
            if state == "par_exception_add":
                await par_add_exception(db_pool, user_id, key)
                note = "استثنا ثبت شد."
            else:
                removed = await par_remove_exception(db_pool, user_id, key)
                note = "استثنا حذف شد." if removed else "این استثنا در فهرست نبود."
            bot_states.pop(user_id, None)
            await bot_send(
                chat["id"],
                await private_auto_reply_exceptions_view(user_id, note))
            return

        if state == "auto_reply_trigger":
            trigger = text.strip()
            if not trigger or len(trigger) > 100:
                await bot_send(chat["id"], "عبارت محرک باید بین ۱ تا ۱۰۰ کاراکتر باشد. دوباره ارسال کنید یا «لغو» را بفرستید.")
                return
            current_state["trigger"] = trigger
            current_state["state"] = "auto_reply_response"
            await bot_send(
                chat["id"],
                f"""<b>Sᴀʟғ1 · متن پاسخ</b>

عبارت محرک ثبت شد:
<code>{html.escape(trigger)}</code>

حالا متن پاسخی را بفرستید که حساب سلف در گروه ارسال کند.
حداکثر ۴۰۰۰ کاراکتر.

برای لغو، «لغو» را ارسال کنید."""
            )
            return

        if state == "auto_reply_response":
            response_text = text.strip()
            if not response_text or len(response_text) > 4000:
                await bot_send(chat["id"], "متن پاسخ باید بین ۱ تا ۴۰۰۰ کاراکتر باشد. دوباره ارسال کنید یا «لغو» را بفرستید.")
                return
            target_group = int(current_state.get("chat_id") or 0)
            group_title = str(current_state.get("chat_title") or target_group)
            trigger = str(current_state.get("trigger") or "")
            try:
                await create_auto_reply_rule(
                    db_pool, user_id, target_group, group_title,
                    trigger, response_text, "contains", DEFAULT_COOLDOWN_SECONDS,
                )
            except ValueError as exc:
                current_state["state"] = "auto_reply_trigger"
                current_state.pop("trigger", None)
                await bot_send(chat["id"], f"<b>قانون ذخیره نشد</b>\n\n{html.escape(str(exc))}\n\nعبارت محرک دیگری ارسال کنید.")
                return
            except Exception as exc:
                print(f"Auto-reply rule save failed for {customer_key(str(user_id))}: {type(exc).__name__}")
                bot_states.pop(user_id, None)
                await bot_send(chat["id"], "ذخیره قانون انجام نشد. پایگاه داده را بررسی کنید و دوباره تلاش کنید.")
                return
            bot_states.pop(user_id, None)
            await bot_send(chat["id"], await auto_reply_group_view(user_id, target_group, "قانون با موفقیت ذخیره شد."))
            return

        if state == "auto_reply_edit_trigger":
            new_trigger = text.strip()
            if not new_trigger or len(new_trigger) > 100:
                await bot_send(chat["id"], "عبارت محرک باید بین ۱ تا ۱۰۰ کاراکتر باشد. دوباره ارسال کنید یا «لغو» را بفرستید.")
                return
            current_state["new_trigger"] = new_trigger
            current_state["state"] = "auto_reply_edit_response"
            await bot_send(
                chat["id"],
                f"""<b>Sᴀʟғ1 · ویرایش پاسخ</b>

عبارت جدید:
<code>{html.escape(new_trigger)}</code>

متن پاسخ جدید را ارسال کنید.
برای لغو، «لغو» را بفرستید."""
            )
            return

        if state == "auto_reply_edit_response":
            new_response = text.strip()
            if not new_response or len(new_response) > 4000:
                await bot_send(chat["id"], "متن پاسخ باید بین ۱ تا ۴۰۰۰ کاراکتر باشد. دوباره ارسال کنید یا «لغو» را بفرستید.")
                return
            target_group = int(current_state.get("chat_id") or 0)
            rule_id = int(current_state.get("rule_id") or 0)
            try:
                changed = await update_auto_reply_rule(
                    db_pool, user_id, target_group, rule_id,
                    str(current_state.get("new_trigger") or ""),
                    new_response,
                )
                if not changed:
                    raise LookupError("قانون پیدا نشد یا دیگر در دسترس نیست.")
            except Exception as exc:
                print(f"Auto-reply rule update failed for {customer_key(str(user_id))}: {type(exc).__name__}")
                await bot_send(chat["id"], "ویرایش ذخیره نشد؛ ممکن است عبارت تکراری باشد یا خطای پایگاه داده رخ داده باشد. دوباره تلاش کنید.")
                return
            bot_states.pop(user_id, None)
            await bot_send(chat["id"], await auto_reply_group_view(user_id, target_group, "قانون با موفقیت ویرایش شد."))
            return

        if state in {"member_auto_welcome_text", "member_auto_pin_text"}:
            new_template = text.strip()
            if not new_template or len(new_template) > 3500:
                await bot_send(chat["id"], "متن باید بین ۱ تا ۳۵۰۰ کاراکتر باشد. دوباره ارسال کنید یا «لغو» را بفرستید.")
                return
            target_group = int(current_state.get("chat_id") or 0)
            group_title = str(current_state.get("chat_title") or target_group)
            field = "welcome_text" if state == "member_auto_welcome_text" else "pin_text"
            try:
                settings = await get_member_automation_settings(db_pool, user_id, target_group)
                settings[field] = new_template
                await save_member_automation_settings(db_pool, user_id, target_group, group_title, settings)
                invalidate_group_settings_cache(user_id, target_group)
            except Exception as exc:
                print(f"Member automation template save failed for {customer_key(str(user_id))}: {type(exc).__name__}: {exc}")
                await bot_send(chat["id"], "ذخیره متن انجام نشد. متن را بررسی کنید و دوباره تلاش کنید.")
                return
            bot_states.pop(user_id, None)
            await bot_send(chat["id"], await member_automation_group_view(user_id, target_group, "متن با موفقیت ذخیره شد."))
            return

        if state in PIN_TAG_INPUT_STATES:
            await handle_pin_tag_input(user_id, current_state, text)
            return

        if state == "clock_timezone_custom":
            try:
                ZoneInfo(text)
            except Exception:
                await bot_send(
                    chat["id"],
                    """<b>Sᴀʟғ1 · منطقه زمانی</b>

منطقه IANA معتبر نیست.

نمونه
<code>Asia/Baku</code>
<code>Europe/Berlin</code>
<code>America/New_York</code>""",
                )
                return
            config = await clock_get_settings(user_id)
            config["timezone"] = text
            config["city"] = text.split("/")[-1].replace("_", " ")
            await clock_save_settings(user_id, config)
            bot_states.pop(user_id, None)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_send(
                chat["id"],
                await clock_page_text(user_id, "timezone"),
                clock_page_markup("timezone", config),
            )
            return

        if state in {"clock_template_name", "clock_template_bio"}:
            cleaned = text.replace("\\n", " ").strip()
            if not cleaned:
                return
            if len(cleaned) > 70:
                await bot_send(
                    chat["id"],
                    "<b>Sᴀʟғ1 · قالب ساعت</b>\\n\\nقالب بیش از ۷۰ کاراکتر است.",
                )
                return
            config = await clock_get_settings(user_id)
            if state == "clock_template_name":
                config["name_template"] = cleaned[:64]
            else:
                config["bio_template"] = cleaned[:70]
            await clock_save_settings(user_id, config)
            bot_states.pop(user_id, None)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_send(
                chat["id"],
                await clock_page_text(user_id, "template"),
                clock_page_markup("template", config),
            )
            return

        if state in {"clock_schedule_start", "clock_schedule_end"}:
            import re
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text):
                await bot_send(
                    chat["id"],
                    "<b>Sᴀʟғ1 · زمان‌بندی</b>\\n\\nزمان را با فرمت <code>HH:MM</code> ارسال کنید.",
                )
                return
            config = await clock_get_settings(user_id)
            if state == "clock_schedule_start":
                config["schedule_start"] = text
            else:
                config["schedule_end"] = text
            config["schedule_enabled"] = True
            await clock_save_settings(user_id, config)
            bot_states.pop(user_id, None)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_send(
                chat["id"],
                await clock_page_text(user_id, "schedule"),
                clock_page_markup("schedule", config),
            )
            return

    # Custom Emoji ID extractor.
    entities = message.get("entities") or []
    custom_emoji_ids = [
        str(entity.get("custom_emoji_id"))
        for entity in entities
        if entity.get("type") == "custom_emoji" and entity.get("custom_emoji_id")
    ]

    if bot_states.get(user_id) == "emojiid" and custom_emoji_ids:
        bot_states.pop(user_id, None)
        unique_ids = list(dict.fromkeys(custom_emoji_ids))
        lines = [
            "<b>Sᴀʟғ1 · شناسه ایموجی</b>",
            "",
            "تعداد : <b>" + str(len(unique_ids)) + "</b>",
            "",
        ]
        for index, emoji_id in enumerate(unique_ids, 1):
            lines.append(f"{index} <code>{html.escape(emoji_id)}</code>")
        lines.extend([
            "",
            "[[RICH_DIVIDER]]",
            "",
            "✓ شناسه با موفقیت دریافت شد.",
            "این شناسه برای ایموجی دکمه‌های سلف استفاده می‌شود.",
        ])
        await bot_send(chat["id"], "\n".join(lines))
        return

    normalized = normalize_text(text)
    if normalized in {"/emojiid", "emojiid", "آیدی ایموجی", "شناسه ایموجی"}:
        bot_states[user_id] = "emojiid"
        await bot_send(
            chat["id"],
            """<b>Sᴀʟғ1 · شناسه ایموجی</b>

دریافت شناسه روشن شد.
ایموجی پرمیوم را در یک پیام بفرستید.
شناسه واقعی آن خوانده می‌شود.

★ فقط Custom Emoji ارسال کن؛ ایموجی معمولی ID ندارد.
★ برای لغو، /cancel را بفرست."""
        )
        return

    if normalized in {"لغو", "cancel", "انصراف"}:
        bot_states.pop(user_id, None)
        await bot_send(chat["id"], await mini_manage_text(user_id), await user_manage_markup(user_id))
        return


    if await is_admin_user(user_id, username):
        try:
            charge = parse_admin_charge(text)
        except ValueError as exc:
            first = text.strip().split(maxsplit=1)[0].lstrip("/").casefold() if text.strip() else ""
            if first in {"شارژ", "charge", "credit", "افزایش"}:
                await bot_send(chat["id"], f"شارژ انجام نشد. {html.escape(str(exc))} نمونه شارژ 7253338062 1000 است.")
                return
            charge = None
        if charge:
            target_id, amount = charge
            target_row = await db_user(str(target_id))
            if not target_row:
                await bot_send(chat["id"], "کاربر پیدا نشد.")
                return
            bot_states[user_id] = {"state": "admin_charge_confirm", "target_id": target_id, "amount": amount}
            current = int(target_row["tron_balance"])
            await bot_send(
                chat["id"],
                capability_page("تأیید شارژ", "شارژ بعد از تأیید شما ثبت می‌شود.",
                    [("شناسه", target_id), ("موجودی فعلی", f"{current:,} جم"),
                     ("مقدار شارژ", f"{amount:,} جم"),
                     ("موجودی پس از شارژ", f"{current + amount:,} جم")],
                    "برای ثبت شارژ تأیید شارژ را بزنید."),
                {"inline_keyboard": [
                    [{"text": "› تأیید شارژ", "callback_data": "admin_charge_confirm"}],
                    [{"text": "› لغو", "callback_data": "admin_charge_cancel"}],
                ]},
            )
            return
        normalized_admin = normalize_text(text)
        if normalized_admin in {"مدیریت", "مدیریت اصلی", "پنل مدیریت", "admin", "admin panel"}:
            await bot_send(chat["id"], await admin_panel_text(), admin_panel_markup())
            return

    # «پنل» belongs to the connected self-account flow. Do not open the
    # Command Center inside the bot chat when the bot itself receives that word.
    # The self worker generates the canonical bot message and forwards it to the
    # exact place where the owner typed «پنل».


    if normalized in {
        "سلف روشن", "self on", "روشن کردن سلف",
        "سلف خاموش", "self off", "خاموش کردن سلف",
        "وضعیت سلف", "self status", "status", "موجودی", "balance",
    }:
        if normalized in {"سلف خاموش", "self off", "خاموش کردن سلف"}:
            await set_salf_enabled(str(user_id), False, user_choice=True)
            await bot_send(chat["id"], capability_page(
                "وضعیت سلف", "سلف خاموش شد.",
                [("سلف", "خاموش")],
                "قابلیت‌های خودکار متوقف شد. برای روشن کردن بنویسید سلف روشن."),
                await user_manage_markup(user_id))
            return
        state = await reconcile_account_activation(str(user_id))
        row = await db_user(str(user_id))
        if normalized in {"سلف روشن", "self on", "روشن کردن سلف"}:
            if not state.get("has_session") or not state.get("connected"):
                await bot_send(chat["id"], capability_page(
                    "وضعیت سلف", "حساب تلگرام به فروهر سلف متصل نیست.",
                    [("حساب تلگرام", "متصل نیست"),
                     ("سلف", "خاموش"),
                     ("موجودی", gem_balance_text(row, bool(state.get("unlimited"))))],
                    "فعال بودن نشست در فهرست دستگاه‌های تلگرام به‌تنهایی کافی نیست. تنظیمات و موجودی شما حفظ شده است. از مدیریت سلف اتصال حساب را بزنید تا سلف خودکار روشن شود."),
                    {"inline_keyboard": [
                        [{"text": "› اتصال حساب", "callback_data": "login"}],
                        [{"text": "‹ بازگشت", "callback_data": "home"}],
                    ]})
                return
            if not state.get("eligible"):
                await bot_send(chat["id"], capability_page(
                    "وضعیت سلف", "موجودی کافی نیست.",
                    [("حساب تلگرام", "متصل"), ("سلف", "خاموش"),
                     ("موجودی", gem_balance_text(row, bool(state.get("unlimited"))))],
                    "برای روشن شدن سلف حساب را شارژ کنید."),
                    await user_manage_markup(user_id))
                return
            await set_salf_enabled(str(user_id), True, user_choice=True)
            state = await reconcile_account_activation(str(user_id))
        await bot_send(chat["id"], capability_page(
            "وضعیت سلف", "وضعیت حساب و سلف شما اینجاست.",
            [("حساب تلگرام", "متصل" if state.get("connected") else "متصل نیست"),
             ("سلف", "روشن" if state.get("enabled") else "خاموش"),
             ("موجودی", gem_balance_text(row, bool(state.get("unlimited")))),
             ("زمان باقی‌مانده", "∞" if state.get("unlimited") or has_infinite_gems(row) else trial_remaining_text(row))],
            "برای تغییر وضعیت بنویسید سلف روشن یا سلف خاموش."),
            await user_manage_markup(user_id))
        return

    if normalized in {"مدیریت سلف", "مدیریت", "salf", "self"}:
        await bot_send(chat["id"], await mini_manage_text(user_id), await user_manage_markup(user_id))
        return

    if normalized in {"الماس رایگان", "الماس", "رفرال", "referral"}:
        referral_message, markup = await referral_text(user_id)
        await bot_send(chat["id"], referral_message, markup)
        return

    if normalized in {"راهنما", "help"} or is_guide_command_text(text):
        await bot_send(chat["id"], customer_guide_text(user_id), external_buttons=False)
        return



async def _instant_inline_panel_text(user_id: int, from_user: dict) -> str:
    """Panel text for an inline answer, without waiting on the DB.

    Telegram closes the inline answer window quickly. The old path
    ensured the bot user and rendered the panel from the database
    before answering, so one slow database moment made Telegram
    report BotResponseTimeout and «پنل» in Saved Messages became a
    link notice. A cached panel answers at once and refreshes
    behind it. With no cache, the database render gets a short
    budget and a same-template panel answers instead of silence.
    """
    cached = _panel_text_cache.get(int(user_id))
    if cached and time.monotonic() - cached[0] < 300.0:
        if time.monotonic() - cached[0] >= 5.0:
            _spawn_callback_task(_prefetch_panel_pages(user_id))
        return cached[1]
    try:
        return await asyncio.wait_for(
            salf_panel_text(user_id), timeout=1.2)
    except Exception:
        _spawn_callback_task(_prefetch_panel_pages(user_id))
        name = str(from_user.get("first_name") or "کاربر")
        return capability_page(
            "پنل سلف", "همه بخش‌های سلف از اینجا باز می‌شود.",
            [("نام", html.escape(name)), ("شناسه", int(user_id))],
            "بخش موردنظر را از دکمه‌های زیر انتخاب کنید.")


async def process_inline_query(inline_query: dict):
    """Answer @FarvahrSelfBot inline queries with the panel menu itself."""
    query_id = inline_query.get("id")
    from_user = inline_query.get("from") or {}
    if not query_id or not from_user.get("id"):
        return
    raw_query = str(inline_query.get("query") or "").strip()
    if raw_query.startswith("download:"):
        token = raw_query.split(":", 1)[1].strip()
        job = await get_download_by_token(db_pool, token)
        if not job or int(job["customer_id"]) != int(from_user["id"]):
            await bot_api(
                "answerInlineQuery",
                {"inline_query_id": query_id, "results": [],
                 "cache_time": 0, "is_personal": True},
                timeout=10,
            )
            return
        await bot_api(
            "answerInlineQuery",
            {"inline_query_id": query_id,
             "results": [_download_inline_result(job)],
             "cache_time": 0, "is_personal": True},
            timeout=10,
        )
        return
    if raw_query.startswith("music:"):
        token = raw_query.split(":", 1)[1].strip()
        session = await get_music_session(db_pool, token)
        if not session or int(session["customer_id"]) != int(from_user["id"]):
            await bot_api(
                "answerInlineQuery",
                {"inline_query_id": query_id, "results": [],
                 "cache_time": 0, "is_personal": True},
                timeout=10,
            )
            return
        result = await bot_api(
            "answerInlineQuery",
            {"inline_query_id": query_id,
             "results": [_music_inline_result(session)],
             "cache_time": 0, "is_personal": True},
            timeout=10,
        )
        if isinstance(result, dict) and result.get("ok"):
            return
        await bot_api(
            "answerInlineQuery",
            {"inline_query_id": query_id,
             "results": [_music_inline_result(session, plain=True)],
             "cache_time": 0, "is_personal": True},
            timeout=10,
        )
        return
    guide_query = is_inline_guide_query(inline_query.get("query"))
    if not guide_query and not is_inline_panel_query(inline_query.get("query")):
        await bot_api(
            "answerInlineQuery",
            {"inline_query_id": query_id, "results": [],
             "cache_time": 0, "is_personal": True},
            timeout=10,
        )
        return
    user_id = int(from_user["id"])
    ensured = _ensured_user_cache.get(user_id)
    if not (ensured and time.monotonic() - ensured[0] < 300
            and ensured[1] == str(from_user.get("username") or "")
            and ensured[2] == str(from_user.get("first_name") or "کاربر")):
        # Registering the bot user must not eat the inline answer
        # window. It runs behind the answer.
        async def _ensure_behind_answer():
            try:
                await ensure_bot_user(
                    user_id, from_user.get("username"),
                    from_user.get("first_name") or "کاربر",
                )
                _ensured_user_cache[user_id] = (
                    time.monotonic(),
                    str(from_user.get("username") or ""),
                    str(from_user.get("first_name") or "کاربر"))
            except Exception as exc:
                print(f"Inline panel ensure deferred: {type(exc).__name__}")
        _spawn_callback_task(_ensure_behind_answer())
    guide_section = inline_guide_section(inline_query.get("query"))
    panel_text = (customer_guide_section_text(guide_section, user_id)
                  if guide_section else customer_guide_text(user_id) if guide_query
                  else await _instant_inline_panel_text(user_id, from_user))
    panel_markup = (None if guide_query else salf_panel_markup())
    rich_html = render_custom_emoji(rich_message_html(panel_text))
    result = await bot_api(
        "answerInlineQuery",
        {
            "inline_query_id": query_id,
            "results": [inline_panel_result(
                user_id, rich_html, panel_markup,
                result_id=f"guide-{user_id}" if guide_query else None,
                title="راهنمای فروهر سلف" if guide_query else "پنل سلف",
                description="راهنمای قدم به قدم مشتری" if guide_query else "منوی اصلی سلف")],
            "cache_time": 0,
            "is_personal": True,
        },
        timeout=5,
    )
    if isinstance(result, dict) and result.get("ok"):
        _spawn_callback_task(_prefetch_panel_pages(user_id))
        return
    # Rich inline content rejected: same menu as Bot API HTML.
    await bot_api(
        "answerInlineQuery",
        {
            "inline_query_id": query_id,
            "results": [inline_panel_result(
                user_id, rich_html, panel_markup,
                plain_html=plain_panel_html(panel_text),
                result_id=f"guide-{user_id}" if guide_query else None,
                title="راهنمای فروهر سلف" if guide_query else "پنل سلف",
                description="راهنمای قدم به قدم مشتری" if guide_query else "منوی اصلی سلف",
            )],
            "cache_time": 0,
            "is_personal": True,
        },
        timeout=5,
    )


async def _panel_page_with_budget(user_id: int, name: str, fresh,
                                  fallback: str):
    """A navigation press never waits minutes on a database render.

    Fresh renders get a short budget. On timeout the last cached
    page answers (even past its TTL) and the next press re-renders;
    with no cache at all a same-template page answers instead of a
    frozen button. This is the guard behind the 130-second
    panel_self/panel_account presses of 2026-12-31.
    """
    cached = _cached_page(user_id, name)
    if cached is not None:
        return cached
    started = time.monotonic()
    try:
        text = await asyncio.wait_for(fresh(user_id), timeout=4.0)
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        print(
            f"panel_render_timeout page={name} ms={elapsed_ms} "
            f"error={type(exc).__name__}",
            flush=True,
        )
        stale = _panel_page_cache.get((int(user_id), name))
        if stale is not None:
            return stale[1]
        return fallback
    elapsed_ms = int((time.monotonic() - started) * 1000)
    if elapsed_ms > 1500:
        print(f"panel_render_slow page={name} ms={elapsed_ms}",
              flush=True)
    return _cache_page(user_id, name, text)


async def salf_settings_text(user_id: int):
    return await _panel_page_with_budget(
        user_id, "settings", _salf_settings_text_fresh,
        capability_page(
            "تنظیمات سلف", "قابلیت‌های سلف داخل همین بخش است.", [],
            "برای تغییر هر قابلیت وارد بخش قابلیت‌های سلف شوید."))


async def self_features_text(user_id: int):
    return await _panel_page_with_budget(
        user_id, "features", _self_features_text_fresh,
        capability_page(
            "قابلیت‌های سلف", "هر قابلیت را از همین‌جا تنظیم کنید.", [],
            "قابلیت موردنظر را انتخاب کنید.",
            [rich_button_row(
                rich_button("› قابلیت‌های سلف", "self_features"),
                rich_button("‹ بازگشت", "panel", "primary"))]))


async def mini_manage_text(user_id: int):
    return await _panel_page_with_budget(
        user_id, "manage", _mini_manage_text_fresh,
        capability_page(
            "مدیریت سلف",
            "اتصال حساب و روشن بودن سلف را مدیریت کنید.", [],
            "بخش موردنظر را از دکمه‌های زیر انتخاب کنید."))


async def _prefetch_panel_pages(user_id: int):
    """Warm the short caches for the pages opened next from the panel."""
    try:
        tasks = [
            salf_panel_text(user_id),
            salf_settings_text(user_id),
            self_features_text(user_id),
            mini_manage_text(user_id),
        ]
        client = clients.get(str(user_id))
        if client is not None and client.is_connected():
            # Group selection must never scan dialogs on the press.
            tasks.append(cached_dialogs(user_id, client, 300))
            if bot_username and _bot_entity_cache.get(id(client)) is None:
                async def _warm_bot_entity():
                    entity = await client.get_entity(
                        "@" + panel_bot_username(bot_username))
                    _bot_entity_cache[id(client)] = entity
                tasks.append(_warm_bot_entity())
        await asyncio.gather(*tasks, return_exceptions=True)
    except Exception:
        pass


def _callback_panel_key(callback_query: dict) -> tuple[int, int]:
    """One sequence and lock per panel message, never per user.

    Inline panels have no chat or message id in the callback. The old
    key fell back to the user id, so every inline panel that user had
    open shared one sequence and a press on one panel could mark a
    press on another panel stale. Hashing the inline message id
    isolates each panel while keeping the key shape stable.
    """
    message = callback_query.get("message") or {}
    chat = message.get("chat") or {}
    from_user = callback_query.get("from") or {}
    user_id = int(from_user.get("id") or 0)
    inline_message_id = callback_query.get("inline_message_id")
    if inline_message_id:
        digest = hashlib.sha256(
            str(inline_message_id).encode("utf-8")).digest()
        return (user_id, int.from_bytes(digest[:8], "big"))
    chat_id = int(chat.get("id") or user_id)
    message_id = int(message.get("message_id") or 0)
    return (chat_id, message_id or user_id)


def _claim_callback_sequence(callback_query: dict):
    """Claim the press order synchronously when the webhook arrives.

    Callback tasks used to claim their sequence only when the event
    loop scheduled them, so rapid presses could be numbered out of
    order and the newest page was discarded as stale.
    """
    key = _callback_panel_key(callback_query)
    number = _callback_sequence.get(key, 0) + 1
    _callback_sequence[key] = number
    if len(_callback_sequence) > 2048:
        _callback_sequence.clear()
        _callback_sequence[key] = number
    return key, number


async def process_callback(callback_query: dict, sequence=None,
                           answered: bool = False):
    callback_id = callback_query.get("id")
    message = callback_query.get("message") or {}
    from_user = callback_query.get("from") or {}
    data = str(callback_query.get("data") or "")
    chat = message.get("chat") or {}
    inline_message_id = callback_query.get("inline_message_id")
    if not callback_id or not from_user.get("id"):
        return
    if not chat.get("id") and not inline_message_id:
        return

    user_id = int(from_user["id"])
    if data.startswith("gbtn:"):
        parts = data.split(":", 2)
        if len(parts) != 3 or not parts[1].isdigit() or int(parts[1]) != user_id:
            await bot_answer_callback(
                callback_id, "این راهنما برای صاحب سلف است.", show_alert=True)
            return
        data = parts[2]
        bound = (user_id, data)
    else:
        bound = parse_bound_callback(data)
    if bound is not None:
        owner_id, data = bound
        if owner_id != user_id:
            await bot_answer_callback(
                callback_id,
                "این پنل برای صاحب سلف است.",
                show_alert=True,
            )
            return
    elif inline_message_id:
        # Inline panel buttons are always owner-bound; an unbound one
        # is stale and must not let another person drive this panel.
        await bot_answer_callback(
            callback_id,
            "پنل را دوباره با نوشتن پنل باز کنید.",
            show_alert=True,
        )
        return
    if inline_message_id:
        _inline_panel_context.set((str(inline_message_id), user_id))
    _callback_owner_context.set(user_id)
    chat_id = int(chat["id"]) if chat.get("id") else user_id
    message_id = int(message.get("message_id", 0))
    if sequence is None:
        sequence = _claim_callback_sequence(callback_query)
    _callback_sequence_context.set(sequence)
    if not answered:
        _spawn_callback_task(bot_answer_callback(callback_id))
    # Panel session persistence is intentionally kept off the button-response path.
    if data in PANEL_CALLBACKS or data == "member_automation" or data.startswith(("call_groups:", "call_select:", "ma_groups:", "ma_group:", "ma_toggle:", "ma_welcome_toggle:", "ma_pin_toggle:", "ma_edit_welcome:", "ma_edit_pin:", "ma_pin_tag")):
        _spawn_callback_task(
            panel_session_touch_callback(user_id, chat_id, message_id, data)
        )

    if data in {"admin_charge", "admin_balance", "admin_close", "admin_charge_confirm", "admin_charge_cancel"}:
        if not await is_admin_user(user_id, from_user.get("username")):
            await bot_edit(chat_id, message_id, "دسترسی این بخش برای شما فعال نیست.")
            return
        if data == "admin_close":
            await bot_edit(chat_id, message_id, "پنل بسته شد. برای باز کردن دوباره بنویسید پنل.")
            return
        if data == "admin_balance":
            await bot_edit(chat_id, message_id, await admin_panel_text(), admin_panel_markup())
            return
        if data == "admin_charge":
            await bot_edit(
                chat_id, message_id,
                capability_page("شارژ جم", "شارژ مستقیم از این بخش است.", [],
                    "بنویسید شارژ و شناسه و مقدار را بیاورید.",
                    extra="<code>شارژ 7253338062 1000</code>"),
                {"inline_keyboard": [[{"text": "‹ بازگشت", "callback_data": "home"}]]},
            )
            return
        pending = bot_states.get(user_id)
        if not isinstance(pending, dict) or pending.get("state") != "admin_charge_confirm":
            await bot_edit(chat_id, message_id, "درخواست شارژ تمام شده است.", admin_panel_markup())
            return
        target_id = int(pending["target_id"])
        amount = int(pending["amount"])
        if data == "admin_charge_cancel":
            bot_states.pop(user_id, None)
            await bot_edit(chat_id, message_id, "شارژ لغو شد.", admin_panel_markup())
            return
        try:
            new_balance = await admin_credit_balance(user_id, target_id, amount)
        except LookupError:
            bot_states.pop(user_id, None)
            await bot_edit(chat_id, message_id, "کاربر پیدا نشد.", admin_panel_markup())
            return
        except Exception as exc:
            print(f"Admin credit failed for {user_id}: {type(exc).__name__}: {exc}")
            bot_states.pop(user_id, None)
            await bot_edit(chat_id, message_id, "شارژ انجام نشد. موجودی تغییر نکرد.", admin_panel_markup())
            return
        bot_states.pop(user_id, None)
        notify = await bot_send(
            target_id,
            capability_page("شارژ حساب", "شارژ در حساب شما ثبت شد.",
                [("مبلغ شارژ", f"{amount:,} جم"),
                 ("موجودی تازه", f"{new_balance:,} جم")],
                "برای دیدن موجودی بنویسید موجودی.")
        )
        await bot_edit(
            chat_id, message_id,
            capability_page("شارژ انجام شد", "موجودی کاربر تازه شد.",
                [("کاربر", target_id), ("مقدار", f"{amount:,} جم"),
                 ("موجودی تازه", f"{new_balance:,} جم"),
                 ("پیام کاربر", "فرستاده شد" if notify and notify.get("ok") else "فرستاده نشد")],
                "شارژ در حساب کاربر ثبت شده است."),
            admin_panel_markup(),
        )
        return

    if data == "panel_close":
        await bot_edit(
            chat_id, message_id,
            "<b>Sᴀʟғ1 · پنل سلف</b>\n\nپنل بسته شد. "
            "برای باز کردن دوباره بنویسید پنل.",
        )
        target_chat, target_message = chat_id, message_id
        if inline_message_id or not message_id:
            session = panel_sessions.get(
                _panel_session_key(user_id, chat_id)) or {}
            if session.get("message_id"):
                target_chat = int(session.get("chat_id") or chat_id)
                target_message = int(session["message_id"])
        _spawn_callback_task(
            schedule_panel_close_delete(target_chat, target_message))
        return

    if data == "panel_account":
        await bot_edit(
            chat_id, message_id,
            await mini_manage_text(user_id), await user_manage_markup(user_id),
        )
        return

    if data in {"panel_automation", "panel_protection",
                "panel_tools", "panel_system"}:
        # Old panel buttons from before the menu redesign. They open
        # the real feature list instead of doing nothing.
        await bot_edit(chat_id, message_id, await self_features_text(user_id))
        return

    if data == "panel":
        await bot_edit(chat_id, message_id, await salf_panel_text(user_id), salf_panel_markup())
        _spawn_callback_task(_prefetch_panel_pages(user_id))
        return

    if data in GUIDE_CALLBACKS:
        if data == "guide_close":
            await bot_edit(
                chat_id, message_id,
                "<b>Sᴀʟғ1 · راهنمای فروهر سلف</b>\n\nراهنما بسته شد. "
                "برای باز کردن دوباره بنویسید راهنما.",
                external_buttons=False)
            return
        await bot_edit(
            chat_id, message_id,
            customer_guide_text(user_id) if data == "guide"
            else customer_guide_section_text(data, user_id),
            external_buttons=False)
        return

    if data in {"timed_media", "sticker", "call_stats"}:
        pages = {
            "timed_media": ("رسانه زمان‌دار", "عکس و ویدیوی زمان‌دار را در پیام‌های ذخیره‌شده نگه می‌دارد.", [("روشن کردن", "رسانه زمان‌دار روشن"), ("خاموش کردن", "رسانه زمان‌دار خاموش")], "دستور را در پیام‌های ذخیره‌شده بنویسید."),
            "sticker": ("ساخت استیکر", "از پیام موردنظر استیکر می‌سازد.", [("دستور", "ساخت استیکر")], "روی پیام ریپلای کنید و بنویسید ساخت استیکر."),
            "call_stats": ("آمار تماس صوتی", "زمان حضور در تماس صوتی را نشان می‌دهد.", [("دستور", "آمار تماس")], "دستور را در گفتگوی مقصد یا پیام خصوصی بنویسید."),
        }
        title, intro, rows, note = pages[data]
        await bot_edit(chat_id, message_id, capability_page(
            title, intro, rows, note,
            [rich_button_row(rich_button("‹ بازگشت", "guide", "primary"))]))
        return

    if data == "panel_self":
        await bot_edit(
            chat_id,
            message_id,
            await salf_settings_text(user_id),
            salf_settings_markup(),
        )
        return

    if data == "self_features":
        # Render navigation directly in Rich Message HTML instead of relying
        # on legacy inline_keyboard for this feature page.
        await bot_edit(chat_id, message_id, await self_features_text(user_id))
        return

    if data == "download_media":
        await bot_edit(chat_id, message_id, await download_media_page(user_id))
        return

    if data == "music_search":
        await bot_edit(chat_id, message_id, await music_search_page(user_id))
        return

    if data.startswith("dl:"):
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else ""
        token = parts[2] if len(parts) > 2 else ""
        job = await get_download_by_token(db_pool, token)
        if not job or int(job["customer_id"]) != user_id:
            await bot_edit(
                chat_id, message_id,
                "<b>Sᴀʟғ1 · انتخاب کیفیت دانلود</b>\n\n"
                "این انتخاب منقضی شده است. دوباره دستور دانلود را بفرستید.",
                owner_id=user_id, external_buttons=False)
            return
        if action == "cancel":
            cancelled = await cancel_download_selection(
                db_pool, token, user_id)
            note = ("دانلود لغو شد." if cancelled
                    else "این دانلود قبلاً تعیین تکلیف شده است.")
            await bot_edit(chat_id, message_id,
                           _download_quality_text(job, note=note,
                                                  closed=True),
                           owner_id=user_id, external_buttons=False)
            return
        if action == "pick":
            try:
                height = int(parts[3])
            except (IndexError, ValueError):
                height = 0
            valid = {int(option.get("height") or 0)
                     for option in (job.get("probe") or {}).get("options")
                     or []}
            if height not in valid:
                await bot_edit(chat_id, message_id,
                               _download_quality_text(
                                   job, note="این کیفیت دیگر در دسترس نیست."),
                               owner_id=user_id, external_buttons=False)
                return
            selected = await select_download_quality(
                db_pool, token, user_id, height)
            if selected is None:
                await bot_edit(chat_id, message_id,
                               _download_quality_text(
                                   job,
                                   note="این دانلود قبلاً انتخاب شده است.",
                                   closed=True),
                               owner_id=user_id, external_buttons=False)
                return
            await bot_edit(chat_id, message_id,
                           _download_quality_text(
                               job,
                               note=f"کیفیت {height}p انتخاب شد و در صف دانلود است.",
                               closed=True),
                           owner_id=user_id, external_buttons=False)
            claimed = await claim_download_job(db_pool, selected)
            if claimed is not None:
                _spawn_callback_task(_download_process_job(claimed))
            else:
                _download_wakeup.set()
            return
        return

    if data.startswith("music:"):
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else ""
        token = parts[2] if len(parts) > 2 else ""
        session = await get_music_session(db_pool, token)
        if not session or int(session["customer_id"]) != user_id:
            await bot_edit(
                chat_id, message_id,
                "<b>Sᴀʟғ1 · جستجوی آهنگ</b>\n\n"
                "این پلی‌لیست منقضی شده است.\n\n"
                + RICH_DIVIDER + "\n\n"
                "وضعیت : منقضی\n\n" + RICH_DIVIDER + "\n\n"
                "دوباره بنویسید جستجوی آهنگ و نام خواننده یا آهنگ را بیاورید. "
                "برای جستجو با متن بنویسید متن آهنگ و بخشی از متن را بیاورید.")
            return
        if inline_message_id:
            await update_music_session(
                db_pool, token, inline_message_id=str(inline_message_id))
            session["inline_message_id"] = str(inline_message_id)
        if action == "close":
            await update_music_session(db_pool, token, status="closed",
                                       note="پلی‌لیست بسته شد.")
            session["status"] = "closed"
            session["note"] = "پلی‌لیست بسته شد."
            await bot_edit(chat_id, message_id,
                           _music_playlist_text(session),
                           owner_id=user_id, external_buttons=False)
            return
        if action == "page":
            try:
                page = int(parts[3])
            except (IndexError, ValueError):
                page = 0
            total_pages = max(
                1, (len(session.get("results") or []) + MUSIC_PAGE_SIZE - 1)
                // MUSIC_PAGE_SIZE)
            page = max(0, min(page, total_pages - 1))
            await update_music_session(db_pool, token, page=page)
            session["page"] = page
            await bot_edit(chat_id, message_id,
                           _music_playlist_text(session, page=page),
                           owner_id=user_id, external_buttons=False)
            return
        if action == "pick":
            try:
                index = int(parts[3])
            except (IndexError, ValueError):
                index = -1
            job = await enqueue_music_job(db_pool, session, index)
            if job is None:
                await bot_edit(
                    chat_id, message_id,
                    _music_playlist_text(
                        session, note="این گزینه دیگر در دسترس نیست."),
                    owner_id=user_id, external_buttons=False)
                return
            results = session.get("results") or []
            if 0 <= index < len(results):
                _spawn_callback_task(record_music_pick(
                    db_pool, user_id,
                    str(results[index].get("channel") or "")))
            note = "آهنگ انتخاب شد و در صف ارسال است."
            await update_music_session(db_pool, token, note=note)
            session["note"] = note
            await bot_edit(chat_id, message_id,
                           _music_playlist_text(session),
                           owner_id=user_id, external_buttons=False)
            if job.get("status") == "sent":
                await _music_update_status(token, "آهنگ کامل ارسال شد.")
            elif job.get("id"):
                claimed = await claim_music_job(db_pool, int(job["id"]))
                if claimed is not None:
                    _spawn_callback_task(_music_process_job(claimed))
                else:
                    _music_wakeup.set()
            else:
                _spawn_callback_task(_music_process_job(job))
            return
        return

    if data == "video_note":
        await bot_edit(chat_id, message_id, video_note_view())
        return

    if data == "telegram_games":
        await bot_edit(chat_id, message_id, telegram_games_view())
        return

    if data in {"member_automation", "ma_groups"}:
        await bot_edit(chat_id, message_id, await member_automation_groups_view(user_id, 0))
        return

    if data.startswith("ma_groups:"):
        try:
            page = int(data.split(":", 1)[1])
        except (ValueError, IndexError):
            page = 0
        await bot_edit(chat_id, message_id, await member_automation_groups_view(user_id, page))
        return

    if data.startswith("ma_group:"):
        try:
            target_group = int(data.split(":", 1)[1])
        except (ValueError, IndexError):
            await bot_edit(chat_id, message_id, "شناسه گروه معتبر نیست.")
            return
        await bot_edit(
            chat_id, message_id,
            await member_automation_group_view(user_id, target_group),
        )
        return

    if data.startswith(("ma_toggle:", "ma_welcome_toggle:", "ma_pin_toggle:")):
        action, raw_group = data.split(":", 1)
        try:
            target_group = int(raw_group)
            _client, _entity, group_title = await member_automation_resolve_group(user_id, target_group)
            settings = await get_member_automation_settings(db_pool, user_id, target_group)
            if action == "ma_toggle":
                settings["enabled"] = not bool(settings.get("enabled"))
                note = "قابلیت برای این گروه فعال شد." if settings["enabled"] else "قابلیت برای این گروه غیرفعال شد."
            elif action == "ma_welcome_toggle":
                settings["welcome_enabled"] = not bool(settings.get("welcome_enabled"))
                if settings["welcome_enabled"]:
                    settings["enabled"] = True
                note = "وضعیت خوشامدگویی تغییر کرد."
            else:
                settings["pin_enabled"] = not bool(settings.get("pin_enabled"))
                if settings["pin_enabled"]:
                    settings["enabled"] = True
                note = "وضعیت یادآوری روی پیام پین‌شده تغییر کرد."
            await save_member_automation_settings(
                db_pool, user_id, target_group, group_title, settings
            )
            invalidate_group_settings_cache(user_id, target_group)
            view = await member_automation_group_view(user_id, target_group, note)
        except Exception as exc:
            view = (
                "<b>Sᴀʟғ1 · تنظیمات خوشامدگویی</b>\n\n"
                f"<blockquote>{html.escape(str(exc))}</blockquote>\n\n"
                + rich_button_row(rich_button("‹ بازگشت به گروه‌ها", "ma_groups:0", "primary"))
            )
        await bot_edit(chat_id, message_id, view)
        return

    if data.startswith("ma_edit_welcome:") or data.startswith("ma_edit_pin:"):
        action, raw_group = data.split(":", 1)
        try:
            target_group = int(raw_group)
            _client, _entity, group_title = await member_automation_resolve_group(user_id, target_group)
        except Exception as exc:
            await bot_edit(chat_id, message_id, "<b>تنظیم متن</b>\n\n" + html.escape(str(exc)))
            return

        if action == "ma_edit_welcome":
            state = "member_auto_welcome_text"
            prompt = """<b>Sᴀʟғ1 · متن خوشامدگویی</b>

متن جدید خوشامدگویی را ارسال کنید.

نمونه:
<code>سلام خوش اومدی رفیق {mention}</code>

متغیرها:
<code>{mention}</code> تگ قابل کلیک عضو
<code>{username}</code> نام کاربری
<code>{first_name}</code> نام
<code>{user_id}</code> شناسه عددی
<code>{group_name}</code> نام گروه

حداکثر ۳۵۰۰ کاراکتر. اگر {mention} درج نشود، تگ خودکار به انتهای پیام افزوده می‌شود.
برای لغو، «لغو» را ارسال کنید."""
        else:
            state = "member_auto_pin_text"
            prompt = """<b>Sᴀʟғ1 · متن یادآوری روی پین</b>

متن یادآوری را ارسال کنید.

نمونه:
<code>رفیق یادت نره جواب بدی و لایک کنی. {mention}</code>

متغیرها:
<code>{mention}</code> تگ قابل کلیک عضو
<code>{username}</code> نام کاربری
<code>{first_name}</code> نام
<code>{user_id}</code> شناسه عددی
<code>{group_name}</code> نام گروه

این پیام در پاسخ به پیام پین‌شده فعلی گروه ارسال می‌شود. حداکثر ۳۵۰۰ کاراکتر.
برای لغو، «لغو» را ارسال کنید."""

        bot_states[user_id] = {
            "state": state,
            "chat_id": target_group,
            "chat_title": group_title,
        }
        await bot_edit(
            chat_id, message_id,
            prompt + "\n\n" + rich_button_row(
                rich_button("‹ لغو", f"ma_group:{target_group}", "danger")
            ),
        )
        return

    if data.startswith("ma_pin_tag"):
        action, _sep, raw_group = data.partition(":")
        try:
            target_group = int(raw_group)
        except (ValueError, IndexError):
            await bot_edit(chat_id, message_id, "شناسه گروه معتبر نیست.")
            return
        if action == "ma_pin_tag":
            await bot_edit(chat_id, message_id,
                           await pinned_tag_view(user_id, target_group))
            return
        if action == "ma_pin_tag_confirm":
            await bot_edit(chat_id, message_id,
                           await pinned_tag_confirm_view(user_id, target_group))
            return
        if action in {"ma_pin_tag_link", "ma_pin_tag_text",
                      "ma_pin_tag_count", "ma_pin_tag_interval"}:
            try:
                _client, _entity, group_title = \
                    await member_automation_resolve_group(user_id, target_group)
            except Exception as exc:
                await bot_edit(
                    chat_id, message_id,
                    await pinned_tag_view(user_id, target_group, str(exc)))
                return
            prompts = {
                "ma_pin_tag_link": (
                    "member_auto_pin_tag_link",
                    "<b>Sᴀʟғ1 · لینک پیام پین‌شده</b>\n\n"
                    "لینک پیام پین‌شده همین گروه را همین‌جا یا در ربات ارسال کنید. تأیید ذخیره در همین پنل نشان داده می‌شود.\n\n"
                    "نمونه:\n<code>https://t.me/group/123</code>\n\n"
                    "هر تگ ریپلای روی همین پیام ارسال می‌شود.\n"
                    "روی همین پین کسی دوبار تگ نمی‌شود؛ با لینک پین "
                    "جدید، تگ‌شده‌های پین قبلی دوباره قابل تگ‌اند و "
                    "صف پین قبلی لغو می‌شود.\n"
                    "برای لغو، «لغو» را ارسال کنید."),
                "ma_pin_tag_text": (
                    "member_auto_pin_tag_text",
                    "<b>Sᴀʟғ1 · متن تگ پیام پین‌شده</b>\n\n"
                    "متن دقیق منشن را همین‌جا یا در ربات ارسال کنید. تأیید ذخیره در همین پنل نشان داده می‌شود. متن پیش‌فرضی وجود ندارد.\n\n"
                    "تگ عضو خودکار اول پیام می‌آید. اگر جای تگ را خودتان "
                    "می‌خواهید، <code>{mention}</code> را داخل متن بگذارید.\n"
                    "حداکثر 3500 کاراکتر. برای لغو، «لغو» را ارسال کنید."),
                "ma_pin_tag_count": (
                    "member_auto_pin_tag_count",
                    "<b>Sᴀʟғ1 · تعداد تگ</b>\n\n"
                    "چند نفر آنلاین تگ شوند؟ عدد را ارسال کنید.\n\n"
                    "نمونه:\n<code>50</code>\n\n"
                    "برای لغو، «لغو» را ارسال کنید."),
                "ma_pin_tag_interval": (
                    "member_auto_pin_tag_interval",
                    "<b>Sᴀʟғ1 · فاصله هر تگ</b>\n\n"
                    "فاصله هر تگ را ارسال کنید. حداقل 2 دقیقه است.\n\n"
                    "نمونه:\n<code>2</code>\n<code>2 دقیقه</code>\n"
                    "<code>120 ثانیه</code>\n\n"
                    "برای لغو، «لغو» را ارسال کنید."),
            }
            state, prompt = prompts[action]
            inline_context = _inline_panel_context.get()
            bot_states[user_id] = {
                "state": state,
                "chat_id": target_group,
                "chat_title": group_title,
                "panel_chat_id": chat_id,
                "panel_message_id": message_id,
                "panel_inline_message_id": (
                    str(inline_context[0]) if inline_context else None),
            }
            await bot_edit(
                chat_id, message_id,
                prompt + "\n\n" + rich_button_row(
                    rich_button("‹ لغو", f"ma_pin_tag:{target_group}",
                                "danger")))
            return
        if action in {"ma_pin_tag_new", "ma_pin_tag_start",
                      "ma_pin_tag_stop"}:
            try:
                client, entity, group_title = \
                    await member_automation_resolve_group(
                        user_id, target_group, require_entity=True)
                settings = await get_pinned_tag_settings(
                    db_pool, user_id, target_group)
                if action == "ma_pin_tag_new":
                    settings["new_joiner_enabled"] = not bool(
                        settings.get("new_joiner_enabled"))
                    await save_pinned_tag_settings(
                        db_pool, user_id, target_group, group_title, settings)
                    invalidate_group_settings_cache(user_id, target_group)
                    if settings["new_joiner_enabled"]:
                        # New joiners get the welcome AND the pinned tag:
                        # turning this on also enables this group's
                        # welcome (its existing text is kept).
                        member_settings = await get_member_automation_settings(
                            db_pool, user_id, target_group)
                        member_settings["enabled"] = True
                        member_settings["welcome_enabled"] = True
                        await save_member_automation_settings(
                            db_pool, user_id, target_group, group_title,
                            member_settings)
                        invalidate_group_settings_cache(user_id, target_group)
                    if settings["new_joiner_enabled"]:
                        note = (
                            "خوشامدگویی و تگ تازه‌واردها همیشه فعال شد."
                            if pinned_tag_is_configured(settings) else
                            "تازه‌واردها فعال شد؛ برای ارسال، لینک و متن "
                            "تگ را هم تنظیم کنید.")
                    else:
                        note = "تگ تازه‌واردها خاموش شد."
                    _pinned_tag_wakeup.set()
                elif action == "ma_pin_tag_stop":
                    settings["campaign_status"] = CAMPAIGN_STOPPED
                    await save_pinned_tag_settings(
                        db_pool, user_id, target_group, group_title, settings)
                    invalidate_group_settings_cache(user_id, target_group)
                    await cancel_pending_campaign_tags(
                        db_pool, user_id, target_group,
                        int(settings.get("target_message_id") or 0))
                    note = "تگ متوقف شد. تگ تازه‌واردها جدا است و تغییر نکرد."
                else:
                    if not pinned_tag_is_configured(settings):
                        raise ValueError(
                            "اول لینک پیام پین‌شده و متن تگ را تنظیم کنید.")
                    # Re-validate live before starting: link must belong
                    # to this group and the message must still exist.
                    await pinned_tag_validate_target(
                        client, entity, target_group, settings["link"])
                    validate_tag_text(settings["tag_text"])
                    if str(settings.get("campaign_status")) == CAMPAIGN_COMPLETED:
                        settings["campaign_id"] = int(
                            settings.get("campaign_id") or 1) + 1
                        settings["tagged_count"] = 0
                    settings["campaign_status"] = CAMPAIGN_RUNNING
                    settings["last_error"] = ""
                    # No burst after (re)start or restart: the first tag
                    # waits for any remaining spacing from the last send.
                    settings["next_attempt_at"] = pinned_tag_next_due_at(
                        settings.get("last_sent_at"),
                        int(settings.get("interval_seconds")
                            or MIN_INTERVAL_SECONDS))
                    await save_pinned_tag_settings(
                        db_pool, user_id, target_group, group_title, settings)
                    invalidate_group_settings_cache(user_id, target_group)
                    note = "تگ شروع شد. فقط عضو آنلاین یا فعال و با فاصله تنظیم‌شده تگ می‌شود."
                    _pinned_tag_wakeup.set()
                view = await pinned_tag_view(user_id, target_group, note)
            except Exception as exc:
                view = await pinned_tag_view(user_id, target_group, str(exc))
            await bot_edit(chat_id, message_id, view)
            return

    if data == "call_presence":
        await bot_edit(chat_id, message_id, await call_presence_page(user_id))
        return

    if data.startswith("call_groups:"):
        try:
            page = int(data.split(":", 1)[1])
        except (ValueError, IndexError):
            page = 0
        await bot_edit(
            chat_id,
            message_id,
            await call_presence_groups_page(user_id, page),
        )
        return

    if data.startswith("call_select:"):
        try:
            target_group = int(data.split(":", 1)[1])
        except (ValueError, IndexError):
            await bot_edit(
                chat_id,
                message_id,
                await call_presence_page(user_id, "شناسه گروه معتبر نیست."),
            )
            return
        client = clients.get(str(user_id))
        if client is None or not client.is_connected():
            await bot_edit(
                chat_id,
                message_id,
                await call_presence_page(user_id, "ابتدا حساب تلگرام را متصل کنید."),
            )
            return
        if call_presence_controller is None:
            await bot_edit(chat_id, message_id, await call_presence_page(user_id))
            return
        selected_dialog = None
        try:
            for dialog in await cached_dialogs(user_id, client, 200):
                if (getattr(dialog, "is_group", False) or getattr(dialog, "is_channel", False)) and int(dialog.id) == target_group:
                    selected_dialog = dialog
                    break
        except Exception as exc:
            print(f"Call group validation failed for {user_id}: {type(exc).__name__}")
        if selected_dialog is None:
            await bot_edit(
                chat_id,
                message_id,
                await call_presence_groups_page(user_id, 0),
            )
            return
        group_title = str(getattr(selected_dialog, "name", "") or target_group).strip()[:100]
        try:
            await call_presence_controller.set_target(user_id, target_group, group_title)
        except Exception as exc:
            await bot_edit(
                chat_id,
                message_id,
                await call_presence_page(user_id, str(exc)),
            )
            return
        updated_records = await call_presence_controller.get_records(user_id)
        if any(r.get("enabled") for r in updated_records):
            note = "مقصد جدید اضافه شد؛ مقصدهای قبلی فعال باقی می‌مانند و مقصد جدید نیز به‌صورت خودکار وارد صف اتصال می‌شود."
        else:
            note = "مقصد ذخیره شد. برای شروع، «شروع مقصدهای متوقف» را انتخاب کنید."
        await bot_edit(
            chat_id,
            message_id,
            await call_presence_page(user_id, note),
        )
        return

    if data == "call_start":
        if call_presence_controller is None:
            await bot_edit(chat_id, message_id, await call_presence_page(user_id))
            return
        try:
            await call_presence_controller.activate(user_id)
        except Exception as exc:
            await bot_edit(
                chat_id,
                message_id,
                await call_presence_page(user_id, str(exc)),
            )
            return
        await bot_edit(
            chat_id,
            message_id,
            await call_presence_page(user_id, "درخواست شروع ثبت شد؛ کال فعال مقصد بررسی می‌شود. در صورت نبود کال، سلف در حالت انتظار می‌ماند و پس از فعال شدن کال وارد می‌شود."),
        )
        _spawn_callback_task(
            call_presence_start_background(user_id, chat_id, message_id)
        )
        return

    if data.startswith("call_stop:"):
        try:
            target_chat = int(data.split(":", 1)[1])
        except (ValueError, IndexError):
            await bot_edit(chat_id, message_id, await call_presence_page(user_id, "شناسه مقصد معتبر نیست."))
            return
        await call_presence_controller.deactivate(user_id, target_chat)
        await bot_edit(chat_id, message_id, await call_presence_page(user_id, "فقط مقصد انتخاب‌شده متوقف شد؛ سایر مقصدها فعال ماندند."))
        return

    if data == "call_stop":
        if call_presence_controller is None:
            await bot_edit(chat_id, message_id, await call_presence_page(user_id))
            return
        await bot_edit(
            chat_id,
            message_id,
            await call_presence_page(user_id, "درخواست توقف همه مقصدها ثبت شد."),
        )
        _spawn_callback_task(
            call_presence_stop_background(user_id, chat_id, message_id)
        )
        return

    if data == "call_refresh":
        await bot_edit(chat_id, message_id, await call_presence_page(user_id))
        return

    if data in {"par_main", "par_refresh"}:
        await bot_edit(chat_id, message_id,
                       await private_auto_reply_view(user_id))
        return

    if data == "par_toggle":
        par_settings = await _par_settings(str(user_id))
        if par_settings.get("enabled"):
            par_reply, _ = await _par_apply_action(str(user_id), "disable")
            note = "پاسخ خودکار پیام خصوصی غیرفعال شد."
        else:
            par_reply, _ = await _par_apply_action(str(user_id), "enable")
            note = ("پاسخ خودکار پیام خصوصی فعال شد. فقط هنگام آفلاین بودن "
                    "ارسال می‌شود."
                    if (await _par_settings(str(user_id))).get("enabled")
                    else "نخست متن پاسخ را تنظیم کنید.")
        await bot_edit(chat_id, message_id,
                       await private_auto_reply_view(user_id, note))
        return

    if data == "par_set_text":
        bot_states[user_id] = {"state": "par_set_text"}
        await bot_edit(chat_id, message_id, await private_auto_reply_view(
            user_id,
            "متن پاسخ خودکار را بفرستید. برای نام فرستنده "
            "{first_name} بنویسید. برای لغو بنویسید لغو."))
        return

    if data == "par_cooldown":
        await bot_edit(chat_id, message_id,
                       await private_auto_reply_cooldown_view(user_id))
        return

    if data.startswith("par_cd:"):
        try:
            seconds = int(data.split(":", 1)[1])
        except (ValueError, IndexError):
            seconds = 0
        if seconds in PAR_COOLDOWN_CHOICES:
            await _par_apply_action(str(user_id), "cooldown", seconds)
            note = ("فاصله پاسخ دوباره تنظیم شد. "
                    + par_cooldown_text(seconds))
        else:
            note = "فاصله انتخاب‌شده معتبر نیست."
        await bot_edit(chat_id, message_id,
                       await private_auto_reply_view(user_id, note))
        return

    if data == "par_exceptions":
        await bot_edit(chat_id, message_id,
                       await private_auto_reply_exceptions_view(user_id))
        return

    if data in {"par_exception_add", "par_exception_remove"}:
        bot_states[user_id] = {"state": data}
        await bot_edit(
            chat_id, message_id,
            await private_auto_reply_exceptions_view(
                user_id,
                "نام کاربری یا شناسه عددی شخص را بفرستید. "
                "برای لغو بنویسید لغو."))
        return

    if data == "text_font":
        await bot_edit(chat_id, message_id, await text_font_view(user_id))
        return

    if data.startswith("text_font:"):
        style = data.split(":", 1)[1]
        if style == "off":
            await text_font_save_auto_style(db_pool, user_id, None)
            _text_font_auto_cache[str(user_id)] = None
            note = "فونت خودکار خاموش شد."
        elif style in TEXT_FONT_STYLE_NAMES:
            await text_font_save_auto_style(db_pool, user_id, style)
            _text_font_auto_cache[str(user_id)] = style
            note = ("سبک " + TEXT_FONT_STYLE_NAMES[style] +
                    " فعال شد. هر متن شما همان ثانیه با همین سبک ویرایش می‌شود.")
        else:
            note = "سبک انتخاب‌شده معتبر نیست."
        await bot_edit(chat_id, message_id,
                       await text_font_view(user_id, note))
        return

    if data == "anim" or data.startswith("anim_"):
        await handle_animation_callback(data, user_id, chat_id, message_id)
        return

    if data.startswith("tr_"):
        await handle_translation_callback(data, user_id, chat_id, message_id)
        return

    if data == "delete_reply":
        await bot_edit(chat_id, message_id, delete_reply_view())
        return

    if data == "tag_members":
        await bot_edit(chat_id, message_id, tag_members_view())
        return

    if data in {"auto_reply", "ar_groups"} or data.startswith("ar_groups:"):
        try:
            page = int(data.split(":", 1)[1]) if ":" in data else 0
        except (ValueError, IndexError):
            page = 0
        await bot_edit(chat_id, message_id,
                       await auto_reply_groups_view(user_id, page))
        return

    if data.startswith("ar_group:"):
        try:
            target_group = int(data.split(":", 1)[1])
        except (ValueError, IndexError):
            await bot_edit(chat_id, message_id, "شناسه گروه معتبر نیست.")
            return
        await bot_edit(chat_id, message_id, await auto_reply_group_view(user_id, target_group))
        return

    if data.startswith("ar_add:"):
        try:
            target_group = int(data.split(":", 1)[1])
        except (ValueError, IndexError):
            await bot_edit(chat_id, message_id, "شناسه گروه معتبر نیست.")
            return
        client = clients.get(str(user_id))
        if client is None or not client.is_connected():
            await bot_edit(chat_id, message_id, "ابتدا حساب تلگرام را متصل کنید.")
            return
        try:
            entity = await client.get_entity(target_group)
            if not getattr(entity, "megagroup", False) and not getattr(entity, "title", None):
                await bot_edit(chat_id, message_id, "این مقصد یک گروه معتبر نیست.")
                return
            group_title = str(getattr(entity, "title", None) or getattr(entity, "username", None) or target_group)
        except Exception:
            await bot_edit(chat_id, message_id, "به این گروه دسترسی ندارید یا گروه دیگر در دسترس نیست.")
            return
        bot_states[user_id] = {"state": "auto_reply_trigger", "chat_id": target_group, "chat_title": group_title}
        await bot_edit(
            chat_id, message_id,
            f"""<b>Sᴀʟғ1 · قانون جدید پاسخ‌گو</b>

گروه : <b>{html.escape(group_title)}</b>

عبارت یا کلمه محرک را ارسال کنید.
مثال : <code>سلام</code>

تشخیص پیش‌فرض «شامل عبارت» است؛ یعنی پیام‌هایی مانند «سلام، خوبی؟» نیز شناسایی می‌شوند.
برای لغو، «لغو» را ارسال کنید.

""" + rich_button_row(rich_button("‹ لغو", f"ar_group:{target_group}", "danger")),
        )
        return

    if data.startswith("ar_edit:"):
        try:
            _, raw_group, raw_rule = data.split(":", 2)
            target_group = int(raw_group)
            rule_id = int(raw_rule)
            rules = await list_auto_reply_rules(db_pool, user_id, target_group)
            selected = next((item for item in rules if int(item["id"]) == rule_id), None)
            if selected is None:
                raise LookupError("قانون پیدا نشد.")
            bot_states[user_id] = {
                "state": "auto_reply_edit_trigger",
                "chat_id": target_group,
                "chat_title": str(selected["chat_title"] or target_group),
                "rule_id": rule_id,
                "old_trigger": str(selected["trigger_text"]),
                "old_response": str(selected["response_text"]),
            }
            await bot_edit(
                chat_id, message_id,
                f"""<b>Sᴀʟғ1 · ویرایش قانون</b>

عبارت فعلی:
<code>{html.escape(str(selected['trigger_text']))}</code>

عبارت محرک جدید را ارسال کنید.
برای لغو، «لغو» را بفرستید.

""" + rich_button_row(rich_button("‹ لغو", f"ar_group:{target_group}", "danger")),
            )
        except Exception as exc:
            await bot_edit(chat_id, message_id, "ویرایش قانون شروع نشد: " + html.escape(str(exc)))
        return

    if data.startswith("ar_toggle:") or data.startswith("ar_delete:"):
        try:
            action, raw_group, raw_rule = data.split(":", 2)
            target_group = int(raw_group)
            rule_id = int(raw_rule)
            if action == "ar_toggle":
                rules = await list_auto_reply_rules(db_pool, user_id, target_group)
                selected = next((item for item in rules if int(item["id"]) == rule_id), None)
                if selected is None:
                    raise LookupError("قانون پیدا نشد.")
                changed = await set_auto_reply_enabled(db_pool, user_id, target_group, rule_id, not bool(selected["enabled"]))
                note = "وضعیت قانون به‌روزرسانی شد." if changed else "تغییری ثبت نشد."
            else:
                changed = await delete_auto_reply_rule(db_pool, user_id, target_group, rule_id)
                note = "قانون حذف شد." if changed else "قانون پیدا نشد یا قبلاً حذف شده است."
        except Exception as exc:
            note = str(exc) if isinstance(exc, (ValueError, LookupError)) else "عملیات انجام نشد. دوباره تلاش کنید."
        await bot_edit(chat_id, message_id, await auto_reply_group_view(user_id, target_group, note))
        return

    if data == "self_status_center":
        result = await account_status(str(user_id), force=False)
        row = await db_user(str(user_id))
        status_salf = "فعال" if (bool(row["salf_enabled"]) if row else False) else "خاموش"
        await bot_edit(
            chat_id,
            message_id,
            f"""<b>Sᴀʟғ1 · وضعیت و فعالیت</b>

اکانت : {"متصل" if result.get("authorized") else "متصل نیست"}
سلف : {status_salf}

راهنما

این صفحه وضعیت اتصال حساب و سرویس SALF1 را نشان می‌دهد.""",
            {"inline_keyboard":[[{"text":"‹ بازگشت","callback_data":"panel_self"}]]},
        )
        return


    if data in {"presence", "prs_refresh", "prs_online", "prs_online_refresh"}:
        await bot_edit(chat_id, message_id, await presence_page(user_id))
        return

    if data == "prs_online_schedule":
        row = await db_user(str(user_id))
        if not row or not row["account_connected"] or not row["salf_enabled"]:
            await bot_edit(
                chat_id,
                message_id,
                "<b>Sᴀʟғ1 · برنامه هفتگی</b>\n\n<blockquote>برای اجرای برنامه، ابتدا اکانت را متصل و سرویس سلف را فعال کنید.</blockquote>\n\n"
                + rich_button_row(rich_button("‹ بازگشت", "presence", "primary")),
            )
            return
        config = await presence_get_settings(user_id)
        current = next(
            (window for window in (config.get("online_windows") or []) if window.get("enabled", True)),
            None,
        ) if config.get("online_schedule_enabled") else None
        days = list((current or {}).get("days") or [])
        bot_states[user_id] = {
            "state": "presence_wizard_days",
            "days": days,
            "start": str((current or {}).get("start") or ""),
            "end": str((current or {}).get("end") or ""),
            "panel_chat_id": chat_id,
            "panel_message_id": message_id,
        }
        await bot_edit(chat_id, message_id, presence_wizard_days_page(days))
        return

    if data.startswith("prs_wiz_day_"):
        wizard = bot_states.get(user_id)
        if not isinstance(wizard, dict) or wizard.get("state") != "presence_wizard_days":
            await bot_edit(chat_id, message_id, await presence_page(user_id))
            return
        try:
            day = int(data.removeprefix("prs_wiz_day_"))
        except ValueError:
            return
        if day not in range(7):
            return
        days = {int(value) for value in wizard.get("days") or []}
        if day in days:
            days.remove(day)
        else:
            days.add(day)
        wizard["days"] = sorted(days)
        bot_states[user_id] = wizard
        await bot_edit(chat_id, message_id, presence_wizard_days_page(wizard["days"]))
        return

    if data == "prs_wiz_all":
        wizard = bot_states.get(user_id)
        if not isinstance(wizard, dict) or wizard.get("state") != "presence_wizard_days":
            await bot_edit(chat_id, message_id, await presence_page(user_id))
            return
        wizard["days"] = list(range(7))
        bot_states[user_id] = wizard
        await bot_edit(chat_id, message_id, presence_wizard_days_page(wizard["days"]))
        return

    if data == "prs_wiz_continue":
        wizard = bot_states.get(user_id)
        if not isinstance(wizard, dict) or wizard.get("state") != "presence_wizard_days":
            await bot_edit(chat_id, message_id, await presence_page(user_id))
            return
        if not wizard.get("days"):
            page = presence_wizard_days_page([])
            page = page.replace(
                "<blockquote><b>مرحله ۱ از ۴ · انتخاب روزها</b>",
                "<blockquote><b>مرحله ۱ از ۴ · انتخاب روزها</b>\n\nحداقل یک روز را انتخاب کنید.",
                1,
            )
            await bot_edit(chat_id, message_id, page)
            return
        wizard["state"] = "presence_wizard_start"
        bot_states[user_id] = wizard
        await bot_edit(
            chat_id, message_id,
            presence_wizard_time_page("presence_wizard_start", str(wizard.get("start") or "")),
        )
        return

    if data == "prs_wiz_edit_days":
        wizard = bot_states.get(user_id)
        if not isinstance(wizard, dict):
            await bot_edit(chat_id, message_id, await presence_page(user_id))
            return
        wizard["state"] = "presence_wizard_days"
        bot_states[user_id] = wizard
        await bot_edit(chat_id, message_id, presence_wizard_days_page(wizard.get("days") or []))
        return

    if data == "prs_wiz_back_start":
        wizard = bot_states.get(user_id)
        if not isinstance(wizard, dict):
            await bot_edit(chat_id, message_id, await presence_page(user_id))
            return
        wizard["state"] = "presence_wizard_start"
        wizard.pop("start", None)
        wizard.pop("end", None)
        bot_states[user_id] = wizard
        await bot_edit(chat_id, message_id, presence_wizard_time_page("presence_wizard_start"))
        return

    if data == "prs_wiz_back_end":
        wizard = bot_states.get(user_id)
        if not isinstance(wizard, dict):
            await bot_edit(chat_id, message_id, await presence_page(user_id))
            return
        wizard["state"] = "presence_wizard_end"
        wizard.pop("end", None)
        bot_states[user_id] = wizard
        await bot_edit(
            chat_id, message_id,
            presence_wizard_time_page("presence_wizard_end", str(wizard.get("start") or "")),
        )
        return

    if data == "prs_wiz_cancel":
        bot_states.pop(user_id, None)
        await bot_edit(chat_id, message_id, await presence_page(user_id))
        return

    if data == "prs_wiz_confirm":
        wizard = bot_states.get(user_id)
        if not isinstance(wizard, dict) or wizard.get("state") != "presence_wizard_confirm":
            await bot_edit(chat_id, message_id, await presence_page(user_id))
            return
        try:
            start_time = _presence_v2_parse_clock(str(wizard.get("start") or ""))
            end_time = _presence_v2_parse_clock(str(wizard.get("end") or ""))
            days = sorted({
                int(value) for value in wizard.get("days") or []
                if str(value).isdigit() and int(value) in range(7)
            })
            if not days:
                raise ValueError("حداقل یک روز باید انتخاب شود.")
            if start_time == end_time:
                raise ValueError("ساعت شروع و پایان یکسان معتبر نیست.")
            if db_pool is None:
                raise RuntimeError("DATABASE_UNAVAILABLE")
            row = await db_user(str(user_id))
            if not row or not row["account_connected"] or not row["salf_enabled"]:
                raise RuntimeError("PRESENCE_ACCESS_REQUIRED")
            config = await presence_get_settings(user_id)
            config["online_enabled"] = True
            config["online_mode"] = "schedule"
            config["online_schedule_enabled"] = True
            config["online_windows"] = [{
                "days": days, "start": start_time, "end": end_time, "enabled": True,
            }]
            await presence_save_settings(user_id, config)
            presence_next_online[str(user_id)] = 0.0
            bot_states.pop(user_id, None)
            result = await presence_apply_now(user_id, True)
            if not result.get("ok"):
                print(f"Presence schedule saved but not immediately applied for {customer_key(str(user_id))}: {result.get('reason')}")
            await bot_edit(chat_id, message_id, await presence_page(user_id))
        except ValueError as exc:
            await bot_edit(
                chat_id, message_id,
                f"<b>Sᴀʟғ1 · ثبت برنامه</b>\n\n<blockquote>{html.escape(str(exc))}</blockquote>",
            )
        except Exception as exc:
            if str(exc) == "DATABASE_UNAVAILABLE":
                error = "پایگاه داده در دسترس نیست."
            elif str(exc) == "PRESENCE_ACCESS_REQUIRED":
                error = "اکانت متصل یا سرویس سلف فعال نیست."
            else:
                error = _presence_v2_error_text(_presence_v2_error_code(exc))
            await bot_edit(
                chat_id, message_id,
                f"<b>Sᴀʟғ1 · ثبت برنامه</b>\n\n<blockquote>{html.escape(error)}</blockquote>",
            )
        return

    if data == "prs_online_stop":
        config = await presence_get_settings(user_id)
        config["online_enabled"] = False
        config["online_mode"] = "manual"
        await presence_save_settings(user_id, config)
        presence_next_online[str(user_id)] = 0.0
        await presence_apply_now(user_id, True)
        await bot_edit(chat_id, message_id, await presence_page(user_id))
        return

    if data in {"prs_online_always", "prs_online_manual", "prs_online_toggle"}:
        row = await db_user(str(user_id))
        if not row or not row["account_connected"] or not row["salf_enabled"]:
            await bot_edit(
                chat_id, message_id,
                "<b>Sᴀʟғ1 · وضعیت حضور</b>\n\n<blockquote>ابتدا اکانت را متصل و سرویس سلف را فعال کنید.</blockquote>\n\n"
                + rich_button_row(rich_button("‹ بازگشت", "presence", "primary")),
            )
            return
        config = await presence_get_settings(user_id)
        if data == "prs_online_toggle" and config.get("online_enabled"):
            config["online_enabled"] = False
            config["online_mode"] = "manual"
        else:
            config["online_enabled"] = True
            config["online_mode"] = "always"
            config["online_schedule_enabled"] = False
        await presence_save_settings(user_id, config)
        presence_next_online[str(user_id)] = 0.0
        await presence_apply_now(user_id, True)
        await bot_edit(chat_id, message_id, await presence_page(user_id))
        return



    if data == "prs_activity":
        await bot_edit(chat_id, message_id, await presence_activity_page(user_id))
        return
    if data == "prs_activity_refresh":
        await bot_edit(chat_id, message_id, await presence_activity_page(user_id))
        return
    if data == "prs_activity_toggle":
        row = await db_user(str(user_id))
        if not row or not row["account_connected"] or not row["salf_enabled"]:
            await bot_edit(chat_id, message_id, await presence_activity_page(user_id))
            return
        cfg = await presence_get_settings(user_id)
        if not cfg.get("activity_enabled") and not cfg.get("targets"):
            bot_states[user_id] = {"state":"presence_target_add"}
            await bot_edit(chat_id,message_id,"""<b>Sᴀʟғ1 · افزودن مقصد</b>

برای فعال‌سازی فعالیت داخل چت، ابتدا یک PV یا گروه ارسال کنید.

نمونه
<code>@username</code>
<code>-1001234567890</code>

برای لغو، «لغو» را ارسال کنید.""")
            return
        cfg["activity_enabled"] = not bool(cfg.get("activity_enabled"))
        cfg["typing_enabled"] = bool(cfg["activity_enabled"])
        await presence_save_settings(user_id,cfg)
        await presence_apply_now(user_id,True)
        await bot_edit(chat_id,message_id,await presence_activity_page(user_id))
        return

    if data in {"prs_activity_dynamic","prs_activity_scenario"}:
        cfg=await presence_get_settings(user_id)
        cfg["activity_mode"]="dynamic" if data=="prs_activity_dynamic" else "scenario"
        await presence_save_settings(user_id,cfg)
        await presence_apply_now(user_id,True)
        await bot_edit(chat_id,message_id,await presence_activity_page(user_id))
        return

    if data == "prs_timezone":
        await bot_edit(chat_id,message_id,await presence_timezone_page(user_id))
        return
    if data == "prs_tz_custom":
        bot_states[user_id]={"state":"presence_timezone_custom"}
        await bot_edit(chat_id,message_id,"""<b>Sᴀʟғ1 · منطقه زمانی</b>

نام منطقه IANA را ارسال کنید.

نمونه
<code>Asia/Baku</code>
<code>Asia/Tehran</code>
<code>Europe/Berlin</code>""")
        return
    if data.startswith("prs_tz_"):
        key=data.removeprefix("prs_tz_")
        tz={x.replace("/","_"):x for x in ("Asia/Tehran","Asia/Baku","Europe/Berlin","UTC")}.get(key)
        if tz:
            await presence_set_timezone(user_id,tz)
            await bot_edit(chat_id,message_id,await presence_timezone_page(user_id))
        return

    if data == "prs_schedule":
        await bot_edit(chat_id,message_id,await presence_schedule_page(user_id,"online"))
        return
    if data in {"prs_schedule_online","prs_schedule_activity"}:
        engine="online" if data.endswith("online") else "activity"
        await bot_edit(chat_id,message_id,await presence_schedule_page(user_id,engine))
        return
    if data in {"prs_schedule_toggle_online","prs_schedule_toggle_activity"}:
        engine="online" if data.endswith("online") else "activity"
        cfg=await presence_get_settings(user_id)
        key=f"{engine}_schedule_enabled"
        cfg[key]=not bool(cfg.get(key))
        if engine=="online" and cfg[key]:
            cfg["online_mode"]="schedule"
        await presence_save_settings(user_id,cfg)
        await presence_apply_now(user_id,True)
        await bot_edit(chat_id,message_id,await presence_schedule_page(user_id,engine))
        return
    if data in {"prs_schedule_add_online","prs_schedule_add_activity"}:
        engine="online" if data.endswith("online") else "activity"
        bot_states[user_id]={"state":f"presence_schedule_add_{engine}"}
        await bot_edit(chat_id,message_id,"""<b>Sᴀʟғ1 · افزودن بازه</b>

فرمت:
<code>شنبه 08:00-12:00</code>
<code>شنبه 15:00-23:30</code>
<code>همه 10:00-22:00</code>""")
        return
    if data in {"prs_schedule_clear_online","prs_schedule_clear_activity"}:
        engine="online" if data.endswith("online") else "activity"
        await presence_clear_schedule(user_id,engine)
        await bot_edit(chat_id,message_id,await presence_schedule_page(user_id,engine))
        return
    if data in {"prs_schedule_refresh_online","prs_schedule_refresh_activity"}:
        engine="online" if data.endswith("online") else "activity"
        await bot_edit(chat_id,message_id,await presence_schedule_page(user_id,engine))
        return

    if data == "prs_exceptions":
        await bot_edit(chat_id,message_id,await presence_exceptions_page(user_id))
        return
    if data == "prs_exception_add":
        bot_states[user_id]={"state":"presence_exception_add"}
        await bot_edit(chat_id,message_id,"""<b>Sᴀʟғ1 · افزودن استثناء</b>

فرمت:
<code>2026-10-06 off</code>
<code>2026-10-07 18:00-23:00</code>

برای موتور خاص:
<code>2026-10-07 18:00-23:00 activity</code>""")
        return
    if data == "prs_exception_clear":
        cfg=await presence_get_settings(user_id); cfg["exceptions"]=[]
        await presence_save_settings(user_id,cfg); await presence_apply_now(user_id,True)
        await bot_edit(chat_id,message_id,await presence_exceptions_page(user_id))
        return
    if data == "prs_exception_refresh":
        await bot_edit(chat_id,message_id,await presence_exceptions_page(user_id))
        return

    if data == "prs_destinations" or data.startswith("prs_destinations:"):
        try:
            page = int(data.split(":", 1)[1]) if ":" in data else 0
        except ValueError:
            page = 0
        await bot_edit(chat_id, message_id,
                       await presence_targets_page(user_id, page))
        return
    if data == "prs_destinations_refresh":
        await bot_edit(chat_id,message_id,await presence_targets_page(user_id))
        return
    if data == "prs_destination_add":
        bot_states[user_id]={"state":"presence_target_add"}
        await bot_edit(chat_id,message_id,"""<b>Sᴀʟғ1 · افزودن مقصد</b>

PV یا گروه را در پیام بعدی ارسال کنید.

نمونه
<code>@username</code>
<code>-1001234567890</code>""")
        return
    if data.startswith("prs_destination_toggle_"):
        i=int(data.removeprefix("prs_destination_toggle_"))
        cfg=await presence_get_settings(user_id); targets=list(cfg.get("targets") or [])
        if 0<=i<len(targets):
            targets[i]["enabled"]=not bool(targets[i].get("enabled",True)); cfg["targets"]=targets
            await presence_save_settings(user_id,cfg); await presence_apply_now(user_id,True)
        await bot_edit(chat_id,message_id,await presence_targets_page(user_id))
        return
    if data.startswith("prs_destination_remove_"):
        i=int(data.removeprefix("prs_destination_remove_"))
        cfg=await presence_get_settings(user_id); targets=list(cfg.get("targets") or [])
        if 0<=i<len(targets):
            targets.pop(i); cfg["targets"]=targets
            if not targets: cfg["activity_enabled"]=False; cfg["typing_enabled"]=False
            await presence_save_settings(user_id,cfg); await presence_apply_now(user_id,True)
        await bot_edit(chat_id,message_id,await presence_targets_page(user_id))
        return

    if data == "prs_scenarios" or data.startswith("prs_scenarios:"):
        try:
            page = int(data.split(":", 1)[1]) if ":" in data else 0
        except ValueError:
            page = 0
        await bot_edit(chat_id, message_id,
                       await presence_scenarios_page(user_id, page))
        return
    if data == "prs_scenarios_refresh":
        await bot_edit(chat_id,message_id,await presence_scenarios_page(user_id))
        return
    if data.startswith("prs_scenario_apply_"):
        i=int(data.removeprefix("prs_scenario_apply_"))
        cfg=await presence_get_settings(user_id); scenarios=list(cfg.get("scenarios") or [])
        if 0<=i<len(scenarios):
            sid=str(scenarios[i].get("id") or "")
            if sid:
                cfg["active_scenario"]=sid
                for t in cfg.get("targets") or []: t["scenario"]=sid
                await presence_save_settings(user_id,cfg); await presence_apply_now(user_id,True)
        await bot_edit(chat_id,message_id,await presence_scenarios_page(user_id))
        return
    if data.startswith("prs_scenario_delete_"):
        i=int(data.removeprefix("prs_scenario_delete_"))
        cfg=await presence_get_settings(user_id); scenarios=list(cfg.get("scenarios") or [])
        if 0<=i<len(scenarios):
            sid=str(scenarios[i].get("id") or "")
            if sid.startswith("custom_"):
                scenarios.pop(i); cfg["scenarios"]=scenarios
                if cfg.get("active_scenario")==sid: cfg["active_scenario"]="preset_normal"
                for t in cfg.get("targets") or []:
                    if t.get("scenario")==sid: t["scenario"]=cfg["active_scenario"]
                await presence_save_settings(user_id,cfg); await presence_apply_now(user_id,True)
        await bot_edit(chat_id,message_id,await presence_scenarios_page(user_id))
        return
    if data == "prs_scenario_new":
        bot_states[user_id]={"state":"presence_scenario_name"}
        await bot_edit(chat_id,message_id,"""<b>Sᴀʟғ1 · ساخت سناریو</b>

نام سناریو را در پیام بعدی ارسال کنید.""")
        return

    if data == "prs_profiles" or data.startswith("prs_profiles:"):
        try:
            page = int(data.split(":", 1)[1]) if ":" in data else 0
        except ValueError:
            page = 0
        await bot_edit(chat_id, message_id,
                       await presence_profiles_page(user_id, page))
        return
    if data == "prs_profiles_refresh":
        await bot_edit(chat_id,message_id,await presence_profiles_page(user_id))
        return
    if data == "prs_profile_save":
        bot_states[user_id]={"state":"presence_profile_save"}
        await bot_edit(chat_id,message_id,"""<b>Sᴀʟғ1 · ذخیره پروفایل حضور</b>

نام پروفایل را ارسال کنید.""")
        return
    if data.startswith("prs_profile_apply_"):
        await presence_apply_profile(user_id,int(data.removeprefix("prs_profile_apply_")))
        await bot_edit(chat_id,message_id,await presence_profiles_page(user_id))
        return
    if data.startswith("prs_profile_delete_"):
        await presence_profile_delete(user_id,int(data.removeprefix("prs_profile_delete_")))
        await bot_edit(chat_id,message_id,await presence_profiles_page(user_id))
        return
    if data == "prs_profile_clear":
        await presence_profile_clear(user_id)
        await bot_edit(chat_id,message_id,await presence_profiles_page(user_id))
        return

    if data == "prs_advanced":
        await bot_edit(chat_id,message_id,await presence_advanced_page(user_id))
        return
    if data in {"prs_adv_rate","prs_adv_retry","prs_adv_log","prs_adv_watchdog"}:
        cfg=await presence_get_settings(user_id)
        key={"prs_adv_rate":"rate_limit_guard","prs_adv_retry":"retry","prs_adv_log":"logging","prs_adv_watchdog":"watchdog"}[data]
        cfg[key]=not bool(cfg.get(key,True))
        await presence_save_settings(user_id,cfg)
        await bot_edit(chat_id,message_id,await presence_advanced_page(user_id))
        return
    if data == "prs_advanced_refresh":
        await bot_edit(chat_id,message_id,await presence_advanced_page(user_id))
        return
    if data in {"prs_stats","prs_stats_refresh"}:
        await bot_edit(chat_id,message_id,await presence_stats_page(user_id))
        return

    if data == "clock":
        await bot_edit(chat_id, message_id, await clock_settings_text(user_id), await clock_main_markup_async(user_id))
        return

    if data == "clock_status":
        await bot_edit(
            chat_id,
            message_id,
            await clock_settings_text(user_id),
            {"inline_keyboard":[[{"text":"› بروزرسانی فوری","callback_data":"clock_force_sync"}],[{"text":"‹ بازگشت","callback_data":"clock"}]]},
        )
        return

    if data == "clock_channel" or data.startswith("cch:"):
        await handle_cch_callback(
            "cch:home" if data == "clock_channel" else data,
            user_id, chat_id, message_id)
        return

    clock_pages = {
        "clock_destinations":"destinations",
        "clock_timezone":"timezone",
        "clock_format":"format",
        "clock_font":"font",
        "clock_appearance":"appearance",
        "clock_template":"template",
        "clock_schedule":"schedule",
        "clock_engine":"engine",
        "clock_preview":"preview",
        "clock_stats":"stats",
        "clock_advanced":"advanced",
        "clock_profiles":"profiles",
        "clock_channel":"channel",
    }
    if data in clock_pages:
        page = clock_pages[data]
        await bot_edit(chat_id, message_id, await clock_page_text(user_id, page), clock_page_markup(page, await clock_get_settings(user_id)))
        return

    if data == "clock_toggle":
        config = await clock_get_settings(user_id)
        turning_on = not bool(config.get("enabled"))
        if turning_on:
            # Refresh the saved account session before reporting the clock as
            # active; a successful Railway deployment alone is not enough.
            await account_health_snapshot(str(user_id), force=True)
            account_row = await db_user(str(user_id))
            client = clients.get(str(user_id))
            blocker = clock_runtime_blocker(
                config,
                account_connected=bool(account_row and account_row["account_connected"]),
                salf_enabled=bool(account_row and account_row["salf_enabled"]),
                client_connected=bool(client and client.is_connected()),
            )
            if blocker:
                messages = {
                    "account_disconnected": "نشست حساب تلگرام متصل نیست. ابتدا اتصال حساب را از پنل بررسی و دوباره برقرار کن.",
                    "salf_disabled": "سلف خاموش است. ابتدا سلف را از بخش مدیریت روشن کن.",
                    "destination_missing": "هیچ مقصدی برای ساعت انتخاب نشده است. ابتدا حداقل یکی از «نام»، «Bio» یا «نام خانوادگی» را در بخش مقصدهای ساعت فعال کن.",
                }
                if blocker == "destination_missing":
                    destination_config = await clock_get_settings(user_id)
                    destination_text = await clock_page_text(user_id, "destinations")
                    await bot_edit(
                        chat_id,
                        message_id,
                        destination_text + "\n\n<b>ساعت پروفایل روشن نشد</b>\n" + messages[blocker],
                        clock_page_markup("destinations", destination_config),
                    )
                else:
                    await bot_edit(
                        chat_id,
                        message_id,
                        await clock_settings_text(user_id) + "\n\n<b>ساعت پروفایل روشن نشد</b>\n" + messages[blocker],
                        await clock_main_markup_async(user_id),
                    )
                return
        config["enabled"] = turning_on
        await clock_save_settings(user_id, config)
        clock_last_outputs.pop(str(user_id), None)
        result = await clock_apply_now(user_id, force=True)
        note = ""
        if isinstance(result, dict) and not result.get("ok"):
            reason = result.get("reason")
            if reason == "flood_wait":
                note = f"\n\nمحدودیت موقت تلگرام؛ تلاش بعدی پس از {int(result.get('seconds') or 0)} ثانیه انجام می‌شود."
            elif reason == "update_failed":
                note = "\n\nتلگرام تغییر پروفایل را نپذیرفت؛ گزارش خطا در لاگ Worker ثبت شد."
            elif reason == "unauthorized":
                note = "\n\nنشست تلگرام نیاز به اتصال مجدد دارد."
            elif reason == "client_offline":
                note = "\n\nاتصال نشست قطع است؛ ساعت پروفایل تا اتصال مجدد اجرا نمی‌شود."
        await bot_edit(
            chat_id,
            message_id,
            await clock_settings_text(user_id) + note,
            await clock_main_markup_async(user_id),
        )
        return

    if data in {"clock_dest_name","clock_dest_bio","clock_dest_last"}:
        config = await clock_get_settings(user_id)
        key = {
            "clock_dest_name":"destination_name",
            "clock_dest_bio":"destination_bio",
            "clock_dest_last":"destination_last_name",
        }[data]
        config[key] = not bool(config.get(key))
        await clock_save_settings(user_id, config)
        clock_last_outputs.pop(str(user_id), None)
        if config.get("enabled"):
            await clock_apply_now(user_id, force=True)
        await bot_edit(chat_id, message_id, await clock_page_text(user_id, "destinations"), clock_page_markup("destinations", config))
        return

    if data == "clock_profile_info":
        await bot_edit(
            chat_id,
            message_id,
            """<b>Sᴀʟғ1 · تصویر پروفایل</b>

مقصد تصویر پروفایل در معماری ساعت وجود دارد، اما اجرای زنده آن هنوز به موتور رسانه متصل نشده است.

راهنما

این مقصد بعداً می‌تواند با موتور تصویر و زمان‌بندی رسانه یکپارچه شود.""",
            {"inline_keyboard":[[{"text":"‹ بازگشت","callback_data":"clock_destinations"}]]},
        )
        return

    if data == "clock_tz_custom":
        bot_states[user_id] = {"state":"clock_timezone_custom"}
        await bot_edit(
            chat_id,
            message_id,
            """<b>Sᴀʟғ1 · منطقه زمانی سفارشی</b>

منطقه زمانی IANA را در پیام بعدی ارسال کنید.

نمونه

<code>Asia/Baku</code>
<code>Europe/Berlin</code>
<code>America/New_York</code>

راهنما

فقط نام معتبر IANA پذیرفته می‌شود.""",
            {"inline_keyboard":[[{"text":"‹ لغو","callback_data":"clock_timezone_cancel"}]]},
        )
        return

    if data in {"clock_timezone_cancel","clock_template_cancel","clock_schedule_cancel"}:
        bot_states.pop(user_id, None)
        page = "timezone" if data == "clock_timezone_cancel" else ("template" if data == "clock_template_cancel" else "schedule")
        config = await clock_get_settings(user_id)
        await bot_edit(chat_id, message_id, await clock_page_text(user_id, page), clock_page_markup(page, config))
        return

    if data.startswith("clock_tz_"):
        tz_name = data.removeprefix("clock_tz_")
        valid = {item[0]: item[1] for item in CLOCK_TIMEZONE_PRESETS}
        if tz_name in valid:
            config = await clock_get_settings(user_id)
            config["timezone"] = tz_name
            config["city"] = valid[tz_name]
            await clock_save_settings(user_id, config)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_edit(chat_id, message_id, await clock_page_text(user_id, "timezone"), clock_page_markup("timezone", config))
        return

    if data.startswith("clock_fmt_"):
        key = data.removeprefix("clock_fmt_")
        if key in CLOCK_FORMAT_NAMES:
            config = await clock_get_settings(user_id)
            config["format"] = key
            config["show_seconds"] = key.endswith("seconds")
            await clock_save_settings(user_id, config)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_edit(chat_id, message_id, await clock_page_text(user_id, "format"), clock_page_markup("format", config))
        return

    if data.startswith("clock_digits_"):
        key = data.removeprefix("clock_digits_")
        if key in CLOCK_DIGIT_NAMES:
            config = await clock_get_settings(user_id)
            config["digits"] = key
            await clock_save_settings(user_id, config)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_edit(chat_id, message_id, await clock_page_text(user_id, "format"), clock_page_markup("format", config))
        return

    if data.startswith("clock_sep_"):
        key = data.removeprefix("clock_sep_")
        separators = {"colon":":","dot":"·","dash":"-","pipe":"|"}
        if key in separators:
            config = await clock_get_settings(user_id)
            config["separator"] = separators[key]
            await clock_save_settings(user_id, config)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_edit(chat_id, message_id, await clock_page_text(user_id, "format"), clock_page_markup("format", config))
        return

    if data.startswith("clock_font_"):
        key = data.removeprefix("clock_font_")
        if key == "custom":
            await bot_edit(chat_id,message_id,
                """<b>Sᴀʟғ1 · فونت سفارشی</b>

فونت سفارشی در نسخه فعلی با presetهای Unicode محدود است.

راهنما

Telegram نام و Bio را با فونت فایل‌محور نمایش نمی‌دهد. برای همین سیستم فونت SALF1 بر پایه Styleهای Unicode طراحی شده است.""",
                {"inline_keyboard":[[{"text":"‹ بازگشت","callback_data":"clock_font"}]]})
            return
        if key in CLOCK_FONT_NAMES:
            config = await clock_get_settings(user_id)
            config["font"] = key
            await clock_save_settings(user_id, config)
            clock_last_outputs.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_edit(chat_id, message_id, await clock_page_text(user_id, "font"), clock_page_markup("font", config))
        return

    toggle_fields = {
        "clock_show_city":"show_city",
        "clock_show_tz":"show_timezone",
        "clock_show_date":"show_date",
        "clock_show_day":"show_day",
        "clock_show_seconds":"show_seconds",
        "clock_engine_smart":"smart_update",
        "clock_engine_retry":"retry",
        "clock_engine_queue":"queue",
        "clock_engine_rate":"rate_limit_guard",
        "clock_adv_logging":"logging",
        "clock_adv_debug":"debug",
        "clock_adv_cache":"cache",
    }
    if data in toggle_fields:
        key = toggle_fields[data]
        config = await clock_get_settings(user_id)
        config[key] = not bool(config.get(key))
        await clock_save_settings(user_id, config)
        clock_last_outputs.pop(str(user_id), None)
        if config.get("enabled"):
            await clock_apply_now(user_id, force=True)
        page = "appearance" if data.startswith("clock_show_") else ("engine" if data.startswith("clock_engine_") else "advanced")
        await bot_edit(chat_id, message_id, await clock_page_text(user_id, page), clock_page_markup(page, config))
        return

    if data.startswith("clock_interval_"):
        value = int(data.removeprefix("clock_interval_"))
        if value in {1, 5, 10, 30, 60}:
            config = await clock_get_settings(user_id)
            config["update_interval_seconds"] = value
            await clock_save_settings(user_id, config)
            clock_last_outputs.pop(str(user_id), None)
            clock_next_allowed.pop(str(user_id), None)
            if config.get("enabled"):
                await clock_apply_now(user_id, force=True)
            await bot_edit(chat_id,message_id,await clock_page_text(user_id,"engine"),clock_page_markup("engine",config))
        return

    if data.startswith(("clock_ch_toggle_", "clock_ch_mode_")):
        # Save first, title edit in background: the button never locks.
        try:
            idx = int(data.rsplit("_", 1)[1])
        except ValueError:
            idx = -1
        config = await clock_get_settings(user_id)
        channels = clock_channels(config)
        note = ""
        if 0 <= idx < len(channels):
            entry = channels[idx]
            if data.startswith("clock_ch_toggle_"):
                action = "off" if entry.get("enabled") else (
                    entry.get("mode") or CHANNEL_CLOCK_BESIDE)
            else:
                action = (CHANNEL_CLOCK_BESIDE
                          if entry.get("mode") == CHANNEL_CLOCK_ONLY
                          else CHANNEL_CLOCK_ONLY)
            client = clients.get(str(user_id))
            entity = None
            if client is not None and client.is_connected():
                try:
                    entity = await _channel_entity(client, entry)
                except Exception:
                    entity = None
            if entity is None:
                note = "\n\nکانال در دسترس نیست. اتصال سلف را بررسی کنید."
            else:
                note = "\n\n" + await clock_channel_set(user_id, entity, action)
        config = await clock_get_settings(user_id)
        await bot_edit(chat_id, message_id,
                       await clock_page_text(user_id, "channel") + note,
                       clock_page_markup("channel", config))
        return

    if data == "clock_force_sync":
        result = await clock_apply_now(user_id, force=True)
        config = await clock_get_settings(user_id)
        notice = "اعمال آزمایشی انجام شد." if result.get("ok") else "اعمال فوری انجام نشد؛ وضعیت اتصال حساب را بررسی کنید."
        await bot_edit(chat_id, message_id, await clock_page_text(user_id, "preview"), clock_page_markup("preview", config))
        await bot_send(chat_id, notice)
        return

    if data == "clock_schedule_toggle":
        config = await clock_get_settings(user_id)
        config["schedule_enabled"] = not bool(config.get("schedule_enabled"))
        await clock_save_settings(user_id, config)
        clock_last_outputs.pop(str(user_id), None)
        if config.get("enabled"):
            await clock_apply_now(user_id, force=True)
        await bot_edit(chat_id,message_id,await clock_page_text(user_id,"schedule"),clock_page_markup("schedule",config))
        return

    if data == "clock_schedule_start":
        bot_states[user_id] = {"state":"clock_schedule_start"}
        await bot_edit(chat_id,message_id,
            """<b>Sᴀʟғ1 · زمان شروع</b>

زمان شروع را با فرمت <code>HH:MM</code> در پیام بعدی ارسال کنید.

راهنما

مثال: <code>08:00</code>""",
            {"inline_keyboard":[[{"text":"‹ لغو","callback_data":"clock_schedule_cancel"}]]})
        return

    if data == "clock_schedule_end":
        bot_states[user_id] = {"state":"clock_schedule_end"}
        await bot_edit(chat_id,message_id,
            """<b>Sᴀʟғ1 · زمان پایان</b>

زمان پایان را با فرمت <code>HH:MM</code> در پیام بعدی ارسال کنید.

راهنما

مثال: <code>18:00</code>""",
            {"inline_keyboard":[[{"text":"‹ لغو","callback_data":"clock_schedule_cancel"}]]})
        return

    if data == "clock_schedule_day":
        config = await clock_get_settings(user_id)
        config["schedule_enabled"] = True
        config["schedule_start"] = "08:00"
        config["schedule_end"] = "18:00"
        await clock_save_settings(user_id,config)
        clock_last_outputs.pop(str(user_id),None)
        if config.get("enabled"):
            await clock_apply_now(user_id,force=True)
        await bot_edit(chat_id,message_id,await clock_page_text(user_id,"schedule"),clock_page_markup("schedule",config))
        return

    if data == "clock_schedule_night":
        config = await clock_get_settings(user_id)
        config["schedule_enabled"] = True
        config["schedule_start"] = "18:00"
        config["schedule_end"] = "00:00"
        await clock_save_settings(user_id,config)
        clock_last_outputs.pop(str(user_id),None)
        if config.get("enabled"):
            await clock_apply_now(user_id,force=True)
        await bot_edit(chat_id,message_id,await clock_page_text(user_id,"schedule"),clock_page_markup("schedule",config))
        return

    if data == "clock_schedule_all":
        config = await clock_get_settings(user_id)
        config["schedule_enabled"] = False
        config["schedule_start"] = "00:00"
        config["schedule_end"] = "23:59"
        config["schedule_days"] = [0,1,2,3,4,5,6]
        await clock_save_settings(user_id,config)
        clock_last_outputs.pop(str(user_id),None)
        if config.get("enabled"):
            await clock_apply_now(user_id,force=True)
        await bot_edit(chat_id,message_id,await clock_page_text(user_id,"schedule"),clock_page_markup("schedule",config))
        return

    if data == "clock_schedule_weekdays":
        config = await clock_get_settings(user_id)
        config["schedule_enabled"] = True
        config["schedule_days"] = [0,1,2,3,4]
        await clock_save_settings(user_id,config)
        if config.get("enabled"):
            await clock_apply_now(user_id,force=True)
        await bot_edit(chat_id,message_id,await clock_page_text(user_id,"schedule"),clock_page_markup("schedule",config))
        return

    if data == "clock_schedule_all_days":
        config = await clock_get_settings(user_id)
        config["schedule_enabled"] = True
        config["schedule_days"] = [0,1,2,3,4,5,6]
        await clock_save_settings(user_id,config)
        await bot_edit(chat_id,message_id,await clock_page_text(user_id,"schedule"),clock_page_markup("schedule",config))
        return

    if data == "clock_template_name":
        bot_states[user_id] = {"state":"clock_template_name"}
        await bot_edit(chat_id,message_id,
            """<b>Sᴀʟғ1 · قالب نام</b>

قالب جدید را در پیام بعدی ارسال کنید.

نمونه

<code>{BASE_NAME} | {TIME}</code>

راهنما

می‌توانید از متغیرهای صفحه متن هوشمند استفاده کنید.""",
            {"inline_keyboard":[[{"text":"‹ لغو","callback_data":"clock_template_cancel"}]]})
        return

    if data == "clock_template_bio":
        bot_states[user_id] = {"state":"clock_template_bio"}
        await bot_edit(chat_id,message_id,
            """<b>Sᴀʟғ1 · قالب Bio</b>

قالب جدید را در پیام بعدی ارسال کنید.

نمونه

<code>{CITY} · {TIME}</code>

راهنما

خروجی Bio حداکثر ۷۰ کاراکتر می‌شود.""",
            {"inline_keyboard":[[{"text":"‹ لغو","callback_data":"clock_template_cancel"}]]})
        return

    if data == "clock_template_reset":
        config = await clock_get_settings(user_id)
        config["name_template"] = "{BASE_NAME} | {TIME}"
        config["bio_template"] = "{TIME}"
        config["last_name_template"] = "{TIME}"
        await clock_save_settings(user_id,config)
        clock_last_outputs.pop(str(user_id),None)
        if config.get("enabled"):
            await clock_apply_now(user_id,force=True)
        await bot_edit(chat_id,message_id,await clock_page_text(user_id,"template"),clock_page_markup("template",config))
        return

    if data == "clock_stats_reset":
        if db_pool is not None:
            await db_pool.execute(
                "update salf1_clock_settings set stats='{}'::jsonb, updated_at=now() where customer_id=$1",
                user_id,
            )
        await bot_edit(chat_id,message_id,await clock_page_text(user_id,"stats"),clock_page_markup("stats",await clock_get_settings(user_id)))
        return

    if data == "clock_profile_save":
        await clock_save_profile(user_id)
        config = await clock_get_settings(user_id)
        await bot_edit(chat_id,message_id,await clock_page_text(user_id,"profiles"),clock_page_markup("profiles",config))
        return

    if data.startswith("clock_profile_apply_"):
        idx = int(data.removeprefix("clock_profile_apply_"))
        config = await clock_get_settings(user_id)
        profiles = config.get("profiles") or []
        if 0 <= idx < len(profiles):
            snapshot = profiles[idx].get("config") or {}
            keep_profiles = profiles
            keep_channels = clock_channels(config)
            keep_section = clock_channel_section(config)
            config = clock_default_config()
            config.update(snapshot)
            config["profiles"] = keep_profiles
            config["channels"] = keep_channels
            config["channel_clock"] = keep_section
            await clock_save_settings(user_id, config)
            clock_last_outputs.pop(str(user_id),None)
            if config.get("enabled"):
                await clock_apply_now(user_id,force=True)
        await bot_edit(chat_id,message_id,await clock_page_text(user_id,"profiles"),clock_page_markup("profiles",await clock_get_settings(user_id)))
        return

    if data.startswith("clock_profile_delete_"):
        idx = int(data.removeprefix("clock_profile_delete_"))
        config = await clock_get_settings(user_id)
        profiles = list(config.get("profiles") or [])
        if 0 <= idx < len(profiles):
            profiles.pop(idx)
            config["profiles"] = profiles
            await clock_save_settings(user_id,config)
        await bot_edit(chat_id,message_id,await clock_page_text(user_id,"profiles"),clock_page_markup("profiles",config))
        return

    if data == "clock_reset":
        # Keep channel opt-ins so no channel title is left ownerless.
        _old = await clock_get_settings(user_id)
        keep_channels = clock_channels(_old)
        keep_section = clock_channel_section(_old)
        config = clock_default_config()
        config["channels"] = keep_channels
        config["channel_clock"] = keep_section
        await clock_save_settings(user_id, config)
        clock_last_outputs.pop(str(user_id),None)
        await clock_apply_now(user_id,force=True)
        await bot_edit(chat_id,message_id,await clock_settings_text(user_id),await clock_main_markup_async(user_id))
        return

    if data in {"clock_font","clock_timezone","clock_destinations","clock_format","clock_appearance","clock_template","clock_schedule","clock_engine","clock_preview","clock_stats","clock_advanced","clock_profiles","clock_channel"}:
        config = await clock_get_settings(user_id)
        page = clock_pages.get(data)
        if page:
            await bot_edit(chat_id,message_id,await clock_page_text(user_id,page),clock_page_markup(page,config))
        return

    if data in {"feature_date","feature_counter","feature_activity","feature_auto_text"}:
        await bot_edit(
            chat_id, message_id,
            capability_page("قابلیت‌های سلف", "هر قابلیت را از همین‌جا تنظیم کنید.", [], "قابلیت مورد نظر را انتخاب کنید."),
            {"inline_keyboard":[[{"text":"‹ بازگشت به قابلیت‌ها","callback_data":"self_features"}]]},
        )
        return

    if data.startswith("panel_"):
        section = data.removeprefix("panel_")
        titles = {"account":"حساب کاربری","automation":"اتوماسیون","protection":"محافظت","tools":"ابزارها","system":"سیستم"}
        title = titles.get(section)
        if title:
            await bot_edit(chat_id, message_id, capability_page(html.escape(title), "این بخش از پنل سلف است.", [], "بخش مورد نظر را از دکمه‌های زیر انتخاب کنید."), {"inline_keyboard":[[{"text":"‹ بازگشت","callback_data":"panel"}]]})
        return

    if data == "home":
        await bot_edit(
            chat_id,
            message_id,
            await mini_main_text(user_id, from_user.get("first_name")),
            main_menu_markup(),
        )
        return

    if data == "manage":
        await bot_edit(
            chat_id, message_id,
            await mini_manage_text(user_id),
            await user_manage_markup(user_id),
        )
        return

    if data == "status":
        await bot_edit(
            chat_id, message_id,
            await mini_manage_text(user_id),
            await user_manage_markup(user_id),
        )
        return

    if data == "login":
        # Never delete an existing Telegram session merely by opening the
        # login screen. Session removal is reserved for explicit disconnect.
        current = await account_status(str(user_id))
        if current.get("authorized"):
            await bot_edit(
                chat_id,
                message_id,
                capability_page("اتصال حساب", "حساب از قبل متصل است.",
                    [("وضعیت", "متصل")],
                    "برای اتصال دوباره اول قطع اتصال حساب را بزنید."),
                await user_manage_markup(user_id),
            )
            return

        token = await create_web_login_token(str(user_id))
        if not LOGIN_BASE_URL:
            await bot_edit(
                chat_id,
                message_id,
                "پنل ورود امن هنوز آماده نیست.",
                await user_manage_markup(user_id),
            )
            return

        login_url = f"{LOGIN_BASE_URL}/login?token={token}"
        await bot_edit(
            chat_id,
            message_id,
            capability_page("ورود امن حساب", "حساب تلگرام از پنل امن متصل می‌شود.",
                [("کد ورود", "فقط در پنل امن"), ("اعتبار لینک", "محدود")],
                "کد ورود و رمز دو مرحله‌ای را در چت نفرستید. نتیجه اتصال همین‌جا نشان داده می‌شود."),
            {
                "inline_keyboard": [
                    [{"text": "› باز کردن پنل ورود", "url": login_url}],
                    [{"text": "‹ لغو ورود", "callback_data": "cancel_login"}],
                    [{"text": "‹ بازگشت", "callback_data": "manage"}],
                ]
            },
        )
        return

    if data == "cancel_login":
        bot_states.pop(user_id, None)
        await bot_edit(
            chat_id,
            message_id,
            await mini_manage_text(user_id),
            await user_manage_markup(user_id),
        )
        return

    if data in {
        "account_status",
        "account_refresh",
        "account_details",
        "account_presence",
        "account_salf",
        "account_health",
        "account_check",
    }:
        force_check = data in {"account_check"}
        result = await account_status(str(user_id), force=force_check)
        row = await db_user(str(user_id))
        connected = bool(result.get("connected"))
        bot_state = result.get("bot_presence_state", "unknown")
        enabled = bool(result.get("salf_enabled"))
        unlimited = bool(result.get("unlimited"))
        user = result.get("user") or {}

        if data in {"account_status", "account_refresh"}:
            if connected:
                account_presence = (
                    "حاضر" if bot_state == "present"
                    else "حاضر نیست" if bot_state == "absent"
                    else "در حال بررسی"
                )
                summary = (
                    "حساب متصل است و حضور بات در حال بررسی است."
                    if bot_state == "unknown"
                    else "حساب متصل است و حضور بات تأیید شده است."
                    if bot_state == "present"
                    else "حساب متصل است و حضور بات تأیید نشده است."
                )
            else:
                account_presence = "قابل بررسی نیست"
                summary = (
                    "حساب تلگرام هنوز متصل نشده است. اول حساب را متصل کنید."
                )
            text = capability_page("وضعیت حساب", "اتصال حساب و وضعیت سلف اینجاست.",
                [("اتصال حساب", "متصل" if connected else "متصل نیست"),
                 ("حضور بات در حساب", account_presence),
                 ("وضعیت سلف", "روشن" if enabled else "خاموش"),
                 ("اشتراک", "نامحدود" if unlimited else "رایگان")],
                summary)
            markup = {
                "inline_keyboard": [
                    [
                        {"text": "› مشخصات حساب", "callback_data": "account_details"},
                        {"text": "› حضور بات در حساب", "callback_data": "account_presence"},
                    ],
                    [
                        {"text": "› وضعیت سلف", "callback_data": "account_salf"},
                        {"text": "› سلامت سلف", "callback_data": "account_health"},
                    ],
                    [
                        {"text": "› بررسی وضعیت", "callback_data": "account_check"},
                    ],
                    [
                        {"text": "› تازه‌سازی", "callback_data": "account_refresh"},
                        {"text": "‹ بازگشت", "callback_data": "manage"},
                    ],
                ]
            }
            await bot_edit(chat_id, message_id, text, markup)
            return

        if data == "account_details":
            if not connected:
                text = capability_page("مشخصات حساب", "حساب تلگرام هنوز متصل نشده است.", [("اتصال حساب", "متصل نیست")], "اول حساب را از مدیریت سلف متصل کنید.")
            else:
                name = " ".join(
                    part for part in [
                        user.get("first_name"),
                        user.get("last_name"),
                    ] if part
                ) or (str(row["first_name"]) if row else "ثبت نشده")
                username = f"@{user.get('username')}" if user.get("username") else "ثبت نشده"
                text = capability_page("مشخصات حساب", "مشخصات حساب متصل اینجاست.",
                    [("نام", html.escape(name)), ("نام کاربری", html.escape(username)),
                     ("شناسه", int(user.get("id") or user_id)), ("اتصال حساب", "متصل")],
                    "این مشخصات از حساب تلگرام متصل خوانده می‌شود.")
            await bot_edit(
                chat_id,
                message_id,
                text,
                {"inline_keyboard": [[{"text": "‹ بازگشت", "callback_data": "account_status"}]]},
            )
            return

        if data == "account_presence":
            state_text = (
                "حاضر" if bot_state == "present"
                else "حاضر نیست" if bot_state == "absent"
                else "قابل بررسی نیست"
            )
            access_text = (
                "قابل استفاده" if bot_state == "present"
                else "در دسترس نیست" if bot_state == "absent"
                else "قابل بررسی نیست"
            )
            checked_at = result.get("bot_presence_checked_at") or "ثبت نشده"
            error_text = result.get("bot_presence_error") or "ندارد"
            if not connected:
                state_text = "قابل بررسی نیست"
                access_text = "قابل بررسی نیست"
                error_text = "حساب متصل نیست"
            text = capability_page("حضور بات در حساب", "دسترسی بات پنل به حساب اینجاست.",
                [("بات پنل", "@FarvahrSelfBot"), ("حضور در حساب", state_text),
                 ("دسترسی بات", access_text), ("آخرین بررسی", html.escape(str(checked_at))),
                 ("خطا", html.escape(str(error_text)))],
                "بات پنل باید در حساب حاضر باشد تا پنل کار کند.")
            markup = {
                "inline_keyboard": [
                    [{"text": "› بررسی دوباره", "callback_data": "account_check"}],
                    [{"text": "› اخراج بات", "callback_data": "account_kick"}],
                    [{"text": "‹ بازگشت", "callback_data": "account_status"}],
                ]
            }
            await bot_edit(chat_id, message_id, text, markup)
            return

        if data == "account_salf":
            balance = int(row["tron_balance"]) if row else 0
            trial_active = bool(
                row
                and row["trial_expires_at"] is not None
                and row["trial_expires_at"] > datetime.now(row["trial_expires_at"].tzinfo)
            )
            if unlimited:
                test_text = "نامحدود"
                balance_text = "∞"
                run_text = "در حال اجرا" if enabled else "متوقف"
                reason_text = "مالک نامحدود" if enabled else "خاموش‌شده"
            elif has_infinite_gems(row):
                test_text = "جم نامحدود"
                balance_text = gem_balance_text(row)
                run_text = "در حال اجرا" if enabled else "متوقف"
                reason_text = "فعال" if enabled else "حساب متصل نیست" if not connected else "توسط کاربر خاموش شده"
            elif not connected:
                test_text = "قابل بررسی نیست"
                balance_text = gem_balance_text(row)
                run_text = "متوقف"
                reason_text = "حساب متصل نیست"
            else:
                test_text = "فعال" if trial_active else "پایان‌یافته"
                balance_text = gem_balance_text(row)
                run_text = "در حال اجرا" if enabled else "متوقف"
                reason_text = (
                    "فعال"
                    if enabled
                    else "اعتبار مصرفی تمام شده"
                    if balance <= 0 and not trial_active
                    else "توسط کاربر خاموش شده"
                )
            text = capability_page("وضعیت سلف", "روشن بودن سلف و موجودی اینجاست.",
                [("وضعیت سلف", "روشن" if enabled else "خاموش"),
                 ("اشتراک", "نامحدود" if unlimited else "رایگان"),
                 ("موجودی", balance_text), ("دوره آزمایشی", test_text),
                 ("اجرا", run_text), ("دلیل خاموش بودن", reason_text)],
                "سلف روشن در هر دقیقه 1 جم مصرف می‌کند.")
            controls = []
            if connected:
                if enabled:
                    controls.append({"text": "› خاموش کردن سلف", "callback_data": "disable"})
                else:
                    controls.append({"text": "› روشن کردن سلف", "callback_data": "enable"})
            controls.append({"text": "‹ بازگشت", "callback_data": "account_status"})
            await bot_edit(
                chat_id,
                message_id,
                text,
                {"inline_keyboard": [controls]},
            )
            return

        if data == "account_health":
            health_result = await account_status(str(user_id), force=False)
            h_connected = bool(health_result.get("connected"))
            h_bot = health_result.get("bot_presence_state", "unknown")
            h_enabled = bool(health_result.get("salf_enabled"))
            health_ok = h_connected and h_bot == "present"
            text = capability_page("سلامت سلف", "اتصال حساب و بات پنل اینجاست.",
                [("اتصال حساب", "سالم" if h_connected else "برقرار نیست"),
                 ("حضور بات", "تأیید شد" if h_bot == "present" else "تأیید نشد" if h_bot == "absent" else "قابل بررسی نیست"),
                 ("وضعیت سلف", "روشن" if h_enabled else "خاموش"),
                 ("نتیجه", "آماده استفاده" if health_ok else "نیازمند بررسی")],
                "اگر نتیجه آماده استفاده نیست بررسی دوباره را بزنید.")
            await bot_edit(
                chat_id,
                message_id,
                text,
                {"inline_keyboard": [
                    [{"text": "› بررسی دوباره", "callback_data": "account_check"}],
                    [{"text": "‹ بازگشت", "callback_data": "account_status"}],
                ]},
            )
            return

        if data == "account_check":
            checked = await account_status(str(user_id), force=True)
            c_connected = bool(checked.get("connected"))
            c_bot = checked.get("bot_presence_state", "unknown")
            c_enabled = bool(checked.get("salf_enabled"))
            check_ok = c_connected and c_bot == "present"
            check_summary = (
                "حساب متصل است و حضور بات تأیید شد."
                if check_ok
                else "حساب متصل است و حضور بات تأیید نشد."
                if c_connected and c_bot == "absent"
                else "حساب متصل است و حضور بات هنوز تأیید نشده است."
                if c_connected
                else "حساب تلگرام هنوز متصل نشده است. اول حساب را متصل کنید."
            )
            text = capability_page("بررسی وضعیت", "نتیجه بررسی تازه اینجاست.",
                [("اتصال حساب", "متصل" if c_connected else "متصل نیست"),
                 ("حضور بات", "حاضر" if c_bot == "present" else "حاضر نیست" if c_bot == "absent" else "قابل بررسی نیست"),
                 ("وضعیت سلف", "روشن" if c_enabled else "خاموش")],
                check_summary)
            await bot_edit(
                chat_id,
                message_id,
                text,
                {"inline_keyboard": [
                    [{"text": "› بررسی دوباره", "callback_data": "account_check"}],
                    [{"text": "‹ بازگشت", "callback_data": "account_status"}],
                ]},
            )
            return

    if data == "account_kick":
        await bot_edit(
            chat_id,
            message_id,
            """<b>Sᴀʟғ1 · اخراج بات</b>

<blockquote>با انجام این عملیات، دسترسی سلف به @FarvahrSelfBot از این حساب قطع می‌شود. این عملیات اتصال حساب را قطع نمی‌کند.</blockquote>""",
            {"inline_keyboard": [
                [{"text": "تأیید اخراج ›", "callback_data": "account_kick_confirm"}],
                [{"text": "‹ انصراف", "callback_data": "account_presence"}],
            ]},
        )
        return

    if data == "account_kick_confirm":
        if not (await account_status(str(user_id), force=True)).get("connected"):
            await bot_edit(
                chat_id,
                message_id,
                "<b>Sᴀʟғ1 · اخراج بات</b>\n\nحساب متصل نیست و عملیات انجام نشد.",
                {"inline_keyboard": [[{"text": "‹ بازگشت", "callback_data": "account_presence"}]]},
            )
            return
        client = clients.get(str(user_id))
        if client is None:
            try:
                client = await restore_client(str(user_id))
            except Exception:
                client = None
        try:
            if client is None:
                raise RuntimeError("client_unavailable")
            if not client.is_connected():
                await client.connect()
            bot_entity = await client.get_entity("@FarvahrSelfBot")
            await client(functions.contacts.BlockRequest(id=bot_entity))
            await save_bot_presence(user_id, "absent", error="bot_blocked_by_user")
            await set_salf_enabled(str(user_id), False)
            bot_presence_cache.pop(str(user_id), None)
            await bot_edit(
                chat_id,
                message_id,
                """<b>Sᴀʟғ1 · اخراج بات</b>

<blockquote>بات از این حساب اخراج شد. حساب تلگرام همچنان متصل است و سلف خاموش شد.</blockquote>""",
                {"inline_keyboard": [[{"text": "‹ بازگشت", "callback_data": "account_status"}]]},
            )
        except Exception as exc:
            print(f"Bot kick failed for {customer_key(str(user_id))}: {type(exc).__name__}: {exc}")
            await bot_edit(
                chat_id,
                message_id,
                """<b>Sᴀʟғ1 · اخراج بات</b>

<blockquote>اخراج بات انجام نشد. اتصال حساب و وضعیت سلف تغییر نکرد.</blockquote>""",
                {"inline_keyboard": [[{"text": "‹ بازگشت", "callback_data": "account_presence"}]]},
            )
        return

    if data == "enable":
        state = await reconcile_account_activation(str(user_id))
        result = await account_status(str(user_id), force=False)
        if not state.get("connected") or not result.get("authorized"):
            await bot_edit(
                chat_id,
                message_id,
                capability_page(
                    "وضعیت سلف", "حساب تلگرام به فروهر سلف متصل نیست.",
                    [("حساب تلگرام", "متصل نیست"), ("سلف", "خاموش")],
                    "تنظیمات و موجودی شما حفظ شده است. اتصال حساب را بزنید تا پس از ورود سلف خودکار روشن شود."),
                {"inline_keyboard": [
                    [{"text": "› اتصال حساب", "callback_data": "login"}],
                    [{"text": "‹ بازگشت", "callback_data": "manage"}],
                ]},
            )
            return

        row = await db_user(str(user_id))
        if not row:
            await bot_edit(
                chat_id, message_id,
                "<b>Sᴀʟғ1 · وضعیت سلف</b>\n\nاطلاعات حساب پیدا نشد.",
                {"inline_keyboard": [[{"text": "‹ بازگشت", "callback_data": "account_status"}]]},
            )
            return

        trial_active = bool(
            row["trial_expires_at"] is not None
            and row["trial_expires_at"] > datetime.now(row["trial_expires_at"].tzinfo)
        )
        balance = int(row["tron_balance"])
        unlimited = bool(result.get("unlimited"))
        if not unlimited and not trial_active and balance <= 0:
            await bot_edit(
                chat_id,
                message_id,
                "<b>Sᴀʟғ1 · وضعیت سلف</b>\n\nموجودی کافی نیست.",
                {"inline_keyboard": [[{"text": "‹ بازگشت", "callback_data": "account_salf"}]]},
            )
            return

        await set_salf_enabled(str(user_id), True, user_choice=True)
        await bot_edit(
            chat_id,
            message_id,
            "<b>Sᴀʟғ1 · وضعیت سلف</b>\n\nسلف روشن شد.",
            {"inline_keyboard": [
                [{"text": "› وضعیت سلف", "callback_data": "account_salf"}],
                [{"text": "‹ بازگشت", "callback_data": "account_status"}],
            ]},
        )
        return

    if data == "disable":
        result = await account_status(str(user_id), force=False)
        if result.get("unlimited") and result.get("authorized"):
            await bot_edit(
                chat_id,
                message_id,
                "<b>Sᴀʟғ1 · وضعیت سلف</b>\n\nسلف مالک نامحدود است و خاموش‌کردن آن از این بخش فعال نیست.",
                {"inline_keyboard": [[{"text": "‹ بازگشت", "callback_data": "account_salf"}]]},
            )
            return
        await set_salf_enabled(str(user_id), False, user_choice=True)
        await bot_edit(
            chat_id,
            message_id,
            "<b>Sᴀʟғ1 · وضعیت سلف</b>\n\nسلف خاموش شد. اتصال حساب باقی می‌ماند.",
            {"inline_keyboard": [
                [{"text": "› روشن کردن سلف", "callback_data": "enable"}],
                [{"text": "‹ بازگشت", "callback_data": "account_status"}],
            ]},
        )
        return

    if data == "disconnect":
        if call_presence_controller is not None:
            try:
                await call_presence_controller.deactivate(user_id)
            except Exception as exc:
                print(
                    f"Call presence logout cleanup failed for {customer_key(str(user_id))}: "
                    f"{type(exc).__name__}"
                )
        await presence_stop_all(user_id, mark_offline=True)
        presence_next_online.pop(str(user_id), None)
        presence_last_online_state.pop(str(user_id), None)
        presence_runtime_stats.pop(str(user_id), None)
        client = await restore_client(str(user_id))
        if client:
            try:
                await client.connect()
                if await client.is_user_authorized():
                    await client(functions.auth.LogOutRequest())
            except Exception as exc:
                await bot_edit(
                    chat_id,
                    message_id,
                    "خروج از حساب تأیید نشد. اتصال حساب حذف نشد.",
                    await user_manage_markup(user_id),
                )
                print(
                    f"Secure logout failed for {customer_key(str(user_id))}: "
                    f"{type(exc).__name__}"
                )
                return
            try:
                await client.disconnect()
            except Exception:
                pass
            clients.pop(str(user_id), None)

        await release_session_runtime_lock(str(user_id))
        await delete_session_vault(str(user_id))
        me_cache.pop(str(user_id), None)
        enabled_cache[str(user_id)] = False
        pending_phones.pop(str(user_id), None)
        pending_codes.pop(str(user_id), None)
        pending_code_hashes.pop(str(user_id), None)
        pending_2fa.discard(str(user_id))
        login_locks.pop(str(user_id), None)
        await update_account_state(str(user_id), False)
        await set_salf_enabled(str(user_id), False)

        await bot_edit(
            chat_id,
            message_id,
            capability_page("قطع اتصال حساب", "حساب از سلف جدا شد.", [("وضعیت", "متصل نیست")], "برای اتصال دوباره اتصال حساب را بزنید."),
            await user_manage_markup(user_id),
        )
        return

    if data == "referral":
        text, markup = await referral_text(user_id)
        await bot_edit(chat_id, message_id, text, markup)
        return

    if data == "shop":
        await bot_edit(chat_id, message_id,
            capability_page("خرید جم", "خرید جم و دیدن موجودی اینجاست.",
                [("مصرف سلف روشن", "1 جم در دقیقه")],
                "بسته مورد نظر را انتخاب کنید."),
            shop_markup())
        return

    if data in {"shop_buy", "shop_packages"}:
        await bot_edit(chat_id, message_id,
            capability_page("بسته‌های جم", "بسته مورد نظر را انتخاب کنید.",
                [("مصرف سلف روشن", "1 جم در دقیقه")],
                "بعد از پرداخت جم به موجودی اضافه می‌شود."),
            package_markup())
        return

    if data.startswith("package_"):
        packages = {
            "package_60": ("1 ساعت", 60),
            "package_1440": ("24 ساعت", 1440),
            "package_10080": ("7 روز", 10080),
            "package_43200": ("30 روز", 43200),
            "package_86400": ("60 روز", 86400),
        }
        item = packages.get(data)
        if item:
            title, amount = item
            await bot_edit(chat_id, message_id,
                capability_page("بسته جم", "مشخصات بسته انتخاب شده اینجاست.",
                    [("بسته", title), ("مقدار", f"{amount:,} جم"),
                     ("مصرف سلف روشن", "1 جم در دقیقه"),
                     ("وضعیت پرداخت", "در انتظار پرداخت")],
                    "بعد از تأیید پرداخت جم به موجودی اضافه می‌شود. تا قبل از آن موجودی تغییر نمی‌کند."),
                {"inline_keyboard": [
                    [{"text": "› ادامه پرداخت", "callback_data": f"payment_{data.removeprefix('package_')}"}],
                    [{"text": "‹ بازگشت", "callback_data": "shop_packages"}],
                ]})
            return

    if data.startswith("payment_"):
        package_id = data.removeprefix("payment_")
        package_names = {
            "60": ("1 ساعت", 60),
            "1440": ("24 ساعت", 1440),
            "10080": ("7 روز", 10080),
            "43200": ("30 روز", 43200),
            "86400": ("60 روز", 86400),
        }
        item = package_names.get(package_id)
        if not item:
            await bot_edit(chat_id, message_id, "بسته پیدا نشد.", package_markup())
            return
        title, amount = item
        await bot_edit(
            chat_id, message_id,
            capability_page("پرداخت جم", "روش پرداخت را انتخاب کنید.",
                [("بسته", title), ("مقدار", f"{amount:,} جم"),
                 ("مصرف سلف روشن", "1 جم در دقیقه")],
                "بعد از تأیید پرداخت جم به موجودی اضافه می‌شود."),
            payment_markup(package_id),
        )
        return

    if data == "shop_balance":
        text, markup = await balance_text(user_id)
        await bot_edit(chat_id, message_id, text, markup)
        return

    if data == "balance_consumption":
        text, markup = await consumption_history_text(user_id)
        await bot_edit(chat_id, message_id, text, markup)
        return

    if data == "balance_transactions":
        text, markup = await transactions_text(user_id)
        await bot_edit(chat_id, message_id, text, markup)
        return

    if data in {"shop_history", "shop_discount", "shop_support"}:
        if data == "shop_history":
            text = capability_page("تاریخچه خرید", "خرید و شارژ جم شما اینجاست.", [], "تاریخچه خرید شما در این بخش نمایش داده می‌شود.")
        elif data == "shop_discount":
            text = capability_page("کد تخفیف", "کد تخفیف خرید جم را وارد کنید.", [], "کد تخفیف خود را در این بخش وارد کنید.")
        else:
            text = capability_page("پشتیبانی خرید", "پیگیری خرید جم از این بخش است.", [], "برای پیگیری خرید و پرداخت و دریافت جم از این بخش استفاده کنید.")
        await bot_edit(chat_id, message_id, text, shop_markup())
        return

    if data == "support":
        support_text = capability_page("پشتیبانی", "پاسخ پرسش‌های شما اینجاست.", [], "برای ارتباط با پشتیبانی فروهر سلف دکمه زیر را بزنید.")
        await bot_edit(chat_id, message_id, support_text, support_markup())
        return

    if data == "channel":
        channel_text = capability_page("کانال فروهر سلف", "خبرهای تازه فروهر سلف اینجاست.", [], "اطلاعیه‌های فروهر سلف در کانال منتشر می‌شود.")
        await bot_edit(chat_id, message_id, channel_text, channel_markup())
        return

    if data == "channel_missing":
        await bot_edit(
            chat_id,
            message_id,
            "آدرس کانال فروهر سلف هنوز ثبت نشده است.",
            main_menu_markup(),
        )
        return

    # Unknown or stale button from an older panel version. Never
    # leave the press silent: return to the live main panel.
    print(f"Unknown panel callback data={data.split(':', 1)[0]}")
    await bot_edit(
        chat_id, message_id,
        await salf_panel_text(user_id), salf_panel_markup(),
    )


_NAVIGATION_CALLBACKS = {
    "panel", "guide", "guide_close", "guide_start", "guide_music", "guide_download",
    "guide_group", "guide_profile", "guide_text", "guide_games", "guide_gems",
    "timed_media", "sticker", "call_stats", "text_font",
    "panel_self", "panel_account", "panel_automation",
    "panel_protection", "panel_tools", "panel_system", "panel_close",
    "self_features", "home", "manage", "status", "referral", "shop",
    "shop_buy", "shop_packages", "shop_balance", "balance_consumption",
    "balance_transactions", "shop_history", "shop_discount",
    "shop_support", "support", "channel", "channel_missing",
    "download_media", "music_search", "video_note", "telegram_games",
    "member_automation", "ma_groups", "call_presence", "call_refresh",
    "par_main", "par_refresh", "par_cooldown", "par_exceptions",
    "anim", "anim_mine", "anim_favs", "anim_recent", "anim_settings",
    "tr_main", "tr_refresh", "tr_default", "delete_reply",
    "tag_members", "auto_reply", "ar_groups", "self_status_center",
    "presence", "prs_refresh", "prs_online", "prs_online_refresh",
    "prs_activity", "prs_activity_refresh", "prs_timezone",
    "prs_schedule", "prs_schedule_online", "prs_schedule_activity",
    "prs_schedule_refresh_online", "prs_schedule_refresh_activity",
    "prs_exceptions", "prs_exception_refresh", "prs_destinations",
    "prs_destinations_refresh", "prs_scenarios",
    "prs_scenarios_refresh", "prs_profiles", "prs_profiles_refresh",
    "prs_advanced", "prs_advanced_refresh", "prs_stats",
    "prs_stats_refresh", "clock", "clock_status", "clock_channel",
    "clock_font", "clock_timezone", "clock_destinations",
    "clock_format", "clock_appearance", "clock_template",
    "clock_schedule", "clock_engine", "clock_preview", "clock_stats",
    "clock_advanced", "clock_profiles", "clock_profile_info",
    "account_status", "account_refresh", "account_details",
    "account_presence", "account_salf", "account_health",
    "account_check", "admin_balance", "admin_charge", "admin_close",
    "feature_date", "feature_counter", "feature_activity",
    "feature_auto_text",
}
_NAVIGATION_PREFIXES = (
    "ma_groups:", "ma_group:", "ma_pin_tag:", "ma_pin_tag_confirm:",
    "ar_groups:", "ar_group:", "call_groups:", "anim_cat:",
    "anim_item:", "anim_custom:", "prs_destinations:",
    "prs_scenarios:", "prs_profiles:", "cch:home", "cch:page:",
    "cch:chan:", "cch:close", "music:page:", "package_", "payment_",
    "panel_",
)


def _callback_is_navigation(data: str) -> bool:
    """Page-opening presses never wait behind a slow older press.

    Only consequential actions (toggles, deletes, starts, stops,
    state input) are serialized per panel. A navigation press runs
    at once and the stale-edit guard stops an older slow page from
    overwriting it. This is the fix for buttons looking disabled
    for half a minute after one slow group page.
    """
    if data.startswith("gbtn:"):
        parts = data.split(":", 2)
        data = parts[2] if len(parts) == 3 else data
    return data in _NAVIGATION_CALLBACKS or data.startswith(
        _NAVIGATION_PREFIXES)


async def _run_callback_serialized(callback_query: dict, sequence):
    """Latest press wins. Actions stay ordered, navigation is free."""
    key, number = sequence
    started = time.monotonic()
    raw_data = str(callback_query.get("data") or "")
    bound = parse_bound_callback(raw_data)
    data = bound[1] if bound else raw_data
    safe_data = data.split(":", 1)[0]
    try:
        if _callback_is_navigation(data):
            if _callback_sequence.get(key, number) > number:
                print(
                    f"callback_timing data={safe_data} stale=1 "
                    f"ms={int((time.monotonic() - started) * 1000)}",
                    flush=True,
                )
                return
            await process_callback(
                callback_query, sequence=sequence, answered=True)
        else:
            if len(_callback_locks) > 2048:
                for old_key in [k for k, lock in _callback_locks.items()
                                if not lock.locked() and k != key]:
                    _callback_locks.pop(old_key, None)
            lock = _callback_locks.setdefault(key, asyncio.Lock())
            async with lock:
                await process_callback(
                    callback_query, sequence=sequence, answered=True)
        print(
            f"callback_timing data={safe_data} "
            f"ms={int((time.monotonic() - started) * 1000)}",
            flush=True,
        )
    except Exception as exc:
        print(
            f"Panel callback failed data={safe_data}: "
            f"{type(exc).__name__}: {exc}",
            flush=True,
        )
        # Recover the panel in place instead of leaving dead buttons.
        try:
            message = callback_query.get("message") or {}
            chat = message.get("chat") or {}
            from_user = callback_query.get("from") or {}
            user_id = int(from_user.get("id") or 0)
            chat_id = int(chat.get("id") or user_id)
            message_id = int(message.get("message_id") or 0)
            if callback_query.get("inline_message_id"):
                _inline_panel_context.set(
                    (str(callback_query["inline_message_id"]), user_id))
            _callback_owner_context.set(user_id)
            _callback_sequence_context.set(sequence)
            await bot_edit(
                chat_id, message_id,
                capability_page(
                    "پنل سلف", "همه بخش‌های سلف از اینجا باز می‌شود.",
                    [], "بخش موردنظر را از دکمه‌های زیر انتخاب کنید."),
                salf_panel_markup(),
            )
        except Exception as recover_exc:
            print(
                f"Panel callback recovery failed: "
                f"{type(recover_exc).__name__}: {recover_exc}",
                flush=True,
            )


async def _guide_standalone_proof_once():
    """Deliver the standalone guide to the owner once for this version.

    The previous guide never landed (inline external media rejected);
    this proves the fixed rich delivery with poster and table buttons
    in the bot private chat and leaves the owner the guide itself.
    """
    try:
        if db_pool is None:
            return
        await db_pool.execute(
            "create table if not exists salf1_guide_delivery_proof "
            "(version text primary key, delivered_at timestamptz not null default now())")
        claimed = await db_pool.fetchval(
            "insert into salf1_guide_delivery_proof(version) values($1) "
            "on conflict do nothing returning version",
            "guide-standalone-v1")
        if not claimed:
            return
        for owner_id in sorted(BUILTIN_OWNER_USER_IDS):
            result = await bot_send(
                int(owner_id), customer_guide_text(int(owner_id)),
                external_buttons=False)
            print(
                f"guide_proof owner={owner_id} ok="
                f"{bool(isinstance(result, dict) and result.get('ok'))} "
                f"result={result if not (isinstance(result, dict) and result.get('ok')) else 'delivered'}",
                flush=True)
    except Exception as exc:
        print(f"Guide proof delivery failed: {type(exc).__name__}: {exc}", flush=True)


async def mini_bot_loop():
    global bot_username, bot_user_id, bot_supports_inline
    if STANDBY:
        print("Standby role: mini bot disabled, webhook is not touched.")
        return
    if not bot_configured():
        print("Mini bot is disabled: SALF1_BOT_TOKEN and DATABASE_URL are required.")
        return

    if not WEBHOOK_SECRET:
        print("Mini bot is disabled: SALF1_WEBHOOK_SECRET is required.")
        return

    if not LOGIN_BASE_URL:
        print("Mini bot is disabled: SALF1_LOGIN_BASE_URL is required for webhook mode.")
        return

    identity = await bot_api("getMe", {}, timeout=15)
    if not identity or not identity.get("ok"):
        print("Mini bot failed to initialize with getMe.")
        return

    bot_username = str(identity["result"].get("username") or "").strip()
    bot_user_id = int(identity["result"].get("id") or 0)
    bot_supports_inline = bool(
        identity["result"].get("supports_inline_queries")
    )
    print(f"Bot inline mode supported: {bot_supports_inline}")
    if not bot_supports_inline:
        print(
            "Inline panel needs inline mode enabled for the bot in "
            "BotFather (/setinline); until then پنل elsewhere falls "
            "back to direct bot delivery or the notice."
        )
    await validate_custom_emoji_config()
    webhook_url = f"{LOGIN_BASE_URL}/bot/webhook"
    webhook_result = await bot_api(
        "setWebhook",
        {
            "url": webhook_url,
            "secret_token": WEBHOOK_SECRET,
            "allowed_updates": [
                "message", "edited_message", "callback_query",
                "inline_query", "chosen_inline_result",
            ],
            "drop_pending_updates": False,
        },
        timeout=15,
    )
    if not webhook_result or not webhook_result.get("ok"):
        print(f"Mini bot failed to configure webhook: {webhook_result}")
        return

    _spawn_callback_task(_guide_standalone_proof_once())
    print(f"SALF1 mini bot started as @{bot_username} via webhook")
    print(f"Telegram webhook configured: {webhook_url}")

    await asyncio.Event().wait()


async def session_supervisor_loop():
    if STANDBY:
        print("Standby role: session supervisor disabled.")
        return
    while True:
        try:
            if db_pool is not None and SESSION_ENCRYPTION_KEY:
                rows = await db_pool.fetch(
                    "select telegram_user_id from salf1_telegram_sessions"
                )
                for row in rows:
                    customer_id = str(row["telegram_user_id"])
                    client = clients.get(customer_id)
                    if client is None:
                        try:
                            ciphertext = await db_pool.fetchval(
                                "select ciphertext from "
                                "salf1_telegram_sessions "
                                "where telegram_user_id=$1",
                                int(customer_id))
                            if not ciphertext:
                                continue
                            client = client_for(
                                customer_id,
                                decrypt_session_string(customer_id, ciphertext),
                            )
                        except Exception as exc:
                            print(
                                f"Session restore deferred for {customer_key(customer_id)}: "
                                f"{type(exc).__name__}"
                            )
                            continue
                    if client.is_connected():
                        row = await db_user(customer_id)
                        if not row or not row["account_connected"] or not row["salf_enabled"]:
                            await reconcile_account_activation(customer_id)
                        continue
                    if not await acquire_session_runtime_lock(customer_id):
                        print(
                            f"Session reconnect deferred for "
                            f"{customer_key(customer_id)}: session_lock_busy"
                        )
                        continue
                    try:
                        await client.connect()
                        await reconcile_account_activation(customer_id)
                    except Exception as exc:
                        if definitive_session_failure(exc):
                            await invalidate_customer_session(customer_id, exc)
                        else:
                            print(
                                f"Session reconnect deferred for {customer_key(customer_id)}: "
                                f"{type(exc).__name__}"
                            )
        except Exception as exc:
            print(f"Session supervisor error: {type(exc).__name__}")
        await asyncio.sleep(30)


async def main():
    global http_session, db_pool, call_presence_controller, STANDBY

    if DATABASE_URL:
        try:
            db_pool = await asyncpg.create_pool(
                DATABASE_DSN,
                **DATABASE_CONNECT_KWARGS,
                min_size=DB_POOL_MIN,
                max_size=DB_POOL_MAX,
                command_timeout=10,
                max_inactive_connection_lifetime=300,
            )
            print("Salf1 worker database connected.")
            await ensure_bot_users_table()
            print("Salf1 core account schema ready.")
            await init_web_login_tokens_table()
            await init_session_vault_table()
            await init_command_runtime_tables()
            await set_account_health_columns()
            await grant_owner_unlimited()
            await init_clock_settings_table()
            await init_presence_settings_table()
            await init_auto_reply_tables(db_pool)
            try:
                await init_member_automation_tables(db_pool)
                print("Salf1 member automation schema ready.")
                await init_pinned_tag_tables(db_pool)
                print("Salf1 pinned tag schema ready.")
            except Exception as exc:
                print(
                    f"WARNING: member automation feature unavailable: "
                    f"{type(exc).__name__}: {exc}"
                )
            try:
                await init_timed_media_tables(db_pool)
                print("Salf1 timed media schema ready.")
            except Exception as exc:
                print(
                    f"WARNING: timed media feature unavailable: "
                    f"{type(exc).__name__}: {exc}"
                )
            try:
                await init_copy_tables(db_pool)
                print("Salf1 copy schema ready.")
            except Exception as exc:
                print(
                    f"WARNING: copy feature unavailable: "
                    f"{type(exc).__name__}: {exc}"
                )
            try:
                await init_download_tables(db_pool)
                print("Salf1 download schema ready.")
            except Exception as exc:
                print(
                    f"WARNING: download feature unavailable: "
                    f"{type(exc).__name__}: {exc}"
                )
            try:
                await init_music_tables(db_pool)
                print("Salf1 music search schema ready.")
            except Exception as exc:
                print(
                    f"WARNING: music search feature unavailable: "
                    f"{type(exc).__name__}: {exc}"
                )
            try:
                await init_private_auto_reply_tables(db_pool)
                print("Salf1 private auto reply schema ready.")
            except Exception as exc:
                print(
                    f"WARNING: private auto reply feature unavailable: "
                    f"{type(exc).__name__}: {exc}"
                )
            try:
                await init_animation_tables(db_pool)
                print("Salf1 animation schema ready.")
            except Exception as exc:
                print(
                    f"WARNING: animation feature unavailable: "
                    f"{type(exc).__name__}: {exc}"
                )
            try:
                await init_translation_tables(db_pool)
                await init_text_font_tables(db_pool)
                print("Salf1 translation schema ready.")
            except Exception as exc:
                print(
                    f"WARNING: translation feature unavailable: "
                    f"{type(exc).__name__}: {exc}"
                )
            await init_presence_runtime_state_table()
            await presence_restore_runtime_state()
            await ensure_admin_ledger_table()
            print("Salf1 web login token store ready.")
        except Exception as exc:
            print(f"WARNING: database connection failed: {exc}")
            db_pool = None
    else:
        print("WARNING: DATABASE_URL is not configured; mini bot persistence is disabled.")

    if db_pool is not None and not STANDBY:
        try:
            call_presence_controller = CallPresenceController(db_pool, clients)
            await call_presence_controller.init_schema()
            print("Salf1 persistent call presence schema ready.")
        except Exception as exc:
            call_presence_controller = None
            print(f"WARNING: call presence feature unavailable: {type(exc).__name__}: {exc}")

    if not WORKER_API_TOKEN:
        print("WARNING: WORKER_API_TOKEN is not configured; protected endpoints will return 401.")

    if not EVENT_BRIDGE_URL:
        print("WARNING: SALF1_EVENT_BRIDGE_URL is not configured; message events will only be logged.")

    if not KEYWORD_ACK_URL:
        print("WARNING: SALF1_KEYWORD_ACK_URL is not configured; execution counts will not be acknowledged.")

    if not BOT_TOKEN:
        print("WARNING: SALF1_BOT_TOKEN is not configured; the bot API is disabled.")

    print(f"Salf1 worker role: {ROLE}; DB pool={DB_POOL_MIN}-{DB_POOL_MAX}")
    if FORCED_STANDBY_REASON:
        print(
            f"Forced standby ({FORCED_STANDBY_REASON}): this host must never "
            "connect Telegram sessions beside the live primary.",
            flush=True,
        )

    http_session = ClientSession(connector=TCPConnector(
        limit=64, limit_per_host=32, ttl_dns_cache=300,
        keepalive_timeout=30, enable_cleanup_closed=True))
    try:
        # Webhook first. Panel callbacks must not wait for every
        # Telegram session to load after a Railway wake or deploy.
        runner = web.AppRunner(build_app())
        await runner.setup()
        site = web.TCPSite(runner, HOST, PORT)
        await site.start()
        print(f"Salf1 Telegram Worker listening on {HOST}:{PORT}", flush=True)

        async def _warm_sessions_and_panel():
            await init_loaded_sessions()
            await repair_salf_activation_states()
            for customer_id in list(clients):
                try:
                    await _prefetch_panel_pages(int(customer_id))
                except Exception:
                    pass
            print("Salf1 sessions and panel caches warm.", flush=True)
        def _start_primary_tasks():
            tasks = []
            if ROLE in {"bot", "all"}:
                tasks.append(asyncio.create_task(mini_bot_loop()))
                tasks.append(asyncio.create_task(panel_close_delete_loop()))
                tasks.append(asyncio.create_task(clock_loop()))
                tasks.append(asyncio.create_task(presence_loop()))
                tasks.append(asyncio.create_task(session_supervisor_loop()))
                tasks.append(asyncio.create_task(profile_posts_startup_loop()))
                tasks.append(asyncio.create_task(member_automation_outbox_loop()))
                tasks.append(asyncio.create_task(member_automation_reconcile_loop()))
                tasks.append(asyncio.create_task(pinned_tag_loop()))
                tasks.append(asyncio.create_task(timed_media_loop()))
                tasks.append(asyncio.create_task(copy_loop()))
                tasks.append(asyncio.create_task(download_loop()))
                tasks.append(asyncio.create_task(music_loop()))
                tasks.append(asyncio.create_task(bot_presence_loop()))
                if call_presence_controller is not None:
                    tasks.append(asyncio.create_task(call_presence_controller.run_forever()))
            if ROLE in {"billing", "all"}:
                tasks.append(asyncio.create_task(billing_loop()))
            return tasks

        if STANDBY:
            print(
                "Standby role: session warm-up skipped; "
                "no Telegram session or webhook will be touched.",
                flush=True,
            )
        elif ROLE not in {"bot", "all"} or await acquire_primary_instance_lock():
            _spawn_callback_task(_warm_sessions_and_panel())
            _start_primary_tasks()
        else:
            # Another instance sharing this database is already primary.
            # Stay standby (HTTP only) and take over only when it exits,
            # so sessions are never connected from two instances at once.
            STANDBY = True
            print(
                "Primary instance lock busy: staying standby; "
                "no Telegram session or webhook will be touched.",
                flush=True,
            )

            async def _wait_for_primary_lock():
                global STANDBY
                while not await acquire_primary_instance_lock():
                    await asyncio.sleep(15)
                STANDBY = False
                print("Primary instance lock acquired after wait; starting.", flush=True)
                _spawn_callback_task(_warm_sessions_and_panel())
                _start_primary_tasks()

            asyncio.create_task(_wait_for_primary_lock())
        await asyncio.Event().wait()
    finally:
        await release_all_session_runtime_locks()
        await release_primary_instance_lock()
        if db_pool is not None:
            await db_pool.close()
        if http_session is not None:
            await http_session.close()


LOGIN_HTML = """<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>FarvahrSelf Secure Login</title>
<style>
*{box-sizing:border-box}
body{margin:0;color:#f4f4f5;font-family:Arial,sans-serif;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:18px;background:radial-gradient(900px 600px at 85% -10%,rgba(56,189,248,.35),transparent 60%),radial-gradient(800px 600px at 0% 110%,rgba(168,85,247,.32),transparent 60%),linear-gradient(160deg,#070a14,#0b0c0f 55%,#120a1e)}
.card{width:min(94vw,430px);background:linear-gradient(155deg,rgba(255,255,255,.14),rgba(255,255,255,.05) 45%,rgba(255,255,255,.08));border:1px solid rgba(255,255,255,.22);border-radius:28px;padding:30px 26px;box-shadow:0 30px 80px rgba(0,0,0,.55),inset 0 1px 0 rgba(255,255,255,.35);backdrop-filter:blur(22px) saturate(160%);-webkit-backdrop-filter:blur(22px) saturate(160%)}
h1{font-size:22px;margin:0 0 8px;letter-spacing:.2px}.sub{color:#c3c9d4;font-size:13px;line-height:1.9;margin-bottom:22px}
label{display:block;font-size:13px;color:#e2e6ee;margin:12px 0 7px}
input{width:100%;background:rgba(10,12,18,.45);border:1px solid rgba(255,255,255,.2);color:#fff;border-radius:14px;padding:14px;font-size:17px;outline:none;box-shadow:inset 0 1px 0 rgba(255,255,255,.12);transition:border-color .2s,box-shadow .2s}
input:focus{border-color:rgba(125,211,252,.8);box-shadow:0 0 0 3px rgba(56,189,248,.25)}
input::placeholder{color:#8e949f}
.phoneRow{display:flex;gap:10px;direction:rtl}
.phoneRow .cc{flex:0 0 112px;text-align:center;direction:ltr}
.phoneRow .num{flex:1;direction:ltr;text-align:left}
.hint{font-size:12px;color:#9da3ad;line-height:1.8;margin-top:8px}
button{width:100%;margin-top:16px;border:1px solid rgba(255,255,255,.35);border-radius:14px;padding:14px;font-size:15px;font-weight:700;cursor:pointer;color:#0b1020;background:linear-gradient(135deg,#e0f2fe,#a5b4fc 55%,#f0abfc);box-shadow:0 12px 30px rgba(99,102,241,.35),inset 0 1px 0 rgba(255,255,255,.7);transition:transform .15s,opacity .15s}
button:active{transform:scale(.985)}
.notice{margin-top:16px;padding:13px;border-radius:14px;background:rgba(10,12,18,.4);border:1px solid rgba(255,255,255,.14);color:#d6dbe4;font-size:13px;line-height:1.9;white-space:pre-line}
.ok{color:#9fe3b1}.err{color:#ff9f9f}.muted{color:#8e949f}
.hidden{display:none}
</style>
</head>
<body>
<div class="card">
<h1>فروهر سلف. ورود امن</h1>
<div class="sub">ورود اکانت از این پنل انجام می‌شود. کد ورود و رمز دو مرحله‌ای را داخل چت تلگرام ارسال نکنید.</div>

<section id="phoneStep">
<label>کد کشور و شماره تلفن</label>
<form id="phoneForm" method="post" action="/login/start" enctype="application/x-www-form-urlencoded">
<div class="phoneRow">
<input id="countryCode" class="cc" name="country_code" placeholder="+98" value="+98" autocomplete="tel-country-code" inputmode="tel" required aria-label="کد کشور">
<input id="phone" class="num" name="phone" placeholder="1234567890" autocomplete="tel-national" inputmode="tel" required aria-label="شماره تلفن">
</div>
<div class="hint">اول کد کشور، بعد شماره. مثال بنگلادش: کد کشور +880 و شماره 1234567890. صفر اول شماره لازم نیست.</div>
<input type="hidden" name="token" value="">
<button id="startBtn" type="submit">ارسال کد ورود</button>
</form>
</section>

<section id="codeStep" class="hidden">
<label>کد ورود تلگرام</label>
<form id="codeForm" method="post" action="/login/verify" enctype="application/x-www-form-urlencoded">
<input type="hidden" name="token" value="">
<input type="hidden" name="token_code" value="">
<input id="code" name="code" inputmode="numeric" autocomplete="one-time-code" placeholder="12345">
<button id="verifyBtn" type="submit">تأیید کد</button>
</form>
<button id="newCodeBtn" type="button" style="background:#252931;color:#fff">دریافت کد جدید</button>
</section>

<section id="passStep" class="hidden">
<label>رمز دو مرحله‌ای تلگرام</label>
<form id="passwordForm" method="post" action="/login/verify" enctype="application/x-www-form-urlencoded">
<input type="hidden" name="token" value="">
<input type="hidden" name="token_password" value="">
<input id="password" name="password" type="password" autocomplete="current-password" placeholder="رمز 2FA">
<button id="passwordBtn" type="submit">تکمیل اتصال</button>
</form>
</section>

<div id="notice" class="notice">در انتظار شروع ورود…</div>
</div>

<script>
const params=new URLSearchParams(location.search);
const token=(params.get('token')||document.querySelector('input[name="token"]')?.value||location.hash.slice(1)).trim();
const notice=document.getElementById('notice');
const phoneStep=document.getElementById('phoneStep');
const codeStep=document.getElementById('codeStep');
const passStep=document.getElementById('passStep');
const phoneForm=document.getElementById('phoneForm');
const codeForm=document.getElementById('codeForm');
const passwordForm=document.getElementById('passwordForm');
const newCodeBtn=document.getElementById('newCodeBtn');
const startBtn=document.getElementById('startBtn');
const verifyBtn=document.getElementById('verifyBtn');
const passwordBtn=document.getElementById('passwordBtn');

function msg(t,c=''){notice.textContent=t;notice.className='notice '+c}
function showPhone(){phoneStep.classList.remove('hidden');codeStep.classList.add('hidden');passStep.classList.add('hidden');msg('شماره را وارد کنید تا Telegram برای شما کد ورود ارسال کند.')}
async function api(path,body){
  if(!token) throw new Error('لینک ورود نامعتبر یا ناقص است. از داخل بات یک پنل ورود جدید باز کنید.');
  const sep=path.includes('?')?'&':'?';
  const url=path+sep+'token='+encodeURIComponent(token);
  const r=await fetch(url,{
    method:'POST',
    cache:'no-store',
    credentials:'same-origin',
    headers:{'Content-Type':'application/json','X-Login-Token':token},
    body:JSON.stringify(body)
  });
  let d={}; try{d=await r.json()}catch{}
  if(!r.ok) throw new Error(d.error||'خطای ارتباط با سرور');
  return d;
}
function loginPhone(){
  const cc=document.getElementById('countryCode').value.trim().replace(/[^+0-9]/g,'');
  const num=document.getElementById('phone').value.trim().replace(/[^+0-9]/g,'');
  return {country_code:cc,phone:num};
}
function validLoginPhone(p){
  const cc=p.country_code.replace(/^\\+/,'').replace(/^00/,'');
  if(!/^[1-9][0-9]{0,2}$/.test(cc)) return 'کد کشور معتبر نیست. مثال بنگلادش +880 است.';
  let num=p.phone.replace(/^\\+/,'').replace(/^00/,'');
  if(num.startsWith(cc)&&num.length>cc.length+6) num=num.slice(cc.length);
  num=num.replace(/^0+/,'');
  if(num.length<5) return 'شماره تلفن کوتاه است. شماره کامل را وارد کنید.';
  if(cc==='880'&&!(num.length===10&&num.startsWith('1'))) return 'شماره بنگلادش باید 10 رقم و با 1 شروع شود.';
  if(cc.length+num.length>15) return 'شماره تلفن طولانی است.';
  return '';
}
async function startLogin(resend=false){
  const parts=loginPhone();
  const phone=parts.phone;
  const invalid=validLoginPhone(parts);
  if(invalid) return msg(invalid,'err');
  setBusy(startBtn,true);
  try{
    msg(resend ? 'در حال درخواست کد جدید…' : 'در حال ارسال کد…');
    const d=await api('/api/web-login/start',{country_code:parts.country_code,phone,resend});
    phoneStep.classList.add('hidden');
    codeStep.classList.remove('hidden');
    passStep.classList.add('hidden');

    const delivery=d.delivery_message || (
      d.delivery==='SMS'
        ? 'کد به پیامک شماره شما ارسال شده است.'
        : 'کد توسط Telegram ارسال شده است؛ برنامه Telegram را بررسی کنید.'
    );
    const wait=d.resend_after ? ('\n\nدریافت کد جدید پس از '+d.resend_after+' ثانیه امکان‌پذیر است.') : '';
    msg(delivery+wait+'\n\nفقط آخرین کد Telegram را وارد کنید.','ok');
  }catch(e){msg(e.message,'err')}
  finally{setBusy(startBtn,false)}
}
async function verifyCode(){
  const code=document.getElementById('code').value.trim();
  if(!code) return msg('کد ورود را وارد کنید.','err');
  setBusy(verifyBtn,true);
  try{
    msg('در حال تأیید کد…');
    const d=await api('/api/web-login/verify',{code});
    if(d.status==='2fa_required'){
      codeStep.classList.add('hidden');passStep.classList.remove('hidden');
      msg('کد صحیح است. رمز دو مرحله‌ای اکانت را وارد کنید.','ok'); return;
    }
    if(d.status==='connected'){done(d);return;}
    if(d.status==='code_invalid'){msg('کد ورود نادرست است. کد آخرین پیام تلگرام را دقیق وارد کنید.','err');return;}
    if(d.status==='code_expired'){showPhone();msg('کد منقضی شده؛ یک کد جدید بگیرید.','err');return;}
    msg(d.error||'ورود انجام نشد.','err');
  }catch(e){msg(e.message,'err')}
  finally{setBusy(verifyBtn,false)}
}
async function verifyPassword(){
  const password=document.getElementById('password').value.trim();
  if(!password) return msg('رمز دو مرحله‌ای را وارد کنید.','err');
  setBusy(passwordBtn,true);
  try{
    msg('در حال تکمیل ورود…');
    const d=await api('/api/web-login/verify',{password});
    if(d.status==='2fa_invalid'){msg('رمز دو مرحله‌ای نادرست است. دوباره وارد کنید.','err');return;}
    if(d.status==='connected'){done(d);return;}
    msg(d.error||'ورود انجام نشد.','err');
  }catch(e){msg(e.message,'err')}
  finally{setBusy(passwordBtn,false)}
}
window.startLogin=startLogin;
window.verifyCode=verifyCode;
window.verifyPassword=verifyPassword;
function setBusy(button,busy){
  if(!button) return;
  button.disabled=busy;
  button.style.opacity=busy?'0.65':'1';
}
function done(d){
  phoneStep.classList.add('hidden');codeStep.classList.add('hidden');passStep.classList.add('hidden');
  msg('✓ اتصال حساب با موفقیت انجام شد.\nاین صفحه را می‌توانید ببندید.','ok');
}
phoneForm.addEventListener('submit',e=>{e.preventDefault();startLogin()});
codeForm.addEventListener('submit',e=>{e.preventDefault();verifyCode()});
passwordForm.addEventListener('submit',e=>{e.preventDefault();verifyPassword()});
newCodeBtn.addEventListener('click',async()=>{
  const parts=loginPhone();
  const phone=parts.phone;
  if(validLoginPhone(parts)) return showPhone();
  setBusy(newCodeBtn,true);
  try{
    msg('در حال درخواست کد جدید…');
    const d=await api('/api/web-login/start',{country_code:parts.country_code,phone,resend:true});
    phoneStep.classList.add('hidden');
    codeStep.classList.remove('hidden');
    passStep.classList.add('hidden');
    document.getElementById('code').value='';
    const delivery=d.delivery_message || 'کد جدید توسط Telegram درخواست شد؛ Telegram و پیامک را بررسی کنید.';
    msg(delivery+'\n\nفقط آخرین کد را وارد کنید.','ok');
  }catch(e){msg(e.message,'err')}
  finally{setBusy(newCodeBtn,false)}
});
if(!token) msg('لینک ورود نامعتبر یا ناقص است. از داخل بات یک پنل ورود جدید باز کنید.','err');
</script>
</body>
</html>"""


async def login_page(request: web.Request):
    token = request.query.get("token", "").strip()
    if not token:
        token = request.cookies.get("salf1_login_token", "").strip()
    stage = request.query.get("stage", "").strip()
    page = LOGIN_HTML
    if token:
        safe_token = html.escape(token, quote=True)
        page = page.replace('name="token" value=""', f'name="token" value="{safe_token}"')
        page = page.replace('name="token_code" value=""', f'name="token_code" value="{safe_token}"')
        page = page.replace('name="token_password" value=""', f'name="token_password" value="{safe_token}"')
    if stage in {"code", "2fa", "done"} and await web_login_context(token):
        page = page.replace('<section id="phoneStep">', '<section id="phoneStep" class="hidden">', 1)
        if stage == "code":
            page = page.replace('<section id="codeStep" class="hidden">', '<section id="codeStep">', 1)
            page = page.replace('در انتظار شروع ورود…', 'کد ورود ارسال شد؛ کد آخرین پیام تلگرام را وارد کنید.', 1)
        elif stage == "2fa":
            page = page.replace('<section id="passStep" class="hidden">', '<section id="passStep">', 1)
            page = page.replace('در انتظار شروع ورود…', 'کد صحیح است؛ رمز دو مرحله‌ای را وارد کنید.', 1)
        else:
            page = page.replace('در انتظار شروع ورود…', '✓ اتصال حساب با موفقیت انجام شد. این صفحه را می‌توانید ببندید.', 1)
    response = web.Response(
        text=page,
        content_type="text/html",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )
    if token:
        ctx = await web_login_context(token)
        if ctx:
            response.set_cookie(
                "salf1_login_token",
                token,
                max_age=LOGIN_TOKEN_TTL_SECONDS,
                httponly=True,
                secure=True,
                samesite="Lax",
                path="/",
            )
    return response


def web_token_from_request(request: web.Request) -> str:
    header_token = request.headers.get("X-Login-Token", "").strip()
    if header_token:
        return header_token
    query_token = request.query.get("token", "").strip()
    if query_token:
        return query_token
    return request.cookies.get("salf1_login_token", "").strip()


async def web_login_start_form(request: web.Request):
    """No-JS fallback for Telegram WebViews that fail to execute page JavaScript."""
    token = request.query.get("token", "").strip()
    if not token:
        try:
            form = await request.post()
            token = str(form.get("token") or "").strip()
        except Exception:
            token = ""
    ctx = await web_login_context(token)
    if not ctx:
        return web.Response(text="لینک ورود منقضی یا نامعتبر است.", content_type="text/plain", status=401)
    try:
        form = await request.post()
        phone = normalize_login_phone(
            str(form.get("country_code") or ""), str(form.get("phone") or "")
        )
    except ValueError as exc:
        return web.Response(text=str(exc), content_type="text/plain", status=400)
    except Exception:
        return web.Response(text="درخواست نامعتبر است.", content_type="text/plain", status=400)
    try:
        result = await start_customer_login(str(ctx["customer_id"]), phone)
    except Exception as exc:
        return web.Response(text=str(exc), content_type="text/plain", status=400)
    if result.get("status") == "phone_invalid":
        return web.Response(
            text="شماره تلفن معتبر نیست. شماره را با فرمت بین‌المللی وارد کنید.",
            content_type="text/plain",
            status=400,
        )
    if result.get("status") == "flood_wait":
        seconds = int(result.get("seconds") or 0)
        return web.Response(
            text=f"محدودیت موقت Telegram فعال شده است. {seconds} ثانیه صبر کنید و دوباره تلاش کنید.",
            content_type="text/plain",
            status=429,
        )
    if result.get("status") not in {"code_sent", "code_already_sent"}:
        return web.Response(text="ارسال کد انجام نشد.", content_type="text/plain", status=400)
    await web_login_set_stage(token, "code")
    raise web.HTTPFound(f"/login?token={token}&stage=code")


async def web_login_start(request: web.Request):
    token = web_token_from_request(request)
    ctx = await web_login_context(token)
    if not ctx:
        return web.json_response({"ok": False, "error": "لینک ورود منقضی یا نامعتبر است."}, status=401)

    try:
        try:
            payload = await request.json()
        except Exception:
            form = await request.post()
            payload = dict(form)
    except Exception:
        return web.json_response({"ok": False, "error": "درخواست نامعتبر است."}, status=400)

    try:
        phone = normalize_login_phone(
            str(payload.get("country_code") or ""), str(payload.get("phone") or "")
        )
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    try:
        result = await start_customer_login(str(ctx["customer_id"]), phone)
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    await web_login_set_stage(token, "code")
    return web.json_response({"ok": True, **result})


async def web_login_verify_form(request: web.Request):
    token = request.query.get("token", "").strip()
    try:
        form = await request.post()
    except Exception:
        return web.Response(text="درخواست نامعتبر است.", content_type="text/plain", status=400)
    if not token:
        token = str(form.get("token") or "").strip()
    if not token:
        token = str(form.get("token_code") or form.get("token_password") or "").strip()
    ctx = await web_login_context(token)
    if not ctx:
        return web.Response(text="لینک ورود منقضی یا نامعتبر است.", content_type="text/plain", status=401)
    stage = ctx.get("stage", "phone")
    code = normalize_login_code(str(form.get("code") or ""))
    password = str(form.get("password") or "")
    if stage == "2fa":
        code = ""
        if not password:
            return web.Response(text="رمز دو مرحله‌ای را وارد کنید.", content_type="text/plain", status=400)
    elif len(code) < 3:
        return web.Response(text="کد ورود معتبر نیست.", content_type="text/plain", status=400)
    try:
        result = await verify_customer_login(str(ctx["customer_id"]), code, password)
    except Exception as exc:
        return web.Response(text=str(exc), content_type="text/plain", status=400)
    status = result.get("status")
    if status == "2fa_required":
        await web_login_set_stage(token, "2fa")
        raise web.HTTPFound("/login?token=" + token + "&stage=2fa")
    if status == "connected":
        await web_login_set_stage(token, "done")
        bot_states.pop(int(ctx["customer_id"]), None)
        await bot_send(
            int(ctx["customer_id"]),
            capability_page("اتصال حساب", "حساب تلگرام متصل شد.", [("وضعیت", "متصل")], "حالا می‌توانید از قابلیت‌های سلف استفاده کنید."),
            await user_manage_markup(int(ctx["customer_id"])),
        )
        raise web.HTTPFound("/login?token=" + token + "&stage=done")
    if status == "code_expired":
        await web_login_set_stage(token, "phone")
        raise web.HTTPFound("/login?token=" + token + "&stage=phone")
    if status == "code_invalid":
        await web_login_set_stage(token, "code")
        raise web.HTTPFound("/login?token=" + token + "&stage=code")
    if status == "2fa_invalid":
        await web_login_set_stage(token, "2fa")
        raise web.HTTPFound("/login?token=" + token + "&stage=2fa")
    return web.Response(text="ورود انجام نشد.", content_type="text/plain", status=400)

async def web_login_verify(request: web.Request):
    token = web_token_from_request(request)
    ctx = await web_login_context(token)
    if not ctx:
        return web.json_response({"ok": False, "error": "لینک ورود منقضی یا نامعتبر است."}, status=401)

    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "درخواست نامعتبر است."}, status=400)

    stage = ctx.get("stage", "phone")
    code = normalize_login_code(str(payload.get("code") or ""))
    password = str(payload.get("password") or "")

    if stage == "2fa":
        code = ""
    elif len(code) < 3:
        return web.json_response({"ok": False, "error": "کد ورود معتبر نیست."}, status=400)

    try:
        result = await verify_customer_login(str(ctx["customer_id"]), code, password)
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    status = result.get("status")
    if status == "2fa_required":
        await web_login_set_stage(token, "2fa")
    elif status == "connected":
        await web_login_set_stage(token, "done")
        bot_states.pop(int(ctx["customer_id"]), None)
        await bot_send(
            int(ctx["customer_id"]),
            capability_page("اتصال حساب", "حساب تلگرام متصل شد.", [("وضعیت", "متصل")], "حالا می‌توانید از قابلیت‌های سلف استفاده کنید."),
            await user_manage_markup(int(ctx["customer_id"])),
        )
    elif status == "code_expired":
        await web_login_set_stage(token, "phone")
    elif status == "code_invalid":
        await web_login_set_stage(token, "code")
    elif status == "2fa_invalid":
        await web_login_set_stage(token, "2fa")

    return web.json_response({"ok": status in {"2fa_required", "connected", "code_invalid", "code_expired", "2fa_invalid"}, **result})


async def bot_webhook(request: web.Request):
    if STANDBY:
        return web.Response(status=503, text="standby instance")
    if not WEBHOOK_SECRET:
        return web.Response(status=503, text="webhook not configured")

    if request.headers.get("X-Telegram-Bot-Api-Secret-Token", "") != WEBHOOK_SECRET:
        return web.Response(status=401, text="unauthorized")

    try:
        update = await request.json()
        if update.get("inline_query"):
            # Inline panel must answer Telegram fast, but spawning would
            # lose the answer window. Keep it direct and optimized.
            await process_inline_query(update["inline_query"])
        elif update.get("callback_query"):
            callback_query = update["callback_query"]
            # Claim press order and answer the button right here, in
            # webhook arrival order. Page rendering then runs in the
            # per-panel queue and can never leave the button spinning
            # behind busy group traffic.
            sequence = _claim_callback_sequence(callback_query)
            callback_id = callback_query.get("id")
            from_user = callback_query.get("from") or {}
            user_id = int(from_user.get("id") or 0)
            bound = parse_bound_callback(
                str(callback_query.get("data") or ""))
            if bound is not None and bound[0] != user_id:
                _spawn_callback_task(bot_answer_callback(
                    callback_id,
                    "این پنل برای صاحب سلف است.",
                    show_alert=True,
                ))
            elif bound is None and callback_query.get("inline_message_id"):
                _spawn_callback_task(bot_answer_callback(
                    callback_id,
                    "پنل را دوباره با نوشتن پنل باز کنید.",
                    show_alert=True,
                ))
            else:
                # Answer and page work start together. The button
                # never waits for the answer round trip, and the
                # answer never waits for a slow page build.
                _spawn_callback_task(bot_answer_callback(callback_id))
                _spawn_callback_task(
                    _run_callback_serialized(callback_query, sequence))
        elif update.get("message"):
            _spawn_callback_task(process_bot_message(update["message"]))
        elif update.get("edited_message"):
            # Only an edit into «پنل» is a command; other edits must
            # not re-run bot commands.
            edited_message = update["edited_message"]
            edited_text = str(
                edited_message.get("text")
                or edited_message.get("caption")
                or ""
            )
            if is_panel_command_text(edited_text):
                _spawn_callback_task(
                    process_bot_message(edited_message, edited=True)
                )
        return web.json_response({"ok": True})
    except Exception as exc:
        print(f"Webhook update error: {exc}")
        return web.json_response({"ok": False}, status=500)


async def web_login_status(request: web.Request):
    token = request.query.get("token", "").strip()
    ctx = await web_login_context(token)
    if not ctx:
        return web.json_response({"ok": False, "error": "لینک ورود منقضی یا نامعتبر است."}, status=401)
    return web.json_response({"ok": True, "stage": ctx.get("stage", "phone")})


def build_app():
    app = web.Application()
    app.router.add_get("/health", health)
    app.router.add_get("/login", login_page)
    app.router.add_post("/bot/webhook", bot_webhook)
    app.router.add_get("/api/web-login/status", web_login_status)
    app.router.add_post("/login/start", web_login_start_form)
    app.router.add_post("/login/verify", web_login_verify_form)
    app.router.add_post("/api/web-login/start", web_login_start)
    app.router.add_post("/api/web-login/verify", web_login_verify)
    app.router.add_get("/api/telegram/status", status)
    app.router.add_post("/api/telegram/login/start", start_login)
    app.router.add_post("/api/telegram/login/verify", verify_login)
    app.router.add_post("/api/telegram/disconnect", disconnect)
    return app


if __name__ == "__main__":
    asyncio.run(main())