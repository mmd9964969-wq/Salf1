"""Persistent Reaction Manager for SALF1.

The Telegram user session performs MTProto reactions. The SALF1 Bot API
provides the management UI because user sessions cannot send inline keyboards.
"""
from __future__ import annotations

import asyncio
import html
import re
import time
from typing import Any

from telethon import functions, types, utils
from telethon.errors import FloodWaitError
from runtime_guards import classify_chat_type

REACTION_CHOICES = ("🫀", "❤️", "🔥", "😂", "👍", "👎", "😍", "🎉")
MAX_REACTIONS = 3
TARGET_KINDS = {"user", "group", "channel"}
KIND_LABELS = {"user": "کاربران", "group": "گروه‌ها", "channel": "کانال‌ها"}
EVENT_TYPES = {"pm": "user", "group": "group", "channel": "channel"}
GLOBAL_RULE_NAME = "واکنش عمومی"

SCHEMA_READY = False
_pending_target: dict[str, dict] = {}
_pending_manual: dict[str, tuple[int, int]] = {}
_pending_emojis: dict[str, list[str]] = {}
_reaction_locks: dict[str, asyncio.Lock] = {}
_next_reaction_at: dict[str, float] = {}


def normalize_command(value: str) -> str:
    text = str(value or "").strip().casefold()
    text = text.translate(str.maketrans({"ي": "ی", "ك": "ک"}))
    return re.sub(r"[\s\u200c\u200d\u200e\u200f]+", "", text)


def parse_manual_command(value: str) -> tuple[str, str | None] | None:
    compact = normalize_command(value)
    set_prefix = "تنظیمریاکشن"
    delete_prefix = "حذفریاکشن"
    if compact.startswith(set_prefix):
        return "set", compact[len(set_prefix):] or None
    if compact == delete_prefix:
        return "delete", None
    return None


def is_manager_command(value: str) -> bool:
    return normalize_command(value) in {"ریاکشن", "مدیریتریاکشن", "reaction"}


def validate_emojis(values: list[str] | tuple[str, ...]) -> list[str]:
    selected: list[str] = []
    for value in values:
        emoji = str(value or "").strip()
        if emoji not in REACTION_CHOICES:
            raise ValueError("یکی از واکنش‌های انتخاب‌شده پشتیبانی نمی‌شود.")
        if emoji not in selected:
            selected.append(emoji)
    if not selected:
        raise ValueError("حداقل یک واکنش انتخاب کنید.")
    if len(selected) > MAX_REACTIONS:
        raise ValueError(f"حداکثر {MAX_REACTIONS} واکنش قابل انتخاب است.")
    return selected


async def send_reactions(client: Any, message: Any, emojis: list[str]) -> None:
    """Send or clear the current account's reactions through MTProto."""
    peer = await client.get_input_entity(message.peer_id)
    reactions = [types.ReactionEmoji(emoticon=emoji) for emoji in emojis]
    await client(functions.messages.SendReactionRequest(
        peer=peer,
        msg_id=int(message.id),
        reaction=reactions,
        big=False,
    ), flood_sleep_threshold=0)


async def init_schema(pool: Any) -> None:
    global SCHEMA_READY
    SCHEMA_READY = False
    if pool is None:
        return
    await pool.execute("""
        create table if not exists salf1_reaction_rules (
            customer_id bigint primary key,
            rule_name text not null default 'واکنش عمومی',
            enabled boolean not null default false,
            reaction_emojis text[] not null default array['🫀']::text[],
            updated_at timestamptz not null default now()
        );

        create table if not exists salf1_reaction_targets (
            customer_id bigint not null,
            peer_id bigint not null,
            peer_type text not null check (peer_type in ('user','group','channel')),
            title text not null default '',
            enabled boolean not null default true,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            primary key (customer_id, peer_id)
        );
        create index if not exists idx_salf1_reaction_targets_lookup
            on salf1_reaction_targets (customer_id, peer_type, enabled);

        create table if not exists salf1_reaction_logs (
            id bigserial primary key,
            customer_id bigint not null,
            peer_id bigint not null,
            message_id bigint not null,
            source text not null check (source in ('auto','manual')),
            status text not null check (status in ('pending','success','failed')),
            reaction_emojis text[] not null default array[]::text[],
            error_code text not null default '',
            created_at timestamptz not null default now()
        );
        create unique index if not exists uq_salf1_reaction_auto_message
            on salf1_reaction_logs (customer_id, peer_id, message_id)
            where source='auto';
        create index if not exists idx_salf1_reaction_logs_customer_created
            on salf1_reaction_logs (customer_id, created_at desc);
    """)
    await pool.execute("""
        update salf1_reaction_logs
        set status='failed', error_code='interrupted'
        where status='pending' and created_at < now() - interval '2 minutes'
    """)
    await pool.execute("""
        delete from salf1_reaction_logs
        where created_at < now() - interval '30 days'
    """)
    SCHEMA_READY = True


