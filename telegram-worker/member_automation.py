"""Persistent per-group welcome and pinned-message reminders for SALF1."""

from __future__ import annotations

import html
from typing import Any

MAX_TEMPLATE_LENGTH = 3500
DELIVERY_TYPES = frozenset({"welcome", "pin"})

DEFAULT_WELCOME_TEXT = "سلام خوش اومدی رفیق {mention}"
DEFAULT_PIN_TEXT = "رفیق یادت نره جواب بدی و لایک کنی. {mention}"


def default_member_automation_settings() -> dict[str, Any]:
    return {
        "enabled": False,
        "welcome_enabled": True,
        "pin_enabled": False,
        "welcome_text": DEFAULT_WELCOME_TEXT,
        "pin_text": DEFAULT_PIN_TEXT,
    }


def validate_member_template(value: str) -> str:
    template = str(value or "").strip()
    if not template:
        raise ValueError("متن پیام نمی‌تواند خالی باشد.")
    if len(template) > MAX_TEMPLATE_LENGTH:
        raise ValueError(f"متن پیام حداکثر {MAX_TEMPLATE_LENGTH} کاراکتر است.")
    return template


def _user_value(user: Any, key: str, fallback: str = "") -> str:
    if isinstance(user, dict):
        value = user.get(key, fallback)
    else:
        value = getattr(user, key, fallback)
    return str(value or fallback).strip()


def render_member_automation_message(template: str, user: Any, group_title: str) -> str:
    """Render safe Telegram HTML and guarantee a clickable mention is present."""
    value = validate_member_template(template)
    user_id = _user_value(user, "id")
    if not user_id.isdigit() or int(user_id) <= 0:
        raise ValueError("شناسه کاربر برای ساخت تگ معتبر نیست.")

    username = _user_value(user, "username").lstrip("@")
    first_name = _user_value(user, "first_name", "کاربر")
    last_name = _user_value(user, "last_name")
    display_name = " ".join(part for part in (first_name, last_name) if part).strip() or "کاربر"
    mention_label = f"@{username}" if username else display_name
    mention_html = (
        f'<a href="tg://user?id={int(user_id)}">{html.escape(mention_label)}</a>'
    )

    # The mention is mandatory for both welcome and pinned-message reminders.
    if "{mention}" not in value:
        value = value.rstrip() + "\\n{mention}"

    rendered = html.escape(value, quote=False)
    replacements = {
        "{mention}": mention_html,
        "{username}": html.escape(f"@{username}" if username else ""),
        "{first_name}": html.escape(first_name),
        "{user_id}": str(int(user_id)),
        "{group_name}": html.escape(str(group_title or "")),
    }
    for token, replacement in replacements.items():
        rendered = rendered.replace(token, replacement)
    return rendered


async def init_member_automation_tables(pool: Any) -> None:
    if pool is None:
        return

    await pool.execute("""
        create table if not exists salf1_member_automation_settings (
            customer_id bigint not null,
            chat_id bigint not null,
            chat_title text not null default '',
            enabled boolean not null default false,
            welcome_enabled boolean not null default true,
            pin_enabled boolean not null default false,
            welcome_text text not null default 'سلام خوش اومدی رفیق {mention}',
            pin_text text not null default 'رفیق یادت نره جواب بدی و لایک کنی. {mention}',
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            primary key (customer_id, chat_id)
        );

        create index if not exists idx_salf1_member_automation_enabled
            on salf1_member_automation_settings (customer_id, enabled);

        create table if not exists salf1_member_automation_deliveries (
            customer_id bigint not null,
            chat_id bigint not null,
            action_message_id bigint not null,
            user_id bigint not null,
            delivery_type text not null check (delivery_type in ('welcome', 'pin')),
            created_at timestamptz not null default now(),
            primary key (
                customer_id, chat_id, action_message_id, user_id, delivery_type
            )
        );

        create index if not exists idx_salf1_member_automation_deliveries_created
            on salf1_member_automation_deliveries (created_at);
    """)

    await pool.execute(
        "delete from salf1_member_automation_deliveries "
        "where created_at < now() - interval '14 days'"
    )


async def get_member_automation_settings(
    pool: Any, customer_id: int, chat_id: int
) -> dict[str, Any]:
    if pool is None:
        raise RuntimeError("پایگاه داده در دسترس نیست.")

    row = await pool.fetchrow("""
        select enabled, welcome_enabled, pin_enabled, welcome_text, pin_text,
               chat_title
        from salf1_member_automation_settings
        where customer_id=$1 and chat_id=$2
    """, int(customer_id), int(chat_id))

    settings = default_member_automation_settings()
    if row:
        settings.update(dict(row))
    return settings


async def save_member_automation_settings(
    pool: Any,
    customer_id: int,
    chat_id: int,
    chat_title: str,
    settings: dict[str, Any],
) -> dict[str, Any]:
    if pool is None:
        raise RuntimeError("پایگاه داده در دسترس نیست.")

    normalized = default_member_automation_settings()
    normalized.update(settings or {})
    welcome_text = validate_member_template(normalized["welcome_text"])
    pin_text = validate_member_template(normalized["pin_text"])

    await pool.execute("""
        insert into salf1_member_automation_settings (
            customer_id, chat_id, chat_title, enabled, welcome_enabled,
            pin_enabled, welcome_text, pin_text, updated_at
        )
        values ($1,$2,$3,$4,$5,$6,$7,$8,now())
        on conflict (customer_id, chat_id) do update set
            chat_title=excluded.chat_title,
            enabled=excluded.enabled,
            welcome_enabled=excluded.welcome_enabled,
            pin_enabled=excluded.pin_enabled,
            welcome_text=excluded.welcome_text,
            pin_text=excluded.pin_text,
            updated_at=now()
    """,
        int(customer_id),
        int(chat_id),
        str(chat_title or "")[:255],
        bool(normalized["enabled"]),
        bool(normalized["welcome_enabled"]),
        bool(normalized["pin_enabled"]),
        welcome_text,
        pin_text,
    )

    normalized["welcome_text"] = welcome_text
    normalized["pin_text"] = pin_text
    normalized["chat_title"] = str(chat_title or "")[:255]
    return normalized


async def claim_member_automation_delivery(
    pool: Any,
    customer_id: int,
    chat_id: int,
    action_message_id: int,
    user_id: int,
    delivery_type: str,
) -> bool:
    if delivery_type not in DELIVERY_TYPES:
        raise ValueError("نوع ارسال معتبر نیست.")
    if pool is None or int(action_message_id) <= 0 or int(user_id) <= 0:
        return False

    claimed = await pool.fetchval("""
        insert into salf1_member_automation_deliveries (
            customer_id, chat_id, action_message_id, user_id, delivery_type
        )
        values ($1,$2,$3,$4,$5)
        on conflict do nothing
        returning true
    """,
        int(customer_id),
        int(chat_id),
        int(action_message_id),
        int(user_id),
        delivery_type,
    )
    return bool(claimed)


async def release_member_automation_delivery(
    pool: Any,
    customer_id: int,
    chat_id: int,
    action_message_id: int,
    user_id: int,
    delivery_type: str,
) -> None:
    if pool is None or delivery_type not in DELIVERY_TYPES:
        return
    await pool.execute("""
        delete from salf1_member_automation_deliveries
        where customer_id=$1 and chat_id=$2 and action_message_id=$3
          and user_id=$4 and delivery_type=$5
    """,
        int(customer_id),
        int(chat_id),
        int(action_message_id),
        int(user_id),
        delivery_type,
    )
