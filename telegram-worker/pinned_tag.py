"""Pinned-message reply tagging for SALF1.

Two related flows share one persistent, anti-spam queue per account/group:

* a bounded campaign that tags a configured number of members who are
  online at selection time; and
* ongoing tagging of every future valid new joiner while that mode is on.

Every tag is a reply to the configured pinned/target message.  The text is
owner-configured (there is deliberately no default campaign text), and no
tag is sent until both the message link and the text have been set.

Duplicate exclusion is scoped to one target message: renewing a campaign
for the same pin never retags its members, while a genuinely new pin makes
previously tagged members eligible again.  Switching back to an old pin
restores that pin's exclusion history.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

MIN_INTERVAL_SECONDS = 120
DEFAULT_INTERVAL_SECONDS = 120
DEFAULT_TARGET_COUNT = 50
MAX_TARGET_COUNT = 500
MAX_TEXT_LENGTH = 3500
WAITING_RECHECK_SECONDS = 60
# Telegram hides exact last-seen/online status for many members.  A member
# who sent a message in this group within this window is demonstrably
# active now, even when their status object only says "recently".
RECENT_ACTIVITY_SECONDS = 300

CAMPAIGN_OFF = "off"
CAMPAIGN_RUNNING = "running"
CAMPAIGN_WAITING_ONLINE = "waiting_online"
CAMPAIGN_PAUSED_ERROR = "paused_error"
CAMPAIGN_COMPLETED = "completed"
CAMPAIGN_STOPPED = "stopped"

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_digits(value: Any) -> str:
    return str(value or "").translate(_DIGITS)


def parse_target_count(value: Any) -> int:
    text = normalize_digits(value).strip()
    if not re.fullmatch(r"\d+", text):
        raise ValueError("تعداد نفرات باید یک عدد درست باشد. نمونه: 50")
    count = int(text)
    if count < 1 or count > MAX_TARGET_COUNT:
        raise ValueError(f"تعداد نفرات باید بین 1 تا {MAX_TARGET_COUNT} باشد.")
    return count


def parse_interval_seconds(value: Any) -> int:
    """Parse minutes (default), seconds, or m:ss; enforce the 2-minute floor."""
    text = normalize_digits(value).strip().replace("٬", "").replace(",", ".")
    seconds: float | None = None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:ثانیه|ثانيه|sec|seconds?|s)?", text, re.I)
    minute_match = re.fullmatch(
        r"(\d+(?:\.\d+)?)\s*(?:دقیقه|دقيقه|min|minutes?|m)", text, re.I)
    colon_match = re.fullmatch(r"(\d+):([0-5]\d)", text)
    if colon_match:
        seconds = int(colon_match.group(1)) * 60 + int(colon_match.group(2))
    elif minute_match:
        seconds = float(minute_match.group(1)) * 60
    elif match:
        number = float(match.group(1))
        # A bare number is minutes in the panel (the owner asked for
        # «هر ۲ دقیقه»); an explicit seconds suffix stays seconds.
        if re.search(r"(?:ثانیه|ثانيه|sec|seconds?|s)$", text, re.I):
            seconds = number
        else:
            seconds = number * 60
    if seconds is None:
        raise ValueError("فاصله باید مثل 2 یا 2 دقیقه یا 120 ثانیه باشد.")
    result = int(round(seconds))
    if result < MIN_INTERVAL_SECONDS:
        raise ValueError("فاصله تگ‌ها حداقل 2 دقیقه است تا اسپم نشود.")
    if result > 24 * 60 * 60:
        raise ValueError("فاصله تگ‌ها حداکثر 24 ساعت است.")
    return result


def validate_tag_text(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError("متن تگ هنوز تنظیم نشده است.")
    if len(text) > MAX_TEXT_LENGTH:
        raise ValueError(f"متن تگ حداکثر {MAX_TEXT_LENGTH} کاراکتر است.")
    return text


def parse_pinned_link(value: Any) -> dict[str, Any]:
    """Parse a Telegram message link.

    Returns {url, message_id, username, internal_chat_id}.  Exactly one of
    username / internal_chat_id is set.  Raises ValueError with a clear
    Persian message for anything that is not a message link.
    """
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("لینک پیام پین‌شده هنوز تنظیم نشده است.")
    candidate = raw if "://" in raw else "https://" + raw
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower()
    if host not in {"t.me", "telegram.me", "www.t.me", "www.telegram.me"}:
        raise ValueError("لینک پیام تلگرام درست نیست. نمونه: https://t.me/group/123")
    parts = [part for part in parsed.path.split("/") if part]
    # Thread/topic links carry an extra numeric segment before the message.
    if len(parts) == 3 and parts[0] != "c" and parts[1].isdigit() and parts[2].isdigit():
        parts = [parts[0], parts[2]]
    if len(parts) == 4 and parts[0] == "c" and all(p.isdigit() for p in parts[1:]):
        parts = ["c", parts[1], parts[3]]
    if len(parts) == 3 and parts[0] == "c" and parts[1].isdigit() and parts[2].isdigit():
        internal = int(parts[1])
        message_id = int(parts[2])
        if internal <= 0 or message_id <= 0:
            raise ValueError("لینک پیام تلگرام درست نیست.")
        return {
            "url": f"https://t.me/c/{internal}/{message_id}",
            "message_id": message_id,
            "username": "",
            "internal_chat_id": -1000000000000 - internal,
        }
    if len(parts) == 2 and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", parts[0]) \
            and parts[1].isdigit() and int(parts[1]) > 0:
        username = parts[0]
        message_id = int(parts[1])
        return {
            "url": f"https://t.me/{username}/{message_id}",
            "message_id": message_id,
            "username": username,
            "internal_chat_id": 0,
        }
    raise ValueError("لینک پیام تلگرام درست نیست. نمونه: https://t.me/group/123")


def link_matches_group(parsed: dict[str, Any], chat_id: int,
                       group_username: str = "") -> bool:
    internal = int(parsed.get("internal_chat_id") or 0)
    if internal:
        return internal == int(chat_id)
    username = str(parsed.get("username") or "").strip().lstrip("@").lower()
    group = str(group_username or "").strip().lstrip("@").lower()
    return bool(username and group and username == group)


def _field(user: Any, key: str, fallback: Any = "") -> Any:
    if isinstance(user, dict):
        return user.get(key, fallback)
    return getattr(user, key, fallback)


def is_online(user: Any, now: datetime | None = None) -> bool:
    """True only for a confirmed-online Telegram status.

    Recently/last-week/last-month/hidden/empty statuses are all treated as
    not online, so sleeping or inactive members are never selected.
    """
    status = _field(user, "status", None)
    if status is None:
        return False
    if isinstance(status, str):
        return status.strip().lower() == "online"
    if type(status).__name__ != "UserStatusOnline":
        return False
    expires = getattr(status, "expires", None)
    if expires is not None:
        current = now or datetime.now(timezone.utc)
        try:
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires < current:
                return False
        except Exception:
            return False
    return True


def select_online_candidate(users, *, owner_id: int, excluded_ids=(),
                            now: datetime | None = None):
    excluded = {int(v) for v in (excluded_ids or ()) if int(v or 0) > 0}
    for user in users or []:
        uid = int(_field(user, "id", 0) or 0)
        if not uid or uid == int(owner_id or 0) or uid in excluded:
            continue
        if _field(user, "bot", False) or _field(user, "deleted", False):
            continue
        if not is_online(user, now=now):
            continue
        return user
    return None


def recent_active_sender_ids(messages, *, owner_id: int, excluded_ids=(),
                             now: datetime | None = None,
                             window_seconds: int = RECENT_ACTIVITY_SECONDS
                             ) -> list[int]:
    """Sender ids active in the group in the last few minutes, newest first.

    This is the privacy-safe online signal: Telegram often reports a
    currently active member only as UserStatusRecently when last-seen is
    hidden, so confirmed-online status alone can find nobody in a busy
    group.  Sending a group message minutes ago proves the member is not
    sleeping/inactive.  Anonymous/channel senders (non-positive ids),
    the owner and already tagged/queued members are skipped.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    excluded = {int(v) for v in (excluded_ids or ()) if int(v or 0) > 0}
    result: list[int] = []
    seen: set[int] = set()
    for message in messages or []:
        sender_id = int(_field(message, "sender_id", 0) or 0)
        sent_at = _field(message, "date", None)
        if sender_id <= 0 or sender_id == int(owner_id or 0) \
                or sender_id in excluded or sender_id in seen:
            continue
        if not isinstance(sent_at, datetime):
            continue
        if sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=timezone.utc)
        age = (current - sent_at).total_seconds()
        if age < -60 or age > max(1, int(window_seconds)):
            continue
        seen.add(sender_id)
        result.append(sender_id)
    return result


