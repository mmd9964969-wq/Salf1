"""Persistent, per-user automatic replies for SALF1.

Each user receives a matching rule's response once per Iran-local day window,
from 06:00 Asia/Tehran until 06:00 the following day. Cooldowns are stored per
customer, group, rule, and Telegram sender in PostgreSQL, so they survive
worker restarts and do not affect other members.
"""
from __future__ import annotations

import re
from typing import Any

MAX_TRIGGER_LENGTH = 100
MAX_REPLY_LENGTH = 4000
DEFAULT_COOLDOWN_SECONDS = 24 * 60 * 60

# Excluded only from automatic replies; other SALF1 handlers remain unaffected.
AUTO_REPLY_EXCLUDED_SENDER_IDS = frozenset({8820154161})


def is_auto_reply_excluded_sender(sender_id: int) -> bool:
    try:
        return int(sender_id) in AUTO_REPLY_EXCLUDED_SENDER_IDS
    except (TypeError, ValueError):
        return False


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
    needle = normalize_auto_reply_text(trigger)
    haystack = normalize_auto_reply_text(message_text)
    if not needle or not haystack:
        return False
    if match_mode == "exact":
        return haystack == needle
    if match_mode == "contains":
        # Match a complete word/phrase, not a substring inside another word.
        # Python's Unicode-aware \w keeps Persian and Arabic letters together.
        pattern = rf"(?<!\w){re.escape(needle)}(?!\w)"
        return re.search(pattern, haystack, flags=re.UNICODE) is not None
    return False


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
    if not normalize_auto_reply_text(trigger):
        raise ValueError("عبارت محرک پس از نرمال‌سازی معتبر نیست.")

    # The actual limit is a fixed Tehran-local 06:00-to-06:00 daily window.
    # Ignore caller-supplied rolling cooldowns so legacy paths cannot shorten it.
    return trigger, response, mode, DEFAULT_COOLDOWN_SECONDS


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
            cooldown_seconds integer not null default 86400,
            last_sent_at timestamptz,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            unique (customer_id, chat_id, trigger_normalized)
        );

        create index if not exists idx_salf1_auto_reply_lookup
            on salf1_auto_reply_rules (customer_id, chat_id, enabled);

        -- Upgrade the legacy per-rule/one-hour setting to the fixed
        -- daily 06:00 Asia/Tehran window. Drop the old CHECK before normalizing rows.
        alter table salf1_auto_reply_rules
            alter column cooldown_seconds set default 86400;
        alter table salf1_auto_reply_rules
            drop constraint if exists salf1_auto_reply_rules_cooldown_seconds_check;
        alter table salf1_auto_reply_rules
            drop constraint if exists salf1_auto_reply_rules_cooldown_fixed_check;
        update salf1_auto_reply_rules
            set cooldown_seconds=86400
            where cooldown_seconds is distinct from 86400;
        alter table salf1_auto_reply_rules
            add constraint salf1_auto_reply_rules_cooldown_fixed_check
            check (cooldown_seconds=86400);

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
            rule_id bigint not null references salf1_auto_reply_rules(id) on delete cascade,
            sender_id bigint not null,
            last_sent_at timestamptz not null default now(),
            primary key (customer_id, chat_id, rule_id, sender_id)
        );
        create index if not exists idx_salf1_auto_reply_user_cooldowns_last_sent
            on salf1_auto_reply_user_cooldowns (last_sent_at);
    """)

    await pool.execute(
        "delete from salf1_auto_reply_deliveries where created_at < now() - interval '14 days'"
    )
    await pool.execute("""
        create table if not exists salf1_auto_reply_user_daily_limits (
            customer_id bigint not null,
            chat_id bigint not null,
            sender_id bigint not null,
            last_sent_at timestamptz not null default now(),
            primary key (customer_id, chat_id, sender_id)
        )
    """)
    # Carry forward the latest historical response per user/group so deployment
    # does not reset anyone's current daily allowance.
    await pool.execute("""
        insert into salf1_auto_reply_user_daily_limits
            (customer_id, chat_id, sender_id, last_sent_at)
        select customer_id, chat_id, sender_id, max(last_sent_at)
        from salf1_auto_reply_user_cooldowns
        group by customer_id, chat_id, sender_id
        on conflict (customer_id, chat_id, sender_id)
        do update set last_sent_at = greatest(
            salf1_auto_reply_user_daily_limits.last_sent_at,
            excluded.last_sent_at
        )
    """)
    await pool.execute(
        "delete from salf1_auto_reply_user_cooldowns where last_sent_at < now() - interval '30 days'"
    )
    await pool.execute(
        "delete from salf1_auto_reply_user_daily_limits where last_sent_at < now() - interval '30 days'"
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
            cooldown_seconds=$7, updated_at=now()
        where customer_id=$1 and chat_id=$2 and id=$3
        returning id
    """, int(customer_id), int(chat_id), int(rule_id), trigger,
        normalize_auto_reply_text(trigger), response, cooldown)
    return bool(row)


async def claim_auto_reply(pool: Any, customer_id: int, chat_id: int,
                           sender_id: int, message_id: int, message_text: str) -> dict | None:
    """Claim a reply once per sender/rule/daily 06:00 Asia/Tehran window, atomically."""
    normalized = normalize_auto_reply_text(message_text)
    if (not normalized or normalized.startswith("/") or not message_id or not sender_id
            or is_auto_reply_excluded_sender(sender_id)):
        return None

    async with pool.acquire() as conn:
        async with conn.transaction():
            candidate_rules = await conn.fetch("""
                select id, trigger_text, trigger_normalized, response_text,
                       match_mode, cooldown_seconds
                from salf1_auto_reply_rules
                where customer_id=$1 and chat_id=$2 and enabled=true
                  and (
                    (match_mode='exact' and trigger_normalized=$3)
                    or (match_mode='contains' and strpos($3, trigger_normalized)>0)
                  )
                order by case when match_mode='exact' then 0 else 1 end,
                         length(trigger_normalized) desc, id asc
                for update
            """, int(customer_id), int(chat_id), normalized)
            rule = next(
                (
                    candidate for candidate in candidate_rules
                    if matches_auto_reply(
                        str(candidate["trigger_normalized"]),
                        normalized,
                        str(candidate["match_mode"]),
                    )
                ),
                None,
            )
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

            cooldown_claim = await conn.fetchrow("""
                insert into salf1_auto_reply_user_daily_limits
                    (customer_id, chat_id, sender_id, last_sent_at)
                values ($1,$2,$3,now())
                on conflict (customer_id, chat_id, sender_id)
                do update set last_sent_at=now()
                where salf1_auto_reply_user_daily_limits.last_sent_at < (
                    (
                        date_trunc(
                            'day',
                            (now() at time zone 'Asia/Tehran') - interval '6 hours'
                        ) + interval '6 hours'
                    ) at time zone 'Asia/Tehran'
                )
                returning last_sent_at
            """, int(customer_id), int(chat_id), int(sender_id))
            if not cooldown_claim:
                # Keep the delivery reservation: a duplicate Telegram update
                # for this same message must never become eligible later.
                return None

            return {
                "rule_id": int(rule["id"]),
                "response_text": str(rule["response_text"]),
                "cooldown_seconds": int(rule["cooldown_seconds"]),
            }