async def get_rule(pool: Any, customer_id: int) -> dict:
    row = await pool.fetchrow("""
        insert into salf1_reaction_rules (customer_id)
        values ($1)
        on conflict (customer_id) do update set customer_id=excluded.customer_id
        returning customer_id, rule_name, enabled, reaction_emojis, updated_at
    """, int(customer_id))
    return dict(row)


async def save_emojis(pool: Any, customer_id: int, emojis: list[str]) -> list[str]:
    selected = validate_emojis(emojis)
    row = await pool.fetchrow("""
        update salf1_reaction_rules
        set reaction_emojis=$2, updated_at=now()
        where customer_id=$1
        returning reaction_emojis
    """, int(customer_id), selected)
    if not row:
        raise RuntimeError("قانون سراسری در دسترس نیست.")
    return list(row["reaction_emojis"] or [])


async def set_global_enabled(pool: Any, customer_id: int, enabled: bool) -> bool:
    result = await pool.execute("""
        update salf1_reaction_rules
        set enabled=$2, updated_at=now()
        where customer_id=$1
    """, int(customer_id), bool(enabled))
    return result.endswith(" 1")


async def list_targets(pool: Any, customer_id: int, kind: str | None = None) -> list[dict]:
    if kind not in TARGET_KINDS and kind is not None:
        raise ValueError("نوع مقصد معتبر نیست.")
    if kind:
        rows = await pool.fetch("""
            select peer_id, peer_type, title, enabled, created_at
            from salf1_reaction_targets
            where customer_id=$1 and peer_type=$2
            order by created_at desc limit 100
        """, int(customer_id), kind)
    else:
        rows = await pool.fetch("""
            select peer_id, peer_type, title, enabled, created_at
            from salf1_reaction_targets
            where customer_id=$1
            order by created_at desc limit 300
        """, int(customer_id))
    return [dict(row) for row in rows]


async def resolve_target(client: Any, value: str, expected_kind: str) -> tuple[int, str]:
    if expected_kind not in TARGET_KINDS:
        raise ValueError("دسته مقصد معتبر نیست.")
    raw = str(value or "").strip()
    if not raw or len(raw) > 160:
        raise ValueError("شناسه یا نام کاربری مقصد معتبر نیست.")
    entity = await client.get_entity(raw)
    class_name = entity.__class__.__name__
    if class_name == "User":
        actual_kind = "user"
    elif class_name == "Chat" or bool(getattr(entity, "megagroup", False)) or bool(getattr(entity, "gigagroup", False)):
        actual_kind = "group"
    elif class_name == "Channel":
        actual_kind = "group" if bool(getattr(entity, "megagroup", False)) else "channel"
    else:
        raise ValueError("این نوع مقصد پشتیبانی نمی‌شود.")
    if actual_kind != expected_kind:
        raise ValueError(f"این مقصد از نوع «{KIND_LABELS[actual_kind]}» است، نه «{KIND_LABELS[expected_kind]}».")
    if actual_kind == "user" and bool(getattr(entity, "bot", False)):
        raise ValueError("ثبت حساب‌های رباتی به‌عنوان مقصد مجاز نیست.")
    peer_id = int(utils.get_peer_id(entity))
    title = (
        getattr(entity, "title", None)
        or " ".join(part for part in (
            str(getattr(entity, "first_name", "") or "").strip(),
            str(getattr(entity, "last_name", "") or "").strip(),
        ) if part)
        or getattr(entity, "username", None)
        or str(peer_id)
    )
    return peer_id, str(title)[:120]


async def add_target(pool: Any, customer_id: int, peer_id: int, kind: str, title: str) -> bool:
    if kind not in TARGET_KINDS:
        raise ValueError("نوع مقصد معتبر نیست.")
    row = await pool.fetchrow("""
        insert into salf1_reaction_targets
            (customer_id, peer_id, peer_type, title, enabled)
        values ($1,$2,$3,$4,true)
        on conflict (customer_id, peer_id) do nothing
        returning peer_id
    """, int(customer_id), int(peer_id), kind, str(title or "")[:120])
    return bool(row)