def mention_html(user: Any) -> str:
    uid = int(_field(user, "id", 0) or 0)
    if uid <= 0:
        raise ValueError("شناسه کاربر برای ساخت تگ معتبر نیست.")
    username = str(_field(user, "username", "") or "").strip().lstrip("@")
    if username:
        return "@" + html.escape(username)
    first = str(_field(user, "first_name", "") or "").strip()
    last = str(_field(user, "last_name", "") or "").strip()
    name = " ".join(part for part in (first, last) if part).strip()
    if not name:
        # Never render the plain fallback «کاربر»; without a real name or
        # username there is nothing honest to tag with.
        raise ValueError("نام یا نام کاربری عضو برای تگ در دسترس نیست.")
    ref = str(_field(user, "mention_ref", "") or _field(user, "ref", "") or "").strip()
    href = f"tg://user?ref={ref}" if re.fullmatch(r"[A-Za-z0-9._-]+", ref or "") \
        else f"tg://user?id={uid}"
    return f'<a href="{href}">{html.escape(name)}</a>'


def render_pinned_tag(tag_text: Any, user: Any) -> str:
    """Mention + the owner's exact text (HTML-escaped), nothing added.

    If the owner put {mention} in the text it is replaced in place;
    otherwise the mention goes on its own first line and the exact text
    follows unchanged.
    """
    text = validate_tag_text(tag_text)
    mention = mention_html(user)
    if "{mention}" in text:
        return html.escape(text, quote=False).replace("{mention}", mention)
    return mention + "\n" + html.escape(text, quote=False)


