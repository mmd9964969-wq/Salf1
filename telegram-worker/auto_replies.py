"""Persistent, per-group automatic replies for SALF1.

The Telegram runtime calls this module only for incoming group messages.  The
database transaction reserves each source message and applies a per-user
cooldown atomically, preventing duplicate replies across worker restarts.
"""
from __future__ import annotations

import re
from typing import Any

MAX_TRIGGER_LENGTH = 100
MAX_REPLY_LENGTH = 4000
DEFAULT_COOLDOWN_SECONDS = 30
MIN_COOLDOWN_SECONDS = 5
MAX_COOLDOWN_SECONDS = 3600
USER_COOLDOWN_SECONDS = 5 * 60 * 60


def normalize_auto_reply_text(value: str) -> str:
    """Normalize Persian/Arabic variants and whitespace without losing words."""
    text = str(value or "").strip().casefold()
    text = text.translate(str.maketrans({
        "ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه",
        "ؤ": "و", "إ": "ا", "أ": "ا", "ٱ": "ا",
    }))
    text = text.replace("\u200c", " ").replace("\u200f", "").replace("\u200e", "")
    text = re.sub(r"[\u064b-\u065f\u0670\u0640]", "", text)
    return re.sub(r"\s+", " ", text).strip()



def matches_auto_reply(trigger: str, message_text: str, match_mode: str = "contains") -> bool:
    """Match exact text or a phrase bounded by complete word boundaries."""
    needle = normalize_auto_reply_text(trigger)
    haystack = normalize_auto_reply_text(message_text)
    if not needle or not haystack:
        return False
    if match_mode == "exact":
        return haystack == needle
    if match_mode != "contains":
        return False

    # Persian/Arabic letters and digits are Unicode word characters in Python.
    # This prevents "سلام" from matching inside words such as "سلامتیت".
    left_boundary = r"(?<!\w)" if re.match(r"\w", needle[0], flags=re.UNICODE) else ""
    right_boundary = r"(?!\w)" if re.match(r"\w", needle[-1], flags=re.UNICODE) else ""
    pattern = left_boundary + re.escape(needle) + right_boundary
    return re.search(pattern, haystack, flags=re.UNICODE) is not None


def validate_auto_reply_rule(trigger: str, response: str, match_mode: str = "contains",
                             cooldown_seconds: int = DEFAULT_COOLDOWN_SECONDS) -> tuple[str, str, str, int]:
    trigger = str(trigger or "").strip()
    response = str(response or "").strip()
    mode = str(match_mode or "contains").strip().lower()
    if not trigger:
        raise ValueError("عبارت محرک نمی‌تواند خالی باشد.")
    if len(trigger) > MAX_TRIGGER_LENGTH:
        raise ValueError(f"عبارت محرک حداکثر {MAX_TRIGGER_LENGTH} کاراکتر است.")
    if not response:
        raise ValueError("متن پاسخ نمی‌تواند خالی باشد.")
    if len(response) > MAX_REPLY_LENGTH:
        raise ValueError(f"متن پاسخ حداکثر {MAX_REPLY_LENGTH} کاراکتر است.")
    if mode not in {"exact", "contains"}:
        raise ValueError("نوع تطبیق معتبر نیست.")
    cooldown = max(MIN_COOLDOWN_SECONDS, min(MAX_COOLDOWN_SECONDS, int(cooldown_seconds)))
    normalized = normalize_auto_reply_text(trigger)
    if not normalized:
        raise ValueError("عبارت محرک پس از نرمال‌سازی معتبر نیست.")
    return trigger, response, mode, cooldown