async def set_target_enabled(pool: Any, customer_id: int, peer_id: int, enabled: bool) -> bool:
    result = await pool.execute("""
        update salf1_reaction_targets
        set enabled=$3, updated_at=now()
        where customer_id=$1 and peer_id=$2
    """, int(customer_id), int(peer_id), bool(enabled))
    return result.endswith(" 1")


async def delete_target(pool: Any, customer_id: int, peer_id: int) -> bool:
    result = await pool.execute("""
        delete from salf1_reaction_targets
        where customer_id=$1 and peer_id=$2
    """, int(customer_id), int(peer_id))
    return result.endswith(" 1")


async def get_stats(pool: Any, customer_id: int) -> dict:
    row = await pool.fetchrow("""
        select
            count(*) filter (where source='auto' and status='success') as auto_success,
            count(*) filter (where source='auto' and status='failed') as auto_failed,
            count(*) filter (where source='manual' and status='success') as manual_success,
            count(*) filter (where source='manual' and status='failed') as manual_failed
        from salf1_reaction_logs
        where customer_id=$1 and created_at >= now() - interval '7 days'
    """, int(customer_id))
    return dict(row or {})


async def claim_auto_log(pool: Any, customer_id: int, peer_id: int, message_id: int, emojis: list[str]) -> int | None:
    row = await pool.fetchrow("""
        insert into salf1_reaction_logs
            (customer_id, peer_id, message_id, source, status, reaction_emojis)
        values ($1,$2,$3,'auto','pending',$4)
        on conflict do nothing
        returning id
    """, int(customer_id), int(peer_id), int(message_id), emojis)
    return int(row["id"]) if row else None


async def finish_log(pool: Any, log_id: int, success: bool, error_code: str = "") -> None:
    await pool.execute("""
        update salf1_reaction_logs
        set status=$2, error_code=$3
        where id=$1
    """, int(log_id), "success" if success else "failed", str(error_code or "")[:160])


async def record_manual_log(pool: Any, customer_id: int, peer_id: int, message_id: int,
                            emojis: list[str], success: bool, error_code: str = "") -> None:
    await pool.execute("""
        insert into salf1_reaction_logs
            (customer_id, peer_id, message_id, source, status, reaction_emojis, error_code)
        values ($1,$2,$3,'manual',$4,$5,$6)
    """, int(customer_id), int(peer_id), int(message_id),
        "success" if success else "failed", emojis, str(error_code or "")[:160])


async def _log_manual(pool: Any, customer_id: int, peer_id: int, message_id: int,
                      emojis: list[str], success: bool, error_code: str = "") -> None:
    if pool is None or not SCHEMA_READY:
        return
    await record_manual_log(pool, customer_id, peer_id, message_id, emojis, success, error_code)


def _button(text: str, data: str, style: str | None = None) -> str:
    callback = str(data or "").strip()
    if not callback or len(callback.encode("utf-8")) > 64:
        raise ValueError("Reaction Manager callback data is invalid.")
    styles = {"primary": "primary", "success": "success", "danger": "danger"}
    selected = styles.get(str(style or "").strip().lower())
    style_attr = f' style="{selected}"' if selected else ""
    return (
        f'<tg-button type="callback_data" data="{html.escape(callback, quote=True)}"'
        f'{style_attr}>{html.escape(str(text or "").strip())}</tg-button>'
    )


def _row(*buttons: str) -> str:
    items = [str(value) for value in buttons if value]
    if not items:
        return ""
    if len(items) > 8:
        raise ValueError("A Reaction Manager button row supports at most 8 buttons.")
    return f'<tg-button-row align="center">{"".join(items)}</tg-button-row>'


def _main_markup(rule: dict) -> str:
    active = bool(rule["enabled"])
    status = "› توقف واکنش خودکار" if active else "› فعال‌سازی واکنش خودکار"
    status_style = "danger" if active else "success"
    return "\n".join([
        _row(_button("› مدیریت کاربران", "rx:list:user"), _button("› مدیریت گروه‌ها", "rx:list:group")),
        _row(_button("› مدیریت کانال‌ها", "rx:list:channel")),
        _row(_button("› قوانین سراسری", "rx:global"), _button("› راهنمای واکنش دستی", "rx:manual")),
        _row(_button("› گزارش عملکرد", "rx:stats")),
        _row(_button(status, "rx:toggle", status_style)),
    ])