def next_due_at(last_sent_at: datetime | None, interval_seconds: int,
                now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    interval = max(MIN_INTERVAL_SECONDS, int(interval_seconds or 0))
    if last_sent_at is None:
        return current
    last = last_sent_at
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    due = last + timedelta(seconds=interval)
    return max(current, due)


def estimated_duration_seconds(target_count: int, interval_seconds: int) -> int:
    count = max(0, int(target_count or 0))
    if count <= 1:
        return 0
    return (count - 1) * max(MIN_INTERVAL_SECONDS, int(interval_seconds or 0))


def default_pinned_tag_settings() -> dict[str, Any]:
    return {
        "chat_title": "",
        "link": "",
        "target_message_id": 0,
        "tag_text": "",
        "target_count": DEFAULT_TARGET_COUNT,
        "interval_seconds": DEFAULT_INTERVAL_SECONDS,
        "new_joiner_enabled": False,
        "campaign_status": CAMPAIGN_OFF,
        "campaign_id": 1,
        "tagged_count": 0,
        "last_sent_at": None,
        "next_attempt_at": None,
        "last_error": "",
    }


def is_configured(settings: dict[str, Any]) -> bool:
    return bool(
        str(settings.get("link") or "").strip()
        and int(settings.get("target_message_id") or 0) > 0
        and str(settings.get("tag_text") or "").strip()
    )


async def init_pinned_tag_tables(pool: Any) -> None:
    if pool is None:
        return
    await pool.execute("""
        create table if not exists salf1_pinned_tag_settings (
            customer_id bigint not null,
            chat_id bigint not null,
            chat_title text not null default '',
            link text not null default '',
            target_message_id bigint not null default 0,
            tag_text text not null default '',
            target_count integer not null default 50,
            interval_seconds integer not null default 120,
            new_joiner_enabled boolean not null default false,
            campaign_status text not null default 'off',
            campaign_id integer not null default 1,
            tagged_count integer not null default 0,
            last_sent_at timestamptz,
            next_attempt_at timestamptz,
            last_error text not null default '',
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            primary key (customer_id, chat_id)
        );

        create table if not exists salf1_pinned_tag_deliveries (
            id bigserial primary key,
            customer_id bigint not null,
            chat_id bigint not null,
            user_id bigint not null,
            source text not null check (source in ('campaign', 'new_joiner')),
            campaign_id integer not null default 0,
            join_key text,
            target_message_id bigint not null default 0,
            target_link text not null default '',
            status text not null default 'pending',
            rendered_text text not null,
            attempts integer not null default 0,
            next_attempt_at timestamptz not null default now(),
            sent_message_id bigint,
            last_error text not null default '',
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now()
        );

        alter table salf1_pinned_tag_deliveries
            add column if not exists target_message_id bigint not null default 0;
        alter table salf1_pinned_tag_deliveries
            add column if not exists target_link text not null default '';

        -- Existing deliveries were all made for the target configured at
        -- migration time.  Backfill them to that current target before
        -- target-scoped exclusion starts, so the live campaign cannot
        -- suddenly retag the same members for the same pin.
        update salf1_pinned_tag_deliveries d
        set target_message_id = s.target_message_id,
            target_link = s.link,
            updated_at = now()
        from salf1_pinned_tag_settings s
        where s.customer_id = d.customer_id
          and s.chat_id = d.chat_id
          and d.target_message_id = 0
          and s.target_message_id > 0;

        drop index if exists idx_salf1_pinned_tag_join_once;
        create unique index if not exists idx_salf1_pinned_tag_join_once_target
            on salf1_pinned_tag_deliveries
               (customer_id, chat_id, join_key, user_id, target_message_id)
            where join_key is not null;
        create unique index if not exists idx_salf1_pinned_tag_campaign_once_target
            on salf1_pinned_tag_deliveries
               (customer_id, chat_id, user_id, target_message_id)
            where source = 'campaign'
              and status in ('pending', 'processing', 'sent')
              and target_message_id > 0;
        create index if not exists idx_salf1_pinned_tag_due
            on salf1_pinned_tag_deliveries (status, next_attempt_at, id);
        create index if not exists idx_salf1_pinned_tag_user
            on salf1_pinned_tag_deliveries (customer_id, chat_id, user_id, status);
        create index if not exists idx_salf1_pinned_tag_target_user
            on salf1_pinned_tag_deliveries
               (customer_id, chat_id, target_message_id, user_id, status);
    """)


async def get_pinned_tag_settings(pool: Any, customer_id: int,
                                  chat_id: int) -> dict[str, Any]:
    if pool is None:
        raise RuntimeError("پایگاه داده در دسترس نیست.")
    row = await pool.fetchrow("""
        select chat_title, link, target_message_id, tag_text, target_count,
               interval_seconds, new_joiner_enabled, campaign_status,
               campaign_id, tagged_count, last_sent_at, next_attempt_at,
               last_error
        from salf1_pinned_tag_settings
        where customer_id=$1 and chat_id=$2
    """, int(customer_id), int(chat_id))
    settings = default_pinned_tag_settings()
    if row:
        settings.update(dict(row))
    settings["interval_seconds"] = max(
        MIN_INTERVAL_SECONDS, int(settings.get("interval_seconds") or 0))
    settings["target_count"] = min(
        MAX_TARGET_COUNT, max(1, int(settings.get("target_count") or 0)
                              or DEFAULT_TARGET_COUNT))
    return settings


async def save_pinned_tag_settings(pool: Any, customer_id: int, chat_id: int,
                                   chat_title: str,
                                   settings: dict[str, Any]) -> dict[str, Any]:
    if pool is None:
        raise RuntimeError("پایگاه داده در دسترس نیست.")
    normalized = default_pinned_tag_settings()
    normalized.update(settings or {})
    # Text/link may legitimately be empty while the owner is still setting
    # the feature up; non-empty values are validated.
    tag_text = str(normalized.get("tag_text") or "").strip()
    if tag_text:
        tag_text = validate_tag_text(tag_text)
    link = str(normalized.get("link") or "").strip()
    target_message_id = int(normalized.get("target_message_id") or 0)
    if link:
        parsed = parse_pinned_link(link)
        link = parsed["url"]
        target_message_id = int(parsed["message_id"])
    else:
        target_message_id = 0
    target_count = parse_target_count(normalized.get("target_count"))
    interval = int(normalized.get("interval_seconds") or 0)
    if interval < MIN_INTERVAL_SECONDS:
        raise ValueError("فاصله تگ‌ها حداقل 2 دقیقه است تا اسپم نشود.")
    status = str(normalized.get("campaign_status") or CAMPAIGN_OFF)
    if status not in {CAMPAIGN_OFF, CAMPAIGN_RUNNING, CAMPAIGN_WAITING_ONLINE,
                      CAMPAIGN_PAUSED_ERROR, CAMPAIGN_COMPLETED,
                      CAMPAIGN_STOPPED}:
        status = CAMPAIGN_OFF
    previous_target = await pool.fetchval("""
        select target_message_id from salf1_pinned_tag_settings
        where customer_id=$1 and chat_id=$2
    """, int(customer_id), int(chat_id))
    await pool.execute("""
        insert into salf1_pinned_tag_settings (
            customer_id, chat_id, chat_title, link, target_message_id,
            tag_text, target_count, interval_seconds, new_joiner_enabled,
            campaign_status, campaign_id, tagged_count, last_sent_at,
            next_attempt_at, last_error, updated_at
        ) values ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,now())
        on conflict (customer_id, chat_id) do update set
            chat_title=excluded.chat_title,
            link=excluded.link,
            target_message_id=excluded.target_message_id,
            tag_text=excluded.tag_text,
            target_count=excluded.target_count,
            interval_seconds=excluded.interval_seconds,
            new_joiner_enabled=excluded.new_joiner_enabled,
            campaign_status=excluded.campaign_status,
            campaign_id=excluded.campaign_id,
            tagged_count=excluded.tagged_count,
            last_sent_at=excluded.last_sent_at,
            next_attempt_at=excluded.next_attempt_at,
            last_error=excluded.last_error,
            updated_at=now()
    """,
        int(customer_id), int(chat_id), str(chat_title or "")[:255], link,
        target_message_id, tag_text, target_count, interval,
        bool(normalized.get("new_joiner_enabled")), status,
        max(1, int(normalized.get("campaign_id") or 1)),
        max(0, int(normalized.get("tagged_count") or 0)),
        normalized.get("last_sent_at"), normalized.get("next_attempt_at"),
        str(normalized.get("last_error") or "")[:500],
    )
    superseded_pending = 0
    if previous_target is not None \
            and int(previous_target or 0) != target_message_id:
        # A pending tag belongs to the pin it was queued for.  Never send
        # it as a reply to a different pin; cancel it and preserve all
        # sent history for its original target.
        superseded_pending = await cancel_superseded_pending_tags(
            pool, customer_id, chat_id, target_message_id)
    normalized["superseded_pending_count"] = superseded_pending
    normalized["previous_target_message_id"] = int(previous_target or 0)
    normalized.update({
        "chat_title": str(chat_title or "")[:255], "link": link,
        "target_message_id": target_message_id, "tag_text": tag_text,
        "target_count": target_count, "interval_seconds": interval,
        "campaign_status": status,
    })
    return normalized



async def enqueue_pinned_tag(pool: Any, customer_id: int, chat_id: int,
                             user_id: int, source: str, rendered_text: str,
                             campaign_id: int = 0,
                             join_key: str | None = None,
                             target_message_id: int = 0,
                             target_link: str = "") -> bool:
    if pool is None or int(user_id) <= 0 or int(target_message_id or 0) <= 0:
        return False
    if source not in {"campaign", "new_joiner"}:
        raise ValueError("نوع تگ معتبر نیست.")
    row = await pool.fetchval("""
        insert into salf1_pinned_tag_deliveries (
            customer_id, chat_id, user_id, source, campaign_id, join_key,
            target_message_id, target_link, status, rendered_text,
            next_attempt_at, updated_at
        ) values ($1,$2,$3,$4,$5,$6,$7,$8,'pending',$9,now(),now())
        on conflict do nothing
        returning id
    """, int(customer_id), int(chat_id), int(user_id), source,
        int(campaign_id or 0), join_key, int(target_message_id),
        str(target_link or ""), str(rendered_text))
    return bool(row)


async def pinned_tag_excluded_user_ids(pool: Any, customer_id: int,
                                       chat_id: int,
                                       target_message_id: int) -> set[int]:
    """Users tagged/queued for this target pin only.

    The same pin excludes them forever; a new pin starts with a clean
    eligibility set, and switching back restores the old pin's set.
    """
    if pool is None or int(target_message_id or 0) <= 0:
        return set()
    rows = await pool.fetch("""
        select distinct user_id from salf1_pinned_tag_deliveries
        where customer_id=$1 and chat_id=$2 and target_message_id=$3
          and status in ('pending', 'processing', 'sent')
    """, int(customer_id), int(chat_id), int(target_message_id))
    return {int(r["user_id"]) for r in rows}


async def pinned_tag_pending_counts(pool: Any, customer_id: int,
                                    chat_id: int,
                                    target_message_id: int = 0) -> dict[str, int]:
    if pool is None:
        return {"campaign": 0, "new_joiner": 0}
    rows = await pool.fetch("""
        select source, count(*) as n from salf1_pinned_tag_deliveries
        where customer_id=$1 and chat_id=$2
          and ($3=0 or target_message_id=$3)
          and status in ('pending', 'processing')
        group by source
    """, int(customer_id), int(chat_id), int(target_message_id or 0))
    counts = {"campaign": 0, "new_joiner": 0}
    for row in rows:
        counts[str(row["source"])] = int(row["n"])
    return counts


async def cancel_pending_campaign_tags(pool: Any, customer_id: int,
                                       chat_id: int,
                                       target_message_id: int = 0) -> int:
    if pool is None:
        return 0
    rows = await pool.fetch("""
        update salf1_pinned_tag_deliveries
        set status='cancelled', last_error='campaign_stopped',
            updated_at=now()
        where customer_id=$1 and chat_id=$2 and source='campaign'
          and ($3=0 or target_message_id=$3)
          and status='pending'
        returning id
    """, int(customer_id), int(chat_id), int(target_message_id or 0))
    return len(rows)


async def cancel_superseded_pending_tags(pool: Any, customer_id: int,
                                         chat_id: int,
                                         current_target_message_id: int) -> int:
    """Cancel pending tags queued for any pin except the current one."""
    if pool is None:
        return 0
    rows = await pool.fetch("""
        update salf1_pinned_tag_deliveries
        set status='cancelled', last_error='pinned_target_changed',
            updated_at=now()
        where customer_id=$1 and chat_id=$2
          and target_message_id <> $3
          and status='pending'
        returning id
    """, int(customer_id), int(chat_id), int(current_target_message_id or 0))
    return len(rows)


async def recent_pinned_tag_delivery(pool: Any, customer_id: int,
                                     chat_id: int, user_id: int,
                                     since=None, seconds: int = 180,
                                     target_message_id: int = 0) -> bool:
    """True if this join already queued/sent a tag for the current pin.

    The same join can surface through the service message, a participant
    update and the admin log with different synthetic action ids; this
    check keeps it exactly once for the current target while a genuinely
    later rejoin (after ``since``) still gets its tag.  A tag sent for a
    previous pin does not suppress tagging on a new pin.
    """
    if pool is None or int(target_message_id or 0) <= 0:
        return False
    if since is not None:
        row = await pool.fetchval("""
            select true from salf1_pinned_tag_deliveries
            where customer_id=$1 and chat_id=$2 and user_id=$3
              and target_message_id=$5
              and source='new_joiner'
              and status in ('pending', 'processing', 'sent')
              and created_at >= $4::timestamptz - interval '2 minutes'
            limit 1
        """, int(customer_id), int(chat_id), int(user_id), since,
            int(target_message_id))
        return bool(row)
    row = await pool.fetchval("""
        select true from salf1_pinned_tag_deliveries
        where customer_id=$1 and chat_id=$2 and user_id=$3
          and target_message_id=$5
          and source='new_joiner'
          and status in ('pending', 'processing', 'sent')
          and created_at > now() - ($4 * interval '1 second')
        limit 1
    """, int(customer_id), int(chat_id), int(user_id),
        max(1, int(seconds)), int(target_message_id))
    return bool(row)
