"""«کپی» command for FarvahrSelf.

Owner replies «کپی» to any message, or to a message containing a
Telegram post link. A full copy goes to the owner's Saved Messages
and the command message is deleted for everyone. Protected content
is downloaded and re-sent. Nothing is sent to the source chat.
"""
from __future__ import annotations

import copy as _copy
import html
import random
import os
import re
import shutil
import tempfile
from datetime import timezone
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

COMMAND = "کپی"
_LINK_RE = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me|telegram\.dog)/[^\s<>()\[\]{}|\"']+",
    re.IGNORECASE,
)


def normalize_command(text: str) -> str:
    value = str(text or "").strip().replace("\u200c", "").replace("\u0640", "")
    value = value.replace("ي", "ی").replace("ك", "ک")
    return " ".join(value.split())


def is_copy_command(text: str) -> bool:
    return normalize_command(text) == COMMAND


def parse_copy_link_command(text: str) -> str | None:
    """Direct form «کپی https://t.me/...» returns the post URL or None."""
    value = str(text or "").strip()
    parts = value.split(None, 1)
    if len(parts) != 2 or normalize_command(parts[0]) != COMMAND:
        return None
    parsed = parse_post_link(parts[1].strip())
    return parsed["url"] if parsed else None


def parse_post_link(text: str) -> dict[str, Any] | None:
    """Parse a t.me post link to {chat, message_id, url} or None.

    Supports t.me/<username>/<id> and t.me/c/<internal>/<id>, with
    optional thread segment t.me/c/<internal>/<thread>/<id>.
    """
    match = _LINK_RE.search(str(text or ""))
    if not match:
        return None
    raw = match.group(0).rstrip(".,;:!?؟،؛")
    url = raw if raw.lower().startswith("http") else "https://" + raw
    try:
        parts = [p for p in urlparse(url).path.split("/") if p]
    except Exception:
        return None
    if len(parts) < 2 or not parts[-1].isdigit():
        return None
    message_id = int(parts[-1])
    if message_id <= 0:
        return None
    if parts[0].lower() == "c":
        if len(parts) < 3 or not parts[1].isdigit():
            return None
        return {"chat": -1000000000000 - int(parts[1]),
                "message_id": message_id, "url": url, "internal": True}
    username = parts[0].lstrip("@")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", username):
        return None
    if username.lower() in {"joinchat", "addstickers", "addemoji", "share", "proxy", "socks"}:
        return None
    return {"chat": username, "message_id": message_id, "url": url,
            "internal": False}