def _global_markup(rule: dict, selected_emojis: list[str] | None = None) -> str:
    chosen = set(selected_emojis if selected_emojis is not None else (rule.get("reaction_emojis") or []))
    rows = []
    row = []
    for emoji in REACTION_CHOICES:
        selected = emoji in chosen
        row.append(_button(
            ("› انتخاب‌شده " if selected else "› افزودن ") + emoji,
            "rx:emoji:" + emoji,
            "success" if selected else None,
        ))
        if len(row) == 4:
            rows.append(_row(*row))
            row = []
    if row:
        rows.append(_row(*row))
    rows.extend([
        _row(_button("› ذخیره واکنش‌ها", "rx:emoji:save", "success")),
        _row(_button("‹ بازگشت", "rx:home", "primary")),
    ])
    return "\n".join(rows)


def _targets_markup(targets: list[dict], kind: str) -> str:
    rows = []
    for target in targets[:20]:
        peer_id = int(target["peer_id"])
        title = str(target.get("title") or peer_id)[:22]
        enabled = bool(target.get("enabled"))
        rows.append(_row(
            _button(("› غیرفعال‌سازی " if enabled else "› فعال‌سازی ") + title,
                    f"rx:target:toggle:{peer_id}", "danger" if enabled else "success"),
            _button("› حذف", f"rx:target:remove:{peer_id}", "danger"),
        ))
    rows.extend([
        _row(_button("› افزودن مقصد", f"rx:target:add:{kind}")),
        _row(_button("‹ بازگشت", "rx:home", "primary")),
    ])
    return "\n".join(rows)


def _manager_text(rule: dict, targets: list[dict]) -> str:
    enabled = "فعال" if rule["enabled"] else "غیرفعال"
    emoji_text = " ".join(rule.get("reaction_emojis") or [])
    active = sum(1 for item in targets if item.get("enabled"))
    return (
        "<b>Reaction Manager</b>\n\n"
        "مرکز مدیریت واکنش‌های خودکار و دستی\n\n"
        f"وضعیت موتور : <b>{enabled}</b>\n"
        f"قانون سراسری : <b>{GLOBAL_RULE_NAME}</b>\n"
        f"واکنش‌ها : <b>{emoji_text or 'انتخاب نشده'}</b>\n"
        f"مقصدهای فعال : <b>{active}</b>\n\n"
        "تمام پیام‌های جدید در مقصدهای فعال، مطابق قانون سراسری بررسی می‌شوند."
    )


def _category_text(kind: str, targets: list[dict]) -> str:
    active = sum(1 for item in targets if item.get("enabled"))
    lines = [
        f"<b>مدیریت {KIND_LABELS[kind]}</b>",
        "",
        f"مقصدهای ثبت‌شده : <b>{len(targets)}</b>",
        f"مقصدهای فعال : <b>{active}</b>",
        "",
    ]
    if not targets:
        lines.append("هنوز مقصدی در این دسته ثبت نشده است.")
    else:
        for index, target in enumerate(targets[:20], 1):
            status = "فعال" if target["enabled"] else "غیرفعال"
            title = str(target.get("title") or target["peer_id"]).replace("<", "&lt;").replace(">", "&gt;")
            lines.append(f"{index}. {title} · {status}")
    return "\n".join(lines)


def _global_text(rule: dict, selected_emojis: list[str] | None = None) -> str:
    emojis_selected = selected_emojis if selected_emojis is not None else (rule.get("reaction_emojis") or [])
    emojis = " ".join(emojis_selected)
    return (
        "<b>قانون سراسری واکنش</b>\n\n"
        f"نام قانون : <b>{GLOBAL_RULE_NAME}</b>\n"
        f"وضعیت : <b>{'فعال' if rule['enabled'] else 'غیرفعال'}</b>\n"
        f"تعداد واکنش : <b>{len(emojis_selected)}</b>\n"
        f"واکنش‌ها : <b>{emojis}</b>\n\n"
        "این قانون برای تمام مقصدهای فعال در سه دسته کاربران، گروه‌ها و کانال‌ها استفاده می‌شود."
    )


async def _show_home(user_id: int, chat_id: int, message_id: int, pool: Any, bot_edit: Any) -> None:
    rule = await get_rule(pool, user_id)
    targets = await list_targets(pool, user_id)
    await bot_edit(chat_id, message_id, _manager_text(rule, targets) + "\n\n" + _main_markup(rule))


