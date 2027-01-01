"""Automatic saving of timed / view-once media for SALF1.

When a timed (ttl) or view-once photo, video, voice note, video note or
document reaches a connected account that enabled this feature, the media
is downloaded immediately -- before the account owner opens it -- and a
normal copy is sent to that same account's Saved Messages. Nothing is
ever sent to another person, group or channel, and the temporary file on
the server is deleted after a successful send.

The module is duck-typed on purpose: it never imports Telethon, so the
detection / caption / command logic can be unit-tested without it.
"""

from __future__ import annotations

import html
import re
from typing import Any

MEDIA_KINDS = frozenset({"photo", "video", "voice", "video_note", "document"})
SCOPES = frozenset({"all", "private"})

# Official command names; each name says exactly what it does. Commands are
# only answered inside the account's own Saved Messages.
COMMANDS = {
    "ذخیره رسانه تایم دار": "status",
    "وضعیت ذخیره رسانه تایم دار": "status",
    "تنظیمات ذخیره رسانه تایم دار": "settings",
    "فعال کردن ذخیره رسانه تایم دار": "enable",
    "غیرفعال کردن ذخیره رسانه تایم دار": "disable",
    "دامنه ذخیره رسانه تایم دار همه گفتگوها": "scope_all",
    "دامنه ذخیره رسانه تایم دار فقط گفتگوهای خصوصی": "scope_private",
    "حذف داده ذخیره رسانه تایم دار": "delete_ask",
    "تأیید حذف داده ذخیره رسانه تایم دار": "delete_confirm",
    "رسانه زمان دار": "status",
    "رسانه زمان‌دار": "status",
    "رسانه زمان دار روشن": "enable",
    "رسانه زمان‌دار روشن": "enable",
    "رسانه زمان دار خاموش": "disable",
    "رسانه زمان‌دار خاموش": "disable",
    "رسانه زمان دار وضعیت": "status",
    "رسانه زمان‌دار وضعیت": "status",
}


def log_event(event: str, customer_id: Any, chat_id: Any = 0,
              message_id: Any = 0, **extra: Any) -> dict[str, Any]:
    """Build one timed-media log record.

    The first argument is named ``event`` on purpose: callers pass the
    media kind as ``kind=...`` and a parameter also named ``kind`` made
    every received/sent log raise TypeError -- after the copy had already
    been delivered, so the job was retried and saved again and again.
    """
    return {
        "type": f"timed_media.{event}",
        "customer": str(customer_id),
        "chat_id": int(chat_id or 0),
        "message_id": int(message_id or 0),
        **extra,
    }


def normalize_command(value: str) -> str:
    text = str(value or "").strip()
    text = text.replace("ي", "ی").replace("ك", "ک").replace("‌", " ")
    text = re.sub(r"\s+", " ", text)
    return text


def parse_command(value: str) -> str | None:
    """Return the action for an exact official command, else None."""
    return COMMANDS.get(normalize_command(value))


def default_timed_media_settings() -> dict[str, Any]:
    return {
        "enabled": False,
        "scope": "all",
        "include_own": False,
        "error_notify": True,
    }