async def init_auto_reply_tables(pool: Any) -> None:
    if pool is None:
        return
    await pool.execute("""
        create table if not exists salf1_auto_reply_rules (
            id bigserial primary key,
            customer_id bigint not null,
            chat_id bigint not null,
            chat_title text not null default '',
            trigger_text text not null,
            trigger_normalized text not null,
            response_text text not null,
            match_mode text not null default 'contains'
                check (match_mode in ('exact','contains')),
            enabled boolean not null default true,
            cooldown_seconds integer not null default 30
                check (cooldown_seconds between 5 and 3600),
            last_sent_at timestamptz,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            unique (customer_id, chat_id, trigger_normalized)
        );
        create index if not exists idx_salf1_auto_reply_lookup
            on salf1_auto_reply_rules (customer_id, chat_id, enabled);
        create table if not exists salf1_auto_reply_deliveries (
            customer_id bigint not null,
            chat_id bigint not null,
            message_id bigint not null,
            rule_id bigint not null references salf1_auto_reply_rules(id) on delete cascade,
            created_at timestamptz not null default now(),
            primary key (customer_id, chat_id, message_id)
        );
        create index if not exists idx_salf1_auto_reply_deliveries_created
            on salf1_auto_reply_deliveries (created_at);
        create table if not exists salf1_auto_reply_user_cooldowns (
            customer_id bigint not null,
            chat_id bigint not null,
            sender_id bigint not null,
            last_replied_at timestamptz not null default now(),
            last_message_id bigint not null,
            primary key (customer_id, chat_id, sender_id)
        );
        create index if not exists idx_salf1_auto_reply_user_cooldowns_last_replied
            on salf1_auto_reply_user_cooldowns (last_replied_at);
    """)
    await pool.execute(
        "delete from salf1_auto_reply_deliveries where created_at < now() - interval '14 days'"
    )
    await pool.execute(
        "delete from salf1_auto_reply_user_cooldowns where last_replied_at < now() - interval '14 days'"
    )


async def list_auto_reply_rules(pool: Any, customer_id: int, chat_id: int) -> list[dict]:
    rows = await pool.fetch("""
        select id, chat_id, chat_title, trigger_text, response_text,
               match_mode, enabled, cooldown_seconds, last_sent_at
        from salf1_auto_reply_rules
        where customer_id=$1 and chat_id=$2
        order by id desc
        limit 50
    """, int(customer_id), int(chat_id))
    return [dict(row) for row in rows]


async def create_auto_reply_rule(pool: Any, customer_id: int, chat_id: int,
                                 chat_title: str, trigger: str, response: str,
                                 match_mode: str = "contains",
                                 cooldown_seconds: int = DEFAULT_COOLDOWN_SECONDS) -> int:
    trigger, response, mode, cooldown = validate_auto_reply_rule(
        trigger, response, match_mode, cooldown_seconds
    )
    row = await pool.fetchrow("""
        insert into salf1_auto_reply_rules
            (customer_id, chat_id, chat_title, trigger_text, trigger_normalized,
             response_text, match_mode, cooldown_seconds)
        values ($1,$2,$3,$4,$5,$6,$7,$8)
        on conflict (customer_id, chat_id, trigger_normalized) do nothing
        returning id
    """, int(customer_id), int(chat_id), str(chat_title or "")[:255],
        trigger, normalize_auto_reply_text(trigger), response, mode, cooldown)
    if not row:
        raise ValueError("برای این گروه، این عبارت قبلاً ثبت شده است.")
    return int(row["id"])


async def set_auto_reply_enabled(pool: Any, customer_id: int, chat_id: int,
                                 rule_id: int, enabled: bool) -> bool:
    result = await pool.execute("""
        update salf1_auto_reply_rules
        set enabled=$4, updated_at=now()
        where customer_id=$1 and chat_id=$2 and id=$3
    """, int(customer_id), int(chat_id), int(rule_id), bool(enabled))
    return result.endswith(" 1")


async def delete_auto_reply_rule(pool: Any, customer_id: int, chat_id: int,
                                 rule_id: int) -> bool:
    result = await pool.execute("""
        delete from salf1_auto_reply_rules
        where customer_id=$1 and chat_id=$2 and id=$3
    """, int(customer_id), int(chat_id), int(rule_id))
    return result.endswith(" 1")