async def handle_command(event: Any, customer_id: str, text: str, pool: Any, bot_send: Any) -> bool:
    """Handle slashless self-account commands and manual reply reactions."""
    cid = int(customer_id)
    key = str(cid)
    command = parse_manual_command(text)

    # Complete a manual selection started by a reply-based command without emoji.
    pending = _pending_manual.get(key)
    if pending and str(text or "").strip() in REACTION_CHOICES:
        chat_id, message_id = pending
        emoji = str(text).strip()
        _pending_manual.pop(key, None)
        try:
            client = getattr(event, "client", None)
            message = await client.get_messages(chat_id, ids=message_id) if client else None
            if message is None:
                raise ValueError("پیام پیدا نشد.")
            await send_reactions(client, message, [emoji])
            await _log_manual(pool, cid, chat_id, message_id, [emoji], True)
            await event.respond(f"<b>واکنش {emoji} با موفقیت ثبت شد.</b>", parse_mode="html")
        except Exception as exc:
            await _log_manual(pool, cid, chat_id, message_id, [emoji], False, type(exc).__name__)
            await event.respond(f"<b>ثبت واکنش انجام نشد.</b>\n\nعلت : <code>{type(exc).__name__}</code>", parse_mode="html")
        return True

    if normalize_command(text) in {"لغو", "انصراف", "cancel"}:
        if _pending_target.pop(key, None) is not None or _pending_manual.pop(key, None) is not None:
            await event.respond("<b>Reaction Manager</b>\n\nعملیات لغو شد.", parse_mode="html")
            return True

    if command:
        action, emoji = command
        try:
            target_message = await event.get_reply_message()
        except Exception:
            target_message = None
        if target_message is None:
            await event.respond(
                "<b>واکنش دستی</b>\n\nابتدا روی پیام موردنظر ریپلای کنید و سپس دستور را ارسال کنید.",
                parse_mode="html",
            )
            return True
        if action == "delete":
            try:
                await send_reactions(event.client, target_message, [])
                await _log_manual(pool, cid, int(event.chat_id), int(target_message.id), [], True)
                await event.respond("<b>واکنش حذف شد.</b>\n\nواکنش‌های متعلق به اکانت شما از پیام حذف شدند.", parse_mode="html")
            except Exception as exc:
                await _log_manual(pool, cid, int(event.chat_id), int(target_message.id), [], False, type(exc).__name__)
                await event.respond(f"<b>حذف واکنش انجام نشد.</b>\n\nعلت : <code>{type(exc).__name__}</code>", parse_mode="html")
            return True
        if emoji:
            if emoji not in REACTION_CHOICES:
                await event.respond(
                    "<b>واکنش نامعتبر</b>\n\nاز واکنش‌های استاندارد پشتیبانی‌شده استفاده کنید.",
                    parse_mode="html",
                )
                return True
            try:
                await send_reactions(event.client, target_message, [emoji])
                await _log_manual(pool, cid, int(event.chat_id), int(target_message.id), [emoji], True)
                await event.respond(f"<b>واکنش {emoji} ثبت شد.</b>", parse_mode="html")
            except Exception as exc:
                await _log_manual(pool, cid, int(event.chat_id), int(target_message.id), [emoji], False, type(exc).__name__)
                await event.respond(f"<b>ثبت واکنش انجام نشد.</b>\n\nعلت : <code>{type(exc).__name__}</code>", parse_mode="html")
            return True
        _pending_manual[key] = (int(event.chat_id), int(target_message.id))
        await event.respond(
            "<b>تنظیم ری‌اکشن</b>\n\n"
            "اکنون یکی از این واکنش‌ها را در پیام بعدی ارسال کنید:\n"
            + " ".join(REACTION_CHOICES)
            + "\n\nبرای لغو، بنویسید «لغو».",
            parse_mode="html",
        )
        return True

    if is_manager_command(text):
        _pending_target.pop(key, None)
        _pending_manual.pop(key, None)
        if pool is None or not SCHEMA_READY:
            await event.respond("<b>Reaction Manager</b>\n\nذخیره‌سازی موقتاً در دسترس نیست.", parse_mode="html")
            return True
        rule = await get_rule(pool, cid)
        targets = await list_targets(pool, cid)
        result = await bot_send(cid, _manager_text(rule, targets) + "\n\n" + _main_markup(rule))
        if not result or not result.get("ok"):
            await event.respond(
                "<b>پنل مدیریت واکنش ارسال نشد.</b>\n\n"
                "ابتدا وارد گفت‌وگوی ربات SALF1 شوید و دستور <code>/start</code> را اجرا کنید.",
                parse_mode="html",
            )
        return True
    return False


