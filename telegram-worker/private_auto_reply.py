"""Private-chat auto reply for SALF1, only while the owner is offline.

The owner pre-sets one custom text. When a private message arrives and
the account owner is confirmed offline, that exact text is sent once.
When the owner is online -- or the online state cannot be confirmed --
nothing is sent. Fail closed is the whole point of this module: an
auto reply must never land in a conversation the owner is present in.

Duck-typed on purpose (no Telethon import) so command parsing, the
online-state classification and the send decision can be unit-tested
without Telegram.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any

MAX_TEXT_LENGTH = 1000
COOLDOWN_CHOICES = (900, 1800, 3600, 10800, 43200, 86400)
DEFAULT_COOLDOWN_SECONDS = 3600
# A message seen later than this (restart catch-up) never gets a stale
# auto reply.
MAX_MESSAGE_AGE_SECONDS = 300

COMMANDS = {
    "پاسخ خودکار پیام خصوصی": ("status", None),
    "وضعیت پاسخ خودکار پیام خصوصی": ("status", None),
    "تنظیمات پاسخ خودکار پیام خصوصی": ("settings", None),
    "تنظیم متن پاسخ خودکار": ("set_text", None),
    "فعال کردن پاسخ خودکار پیام خصوصی": ("enable", None),
    "غیرفعال کردن پاسخ خودکار پیام خصوصی": ("disable", None),
    "فهرست استثنا": ("exception_list", None),
    "حذف داده پاسخ خودکار پیام خصوصی": ("delete_ask", None),
    "تأیید حذف داده پاسخ خودکار پیام خصوصی": ("delete_confirm", None),
    "پاسخ خودکار پیوی": ("status", None),
    "فعال کردن پاسخ خودکار پیوی": ("enable", None),
    "غیرفعال کردن پاسخ خودکار پیوی": ("disable", None),
}

_COOLDOWN_RE = re.compile(
    r"^فاصله پاسخ خودکار پیام خصوصی (15|30|60) دقیقه$"
    r"|^فاصله پاسخ خودکار پیام خصوصی (3|12|24) ساعت$"
)
_EXCEPTION_RE = re.compile(
    r"^(حذف )?استثنای پاسخ خودکار پیام خصوصی (@?[A-Za-z0-9_]{3,64}|\d{3,20})$"
)


def normalize_command(value: str) -> str:
    text = str(value or "").strip()
    text = text.replace("ي", "ی").replace("ك", "ک").replace("‌", " ")
    # Persian/Arabic digits in a command mean the same number.
    for fa, en in zip("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"):
        text = text.replace(fa, en)
    return re.sub(r"\s+", " ", text)


def parse_command(value: str) -> tuple[str, Any] | None:
    """Return (action, argument) for an exact official command, else None."""
    text = normalize_command(value).replace("پاسخ خودکار پیوی", "پاسخ خودکار پیام خصوصی")
    if text in COMMANDS:
        return COMMANDS[text]
    match = _COOLDOWN_RE.match(text)
    if match:
        if match.group(1):
            return ("cooldown", int(match.group(1)) * 60)
        return ("cooldown", int(match.group(2)) * 3600)
    match = _EXCEPTION_RE.match(text)
    if match:
        key = exception_key(match.group(2))
        if key:
            return ("exception_remove" if match.group(1) else "exception_add", key)
    return None


def exception_key(value: Any) -> str | None:
    """Normalize an exception entry: username without @, or numeric id."""
    raw = str(value or "").strip().lstrip("@").casefold()
    if raw.isdigit() and 3 <= len(raw) <= 20:
        return raw
    if re.fullmatch(r"[a-z0-9_]{3,64}", raw):
        return raw
    return None


def default_settings() -> dict[str, Any]:
    return {
        "enabled": False,
        "reply_text": "",
        "cooldown_seconds": DEFAULT_COOLDOWN_SECONDS,
    }


def validate_reply_text(value: str) -> str:
    """Return the exact text to store, or raise ValueError with the reason."""
    text = str(value or "").strip()
    if not text:
        raise ValueError("متن پاسخ خالی است.")
    if len(text) > MAX_TEXT_LENGTH:
        raise ValueError(
            f"متن پاسخ بلندتر از {MAX_TEXT_LENGTH} نویسه است.")
    return text


def render_reply_text(template: str, first_name: str | None) -> str:
    """Substitute {first_name}; a missing name never breaks the text."""
    name = str(first_name or "").strip()
    rendered = str(template or "").replace("{first_name}", name)
    # Collapse the double space a missing name can leave behind, without
    # touching the owner's own line breaks.
    rendered = re.sub(r"[ \t]{2,}", " ", rendered)
    return rendered.strip()


def cooldown_text(seconds: int) -> str:
    seconds = int(seconds or DEFAULT_COOLDOWN_SECONDS)
    if seconds > 3600 and seconds % 3600 == 0:
        return f"{seconds // 3600} ساعت"
    return f"{seconds // 60} دقیقه"


# ---------------------------------------------------------------------------
# Owner online state. Only a confirmed offline state may send.
# ---------------------------------------------------------------------------

def classify_owner_status(status: Any, now: datetime | None = None) -> str:
    """Classify a Telegram user-status object: online | offline | unknown.

    Duck-typed on the Telethon TL class name. UserStatusOnline is online
    only until its expiry. Offline / Recently / LastWeek / LastMonth /
    Empty mean the owner is not online now. Anything else is unknown,
    and unknown never sends.
    """
    if status is None:
        return "unknown"
    name = type(status).__name__
    if name == "UserStatusOnline":
        expires = getattr(status, "expires", None)
        if expires is None:
            return "online"
        try:
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            current = now or datetime.now(timezone.utc)
            if current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)
            return "online" if expires > current else "offline"
        except Exception:
            return "online"
    if name in {
        "UserStatusOffline",
        "UserStatusRecently",
        "UserStatusLastWeek",
        "UserStatusLastMonth",
        "UserStatusEmpty",
    }:
        return "offline"
    return "unknown"


def decide_reply(
    *,
    enabled: bool,
    reply_text: str,
    owner_state: str,
    is_private: bool,
    is_outgoing: bool,
    sender_is_bot: bool,
    sender_is_self: bool,
    sender_deleted: bool,
    is_exception: bool,
    message_age_seconds: float | None,
) -> tuple[bool, str]:
    """Pure send decision. Returns (send, reason). Never sends online."""
    if not enabled:
        return False, "disabled"
    if not str(reply_text or "").strip():
        return False, "no_text"
    if not is_private or is_outgoing:
        return False, "not_private_incoming"
    if sender_is_self:
        return False, "self"
    if sender_is_bot:
        return False, "bot"
    if sender_deleted:
        return False, "deleted"
    if is_exception:
        return False, "exception"
    if message_age_seconds is not None and message_age_seconds > MAX_MESSAGE_AGE_SECONDS:
        return False, "stale"
    if owner_state == "online":
        return False, "owner_online"
    if owner_state != "offline":
        return False, "owner_state_unknown"
    return True, "offline"


def log_event(event: str, customer_id: Any, peer_id: Any = 0,
              message_id: Any = 0, **extra: Any) -> dict[str, Any]:
    """Log record without any message text, ever."""
    return {
        "type": f"private_auto_reply.{event}",
        "customer": str(customer_id),
        "peer_id": int(peer_id or 0),
        "message_id": int(message_id or 0),
        **extra,
    }


def status_text(settings: dict[str, Any], stats: dict[str, Any] | None = None,
                owner_state: str = "unknown") -> str:
    stats = stats or {}
    enabled = bool(settings.get("enabled"))
    text = str(settings.get("reply_text") or "").strip()
    cooldown = cooldown_text(int(settings.get("cooldown_seconds")
                                 or DEFAULT_COOLDOWN_SECONDS))
    owner_line = {
        "online": "آنلاین هستید و پاسخ خودکار اکنون ارسال نمی‌شود.",
        "offline": "آفلاین هستید و پاسخ خودکار آماده ارسال است.",
    }.get(owner_state,
          "وضعیت آنلاین بودن روشن نیست و پاسخ خودکار ارسال نمی‌شود.")
    lines = [
        "<b>پاسخ خودکار پیام خصوصی</b>",
        "",
        "فقط وقتی آفلاین باشید به پیام خصوصی تازه پاسخ داده می‌شود.",
        "وقتی آنلاین باشید هیچ پاسخی ارسال نمی‌شود.",
        "",
        f"وضعیت | {'روشن' if enabled else 'خاموش'}",
        f"متن پاسخ | {html.escape(text) if text else 'تنظیم نشده است'}",
        f"فاصله پاسخ دوباره | {cooldown}",
        f"پاسخ امروز | {int(stats.get('sent_today') or 0)}",
        f"توقف به علت آنلاین بودن امروز | {int(stats.get('skipped_online_today') or 0)}",
        "",
        owner_line,
    ]
    if not text:
        lines.extend(["", "برای تنظیم متن بنویسید.", "تنظیم متن پاسخ خودکار"])
    elif not enabled:
        lines.extend(["", "برای روشن کردن بنویسید.",
                      "فعال کردن پاسخ خودکار پیام خصوصی"])
    return "\n".join(lines)


def settings_text(settings: dict[str, Any],
                  exceptions: list[str] | None = None) -> str:
    enabled = bool(settings.get("enabled"))
    text = str(settings.get("reply_text") or "").strip()
    cooldown = cooldown_text(int(settings.get("cooldown_seconds")
                                 or DEFAULT_COOLDOWN_SECONDS))
    exception_line = "، ".join(exceptions or []) or "خالی"
    return (
        "<b>تنظیمات پاسخ خودکار پیام خصوصی</b>\n\n"
        f"وضعیت | {'روشن' if enabled else 'خاموش'}\n"
        f"متن پاسخ | {html.escape(text) if text else 'تنظیم نشده است'}\n"
        f"فاصله پاسخ دوباره | {cooldown}\n"
        "ارسال هنگام آنلاین بودن | هرگز\n"
        "پاسخ به ربات‌ها | خاموش\n"
        "پاسخ در گروه و کانال | خاموش\n"
        f"فهرست استثنا | {html.escape(exception_line)}\n\n"
        "دستورها را همین جا در پیام‌های ذخیره‌شده بنویسید.\n"
        "تنظیم متن پاسخ خودکار\n"
        "فعال کردن پاسخ خودکار پیام خصوصی\n"
        "غیرفعال کردن پاسخ خودکار پیام خصوصی\n"
        "فاصله پاسخ خودکار پیام خصوصی 60 دقیقه\n"
        "استثنای پاسخ خودکار پیام خصوصی @username\n"
        "حذف استثنای پاسخ خودکار پیام خصوصی @username\n"
        "وضعیت پاسخ خودکار پیام خصوصی"
    )


# ---------------------------------------------------------------------------
# Persistence: settings, exceptions, and one activity ledger that gives
# exactly-once delivery, the per-person cooldown, manual-reply stand
# down and statistics. Separate from every other feature's queue.
# ---------------------------------------------------------------------------

async def init_private_auto_reply_tables(pool: Any) -> None:
    if pool is None:
        return
    await pool.execute("""
        create table if not exists salf1_private_auto_reply_settings (
            customer_id bigint primary key,
            enabled boolean not null default false,
            reply_text text not null default '',
            cooldown_seconds integer not null default 3600
                check (cooldown_seconds in (900,1800,3600,10800,43200,86400)),
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now()
        );

        create table if not exists salf1_private_auto_reply_exceptions (
            customer_id bigint not null,
            exception_key text not null,
            created_at timestamptz not null default now(),
            primary key (customer_id, exception_key)
        );

        create table if not exists salf1_private_auto_reply_activity (
            customer_id bigint not null,
            peer_id bigint not null,
            message_id bigint not null,
            kind text not null check (kind in ('auto','manual')),
            status text not null default 'claimed'
                check (status in ('claimed','sent','failed','skipped')),
            reason text,
            sent_message_id bigint,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            primary key (customer_id, peer_id, message_id, kind)
        );

        create index if not exists idx_salf1_par_activity_peer
            on salf1_private_auto_reply_activity
            (customer_id, peer_id, created_at desc);
    """)
    await pool.execute(
        "delete from salf1_private_auto_reply_activity "
        "where updated_at < now() - interval '30 days'"
    )


async def get_settings(pool: Any, customer_id: int) -> dict[str, Any]:
    settings = default_settings()
    if pool is None:
        return settings
    row = await pool.fetchrow(
        "select enabled, reply_text, cooldown_seconds "
        "from salf1_private_auto_reply_settings where customer_id=$1",
        int(customer_id),
    )
    if row:
        settings.update(dict(row))
    if int(settings.get("cooldown_seconds") or 0) not in COOLDOWN_CHOICES:
        settings["cooldown_seconds"] = DEFAULT_COOLDOWN_SECONDS
    return settings


async def save_settings(pool: Any, customer_id: int,
                        settings: dict[str, Any]) -> dict[str, Any]:
    if pool is None:
        raise RuntimeError("پایگاه داده در دسترس نیست.")
    normalized = default_settings()
    normalized.update(settings or {})
    normalized["reply_text"] = str(normalized.get("reply_text") or "")[:MAX_TEXT_LENGTH]
    if int(normalized.get("cooldown_seconds") or 0) not in COOLDOWN_CHOICES:
        normalized["cooldown_seconds"] = DEFAULT_COOLDOWN_SECONDS
    if normalized["enabled"] and not normalized["reply_text"].strip():
        normalized["enabled"] = False
    await pool.execute("""
        insert into salf1_private_auto_reply_settings
            (customer_id, enabled, reply_text, cooldown_seconds, updated_at)
        values ($1,$2,$3,$4,now())
        on conflict (customer_id) do update set
            enabled=excluded.enabled, reply_text=excluded.reply_text,
            cooldown_seconds=excluded.cooldown_seconds, updated_at=now()
    """, int(customer_id), bool(normalized["enabled"]),
        normalized["reply_text"], int(normalized["cooldown_seconds"]))
    return normalized


async def list_exceptions(pool: Any, customer_id: int) -> list[str]:
    if pool is None:
        return []
    rows = await pool.fetch(
        "select exception_key from salf1_private_auto_reply_exceptions "
        "where customer_id=$1 order by exception_key",
        int(customer_id),
    )
    return [str(row["exception_key"]) for row in rows]


async def add_exception(pool: Any, customer_id: int, key: str) -> bool:
    normalized = exception_key(key)
    if pool is None or not normalized:
        return False
    row = await pool.fetchval("""
        insert into salf1_private_auto_reply_exceptions
            (customer_id, exception_key) values ($1,$2)
        on conflict do nothing returning true
    """, int(customer_id), normalized)
    return bool(row)


async def remove_exception(pool: Any, customer_id: int, key: str) -> bool:
    normalized = exception_key(key)
    if pool is None or not normalized:
        return False
    result = await pool.execute(
        "delete from salf1_private_auto_reply_exceptions "
        "where customer_id=$1 and exception_key=$2",
        int(customer_id), normalized)
    return str(result).endswith(" 1")


async def is_exception(pool: Any, customer_id: int, peer_id: int,
                       username: str | None) -> bool:
    if pool is None:
        return False
    keys = [str(int(peer_id))]
    normalized = exception_key(username or "")
    if normalized and not normalized.isdigit():
        keys.append(normalized)
    row = await pool.fetchval(
        "select true from salf1_private_auto_reply_exceptions "
        "where customer_id=$1 and exception_key = any($2::text[]) limit 1",
        int(customer_id), keys)
    return bool(row)


async def delete_data(pool: Any, customer_id: int) -> None:
    if pool is None:
        return
    await pool.execute(
        "delete from salf1_private_auto_reply_activity where customer_id=$1",
        int(customer_id))
    await pool.execute(
        "delete from salf1_private_auto_reply_exceptions where customer_id=$1",
        int(customer_id))
    await pool.execute(
        "delete from salf1_private_auto_reply_settings where customer_id=$1",
        int(customer_id))


async def record_manual(pool: Any, customer_id: int, peer_id: int,
                        message_id: int) -> None:
    """Owner replied by hand: auto reply stands down for this person."""
    if pool is None or not peer_id or not message_id:
        return
    await pool.execute("""
        insert into salf1_private_auto_reply_activity
            (customer_id, peer_id, message_id, kind, status)
        values ($1,$2,$3,'manual','sent')
        on conflict do nothing
    """, int(customer_id), int(peer_id), int(message_id))


async def record_skipped(pool: Any, customer_id: int, peer_id: int,
                         message_id: int, reason: str) -> None:
    if pool is None or not peer_id or not message_id:
        return
    await pool.execute("""
        insert into salf1_private_auto_reply_activity
            (customer_id, peer_id, message_id, kind, status, reason)
        values ($1,$2,$3,'auto','skipped',$4)
        on conflict do nothing
    """, int(customer_id), int(peer_id), int(message_id), str(reason)[:64])


async def claim_reply(pool: Any, customer_id: int, peer_id: int,
                      message_id: int, cooldown_seconds: int) -> tuple[bool, str]:
    """Atomically claim one auto reply.

    Exactly once per incoming message, at most one auto reply per person
    inside the cooldown, and no auto reply inside the cooldown after the
    owner's own manual reply to that person. Concurrent messages from
    the same person serialize on an advisory lock, so a burst still
    produces a single reply.
    """
    if pool is None:
        return False, "no_database"
    cooldown = int(cooldown_seconds or DEFAULT_COOLDOWN_SECONDS)
    async with pool.acquire() as conn:
        async with conn.transaction():
            # Telegram ids exceed int4, so lock on one hashed bigint key.
            await conn.execute(
                "select pg_advisory_xact_lock(hashtextextended($1, 0))",
                f"{int(customer_id)}:{int(peer_id)}")
            existing = await conn.fetchval("""
                select status from salf1_private_auto_reply_activity
                where customer_id=$1 and peer_id=$2 and message_id=$3
                  and kind='auto'
            """, int(customer_id), int(peer_id), int(message_id))
            if existing:
                return False, "duplicate"
            recent = await conn.fetchval("""
                select kind from salf1_private_auto_reply_activity
                where customer_id=$1 and peer_id=$2
                  and created_at > now() - ($3 * interval '1 second')
                  and ((kind='auto' and status in ('claimed','sent'))
                       or kind='manual')
                order by created_at desc limit 1
            """, int(customer_id), int(peer_id), cooldown)
            if recent:
                await conn.execute("""
                    insert into salf1_private_auto_reply_activity
                        (customer_id, peer_id, message_id, kind, status, reason)
                    values ($1,$2,$3,'auto','skipped',$4)
                    on conflict do nothing
                """, int(customer_id), int(peer_id), int(message_id),
                    "cooldown" if recent == "auto" else "manual_recent")
                return False, "cooldown" if recent == "auto" else "manual_recent"
            await conn.execute("""
                insert into salf1_private_auto_reply_activity
                    (customer_id, peer_id, message_id, kind, status)
                values ($1,$2,$3,'auto','claimed')
            """, int(customer_id), int(peer_id), int(message_id))
            return True, "claimed"


async def has_recent_manual(pool: Any, customer_id: int, peer_id: int,
                            cooldown_seconds: int) -> bool:
    if pool is None:
        return False
    row = await pool.fetchval("""
        select true from salf1_private_auto_reply_activity
        where customer_id=$1 and peer_id=$2 and kind='manual'
          and created_at > now() - ($3 * interval '1 second')
        limit 1
    """, int(customer_id), int(peer_id),
        int(cooldown_seconds or DEFAULT_COOLDOWN_SECONDS))
    return bool(row)


async def mark_sent(pool: Any, customer_id: int, peer_id: int,
                    message_id: int, sent_message_id: int) -> None:
    await pool.execute("""
        update salf1_private_auto_reply_activity
        set status='sent', sent_message_id=$4, reason=null, updated_at=now()
        where customer_id=$1 and peer_id=$2 and message_id=$3 and kind='auto'
    """, int(customer_id), int(peer_id), int(message_id),
        int(sent_message_id or 0) or None)


async def mark_failed(pool: Any, customer_id: int, peer_id: int,
                      message_id: int, reason: str,
                      status: str = "failed") -> None:
    if status not in {"failed", "skipped"}:
        status = "failed"
    await pool.execute("""
        update salf1_private_auto_reply_activity
        set status=$4, reason=$5, updated_at=now()
        where customer_id=$1 and peer_id=$2 and message_id=$3
          and kind='auto' and status <> 'sent'
    """, int(customer_id), int(peer_id), int(message_id), status,
        str(reason)[:64])


async def stats(pool: Any, customer_id: int) -> dict[str, int]:
    if pool is None:
        return {"sent_today": 0, "skipped_online_today": 0}
    row = await pool.fetchrow("""
        select
          count(*) filter (
            where kind='auto' and status='sent'
              and (updated_at at time zone 'Asia/Tehran')::date
                  = (now() at time zone 'Asia/Tehran')::date
          ) as sent_today,
          count(*) filter (
            where kind='auto' and status='skipped'
              and reason in ('owner_online','owner_state_unknown')
              and (created_at at time zone 'Asia/Tehran')::date
                  = (now() at time zone 'Asia/Tehran')::date
          ) as skipped_online_today
        from salf1_private_auto_reply_activity where customer_id=$1
    """, int(customer_id))
    if not row:
        return {"sent_today": 0, "skipped_online_today": 0}
    return {
        "sent_today": int(row["sent_today"] or 0),
        "skipped_online_today": int(row["skipped_online_today"] or 0),
    }