def _attr(obj, key, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def sender_html(sender) -> str:
    username = str(_attr(sender, "username", "") or "").strip().lstrip("@")
    if username:
        return html.escape("@" + username)
    first = str(_attr(sender, "first_name", "") or "").strip()
    last = str(_attr(sender, "last_name", "") or "").strip()
    title = str(_attr(sender, "title", "") or "").strip()
    display = " ".join(p for p in (first, last) if p) or title
    sender_id = _attr(sender, "id")
    if not display:
        display = str(sender_id or "فرستنده")
    if sender_id and str(sender_id).isdigit() and int(sender_id) > 0:
        return f'<a href="tg://user?id={int(sender_id)}">{html.escape(display)}</a>'
    return html.escape(display)


def chat_title(chat) -> str:
    title = str(_attr(chat, "title", "") or "").strip()
    if title:
        return title
    first = str(_attr(chat, "first_name", "") or "").strip()
    last = str(_attr(chat, "last_name", "") or "").strip()
    name = " ".join(p for p in (first, last) if p)
    if name:
        return name
    username = str(_attr(chat, "username", "") or "").strip().lstrip("@")
    return "@" + username if username else ""


def message_time(message) -> str:
    date = _attr(message, "date")
    if date is None:
        return ""
    try:
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return date.astimezone(ZoneInfo("Asia/Tehran")).strftime("%H:%M")
    except Exception:
        return ""


def build_metadata(*, chat=None, sender=None, message=None,
                   link_url: str = "") -> str:
    lines = ["کپی ذخیره شد."]
    title = chat_title(chat)
    if title:
        lines.append(f"مبدأ | {html.escape(title)}")
    if link_url:
        lines.append(f"لینک پست | {html.escape(link_url)}")
    elif sender is not None:
        lines.append(f"فرستنده | {sender_html(sender)}")
    when = message_time(message)
    if when:
        label = "زمان پست" if link_url else "زمان پیام"
        lines.append(f"{label} | {when}")
    return "\n".join(lines)


def error_text() -> str:
    return ("<b>کپی انجام نشد.</b>\n\n"
            "پیام یا پست در دسترس نیست. نسخه‌ای ساخته نشد.")


# --- premium emoji / rich messages --------------------------------------
# A non-Premium account cannot re-send MessageEntityCustomEmoji or a
# RichMessage (RICH_MESSAGE_UNSUPPORTED). The plain alt emoji already
# sits in the text, so dropping the entity keeps readable content.

def plain_entities(entities):
    if not entities:
        return None
    kept=[e for e in entities
          if type(e).__name__ != "MessageEntityCustomEmoji"
          and _attr(e, "document_id") is None]
    return kept or None

def _rich_plain(node, depth=0) -> str:
    if node is None or depth > 40:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, (list, tuple)):
        return "".join(_rich_plain(x, depth+1) for x in node)
    name=type(node).__name__
    if name in ("TextCustomEmoji", "RichTextCustomEmoji"):
        return str(_attr(node, "alt", "") or "")
    if name in ("TextMath", "PageBlockMath"):
        return str(_attr(node, "source", "") or "")
    if name == "PageBlockDivider":
        return "\n———\n"
    if name == "PageBlockAnchor":
        return ""
    parts=[]
    for field in ("text", "texts", "title", "caption", "credit",
                  "items", "blocks", "rows", "cells", "buttons"):
        value=_attr(node, field)
        if value is None:
            continue
        rendered=_rich_plain(value, depth+1)
        if rendered.strip():
            parts.append(rendered)
    if name.startswith("PageBlock") or name in (
            "PageListItemText", "PageListItemBlocks",
            "PageListOrderedItemText", "PageListOrderedItemBlocks",
            "PageTableRow"):
        return "\n".join(x.strip() for x in parts if x.strip()) + ("\n" if parts else "")
    if name == "PageTableCell":
        return " | ".join(parts)
    return "".join(parts)

def rich_plain_text(rich) -> str:
    text=_rich_plain(_attr(rich, "blocks") or [])
    lines=[ln.rstrip() for ln in text.splitlines()]
    out=[]
    for ln in lines:
        if ln.strip() or (out and out[-1].strip()):
            out.append(ln)
    text=re.sub(r"\n{3,}","\n\n","\n".join(out)).strip()
    return text.replace("\n\n———\n","\n———\n")

_AUTO_UNWRAP={"TextAutoUrl","TextAutoEmail","TextAutoPhone","TextMention",
              "TextHashtag","TextCashtag","TextBotCommand","TextBankCard",
              "TextTonAddress","TextDiff","TextMentionName"}
_ALLOWED_BUTTONS={"InlineButtonTypeUrl","InlineButtonTypeCopy",
                  "InputInlineButtonTypeUserProfile"}

