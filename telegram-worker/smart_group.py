"""مدیریت هوشمند گروه, private MVP for one Telegram account only.

Every public function hard-gates on ALLOWED_OWNER_ID.  Other self
accounts cannot see the panel, collect group data, or trigger actions.
No message is ever sent to a group from this module; sending happens in
main.py only after the owner presses an approval button.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ALLOWED_OWNER_ID = 9286109307
FEATURE_NAME = "مدیریت هوشمند گروه"
MODES = ("suggest", "approve", "auto")
MODE_LABELS = {
    "suggest": "پیشنهاددهی",
    "approve": "تأیید مدیر",
    "auto": "اجرای خودکار محدود",
}
GOALS = ("گفت‌وگوی دوستانه", "آموزش و پاسخ به سؤال", "فروش و معرفی محصول",
         "بازی و سرگرمی", "خبر و اطلاع‌رسانی", "شبکه‌سازی و ارتباط اعضا",
         "پشتیبانی مشتری")
TONES = ("دوستانه", "رسمی", "صمیمی")
INBOX_LABELS = {
    "question": "سؤال بی‌پاسخ",
    "complaint": "شکایت",
    "sales": "فرصت فروش",
    "tension": "هشدار تنش",
}
STOPWORDS = {
    "این", "آن", "که", "را", "به", "از", "در", "با", "برای", "است", "هست",
    "می", "شود", "شد", "کرد", "کنم", "کنی", "کنه", "من", "تو", "ما", "شما",
    "او", "هم", "یا", "و", "اگر", "ولی", "چون", "تا", "روی", "زیر", "بین",
    "خیلی", "فقط", "دیگه", "داره", "دارم", "داری", "بود", "باشه", "نیست",
    "the", "and", "for", "with", "this", "that", "you", "are",
}
SALES_WORDS = ("قیمت", "چنده", "چقدره", "خرید", "سفارش", "موجود", "هزینه",
               "پرداخت", "فروش", "میخرم", "می‌خرم", "رزرو")
COMPLAINT_WORDS = ("شکایت", "ناراضی", "خراب", "مشکل دارم", "پاسخ نمید",
                   "پاسخ نمی‌د", "جواب نمید", "جواب نمی‌د", "بد بود",
                   "افتضاح", "کلاهبرداری", "پیگیری کنید")
QUESTION_WORDS = ("چطور", "چگونه", "چرا", "کسی میدونه", "کسی می‌دونه",
                  "میشه", "می‌شه", "راهنمایی", "سؤال", "سوال", "کمک")
TENSION_WORDS = ("خفه", "احمق", "بی‌شعور", "بیشعور", "گمشو", "لعنتی",
                 "دعوا", "تهدید", "میزنم", "می‌زنم")


def allowed(owner_id) -> bool:
    try:
        return int(owner_id) == ALLOWED_OWNER_ID
    except (TypeError, ValueError):
        return False


def require_allowed(owner_id) -> int:
    if not allowed(owner_id):
        raise PermissionError("smart_group_not_allowed")
    return ALLOWED_OWNER_ID


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("‌", " ")).strip().casefold()


def parse_command(text: str):
    """Exact formal command and its documented subcommands only."""
    value = normalize(text)
    base = normalize(FEATURE_NAME)
    if value == base:
        return "open"
    for suffix, action in (("گزارش", "report"), ("صندوق", "inbox"),
                           ("توقف", "stop"), ("وضعیت", "status")):
        if value == f"{base} {suffix}":
            return action
    return None


def classify_message(text: str):
    value = normalize(text)
    if not value:
        return None
    if any(word in value for word in TENSION_WORDS):
        return "tension"
    if any(word in value for word in COMPLAINT_WORDS):
        return "complaint"
    if any(word in value for word in SALES_WORDS):
        return "sales"
    if "؟" in value or "?" in value or any(
            word in value for word in QUESTION_WORDS):
        return "question"
    return None


def topic_tokens(text: str):
    words = re.findall(r"[A-Za-z0-9_]{3,}|[^\W\d_]{3,}", normalize(text),
                       flags=re.UNICODE)
    return [word for word in words if word not in STOPWORDS][:12]


def top_topics(rows, limit=5):
    counter = Counter()
    for row in rows or ():
        topics = row.get("topics") if isinstance(row, dict) else row["topics"]
        if isinstance(topics, str):
            try:
                topics = json.loads(topics)
            except ValueError:
                topics = []
        counter.update(str(item) for item in (topics or []) if item)
    return [name for name, _count in counter.most_common(limit)]


def in_quiet_hours(now: datetime, start: str, end: str) -> bool:
    def minutes(value):
        hour, minute = str(value or "00:00").split(":", 1)
        return int(hour) * 60 + int(minute)
    current = now.hour * 60 + now.minute
    first, last = minutes(start), minutes(end)
    if first == last:
        return False
    if first < last:
        return first <= current < last
    return current >= first or current < last


def conversation_text(goal: str, topics, tone: str = "دوستانه") -> str:
    topic = (topics or ["موضوع‌های گروه"])[0]
    if goal == "فروش و معرفی محصول":
        return (f"دوستان، درباره {topic} بیشتر چه چیزی برایتان مهم است. "
                "کیفیت، قیمت یا سرعت پاسخ‌گویی.")
    if goal == "آموزش و پاسخ به سؤال":
        return (f"امروز درباره {topic} چه سؤالی دارید. "
                "سؤال‌ها را همین‌جا بنویسید تا با هم بررسی کنیم.")
    if goal == "بازی و سرگرمی":
        return (f"یک انتخاب سریع درباره {topic}. "
                "گزینه اول را ترجیح می‌دهید یا گزینه دوم را.")
    if tone == "رسمی":
        return (f"اعضای گرامی، تجربه شما درباره {topic} چیست. "
                "دیدگاه خود را با گروه به اشتراک بگذارید.")
    return (f"بچه‌ها، تجربه‌تان درباره {topic} چطور بوده است. "
            "بهترین نکته‌ای که یاد گرفتید چه بوده است.")


def newcomer_text(name: str, topics) -> str:
    safe_name = str(name or "عضو تازه").strip()[:64] or "عضو تازه"
    topic = (topics or ["گفت‌وگوهای گروه"])[0]
    return (f"{safe_name} خوش آمدید. این روزها درباره {topic} صحبت می‌کنیم. "
            "اگر دوست داشتید، خودتان را معرفی کنید و نظرتان را بگویید.")


def inbox_reply_text(kind: str) -> str:
    if kind == "sales":
        return "سلام. پیام شما دیده شد. برای راهنمایی دقیق، همین‌جا پاسخ می‌دهم."
    if kind == "complaint":
        return "سلام. بابت این مشکل عذر می‌خواهم. موضوع را بررسی می‌کنم و همین‌جا پاسخ می‌دهم."
    if kind == "tension":
        return "دوستان، لطفاً گفت‌وگو را آرام و محترمانه ادامه دهیم. موضوع را بدون تنش بررسی می‌کنیم."
    return "سلام. سؤال شما دیده شد. پاسخ را همین‌جا بررسی و اعلام می‌کنم."


async def init_smart_group_tables(pool):
    if pool is None:
        return
    await pool.execute("""
    create table if not exists salf1_smart_group_settings (
      owner_id bigint not null, chat_id bigint not null,
      chat_title text not null default '', enabled boolean not null default false,
      mode text not null default 'approve', goal text not null default 'گفت‌وگوی دوستانه',
      tone text not null default 'دوستانه', notice_confirmed boolean not null default false,
      learning_until timestamptz, quiet_start text not null default '00:00',
      quiet_end text not null default '07:00', daily_limit int not null default 2,
      last_action_at timestamptz, created_at timestamptz not null default now(),
      updated_at timestamptz not null default now(), primary key(owner_id,chat_id));
    create table if not exists salf1_smart_group_events (
      id bigserial primary key, owner_id bigint not null, chat_id bigint not null,
      message_id bigint not null, sender_id bigint, kind text not null default 'message',
      topics jsonb not null default '[]'::jsonb, created_at timestamptz not null default now(),
      unique(owner_id,chat_id,message_id));
    create table if not exists salf1_smart_group_members (
      owner_id bigint not null, chat_id bigint not null, member_id bigint not null,
      display_name text not null default '', username text not null default '',
      message_count bigint not null default 0, topics jsonb not null default '[]'::jsonb,
      opted_out boolean not null default false, first_seen_at timestamptz not null default now(),
      last_seen_at timestamptz not null default now(), primary key(owner_id,chat_id,member_id));
    create table if not exists salf1_smart_group_inbox (
      id bigserial primary key, owner_id bigint not null, chat_id bigint not null,
      message_id bigint not null, sender_id bigint, sender_name text not null default '',
      kind text not null, excerpt text not null default '', status text not null default 'open',
      created_at timestamptz not null default now(), closed_at timestamptz,
      unique(owner_id,chat_id,message_id,kind));
    create table if not exists salf1_smart_group_suggestions (
      id bigserial primary key, owner_id bigint not null, chat_id bigint not null,
      kind text not null, reason text not null default '', body text not null,
      status text not null default 'pending', sent_message_id bigint,
      created_at timestamptz not null default now(), decided_at timestamptz);
    create table if not exists salf1_smart_group_actions (
      id bigserial primary key, owner_id bigint not null, chat_id bigint not null,
      action text not null, detail text not null default '',
      created_at timestamptz not null default now());
    create index if not exists salf1_smart_events_owner_chat_time
      on salf1_smart_group_events(owner_id,chat_id,created_at desc);
    create index if not exists salf1_smart_inbox_open
      on salf1_smart_group_inbox(owner_id,chat_id,status,created_at desc);
    """)


def default_settings(owner_id, chat_id, title=""):
    require_allowed(owner_id)
    return {"owner_id": ALLOWED_OWNER_ID, "chat_id": int(chat_id),
            "chat_title": str(title or ""), "enabled": False,
            "mode": "approve", "goal": GOALS[0], "tone": TONES[0],
            "notice_confirmed": False, "learning_until": None,
            "quiet_start": "00:00", "quiet_end": "07:00", "daily_limit": 2,
            "last_action_at": None}


async def get_settings(pool, owner_id, chat_id, title=""):
    require_allowed(owner_id)
    if pool is None:
        return default_settings(owner_id, chat_id, title)
    row = await pool.fetchrow(
        "select * from salf1_smart_group_settings where owner_id=$1 and chat_id=$2",
        ALLOWED_OWNER_ID, int(chat_id))
    if row is None:
        return default_settings(owner_id, chat_id, title)
    result = dict(row)
    if title and not result.get("chat_title"):
        result["chat_title"] = str(title)
    return result


async def save_settings(pool, owner_id, settings):
    require_allowed(owner_id)
    if pool is None:
        return settings
    mode = settings.get("mode") if settings.get("mode") in MODES else "approve"
    goal = settings.get("goal") if settings.get("goal") in GOALS else GOALS[0]
    tone = settings.get("tone") if settings.get("tone") in TONES else TONES[0]
    row = await pool.fetchrow("""
      insert into salf1_smart_group_settings
      (owner_id,chat_id,chat_title,enabled,mode,goal,tone,notice_confirmed,
       learning_until,quiet_start,quiet_end,daily_limit,last_action_at,updated_at)
      values($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,now())
      on conflict(owner_id,chat_id) do update set
       chat_title=excluded.chat_title,enabled=excluded.enabled,mode=excluded.mode,
       goal=excluded.goal,tone=excluded.tone,
       notice_confirmed=excluded.notice_confirmed,
       learning_until=excluded.learning_until,quiet_start=excluded.quiet_start,
       quiet_end=excluded.quiet_end,daily_limit=excluded.daily_limit,
       last_action_at=excluded.last_action_at,updated_at=now()
      returning *""",
      ALLOWED_OWNER_ID, int(settings["chat_id"]),
      str(settings.get("chat_title") or "")[:160], bool(settings.get("enabled")),
      mode, goal, tone, bool(settings.get("notice_confirmed")),
      settings.get("learning_until"), str(settings.get("quiet_start") or "00:00"),
      str(settings.get("quiet_end") or "07:00"),
      max(0, min(5, int(settings.get("daily_limit") or 2))),
      settings.get("last_action_at"))
    return dict(row)


async def audit(pool, owner_id, chat_id, action, detail=""):
    require_allowed(owner_id)
    if pool is not None:
        await pool.execute(
            "insert into salf1_smart_group_actions(owner_id,chat_id,action,detail) values($1,$2,$3,$4)",
            ALLOWED_OWNER_ID, int(chat_id), str(action)[:80], str(detail or "")[:500])


async def record_message(pool, owner_id, chat_id, message_id, sender_id,
                         sender_name, username, text):
    """Collect only for an enabled group of the one allowed account."""
    if not allowed(owner_id) or pool is None:
        return None
    settings = await get_settings(pool, owner_id, chat_id)
    if not settings.get("enabled"):
        return None
    topics = topic_tokens(text)
    kind = classify_message(text)
    inserted = await pool.fetchval("""
      insert into salf1_smart_group_events
      (owner_id,chat_id,message_id,sender_id,kind,topics)
      values($1,$2,$3,$4,$5,$6::jsonb)
      on conflict(owner_id,chat_id,message_id) do nothing returning id""",
      ALLOWED_OWNER_ID, int(chat_id), int(message_id),
      int(sender_id) if sender_id else None, kind or "message",
      json.dumps(topics, ensure_ascii=False))
    if not inserted:
        return None
    if sender_id:
        member = await pool.fetchrow(
            "select opted_out,topics from salf1_smart_group_members where owner_id=$1 and chat_id=$2 and member_id=$3",
            ALLOWED_OWNER_ID, int(chat_id), int(sender_id))
        if not (member and member["opted_out"]):
            old = []
            if member:
                old = member["topics"]
                if isinstance(old, str):
                    old = json.loads(old or "[]")
            merged = list(dict.fromkeys(list(old or []) + topics))[-30:]
            await pool.execute("""
              insert into salf1_smart_group_members
              (owner_id,chat_id,member_id,display_name,username,message_count,topics,last_seen_at)
              values($1,$2,$3,$4,$5,1,$6::jsonb,now())
              on conflict(owner_id,chat_id,member_id) do update set
               display_name=excluded.display_name,username=excluded.username,
               message_count=salf1_smart_group_members.message_count+1,
               topics=excluded.topics,last_seen_at=now()""",
              ALLOWED_OWNER_ID, int(chat_id), int(sender_id),
              str(sender_name or "")[:100], str(username or "")[:64],
              json.dumps(merged, ensure_ascii=False))
    if kind:
        await pool.execute("""
          insert into salf1_smart_group_inbox
          (owner_id,chat_id,message_id,sender_id,sender_name,kind,excerpt)
          values($1,$2,$3,$4,$5,$6,$7)
          on conflict(owner_id,chat_id,message_id,kind) do nothing""",
          ALLOWED_OWNER_ID, int(chat_id), int(message_id),
          int(sender_id) if sender_id else None, str(sender_name or "")[:100],
          kind, str(text or "")[:500])
    return kind or "message"


async def record_join(pool, owner_id, chat_id, member_id, display_name, username=""):
    if not allowed(owner_id) or pool is None:
        return None
    settings = await get_settings(pool, owner_id, chat_id)
    if not settings.get("enabled"):
        return None
    await pool.execute("""
      insert into salf1_smart_group_members
      (owner_id,chat_id,member_id,display_name,username,last_seen_at)
      values($1,$2,$3,$4,$5,now())
      on conflict(owner_id,chat_id,member_id) do update set
       display_name=excluded.display_name,username=excluded.username,last_seen_at=now()""",
      ALLOWED_OWNER_ID, int(chat_id), int(member_id),
      str(display_name or "")[:100], str(username or "")[:64])
    recent = await pool.fetchval("""
      select id from salf1_smart_group_suggestions
      where owner_id=$1 and chat_id=$2 and kind='newcomer'
        and body like $3 and created_at>now()-interval '24 hours'
      order by id desc limit 1""",
      ALLOWED_OWNER_ID, int(chat_id), f"%{int(member_id)}%")
    if recent:
        return None
    topics = await group_topics(pool, owner_id, chat_id)
    body = newcomer_text(display_name, topics)
    return await create_suggestion(
        pool, owner_id, chat_id, "newcomer",
        f"عضو تازه با شناسه {int(member_id)} وارد گروه شد.", body)


async def group_topics(pool, owner_id, chat_id):
    require_allowed(owner_id)
    if pool is None:
        return []
    rows = await pool.fetch("""
      select topics from salf1_smart_group_events
      where owner_id=$1 and chat_id=$2 and created_at>now()-interval '30 days'
      order by created_at desc limit 300""", ALLOWED_OWNER_ID, int(chat_id))
    return top_topics(rows)


async def create_suggestion(pool, owner_id, chat_id, kind, reason, body):
    require_allowed(owner_id)
    if pool is None:
        return None
    row = await pool.fetchrow("""
      insert into salf1_smart_group_suggestions(owner_id,chat_id,kind,reason,body)
      values($1,$2,$3,$4,$5) returning *""",
      ALLOWED_OWNER_ID, int(chat_id), str(kind)[:40],
      str(reason or "")[:500], str(body or "")[:1000])
    await audit(pool, owner_id, chat_id, f"suggestion_created:{kind}")
    return dict(row)


async def list_suggestions(pool, owner_id, chat_id, status="pending", limit=10):
    require_allowed(owner_id)
    if pool is None:
        return []
    rows = await pool.fetch("""
      select * from salf1_smart_group_suggestions
      where owner_id=$1 and chat_id=$2 and status=$3
      order by created_at desc limit $4""",
      ALLOWED_OWNER_ID, int(chat_id), status, int(limit))
    return [dict(row) for row in rows]


async def get_suggestion(pool, owner_id, suggestion_id):
    require_allowed(owner_id)
    if pool is None:
        return None
    row = await pool.fetchrow(
        "select * from salf1_smart_group_suggestions where owner_id=$1 and id=$2",
        ALLOWED_OWNER_ID, int(suggestion_id))
    return dict(row) if row else None


async def decide_suggestion(pool, owner_id, suggestion_id, status,
                            sent_message_id=None):
    require_allowed(owner_id)
    if status not in {"approved", "rejected", "deferred", "sent", "failed"}:
        raise ValueError("invalid_suggestion_status")
    row = await pool.fetchrow("""
      update salf1_smart_group_suggestions set status=$3,decided_at=now(),
       sent_message_id=coalesce($4,sent_message_id)
      where owner_id=$1 and id=$2 and status='pending' returning *""",
      ALLOWED_OWNER_ID, int(suggestion_id), status,
      int(sent_message_id) if sent_message_id else None)
    if row:
        await audit(pool, owner_id, row["chat_id"], f"suggestion_{status}",
                    str(suggestion_id))
    return dict(row) if row else None


async def list_inbox(pool, owner_id, chat_id, status="open", limit=10):
    require_allowed(owner_id)
    if pool is None:
        return []
    rows = await pool.fetch("""
      select * from salf1_smart_group_inbox
      where owner_id=$1 and chat_id=$2 and status=$3
      order by case kind when 'tension' then 0 when 'complaint' then 1
       when 'sales' then 2 else 3 end,created_at desc limit $4""",
      ALLOWED_OWNER_ID, int(chat_id), status, int(limit))
    return [dict(row) for row in rows]


async def get_inbox(pool, owner_id, inbox_id):
    require_allowed(owner_id)
    row = await pool.fetchrow(
        "select * from salf1_smart_group_inbox where owner_id=$1 and id=$2",
        ALLOWED_OWNER_ID, int(inbox_id)) if pool else None
    return dict(row) if row else None


async def close_inbox(pool, owner_id, inbox_id, status="closed"):
    require_allowed(owner_id)
    row = await pool.fetchrow("""
      update salf1_smart_group_inbox set status=$3,closed_at=now()
      where owner_id=$1 and id=$2 and status='open' returning *""",
      ALLOWED_OWNER_ID, int(inbox_id), status)
    if row:
        await audit(pool, owner_id, row["chat_id"], f"inbox_{status}", str(inbox_id))
    return dict(row) if row else None


async def report(pool, owner_id, chat_id, days=7):
    require_allowed(owner_id)
    days = max(1, min(30, int(days)))
    empty = {"days": days, "messages": 0, "participants": 0, "new_members": 0,
             "open_inbox": 0, "sales_open": 0, "questions_open": 0,
             "complaints_open": 0, "suggestions_pending": 0,
             "suggestions_sent": 0, "topics": [], "top_members": []}
    if pool is None:
        return empty
    row = await pool.fetchrow("""
      select count(*) messages,count(distinct sender_id) participants
      from salf1_smart_group_events where owner_id=$1 and chat_id=$2
       and created_at>now()-($3 || ' days')::interval""",
      ALLOWED_OWNER_ID, int(chat_id), str(days))
    counts = await pool.fetchrow("""
      select
       (select count(*) from salf1_smart_group_members where owner_id=$1 and chat_id=$2
         and first_seen_at>now()-($3 || ' days')::interval) new_members,
       (select count(*) from salf1_smart_group_inbox where owner_id=$1 and chat_id=$2 and status='open') open_inbox,
       (select count(*) from salf1_smart_group_inbox where owner_id=$1 and chat_id=$2 and status='open' and kind='sales') sales_open,
       (select count(*) from salf1_smart_group_inbox where owner_id=$1 and chat_id=$2 and status='open' and kind='question') questions_open,
       (select count(*) from salf1_smart_group_inbox where owner_id=$1 and chat_id=$2 and status='open' and kind='complaint') complaints_open,
       (select count(*) from salf1_smart_group_suggestions where owner_id=$1 and chat_id=$2 and status='pending') suggestions_pending,
       (select count(*) from salf1_smart_group_suggestions where owner_id=$1 and chat_id=$2 and status='sent'
         and decided_at>now()-($3 || ' days')::interval) suggestions_sent""",
      ALLOWED_OWNER_ID, int(chat_id), str(days))
    members = await pool.fetch("""
      select display_name,username,message_count from salf1_smart_group_members
      where owner_id=$1 and chat_id=$2 and opted_out=false
      order by message_count desc,last_seen_at desc limit 5""",
      ALLOWED_OWNER_ID, int(chat_id))
    result = dict(empty)
    result.update(dict(row or {}))
    result.update(dict(counts or {}))
    result["topics"] = await group_topics(pool, owner_id, chat_id)
    result["top_members"] = [dict(item) for item in members]
    return result


async def delete_group_memory(pool, owner_id, chat_id):
    require_allowed(owner_id)
    if pool is None:
        return
    async with pool.acquire() as conn:
        async with conn.transaction():
            for table in ("salf1_smart_group_events", "salf1_smart_group_members",
                          "salf1_smart_group_inbox",
                          "salf1_smart_group_suggestions"):
                await conn.execute(
                    f"delete from {table} where owner_id=$1 and chat_id=$2",
                    ALLOWED_OWNER_ID, int(chat_id))
            await conn.execute(
                "update salf1_smart_group_settings set enabled=false,learning_until=null,updated_at=now() where owner_id=$1 and chat_id=$2",
                ALLOWED_OWNER_ID, int(chat_id))
    await audit(pool, owner_id, chat_id, "memory_deleted")


async def delete_member_memory(pool, owner_id, chat_id, member_id):
    require_allowed(owner_id)
    if pool is None:
        return
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                "delete from salf1_smart_group_events where owner_id=$1 and chat_id=$2 and sender_id=$3",
                ALLOWED_OWNER_ID, int(chat_id), int(member_id))
            await conn.execute(
                "delete from salf1_smart_group_inbox where owner_id=$1 and chat_id=$2 and sender_id=$3",
                ALLOWED_OWNER_ID, int(chat_id), int(member_id))
            await conn.execute("""
              insert into salf1_smart_group_members(owner_id,chat_id,member_id,opted_out)
              values($1,$2,$3,true) on conflict(owner_id,chat_id,member_id)
              do update set display_name='',username='',message_count=0,
               topics='[]'::jsonb,opted_out=true,last_seen_at=now()""",
              ALLOWED_OWNER_ID, int(chat_id), int(member_id))
    await audit(pool, owner_id, chat_id, "member_memory_deleted", str(member_id))


async def maybe_create_conversation(pool, owner_id, chat_id, force=False):
    """Create a pending suggestion only.  It never sends by itself."""
    require_allowed(owner_id)
    settings = await get_settings(pool, owner_id, chat_id)
    if not settings.get("enabled"):
        return None, "مدیریت هوشمند گروه برای این گروه خاموش است."
    now = datetime.now(ZoneInfo("Asia/Tehran"))
    if not force and in_quiet_hours(now, settings["quiet_start"], settings["quiet_end"]):
        return None, "اکنون در ساعت سکوت گروه هستیم."
    learning_until = settings.get("learning_until")
    if not force and learning_until and learning_until > datetime.now(timezone.utc):
        return None, "دوره شناخت هنوز پایان نیافته است."
    pending = await list_suggestions(pool, owner_id, chat_id, limit=1)
    if pending and not force:
        return None, "یک پیشنهاد در انتظار بررسی وجود دارد."
    sent_today = await pool.fetchval("""
      select count(*) from salf1_smart_group_suggestions
      where owner_id=$1 and chat_id=$2 and kind='conversation' and status='sent'
       and decided_at>=date_trunc('day',now())""",
      ALLOWED_OWNER_ID, int(chat_id)) if pool else 0
    if int(sent_today or 0) >= int(settings.get("daily_limit") or 2):
        return None, "سقف شروع گفت‌وگوی امروز پر شده است."
    topics = await group_topics(pool, owner_id, chat_id)
    last = await pool.fetchval("""
      select max(created_at) from salf1_smart_group_events
      where owner_id=$1 and chat_id=$2""", ALLOWED_OWNER_ID, int(chat_id)) if pool else None
    silence = "داده کافی از سکوت گروه وجود ندارد."
    if last:
        hours = max(0, int((datetime.now(timezone.utc) - last).total_seconds() // 3600))
        silence = f"از آخرین پیام ثبت‌شده حدود {hours} ساعت گذشته است."
    body = conversation_text(settings["goal"], topics, settings["tone"])
    suggestion = await create_suggestion(
        pool, owner_id, chat_id, "conversation",
        silence + " متن فقط با تأیید مدیر ارسال می‌شود.", body)
    return suggestion, "پیشنهاد شروع گفت‌وگو ساخته شد."
