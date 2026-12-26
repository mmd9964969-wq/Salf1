"""Persistent per-group welcome and pinned-message reminders for SALF1."""

from __future__ import annotations

import html
import re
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
    first_name = _user_value(user, "first_name")
    last_name = _user_value(user, "last_name")
    display_name = " ".join(part for part in (first_name, last_name) if part).strip() or "کاربر"
    # The name itself is always a clickable profile tag, whether or not the
    # member has a username. {mention} and {username} keep @username when
    # one exists; without a username they use the linked account name.
    # Telethon: tg://user?id= may fail when the sender has no cached
    # access hash for this member; tg://user?ref= (User.ref) is reliable.
    mention_ref = _user_value(user, "mention_ref") or _user_value(user, "ref")
    if mention_ref and re.fullmatch(r"[A-Za-z0-9._-]+", mention_ref):
        mention_href = f"tg://user?ref={mention_ref}"
    else:
        mention_href = f"tg://user?id={int(user_id)}"
    linked_name_html = (
        f'<a href="{mention_href}">'
        f"{html.escape(display_name)}</a>"
    )
    linked_first_name_html = (
        f'<a href="{mention_href}">'
        f"{html.escape(first_name or display_name)}</a>"
    )
    mention_html = html.escape(f"@{username}") if username else linked_name_html
    username_html = html.escape(f"@{username}") if username else linked_name_html

    # A clickable tag is mandatory for welcome and pinned-message
    # reminders. Any of these variables already provides it, so only append
    # {mention} when the template names the member in no way at all. This
    # also stops a second duplicate tag line under a {first_name} welcome.
    if not any(token in value for token in ("{mention}", "{username}", "{first_name}")):
        value = value.rstrip() + "\n{mention}"

    rendered = html.escape(value, quote=False)
    replacements = {
        "{mention}": mention_html,
        "{username}": username_html,
        "{first_name}": linked_first_name_html,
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

        alter table salf1_member_automation_deliveries
            add column if not exists status text not null default 'sent',
            add column if not exists attempts integer not null default 0,
            add column if not exists next_attempt_at timestamptz not null default now(),
            add column if not exists rendered_text text,
            add column if not exists last_error text,
            add column if not exists sent_message_id bigint,
            add column if not exists updated_at timestamptz not null default now();

        create index if not exists idx_salf1_member_automation_deliveries_created
            on salf1_member_automation_deliveries (created_at);
        create index if not exists idx_salf1_member_automation_outbox_due
            on salf1_member_automation_deliveries (status, next_attempt_at);
    """)

    await pool.execute(
        "delete from salf1_member_automation_deliveries "
        "where status='sent' and created_at < now() - interval '14 days'"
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


async def enqueue_member_automation_delivery(pool, customer_id, chat_id, action_message_id, user_id, delivery_type, rendered_text):
    """Persist one delivery exactly once for this join event; return True if new."""
    if delivery_type not in DELIVERY_TYPES:
        raise ValueError("نوع ارسال معتبر نیست.")
    if pool is None or int(action_message_id) <= 0 or int(user_id) <= 0:
        return False
    row = await pool.fetchval("""
        insert into salf1_member_automation_deliveries (
            customer_id, chat_id, action_message_id, user_id, delivery_type,
            status, rendered_text, next_attempt_at, updated_at
        ) values ($1,$2,$3,$4,$5,'pending',$6,now(),now())
        on conflict do nothing returning true
    """, int(customer_id), int(chat_id), int(action_message_id), int(user_id), delivery_type, str(rendered_text))
    return bool(row)


async def claim_due_member_automation_deliveries(pool, limit=20):
    """Atomically claim due outbox rows (also recovers stale processing rows)."""
    if pool is None:
        return []
    rows = await pool.fetch("""
        update salf1_member_automation_deliveries d
        set status='processing', attempts=d.attempts+1, updated_at=now()
        where (d.customer_id,d.chat_id,d.action_message_id,d.user_id,d.delivery_type) in (
            select customer_id,chat_id,action_message_id,user_id,delivery_type
            from salf1_member_automation_deliveries
            where rendered_text is not null and (
                (status='pending' and next_attempt_at <= now())
                or (status='processing' and updated_at < now() - interval '2 minutes')
            )
            order by next_attempt_at, created_at
            limit $1
            for update skip locked
        )
        returning d.*
    """, int(limit))
    return [dict(r) for r in rows]


async def mark_member_automation_sent(pool, row, sent_message_id):
    await pool.execute("""
        update salf1_member_automation_deliveries
        set status='sent', sent_message_id=$6, last_error=null, updated_at=now()
        where customer_id=$1 and chat_id=$2 and action_message_id=$3
          and user_id=$4 and delivery_type=$5
    """, row["customer_id"], row["chat_id"], row["action_message_id"], row["user_id"], row["delivery_type"], int(sent_message_id or 0) or None)


async def mark_member_automation_retry(pool, row, error, delay_seconds, max_attempts=30):
    status = "failed" if int(row.get("attempts") or 0) >= max_attempts else "pending"
    await pool.execute("""
        update salf1_member_automation_deliveries
        set status=$6, last_error=$7,
            next_attempt_at=now() + ($8 * interval '1 second'), updated_at=now()
        where customer_id=$1 and chat_id=$2 and action_message_id=$3
          and user_id=$4 and delivery_type=$5
    """, row["customer_id"], row["chat_id"], row["action_message_id"], row["user_id"], row["delivery_type"], status, str(error)[:1000], max(1, int(delay_seconds)))
    return status


JOIN_ACTION_NAMES = frozenset({
    "MessageActionChatAddUser",
    "MessageActionChatJoinedByLink",
    "MessageActionChatJoinedByRequest",
})

_PARTICIPANT_MEMBER_TYPES = frozenset({
    "ChannelParticipant",
    "ChannelParticipantSelf",
    "ChannelParticipantAdmin",
    "ChannelParticipantCreator",
})
_PARTICIPANT_ABSENT_TYPES = frozenset({
    "",
    "ChannelParticipantLeft",
    "ChannelParticipantBanned",
})


def extract_join_user_ids(action_name, action_users, sender_id):
    """User ids that joined in one service action; empty for non-joins."""
    if action_name == "MessageActionChatAddUser":
        return [int(v) for v in (action_users or []) if int(v or 0) > 0]
    if action_name in {"MessageActionChatJoinedByLink",
                       "MessageActionChatJoinedByRequest"}:
        sender = int(sender_id or 0)
        return [sender] if sender > 0 else []
    return []


def participant_update_is_join(prev_participant_name, new_participant_name):
    """True when an UpdateChannelParticipant means the user just joined.

    Covers approved join requests and invite joins even when the join
    service message update itself is missed. Promotions of an existing
    member (prev is already a member type) are not joins.
    """
    return (
        str(new_participant_name or "") in _PARTICIPANT_MEMBER_TYPES
        and str(prev_participant_name or "") in _PARTICIPANT_ABSENT_TYPES
    )


def join_message_is_recent(message_date, now, max_age_seconds):
    if message_date is None or now is None:
        return False
    try:
        age = (now - message_date).total_seconds()
    except Exception:
        return False
    return -300 <= age <= max_age_seconds


async def list_enabled_member_automation_settings(pool):
    if pool is None:
        return []
    rows = await pool.fetch("""
        select customer_id, chat_id, welcome_enabled, pin_enabled
        from salf1_member_automation_settings
        where enabled=true and (welcome_enabled=true or pin_enabled=true)
        order by customer_id, chat_id
    """)
    return [dict(r) for r in rows]


async def existing_member_automation_deliveries(
        pool, customer_id, chat_id, action_message_ids):
    """Set of (action_message_id, user_id, delivery_type) already recorded."""
    ids = [int(v) for v in (action_message_ids or []) if int(v or 0) > 0]
    if pool is None or not ids:
        return set()
    rows = await pool.fetch("""
        select action_message_id, user_id, delivery_type
        from salf1_member_automation_deliveries
        where customer_id=$1 and chat_id=$2
          and action_message_id = any($3::bigint[])
    """, int(customer_id), int(chat_id), ids)
    return {
        (int(r["action_message_id"]), int(r["user_id"]), str(r["delivery_type"]))
        for r in rows
    }


# Recovery window: only joins from the last few minutes are recovered.
# Older joins never get a late welcome (no backlog flood on enable/start).
MEMBER_RECONCILE_WINDOW_SECONDS = 5 * 60

# Synthetic delivery keys for joins recovered without a service message
# (admin log / participant update). The offsets keep them far away from
# real group message ids while staying inside bigint range.
ADMIN_LOG_ACTION_OFFSET = 9_000_000_000_000
PARTICIPANT_ACTION_OFFSET = 8_000_000_000_000

_ADMIN_LOG_JOIN_ACTIONS = frozenset({
    "ChannelAdminLogEventActionParticipantJoin",
    "ChannelAdminLogEventActionParticipantJoinByInvite",
    "ChannelAdminLogEventActionParticipantJoinByRequest",
})


def admin_log_join_user_id(action_name, event_user_id, participant_user_id=0):
    """Joining user id from one admin-log event; 0 for non-joins.

    For join / join-by-invite / approved join-request events the event
    user is the member who joined. For an invite event the event user is
    the inviter and the joined member is the participant.
    """
    if action_name in _ADMIN_LOG_JOIN_ACTIONS:
        return int(event_user_id or 0)
    if action_name == "ChannelAdminLogEventActionParticipantInvite":
        return int(participant_user_id or 0)
    return 0


async def recent_member_automation_delivery(
        pool, customer_id, chat_id, user_id, delivery_type, seconds=180,
        since=None):
    """True if this member already got this delivery for this join.

    The same join can surface through the service message, a participant
    update and the admin log; whichever path wins, the others must not
    welcome twice. With ``since`` (the join time) any delivery created
    at or after that join counts, however long ago the scan runs; a
    genuinely new join later still welcomes.
    """
    if pool is None:
        return False
    if since is not None:
        row = await pool.fetchval("""
            select true from salf1_member_automation_deliveries
            where customer_id=$1 and chat_id=$2 and user_id=$3
              and delivery_type=$4
              and status in ('pending','processing','sent')
              and created_at >= $5::timestamptz - interval '2 minutes'
            limit 1
        """, int(customer_id), int(chat_id), int(user_id), delivery_type,
            since)
        return bool(row)
    row = await pool.fetchval("""
        select true from salf1_member_automation_deliveries
        where customer_id=$1 and chat_id=$2 and user_id=$3
          and delivery_type=$4
          and status in ('pending','processing','sent')
          and created_at > now() - ($5 * interval '1 second')
        limit 1
    """, int(customer_id), int(chat_id), int(user_id), delivery_type,
        max(1, int(seconds)))
    return bool(row)