def _sanitize_rich(node, depth=0):
    if node is None or depth > 40 or isinstance(node, (str,int,float,bool)):
        return node
    if isinstance(node, (list,tuple)):
        return [x for x in (_sanitize_rich(v,depth+1) for v in node)
                if x is not None]
    name=type(node).__name__
    if name in ("TextCustomEmoji","RichTextCustomEmoji"):
        from telethon.tl.types import TextPlain
        return TextPlain(text=str(_attr(node,"alt","") or ""))
    if name in _AUTO_UNWRAP:
        return _sanitize_rich(_attr(node,"text"), depth+1)
    if name in ("PageBlockThinking",):
        return None
    if name == "PageBlockButtonRow":
        buttons=[b for b in (_sanitize_rich(b,depth+1)
                             for b in (_attr(node,"buttons") or [])) if b]
        if not buttons:
            return None
        node=_copy.copy(node); node.buttons=buttons; return node
    if name in ("PageButton","TextButton"):
        if type(_attr(node,"type")).__name__ not in _ALLOWED_BUTTONS:
            return _sanitize_rich(_attr(node,"text"),depth+1) \
                if name=="TextButton" else None
    node=_copy.copy(node)
    for field in ("text","texts","title","caption","credit","items",
                  "blocks","rows","cells","buttons","type","style","geo"):
        if hasattr(node, field):
            setattr(node, field, _sanitize_rich(getattr(node,field),depth+1))
    if name == "TextUrl":
        node.webpage_id=0
    if name == "PageBlockPhoto":
        node.url=None; node.webpage_id=None
    if name == "PageBlockMap":
        # Received geo cannot be re-sent as-is; caption text survives
        # in the plain fallback, so drop the block from rich resend.
        return None
    return node

def _input_media(items, cls):
    out=[]
    for item in items or []:
        try:
            out.append(cls(id=int(item.id), access_hash=int(item.access_hash),
                           file_reference=item.file_reference))
        except Exception:
            pass
    return out or None

async def _try_send_rich(client, rich) -> int | None:
    try:
        from telethon.tl.functions.messages import SendMessageRequest
        from telethon.tl.types import InputDocument, InputPhoto, InputRichMessage
        blocks=_sanitize_rich(list(_attr(rich,"blocks") or []))
        if not blocks:
            return None
        payload=InputRichMessage(
            blocks=blocks, rtl=bool(_attr(rich,"rtl",False)),
            photos=_input_media(_attr(rich,"photos"), InputPhoto),
            documents=_input_media(_attr(rich,"documents"), InputDocument))
        peer=await client.get_input_entity("me")
        result=await client(SendMessageRequest(
            peer=peer, message="", random_id=random.getrandbits(63),
            rich_message=payload, no_webpage=True))
        for upd in (_attr(result,"updates") or []):
            msg=_attr(upd,"message")
            mid=int(_attr(msg,"id",0) or _attr(upd,"id",0) or 0)
            if mid:
                return mid
        return 0
    except Exception:
        return None

async def _send_plain_chunks(client, text, entities=None) -> int:
    chunks=[text[i:i+4000] for i in range(0,len(text),4000)] or [text]
    first_id=0
    for index,chunk in enumerate(chunks):
        try:
            sent=await client.send_message(
                "me", chunk,
                formatting_entities=entities if index==0 else None,
                link_preview=False)
        except Exception:
            if not entities:
                raise
            sent=await client.send_message("me", chunk, link_preview=False)
        if not first_id:
            first_id=int(_attr(sent,"id",0) or 0)
    return first_id

async def _copy_rich_fallback_media(client, rich) -> None:
    for item in list(_attr(rich,"photos") or [])+list(_attr(rich,"documents") or []):
        try:
            await client.send_file("me", item)
        except Exception:
            try:
                path=await client.download_media(item)
                if path:
                    await client.send_file("me", path, force_document=True)
            except Exception:
                pass

async def _full_rich(client, entity, message):
    rich=_attr(message,"rich_message")
    if rich is None or not _attr(rich,"part",False):
        return rich
    try:
        from telethon.tl.functions.messages import GetRichMessageRequest
        peer=await client.get_input_entity(entity)
        result=await client(GetRichMessageRequest(
            peer=peer, id=int(_attr(message,"id"))))
        for msg in (_attr(result,"messages") or []):
            full=_attr(msg,"rich_message")
            if full is not None:
                return full
    except Exception:
        pass
    return rich