async def handle_bot_message(message: dict, user_id: int, pool: Any,
                             bot_send: Any, bot_edit: Any, client: Any) -> bool:
    """Handle Reaction Manager text input in the bot's private chat."""
    if pool is None or not SCHEMA_READY:
        return False
    chat = message.get("chat") or {}
    chat_id = int(chat.get("id") or 0)
    if chat.get("type") != "private" or chat_id != int(user_id):
        return False
    text = str(message.get("text") or "").strip()
    key = str(int(user_id))
    if is_manager_command(text):
        _pending_target.pop(key, None)
        rule = await get_rule(pool, user_id)
        targets = await list_targets(pool, user_id)
        await bot_send(chat_id, _manager_text(rule, targets) + "\n\n" + _main_markup(rule))
        return True
    pending = _pending_target.get(key)
    if pending:
        pending_kind = str(pending.get("kind") or "")
        panel_chat_id = int(pending.get("chat_id") or chat_id)
        panel_message_id = int(pending.get("message_id") or 0)
        if normalize_command(text) in {"لغو", "انصراف", "cancel"}:
            _pending_target.pop(key, None)
            await bot_edit(panel_chat_id, panel_message_id, "<b>افزودن مقصد لغو شد.</b>\n\n" + _row(_button("‹ بازگشت", f"rx:list:{pending_kind}", "primary")))
            return True
        try:
            if client is None or not client.is_connected():
                raise RuntimeError("اکانت سلف متصل نیست.")
            peer_id, title = await resolve_target(client, text, pending_kind)
            created = await add_target(pool, user_id, peer_id, pending_kind, title)
            _pending_target.pop(key, None)
            targets = await list_targets(pool, user_id, pending_kind)
            result_text = "<b>مقصد با موفقیت اضافه شد.</b>" if created else "<b>این مقصد قبلاً ثبت شده است.</b>"
            await bot_edit(panel_chat_id, panel_message_id, result_text + "\n\n" + _category_text(pending_kind, targets) + "\n\n" + _targets_markup(targets, pending_kind))
        except Exception as exc:
            await bot_edit(
                panel_chat_id, panel_message_id,
                "<b>افزودن مقصد انجام نشد.</b>\n\n"
                f"علت : <code>{type(exc).__name__}</code>\n"
                "شناسه عددی یا نام کاربری معتبر را دوباره ارسال کنید؛ برای لغو بنویسید «لغو».",
                _row(_button("‹ بازگشت", f"rx:list:{pending_kind}", "primary")),
            )
        return True
    return False