def _attr(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _document_kind(document: Any) -> str:
    mime = str(_attr(document, "mime_type", "") or "").lower()
    for attribute in _attr(document, "attributes", None) or []:
        name = type(attribute).__name__
        if name == "DocumentAttributeAudio" and _attr(attribute, "voice"):
            return "voice"
        if name == "DocumentAttributeVideo" and _attr(attribute, "round_message"):
            return "video_note"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "voice"
    return "document"


def detect_timed_media(message: Any) -> dict[str, Any] | None:
    """Return {kind, ttl_seconds} for timed/view-once media, else None.

    Telethon exposes the self-destruct timer as ``ttl_seconds`` on
    MessageMediaPhoto / MessageMediaDocument. Normal media has no timer
    (None or 0) and never enters this path.
    """
    media = _attr(message, "media")
    if media is None:
        return None
    ttl = _attr(media, "ttl_seconds")
    try:
        ttl = int(ttl) if ttl is not None else 0
    except (TypeError, ValueError):
        ttl = 0
    if ttl <= 0:
        return None

    media_name = type(media).__name__
    if media_name == "MessageMediaPhoto" or _attr(media, "photo") is not None:
        kind = "photo"
    else:
        document = _attr(media, "document")
        if document is None:
            return None
        kind = _document_kind(document)
    return {"kind": kind, "ttl_seconds": ttl}


def scope_allows(scope: str, chat_type: str) -> bool:
    """chat_type: private | group | channel | saved | other."""
    if chat_type == "saved":
        return False
    if scope == "private":
        return chat_type == "private"
    return chat_type in {"private", "group", "channel"}


def sender_html(sender: Any) -> str:
    """Username stays @username; otherwise the account name is profile-linked.

    Never a bare generic word: with no name at all the numeric id is linked.
    """
    sender_id = _attr(sender, "id")
    username = str(_attr(sender, "username", "") or "").strip().lstrip("@")
    if username:
        return html.escape(f"@{username}")
    first = str(_attr(sender, "first_name", "") or "").strip()
    last = str(_attr(sender, "last_name", "") or "").strip()
    title = str(_attr(sender, "title", "") or "").strip()
    display = " ".join(part for part in (first, last) if part).strip() or title
    if not display:
        display = str(sender_id or "").strip()
    if not display:
        display = "فرستنده"
    ref = str(_attr(sender, "mention_ref", "") or _attr(sender, "ref", "") or "").strip()
    if ref and re.fullmatch(r"[A-Za-z0-9._-]+", ref):
        href = f"tg://user?ref={ref}"
    elif sender_id and str(sender_id).lstrip("-").isdigit() and int(sender_id) > 0:
        href = f"tg://user?id={int(sender_id)}"
    else:
        return html.escape(display)
    return f'<a href="{href}">{html.escape(display)}</a>'


def ttl_text(ttl_seconds: int) -> str:
    ttl = max(0, int(ttl_seconds or 0))
    if ttl and ttl % 60 == 0:
        return f"{ttl // 60} دقیقه"
    return f"{ttl} ثانیه"


def build_caption(job: dict[str, Any], received_time: str) -> str:
    """Metadata caption under the saved copy. Dot-only, Latin digits."""
    sender = {
        "id": job.get("sender_id"),
        "username": job.get("sender_username"),
        "first_name": job.get("sender_name"),
        "mention_ref": job.get("sender_ref"),
    }
    lines = [
        "رسانه تایم‌دار ذخیره شد.",
        f"فرستنده | {sender_html(sender)}",
    ]
    chat_title = str(job.get("chat_title") or "").strip()
    if chat_title:
        lines.append(f"گفتگو | {html.escape(chat_title)}")
    if received_time:
        lines.append(f"زمان دریافت | {html.escape(received_time)}")
    lines.append(f"زمان رسانه | {ttl_text(int(job.get('ttl_seconds') or 0))}")
    caption = "\n".join(lines)
    original = str(job.get("original_caption") or "").strip()
    if original and len(caption) + len(original) + 2 <= 950:
        caption = caption + "\n\n" + html.escape(original)
    return caption


def status_text(settings: dict[str, Any], stats: dict[str, Any] | None = None) -> str:
    stats = stats or {}
    enabled = bool(settings.get("enabled"))
    scope = "همه گفتگوها" if settings.get("scope") != "private" else "فقط گفتگوهای خصوصی"
    if not enabled:
        return (
            "<b>ذخیره رسانه تایم‌دار</b>\n\n"
            "این قابلیت اکنون خاموش است.\n\n"
            "وضعیت | خاموش\n"
            "مقصد | پیام‌های ذخیره‌شده\n"
            f"دامنه | {scope}\n\n"
            "برای روشن کردن بنویسید.\n"
            "فعال کردن ذخیره رسانه تایم‌دار"
        )
    return (
        "<b>ذخیره رسانه تایم‌دار</b>\n\n"
        "رسانه تایم‌دار پس از رسیدن به صورت خودکار در پیام‌های ذخیره‌شده نگه داشته می‌شود.\n\n"
        "وضعیت | روشن\n"
        "مقصد | پیام‌های ذخیره‌شده\n"
        f"دامنه | {scope}\n"
        f"ذخیره موفق امروز | {int(stats.get('sent_today') or 0)}\n"
        f"در حال انجام | {int(stats.get('in_progress') or 0)}"
    )


def settings_text(settings: dict[str, Any]) -> str:
    enabled = bool(settings.get("enabled"))
    scope = "همه گفتگوها" if settings.get("scope") != "private" else "فقط گفتگوهای خصوصی"
    return (
        "<b>تنظیمات ذخیره رسانه تایم‌دار</b>\n\n"
        f"وضعیت | {'روشن' if enabled else 'خاموش'}\n"
        "مقصد | پیام‌های ذخیره‌شده\n"
        f"دامنه | {scope}\n"
        "عکس و فیلم و پیام صوتی و پیام ویدیویی تایم‌دار | روشن\n"
        "رسانه ارسالی خود حساب | خاموش\n\n"
        "دستورها را همین جا در پیام‌های ذخیره‌شده بنویسید.\n"
        "فعال کردن ذخیره رسانه تایم‌دار\n"
        "غیرفعال کردن ذخیره رسانه تایم‌دار\n"
        "دامنه ذخیره رسانه تایم‌دار همه گفتگوها\n"
        "دامنه ذخیره رسانه تایم‌دار فقط گفتگوهای خصوصی\n"
        "وضعیت ذخیره رسانه تایم‌دار"
    )


# ---------------------------------------------------------------------------
# Persistence: per-account settings + a durable, deduplicated job queue.
# Separate from the welcome outbox so neither feature can block the other.
# ---------------------------------------------------------------------------

async def init_timed_media_tables(pool: Any) -> None:
    if pool is None:
        return
    await pool.execute("""
        create table if not exists salf1_timed_media_settings (
            customer_id bigint primary key,
            enabled boolean not null default false,
            scope text not null default 'all' check (scope in ('all','private')),
            include_own boolean not null default false,
            error_notify boolean not null default true,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now()
        );

        create table if not exists salf1_timed_media_jobs (
            customer_id bigint not null,
            chat_id bigint not null,
            message_id bigint not null,
            sender_id bigint,
            sender_username text,
            sender_name text,
            sender_ref text,
            chat_title text not null default '',
            chat_type text not null default 'private',
            media_kind text not null,
            ttl_seconds integer not null default 0,
            grouped_id bigint,
            original_caption text,
            status text not null default 'pending'
                check (status in ('pending','processing','sent','failed')),
            attempts integer not null default 0,
            next_attempt_at timestamptz not null default now(),
            local_path text,
            sent_message_id bigint,
            last_error text,
            received_at timestamptz not null default now(),
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            primary key (customer_id, chat_id, message_id)
        );

        create index if not exists idx_salf1_timed_media_due
            on salf1_timed_media_jobs (status, next_attempt_at);
    """)
    # Statistics are kept 30 days; saved copies in Saved Messages are the
    # account owner's own messages and are never touched here.
    await pool.execute(
        "delete from salf1_timed_media_jobs "
        "where status in ('sent','failed') and updated_at < now() - interval '30 days'"
    )


async def get_timed_media_settings(pool: Any, customer_id: int) -> dict[str, Any]:
    settings = default_timed_media_settings()
    if pool is None:
        return settings
    row = await pool.fetchrow(
        "select enabled, scope, include_own, error_notify "
        "from salf1_timed_media_settings where customer_id=$1",
        int(customer_id),
    )
    if row:
        settings.update(dict(row))
    return settings


async def save_timed_media_settings(
    pool: Any, customer_id: int, settings: dict[str, Any]
) -> dict[str, Any]:
    if pool is None:
        raise RuntimeError("پایگاه داده در دسترس نیست.")
    normalized = default_timed_media_settings()
    normalized.update(settings or {})
    if normalized["scope"] not in SCOPES:
        normalized["scope"] = "all"
    await pool.execute("""
        insert into salf1_timed_media_settings
            (customer_id, enabled, scope, include_own, error_notify, updated_at)
        values ($1,$2,$3,$4,$5,now())
        on conflict (customer_id) do update set
            enabled=excluded.enabled, scope=excluded.scope,
            include_own=excluded.include_own,
            error_notify=excluded.error_notify, updated_at=now()
    """,
        int(customer_id), bool(normalized["enabled"]), normalized["scope"],
        bool(normalized["include_own"]), bool(normalized["error_notify"]),
    )
    return normalized


async def delete_timed_media_data(pool: Any, customer_id: int) -> None:
    """Delete only this feature's settings/queue/stats for one account."""
    if pool is None:
        return
    await pool.execute(
        "delete from salf1_timed_media_jobs where customer_id=$1", int(customer_id))
    await pool.execute(
        "delete from salf1_timed_media_settings where customer_id=$1", int(customer_id))


async def enqueue_timed_media_job(pool: Any, job: dict[str, Any]) -> bool:
    """Persist one job exactly once per message; True when newly queued."""
    if pool is None:
        return False
    if job.get("media_kind") not in MEDIA_KINDS:
        return False
    row = await pool.fetchval("""
        insert into salf1_timed_media_jobs (
            customer_id, chat_id, message_id, sender_id, sender_username,
            sender_name, sender_ref, chat_title, chat_type, media_kind,
            ttl_seconds, grouped_id, original_caption, status,
            next_attempt_at, received_at, updated_at
        ) values ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,'pending',now(),now(),now())
        on conflict do nothing returning true
    """,
        int(job["customer_id"]), int(job["chat_id"]), int(job["message_id"]),
        int(job["sender_id"]) if job.get("sender_id") else None,
        (str(job["sender_username"])[:64] if job.get("sender_username") else None),
        (str(job["sender_name"])[:128] if job.get("sender_name") else None),
        (str(job["sender_ref"])[:128] if job.get("sender_ref") else None),
        str(job.get("chat_title") or "")[:255],
        str(job.get("chat_type") or "private"),
        job["media_kind"], int(job.get("ttl_seconds") or 0),
        int(job["grouped_id"]) if job.get("grouped_id") else None,
        (str(job["original_caption"])[:2000] if job.get("original_caption") else None),
    )
    return bool(row)


async def claim_timed_media_job(pool: Any, customer_id: int, chat_id: int,
                                message_id: int) -> dict[str, Any] | None:
    """Atomically claim one specific job (the immediate live path)."""
    if pool is None:
        return None
    row = await pool.fetchrow("""
        update salf1_timed_media_jobs
        set status='processing', attempts=attempts+1, updated_at=now()
        where customer_id=$1 and chat_id=$2 and message_id=$3
          and (status='pending'
               or (status='processing' and updated_at < now() - interval '2 minutes'))
        returning *
    """, int(customer_id), int(chat_id), int(message_id))
    return dict(row) if row else None


async def claim_due_timed_media_jobs(pool: Any, limit: int = 10) -> list[dict[str, Any]]:
    """Claim due jobs, recovering stale processing rows after a restart."""
    if pool is None:
        return []
    rows = await pool.fetch("""
        update salf1_timed_media_jobs j
        set status='processing', attempts=j.attempts+1, updated_at=now()
        where (j.customer_id, j.chat_id, j.message_id) in (
            select customer_id, chat_id, message_id
            from salf1_timed_media_jobs
            where (status='pending' and next_attempt_at <= now())
               or (status='processing' and updated_at < now() - interval '2 minutes')
            order by next_attempt_at, created_at
            limit $1
            for update skip locked
        )
        returning j.*
    """, int(limit))
    return [dict(r) for r in rows]


async def mark_timed_media_sent(pool: Any, job: dict[str, Any],
                                sent_message_id: int) -> None:
    await pool.execute("""
        update salf1_timed_media_jobs
        set status='sent', sent_message_id=$4, last_error=null,
            local_path=null, original_caption=null, updated_at=now()
        where customer_id=$1 and chat_id=$2 and message_id=$3
    """, int(job["customer_id"]), int(job["chat_id"]), int(job["message_id"]),
        int(sent_message_id or 0) or None)


async def mark_timed_media_retry(pool: Any, job: dict[str, Any], error: str,
                                 delay_seconds: int, local_path: str | None = None,
                                 max_attempts: int = 5) -> str:
    status = "failed" if int(job.get("attempts") or 0) >= max_attempts else "pending"
    await pool.execute("""
        update salf1_timed_media_jobs
        set status=$4, last_error=$5, local_path=$6,
            next_attempt_at=now() + ($7 * interval '1 second'), updated_at=now()
        where customer_id=$1 and chat_id=$2 and message_id=$3
          and status <> 'sent'
    """, int(job["customer_id"]), int(job["chat_id"]), int(job["message_id"]),
        status, str(error)[:1000], local_path, max(1, int(delay_seconds)))
    return status


async def timed_media_stats(pool: Any, customer_id: int) -> dict[str, int]:
    if pool is None:
        return {"sent_today": 0, "in_progress": 0}
    row = await pool.fetchrow("""
        select
          count(*) filter (
            where status='sent'
              and (updated_at at time zone 'Asia/Tehran')::date
                  = (now() at time zone 'Asia/Tehran')::date
          ) as sent_today,
          count(*) filter (where status in ('pending','processing')) as in_progress
        from salf1_timed_media_jobs where customer_id=$1
    """, int(customer_id))
    if not row:
        return {"sent_today": 0, "in_progress": 0}
    return {"sent_today": int(row["sent_today"] or 0),
            "in_progress": int(row["in_progress"] or 0)}