# --- durable queue -------------------------------------------------------

async def init_copy_tables(pool) -> None:
    if pool is None:
        return
    await pool.execute("""
        create table if not exists salf1_copy_jobs (
            customer_id bigint not null,
            command_chat_id bigint not null,
            command_id bigint not null,
            target_chat_id bigint not null,
            target_id bigint not null,
            link_url text,
            status text not null default 'pending'
                check (status in ('pending','processing','sent','failed')),
            attempts integer not null default 0,
            next_attempt_at timestamptz not null default now(),
            sent_message_id bigint,
            last_error text,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            primary key (customer_id, command_chat_id, command_id)
        );
        create index if not exists idx_salf1_copy_due
            on salf1_copy_jobs (status, next_attempt_at);
    """)
    await pool.execute(
        "delete from salf1_copy_jobs where status in ('sent','failed') "
        "and updated_at < now() - interval '30 days'")


async def enqueue_copy_job(pool, job: dict) -> bool:
    if pool is None:
        return True
    row = await pool.fetchval("""
        insert into salf1_copy_jobs
            (customer_id, command_chat_id, command_id, target_chat_id,
             target_id, link_url)
        values ($1,$2,$3,$4,$5,$6)
        on conflict do nothing returning true
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), int(job["target_chat_id"]),
        int(job["target_id"]), job.get("link_url"))
    return bool(row)


async def claim_copy_job(pool, job: dict):
    if pool is None:
        return dict(job, attempts=1)
    row = await pool.fetchrow("""
        update salf1_copy_jobs
        set status='processing', attempts=attempts+1, updated_at=now()
        where customer_id=$1 and command_chat_id=$2 and command_id=$3
          and (status='pending'
               or (status='processing' and updated_at < now() - interval '3 minutes'))
        returning *
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]))
    return dict(row) if row else None


async def claim_due_copy_jobs(pool, limit: int = 10) -> list[dict]:
    if pool is None:
        return []
    rows = await pool.fetch("""
        update salf1_copy_jobs j
        set status='processing', attempts=j.attempts+1, updated_at=now()
        where (j.customer_id, j.command_chat_id, j.command_id) in (
            select customer_id, command_chat_id, command_id
            from salf1_copy_jobs
            where (status='pending' and next_attempt_at <= now())
               or (status='processing' and updated_at < now() - interval '3 minutes')
            order by next_attempt_at, created_at limit $1
            for update skip locked)
        returning j.*
    """, int(limit))
    return [dict(r) for r in rows]


async def mark_copy_sent(pool, job: dict, sent_id: int) -> None:
    if pool is None:
        return
    await pool.execute("""
        update salf1_copy_jobs set status='sent', sent_message_id=$4,
            last_error=null, updated_at=now()
        where customer_id=$1 and command_chat_id=$2 and command_id=$3
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), int(sent_id or 0) or None)


async def mark_copy_retry(pool, job: dict, error: str, delay: int,
                          max_attempts: int = 5) -> str:
    if pool is None:
        return "failed"
    status = "failed" if int(job.get("attempts") or 0) >= max_attempts else "pending"
    await pool.execute("""
        update salf1_copy_jobs set status=$4, last_error=$5,
            next_attempt_at=now() + ($6 * interval '1 second'), updated_at=now()
        where customer_id=$1 and command_chat_id=$2 and command_id=$3
          and status <> 'sent'
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), status, str(error)[:500], max(1, int(delay)))
    return status


# --- copying -------------------------------------------------------------

def _media_kind(message) -> str:
    if _attr(message, "photo") is not None:
        return "photo"
    if _attr(message, "voice") is not None:
        return "voice"
    if _attr(message, "video_note") is not None:
        return "video_note"
    if _attr(message, "video") is not None:
        return "video"
    if _attr(message, "sticker") is not None:
        return "sticker"
    if _attr(message, "gif") is not None:
        return "video"
    if _attr(message, "audio") is not None:
        return "audio"
    if _attr(message, "document") is not None or _attr(message, "media") is not None:
        return "document"
    return "text"