async def update_auto_reply_rule(pool: Any, customer_id: int, chat_id: int,
                                 rule_id: int, trigger: str, response: str) -> bool:
    trigger, response, mode, cooldown = validate_auto_reply_rule(trigger, response)
    row = await pool.fetchrow("""
        update salf1_auto_reply_rules
        set trigger_text=$4, trigger_normalized=$5, response_text=$6,
            updated_at=now()
        where customer_id=$1 and chat_id=$2 and id=$3
        returning id
    """, int(customer_id), int(chat_id), int(rule_id), trigger,
        normalize_auto_reply_text(trigger), response)
    return bool(row)


async def claim_auto_reply(pool: Any, customer_id: int, chat_id: int,
                           message_id: int, sender_id: int, message_text: str) -> dict | None:
    """Claim one matching reply, limited to once per sender per group per hour."""
    normalized = normalize_auto_reply_text(message_text)
    if not normalized or normalized.startswith("/") or not message_id or not sender_id:
        return None

    async with pool.acquire() as conn:
        async with conn.transaction():
            candidate_rules = await conn.fetch("""
                select id, trigger_text, trigger_normalized, response_text,
                       match_mode
                from salf1_auto_reply_rules
                where customer_id=$1 and chat_id=$2 and enabled=true
                  and (
                    (match_mode='exact' and trigger_normalized=$3)
                    or (match_mode='contains' and strpos($3, trigger_normalized)>0)
                  )
                order by case when match_mode='exact' then 0 else 1 end,
                         length(trigger_normalized) desc, id asc
            """, int(customer_id), int(chat_id), normalized)

            # SQL strpos is only a cheap candidate filter. The final decision
            # uses full-word matching so a trigger cannot match inside a word.
            rule = next((
                item for item in candidate_rules
                if matches_auto_reply(
                    str(item["trigger_normalized"]),
                    normalized,
                    str(item["match_mode"]),
                )
            ), None)
            if not rule:
                return None

            reserved = await conn.fetchrow("""
                insert into salf1_auto_reply_deliveries
                    (customer_id, chat_id, message_id, rule_id)
                values ($1,$2,$3,$4)
                on conflict (customer_id, chat_id, message_id) do nothing
                returning message_id
            """, int(customer_id), int(chat_id), int(message_id), int(rule["id"]))
            if not reserved:
                return None

            # Atomic per-sender gate: the first message inserts immediately;
            # later messages from the same sender are rejected for five hours.
            # A different sender has a separate primary-key row and is not delayed.
            cooldown_claim = await conn.fetchrow("""
                insert into salf1_auto_reply_user_cooldowns
                    (customer_id, chat_id, sender_id, last_replied_at, last_message_id)
                values ($1,$2,$3,now(),$4)
                on conflict (customer_id, chat_id, sender_id) do update
                set last_replied_at=now(), last_message_id=excluded.last_message_id
                where salf1_auto_reply_user_cooldowns.last_replied_at
                      <= now() - make_interval(secs => $5)
                returning sender_id
            """, int(customer_id), int(chat_id), int(sender_id), int(message_id),
                USER_COOLDOWN_SECONDS)
            if not cooldown_claim:
                await conn.execute("""
                    delete from salf1_auto_reply_deliveries
                    where customer_id=$1 and chat_id=$2 and message_id=$3
                """, int(customer_id), int(chat_id), int(message_id))
                return None

            return {
                "rule_id": int(rule["id"]),
                "response_text": str(rule["response_text"]),
                "sender_id": int(sender_id),
                "message_id": int(message_id),
            }


async def release_auto_reply_cooldown(pool: Any, customer_id: int, chat_id: int,
                                      sender_id: int, message_id: int) -> bool:
    """Release a cooldown only when the corresponding Telegram reply failed."""
    result = await pool.execute("""
        delete from salf1_auto_reply_user_cooldowns
        where customer_id=$1 and chat_id=$2 and sender_id=$3 and last_message_id=$4
    """, int(customer_id), int(chat_id), int(sender_id), int(message_id))
    return result.endswith(" 1")