async def handle_bot_callback(user_id: int, chat_id: int, message_id: int, data: str,
                              pool: Any, client: Any, bot_edit: Any) -> bool:
    if not str(data or "").startswith("rx:"):
        return False
    if int(chat_id) != int(user_id):
        await bot_edit(chat_id, message_id, "این پنل فقط در گفت‌وگوی خصوصی مالک قابل استفاده است.")
        return True
    if pool is None or not SCHEMA_READY:
        await bot_edit(chat_id, message_id, "<b>Reaction Manager</b>\n\nذخیره‌سازی موقتاً در دسترس نیست.")
        return True
    cid = int(user_id)
    try:
        if data == "rx:home":
            _pending_emojis.pop(str(cid), None)
            await _show_home(cid, chat_id, message_id, pool, bot_edit)
            return True
        if data == "rx:toggle":
            rule = await get_rule(pool, cid)
            await set_global_enabled(pool, cid, not bool(rule["enabled"]))
            await _show_home(cid, chat_id, message_id, pool, bot_edit)
            return True
        if data == "rx:global":
            rule = await get_rule(pool, cid)
            selected = list(rule.get("reaction_emojis") or ["🫀"])
            _pending_emojis[str(cid)] = selected
            await bot_edit(
                chat_id, message_id,
                _global_text(rule, selected) + "\n\n" + _global_markup(rule, selected),
            )
            return True
        if data.startswith("rx:emoji:"):
            value = data.split(":", 2)[2]
            rule = await get_rule(pool, cid)
            selected = list(_pending_emojis.get(str(cid)) or rule.get("reaction_emojis") or ["🫀"])
            if value == "save":
                selected = validate_emojis(selected)
                await save_emojis(pool, cid, selected)
                _pending_emojis.pop(str(cid), None)
                rule = await get_rule(pool, cid)
                await bot_edit(
                    chat_id, message_id,
                    "<b>قانون سراسری ذخیره شد.</b>\n\n"
                    + _global_text(rule)
                    + "\n\n"
                    + _row(_button("‹ بازگشت", "rx:home", "primary")),
                )
                return True
            if value in selected:
                if len(selected) == 1:
                    await bot_edit(
                        chat_id, message_id,
                        "حداقل یک واکنش باید انتخاب‌شده باقی بماند.\n\n"
                        + _global_text(rule, selected)
                        + "\n\n"
                        + _global_markup(rule, selected),
                    )
                    return True
                selected.remove(value)
            elif value in REACTION_CHOICES and len(selected) < MAX_REACTIONS:
                selected.append(value)
            else:
                await bot_edit(
                    chat_id, message_id,
                    f"حداکثر {MAX_REACTIONS} واکنش قابل انتخاب است.\n\n"
                    + _global_text(rule, selected)
                    + "\n\n"
                    + _global_markup(rule, selected),
                )
                return True
            _pending_emojis[str(cid)] = selected
            await bot_edit(
                chat_id, message_id,
                _global_text(rule, selected) + "\n\n" + _global_markup(rule, selected),
            )
            return True
        if data.startswith("rx:list:"):
            _pending_target.pop(str(cid), None)
            _pending_emojis.pop(str(cid), None)
            kind = data.split(":", 2)[2]
            if kind not in TARGET_KINDS:
                return True
            targets = await list_targets(pool, cid, kind)
            await bot_edit(chat_id, message_id, _category_text(kind, targets) + "\n\n" + _targets_markup(targets, kind))
            return True
        if data.startswith("rx:target:add:"):
            kind = data.split(":", 3)[3]
            if kind not in TARGET_KINDS:
                return True
            if client is None or not client.is_connected():
                await bot_edit(
                    chat_id, message_id,
                    "برای افزودن مقصد، ابتدا اکانت سلف را متصل کنید." + "\n\n" + _row(_button("‹ بازگشت", f"rx:list:{kind}", "primary")),
                )
                return True
            _pending_target[str(cid)] = {"kind": kind, "chat_id": int(chat_id), "message_id": int(message_id)}
            await bot_edit(
                chat_id, message_id,
                f"<b>افزودن مقصد به {KIND_LABELS[kind]}</b>\n\n"
                "شناسه عددی یا نام کاربری مقصد را ارسال کنید.\n"
                "نمونه : <code>@username</code>\n"
                "برای لغو، عبارت «لغو» را ارسال کنید." + "\n\n" + _row(_button("‹ بازگشت", f"rx:list:{kind}", "primary")),
            )
            return True
        if data.startswith("rx:target:toggle:"):
            peer_id = int(data.rsplit(":", 1)[1])
            row = await pool.fetchrow("""
                update salf1_reaction_targets
                set enabled=not enabled, updated_at=now()
                where customer_id=$1 and peer_id=$2
                returning peer_type
            """, cid, peer_id)
            if row:
                kind = str(row["peer_type"])
                targets = await list_targets(pool, cid, kind)
                await bot_edit(chat_id, message_id, _category_text(kind, targets) + "\n\n" + _targets_markup(targets, kind))
            return True
        if data.startswith("rx:target:remove:"):
            peer_id = int(data.rsplit(":", 1)[1])
            row = await pool.fetchrow("""
                select peer_type, title from salf1_reaction_targets
                where customer_id=$1 and peer_id=$2
            """, cid, peer_id)
            if row:
                kind = str(row["peer_type"])
                title = str(row["title"] or peer_id).replace("<", "&lt;").replace(">", "&gt;")
                await bot_edit(
                    chat_id, message_id,
                    f"<b>حذف مقصد</b>\n\nآیا مقصد «{title}» از فهرست واکنش‌ها حذف شود؟" + "\n\n" + "\n".join([
                    _row(_button("› تأیید حذف", f"rx:target:delete:{peer_id}", "danger")),
                    _row(_button("› انصراف", f"rx:list:{kind}", "danger")),
                ]),
                )
            return True
        if data.startswith("rx:target:delete:"):
            peer_id = int(data.rsplit(":", 1)[1])
            row = await pool.fetchrow("""
                select peer_type from salf1_reaction_targets
                where customer_id=$1 and peer_id=$2
            """, cid, peer_id)
            if row:
                kind = str(row["peer_type"])
                await delete_target(pool, cid, peer_id)
                targets = await list_targets(pool, cid, kind)
                await bot_edit(chat_id, message_id, "<b>مقصد حذف شد.</b>\n\n" + _category_text(kind, targets) + "\n\n" + _targets_markup(targets, kind))
            return True
        if data == "rx:manual":
            await bot_edit(
                chat_id, message_id,
                "<b>واکنش دستی</b>\n\n"
                "این عملیات را از اکانت سلف انجام دهید:\n"
                "<code>تنظیم ری‌اکشن 🫀</code>\n"
                "یا\n<code>حذف ری‌اکشن</code>\n\n"
                "دستور را در پاسخ به پیام موردنظر ارسال کنید." + "\n\n" + _row(_button("‹ بازگشت", "rx:home", "primary")),
            )
            return True
        if data == "rx:stats":
            stats = await get_stats(pool, cid)
            text = (
                "<b>گزارش عملکرد ری‌اکشن</b>\n\n"
                "بازه گزارش : <b>۷ روز اخیر</b>\n\n"
                f"واکنش خودکار موفق : <b>{int(stats.get('auto_success') or 0)}</b>\n"
                f"واکنش خودکار ناموفق : <b>{int(stats.get('auto_failed') or 0)}</b>\n"
                f"واکنش دستی موفق : <b>{int(stats.get('manual_success') or 0)}</b>\n"
                f"واکنش دستی ناموفق : <b>{int(stats.get('manual_failed') or 0)}</b>"
            )
            await bot_edit(chat_id, message_id, text + "\n\n" + _row(_button("‹ بازگشت", "rx:home", "primary")))
            return True
    except Exception as exc:
        print(f"Reaction callback failed for customer={cid}: {type(exc).__name__}: {exc}")
        await bot_edit(chat_id, message_id, f"<b>عملیات انجام نشد.</b>\n\nعلت : <code>{type(exc).__name__}</code>")
    return True