def _special_text(message) -> str | None:
    poll = _attr(message, "poll")
    if poll is not None:
        question = str(_attr(_attr(poll, "poll", poll), "question", "") or "")
        answers = []
        for ans in _attr(_attr(poll, "poll", poll), "answers", None) or []:
            text = _attr(ans, "text")
            answers.append(str(_attr(text, "text", text) or ""))
        lines = ["نظرسنجی.", question] + [a for a in answers if a]
        return "\n".join(x for x in lines if x)
    contact = _attr(message, "contact")
    if contact is not None:
        name = " ".join(p for p in (str(_attr(contact, "first_name", "") or ""),
                                    str(_attr(contact, "last_name", "") or "")) if p)
        phone = str(_attr(contact, "phone_number", "") or "")
        return "\n".join(x for x in ("مخاطب.", name, phone) if x)
    geo = _attr(message, "geo") or _attr(message, "venue")
    if geo is not None:
        point = _attr(geo, "geo", geo)
        lat, lon = _attr(point, "lat"), _attr(point, "long")
        title = str(_attr(geo, "title", "") or "")
        address = str(_attr(geo, "address", "") or "")
        lines = ["موقعیت.", title, address]
        if lat is not None and lon is not None:
            lines.append(f"{lat} | {lon}")
        return "\n".join(x for x in lines if x)
    if _attr(message, "action") is not None:
        return None
    return None


async def _album_messages(client, entity, message) -> list:
    grouped = _attr(message, "grouped_id")
    if not grouped:
        return [message]
    mid = int(_attr(message, "id", 0) or 0)
    try:
        nearby = await client.get_messages(
            entity, ids=list(range(max(1, mid - 10), mid + 11)))
    except Exception:
        return [message]
    album = [m for m in (nearby or [])
             if m is not None and _attr(m, "grouped_id") == grouped]
    album.sort(key=lambda m: int(_attr(m, "id", 0) or 0))
    return album or [message]


async def copy_message(client, entity, message, *, chat=None,
                       link_url: str = "") -> int:
    """Copy one message (or its album) to Saved Messages. Returns sent id."""
    messages = await _album_messages(client, entity, message)
    sender = None
    try:
        sender = await message.get_sender()
    except Exception:
        sender = None
    metadata = build_metadata(chat=chat or entity, sender=sender,
                              message=message, link_url=link_url)
    caption = str(_attr(message, "message", "") or "")
    entities = plain_entities(_attr(message, "entities", None))
    rich = await _full_rich(client, entity, message)
    if rich is not None:
        sent_id = await _try_send_rich(client, rich)
        if sent_id is None:
            plain = rich_plain_text(rich)
            if plain.strip():
                sent_id = await _send_plain_chunks(client, plain)
            await _copy_rich_fallback_media(client, rich)
            if not plain.strip() and not (
                    _attr(rich, "photos") or _attr(rich, "documents")):
                raise LookupError("copy_empty_rich")
        await client.send_message("me", metadata, parse_mode="html",
                                  link_preview=False)
        return int(sent_id or 0)

    if len(messages) == 1 and _media_kind(message) == "text":
        special = _special_text(message)
        body = special if special is not None else caption
        if not body.strip():
            raise LookupError("copy_empty_message")
        sent_id = await _send_plain_chunks(
            client, body, entities if special is None else None)
        await client.send_message("me", metadata, parse_mode="html",
                                  link_preview=False)
        return int(sent_id or 0)

    tmp_dir = tempfile.mkdtemp(prefix="salf1-copy-")
    try:
        files, kinds = [], []
        for item in messages:
            downloaded = await client.download_media(
                item, file=os.path.join(tmp_dir, f"media{len(files)}"))
            if not downloaded or not os.path.isfile(str(downloaded)):
                raise LookupError("copy_download_failed")
            files.append(str(downloaded))
            kinds.append(_media_kind(item))
        full_caption = (caption + "\n\n" + metadata).strip() if caption else metadata
        caption_entities = entities if caption and len(full_caption) <= 1024 else None
        use_caption = full_caption if len(full_caption) <= 1024 else caption[:1024]
        options: dict[str, Any] = {"caption": use_caption, "link_preview": False}
        if caption_entities:
            # Entities offset into original caption; metadata appended after
            # keeps offsets valid. HTML metadata would clash, so send plain.
            options["formatting_entities"] = caption_entities
            use_caption = caption + "\n\n" + re.sub(r"<[^>]+>", "", metadata)
            options["caption"] = use_caption[:1024]
        else:
            options["parse_mode"] = "html"
            if caption:
                options["caption"] = html.escape(caption) + "\n\n" + metadata
                if len(options["caption"]) > 1024:
                    options["caption"] = metadata
        if len(files) == 1:
            if kinds[0] == "voice":
                options["voice_note"] = True
            elif kinds[0] == "video_note":
                options["video_note"] = True
            elif kinds[0] == "video":
                options["supports_streaming"] = True
            try:
                sent = await client.send_file("me", files[0], **options)
            except Exception:
                fallback_caption = (caption[:900] + "\n\n" + metadata) \
                    if caption else metadata
                sent = await client.send_file(
                    "me", files[0], caption=fallback_caption[:1024],
                    parse_mode="html" if not caption else None,
                    force_document=True)
        else:
            try:
                sent = await client.send_file("me", files, **options)
            except Exception:
                sent = await client.send_file(
                    "me", files, caption=metadata, parse_mode="html")
        first = sent[0] if isinstance(sent, (list, tuple)) and sent else sent
        if caption and len(caption) + len(metadata) + 2 > 1024:
            await client.send_message("me", caption,
                                      formatting_entities=entities,
                                      link_preview=False)
        return int(_attr(first, "id", 0) or 0)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


async def resolve_chat_entity(client, chat_id):
    """Resolve a marked chat id to an entity.

    get_entity(marked_id) raises ValueError when the entity is not in
    the session cache (seen live for groups), so fall back to scanning
    dialogs, whose entities carry their access hash.
    """
    try:
        return await client.get_entity(int(chat_id))
    except Exception:
        pass
    try:
        async for dialog in client.iter_dialogs(limit=300):
            if int(getattr(dialog, "id", 0) or 0) == int(chat_id):
                return dialog.entity
    except Exception:
        pass
    raise LookupError("copy_chat_unavailable")


async def delete_command_message(client, event, chat_id, command_id) -> bool:
    """Delete «کپی» for everyone, resolving the private peer correctly.

    Never fall back to revoke=False: that deletes only for the owner and
    leaves the command visible to the other side in private chats.
    """
    candidates = []
    # Telethon event carries the exact input peer (with access hash).
    for getter in ("get_input_chat", "get_chat"):
        fn = getattr(event, getter, None)
        if callable(fn):
            try:
                candidates.append(await fn())
            except Exception:
                pass
    message = getattr(event, "message", None)
    candidates.append(getattr(message, "peer_id", None))
    candidates.append(getattr(event, "chat", None))
    # Marked id last; get_input_entity resolves cached private peers.
    try:
        candidates.append(await client.get_input_entity(int(chat_id)))
    except Exception:
        pass
    candidates.append(int(chat_id))
    seen = set()
    for entity in candidates:
        if entity is None:
            continue
        key = (type(entity).__name__, repr(entity))
        if key in seen:
            continue
        seen.add(key)
        try:
            await client.delete_messages(entity, [int(command_id)], revoke=True)
            return True
        except Exception:
            continue
    return False