async def handle_auto_message(event: Any, customer_id: str, pool: Any) -> bool:
    """Apply the global rule to a new incoming message in a selected target."""
    if pool is None or not SCHEMA_READY or bool(getattr(event, "out", False)):
        return False
    message = getattr(event, "message", None)
    if message is None or not getattr(message, "id", None):
        return False
    chat_id = getattr(event, "chat_id", None)
    if chat_id is None:
        return False
    try:
        peer_id = int(chat_id)
        kind = EVENT_TYPES.get(classify_chat_type(event))
        if kind is None:
            return False
        row = await pool.fetchrow("""
            select r.enabled, r.reaction_emojis, t.enabled as target_enabled
            from salf1_reaction_rules r
            join salf1_reaction_targets t on t.customer_id=r.customer_id
            where r.customer_id=$1 and t.peer_id=$2 and t.peer_type=$3
            limit 1
        """, int(customer_id), peer_id, kind)
        if not row or not bool(row["enabled"]) or not bool(row["target_enabled"]):
            return False
        emojis = validate_emojis(list(row["reaction_emojis"] or []))
        log_id = await claim_auto_log(pool, int(customer_id), peer_id, int(message.id), emojis)
        if log_id is None:
            return False
        lock = _reaction_locks.setdefault(str(customer_id), asyncio.Lock())
        try:
            async with lock:
                wait = _next_reaction_at.get(str(customer_id), 0.0) - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(min(wait, 2.0))
                _next_reaction_at[str(customer_id)] = time.monotonic() + 0.35
                await send_reactions(event.client, message, emojis)
            await finish_log(pool, log_id, True)
            print({
                "type": "reaction.auto.success",
                "customer_id": int(customer_id),
                "peer_id": peer_id,
                "message_id": int(message.id),
                "reaction_count": len(emojis),
            })
            return True
        except FloodWaitError as exc:
            await finish_log(pool, log_id, False, f"FloodWait:{int(getattr(exc, 'seconds', 0) or 0)}")
            print(f"Reaction FloodWait for customer={customer_id}: {getattr(exc, 'seconds', 0)}s")
        except Exception as exc:
            await finish_log(pool, log_id, False, type(exc).__name__)
            print(f"Auto reaction failed for customer={customer_id}: {type(exc).__name__}: {exc}")
    except Exception as exc:
        print(f"Auto reaction processing failed for customer={customer_id}: {type(exc).__name__}: {exc}")
    return False
