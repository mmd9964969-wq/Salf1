"""«دانلود» command for FarvahrSelf.

Owner writes «دانلود <Instagram-or-YouTube-link>» in any chat. The
command message is deleted for everyone and the media is downloaded at
the highest quality available at the source, then sent only to the
owner's Saved Messages. Nothing is sent to the source chat.
"""
from __future__ import annotations

import asyncio
import html
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

COMMAND = "دانلود"
# Telegram upload ceiling for a non-Premium account is 2 GB. Stay below
# it so the highest *sendable* quality is chosen instead of failing.
MAX_SEND_BYTES = 1950 * 1024 * 1024
_INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com"}
_YOUTUBE_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtube-nocookie.com", "www.youtube-nocookie.com",
}
_YOUTUBE_SHORT_HOSTS = {"youtu.be", "www.youtu.be"}
_MEDIA_EXTS = {
    ".mp4", ".mov", ".mkv", ".webm", ".m4v", ".jpg", ".jpeg", ".png",
    ".webp", ".gif", ".mp3", ".m4a", ".ogg", ".opus", ".wav",
}
_PERMANENT_MARKERS = (
    "private", "login required", "sign in", "age-restricted",
    "age restricted", "not available", "unavailable", "removed",
    "does not exist", "404", "unsupported url", "no video formats",
    "requested content is not available", "rate-limit reached",
    "checkpoint", "challenge_required",
)


def _normalize(text: str) -> str:
    value = str(text or "").strip().replace("‌", "").replace("ـ", "")
    value = value.replace("ي", "ی").replace("ك", "ک")
    return " ".join(value.split())


def parse_download_command(text: str) -> dict[str, str] | None:
    """Parse «دانلود <link>» to {source, url} or None.

    Only official Instagram / YouTube hosts and single-media paths are
    accepted. Anything else is an ordinary message and is left alone.
    """
    parts = str(text or "").strip().split()
    if len(parts) != 2 or _normalize(parts[0]) != COMMAND:
        return None
    raw = parts[1].strip().strip("<>").rstrip(".,;:!?؟،؛)")
    if not raw.lower().startswith(("http://", "https://")):
        return None
    try:
        parsed = urlparse(raw)
    except Exception:
        return None
    host = (parsed.hostname or "").lower()
    segments = [s for s in parsed.path.split("/") if s]
    if host in _INSTAGRAM_HOSTS:
        # /p/<id>, /reel/<id>, /reels/<id>, /tv/<id>, optionally with a
        # username segment before them. Stories need a login: excluded.
        kinds = {"p", "reel", "reels", "tv"}
        if not any(seg.lower() in kinds for seg in segments):
            return None
        url = urlunparse(("https", "www.instagram.com", parsed.path, "", "", ""))
        return {"source": "instagram", "url": url}
    if host in _YOUTUBE_SHORT_HOSTS:
        if not segments or not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", segments[0]):
            return None
        return {"source": "youtube",
                "url": f"https://www.youtube.com/watch?v={segments[0]}"}
    if host in _YOUTUBE_HOSTS:
        query = parse_qs(parsed.query)
        video_id = (query.get("v") or [""])[0]
        if segments and segments[0].lower() in {"shorts", "live", "embed", "v"}:
            if len(segments) < 2:
                return None
            video_id = segments[1]
        if not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", video_id or ""):
            return None
        # A playlist link downloads only the named video, never the list.
        return {"source": "youtube",
                "url": f"https://www.youtube.com/watch?v={video_id}"}
    return None


def source_label(source: str) -> str:
    return "اینستاگرام" if source == "instagram" else "یوتیوب"


def error_text(source: str, url: str) -> str:
    return (
        "<b>دانلود انجام نشد.</b>\n\n"
        "رسانه در دسترس نیست یا برای دیدن آن ورود به حساب لازم است. "
        "نسخه‌ای ساخته نشد.\n\n"
        f"مبدأ | {source_label(source)}\n"
        f"لینک | {html.escape(url)}"
    )


def build_caption(*, source: str, url: str, title: str = "",
                  uploader: str = "", quality: str = "",
                  total_bytes: int = 0, count: int = 1,
                  capped: bool = False) -> str:
    lines = ["دانلود ذخیره شد.", f"مبدأ | {source_label(source)}"]
    clean_title = " ".join(str(title or "").split())[:300]
    if clean_title:
        lines.append(f"عنوان | {html.escape(clean_title)}")
    clean_uploader = " ".join(str(uploader or "").split())[:120]
    if clean_uploader:
        label = "صفحه" if source == "instagram" else "کانال"
        lines.append(f"{label} | {html.escape(clean_uploader)}")
    if quality:
        lines.append(f"کیفیت | {html.escape(quality)}")
    if count > 1:
        lines.append(f"تعداد رسانه | {count}")
    if total_bytes > 0:
        lines.append(f"حجم | {max(1, round(total_bytes / 1048576))} مگابایت")
    if capped:
        lines.append("توجه | بالاترین کیفیت از سقف ارسال تلگرام بزرگ‌تر بود و "
                     "بزرگ‌ترین کیفیت قابل ارسال ذخیره شد.")
    lines.append(f"لینک | {html.escape(url)}")
    return "\n".join(lines)


def is_permanent_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _PERMANENT_MARKERS)


# --- persistent queue ----------------------------------------------------

async def init_download_tables(pool) -> None:
    if pool is None:
        return
    await pool.execute("""
        create table if not exists salf1_download_jobs (
            customer_id bigint not null,
            command_chat_id bigint not null,
            command_id bigint not null,
            source text not null check (source in ('instagram','youtube')),
            url text not null,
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
        create index if not exists idx_salf1_download_due
            on salf1_download_jobs (status, next_attempt_at);
    """)
    await pool.execute(
        "delete from salf1_download_jobs where status in ('sent','failed') "
        "and updated_at < now() - interval '30 days'")


async def enqueue_download_job(pool, job: dict) -> bool:
    if pool is None:
        return True
    row = await pool.fetchval("""
        insert into salf1_download_jobs
            (customer_id, command_chat_id, command_id, source, url)
        values ($1,$2,$3,$4,$5)
        on conflict do nothing returning true
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), job["source"], job["url"])
    return bool(row)


async def claim_download_job(pool, job: dict):
    if pool is None:
        return dict(job, attempts=1)
    row = await pool.fetchrow("""
        update salf1_download_jobs
        set status='processing', attempts=attempts+1, updated_at=now()
        where customer_id=$1 and command_chat_id=$2 and command_id=$3
          and (status='pending'
               or (status='processing'
                   and updated_at < now() - interval '30 minutes'))
        returning *
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]))
    return dict(row) if row else None


async def claim_due_download_jobs(pool, limit: int = 3) -> list[dict]:
    if pool is None:
        return []
    rows = await pool.fetch("""
        update salf1_download_jobs j
        set status='processing', attempts=j.attempts+1, updated_at=now()
        where (j.customer_id, j.command_chat_id, j.command_id) in (
            select customer_id, command_chat_id, command_id
            from salf1_download_jobs
            where (status='pending' and next_attempt_at <= now())
               or (status='processing'
                   and updated_at < now() - interval '30 minutes')
            order by next_attempt_at, created_at limit $1
            for update skip locked)
        returning j.*
    """, int(limit))
    return [dict(r) for r in rows]


async def mark_download_sent(pool, job: dict, sent_id: int) -> None:
    if pool is None:
        return
    await pool.execute("""
        update salf1_download_jobs
        set status='sent', sent_message_id=$4, last_error=null,
            updated_at=now()
        where customer_id=$1 and command_chat_id=$2 and command_id=$3
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), int(sent_id or 0) or None)


async def mark_download_retry(pool, job: dict, error: str, delay: int,
                              max_attempts: int = 3) -> str:
    if pool is None:
        return "failed"
    status = ("failed" if int(job.get("attempts") or 0) >= max_attempts
              else "pending")
    await pool.execute("""
        update salf1_download_jobs
        set status=$4, last_error=$5,
            next_attempt_at=now() + ($6 * interval '1 second'),
            updated_at=now()
        where customer_id=$1 and command_chat_id=$2 and command_id=$3
          and status <> 'sent'
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), status, str(error)[:500],
        max(1, int(delay)))
    return status


async def download_stats(pool, customer_id: int) -> dict[str, int]:
    stats = {"sent": 0, "failed": 0, "pending": 0}
    if pool is None:
        return stats
    try:
        rows = await pool.fetch(
            "select status, count(*) as n from salf1_download_jobs "
            "where customer_id=$1 group by status", int(customer_id))
        for row in rows:
            key = str(row["status"])
            if key in ("pending", "processing"):
                stats["pending"] += int(row["n"])
            elif key in stats:
                stats[key] = int(row["n"])
    except Exception:
        pass
    return stats


# --- downloading -----------------------------------------------------------

def _format_selector() -> str:
    cap = MAX_SEND_BYTES // 1048576
    # Best video + best audio first; size-filtered fallbacks keep the
    # result sendable on Telegram instead of failing after a huge grab.
    return (
        f"bv*[filesize<{cap}M]+ba/bv*[filesize_approx<{cap}M]+ba/"
        f"b[filesize<{cap}M]/b[filesize_approx<{cap}M]/bv*+ba/b"
    )


def _download_sync(url: str, workdir: str) -> dict[str, Any]:
    from yt_dlp import YoutubeDL

    options = {
        "format": _format_selector(),
        "outtmpl": os.path.join(
            workdir, "%(playlist_index|0)03d-%(id)s.%(ext)s"),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "restrictfilenames": True,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 4,
        "socket_timeout": 30,
        "max_filesize": MAX_SEND_BYTES,
        "writethumbnail": False,
        "ignoreerrors": False,
    }
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
    if not info:
        raise LookupError("download_unavailable")
    entries = [e for e in (info.get("entries") or []) if e] or [info]
    files = sorted(
        (p for p in Path(workdir).iterdir()
         if p.is_file() and p.suffix.lower() in _MEDIA_EXTS
         and p.stat().st_size > 0),
        key=lambda p: p.name)
    if not files:
        raise LookupError("download_unavailable")
    first = entries[0]
    height = max((int(e.get("height") or 0) for e in entries), default=0)
    width = max((int(e.get("width") or 0) for e in entries), default=0)
    quality = ""
    if height:
        quality = f"{height}p"
        if width:
            quality += f" · {width}x{height}"
    elif files:
        quality = "کیفیت اصلی"
    return {
        "files": [str(p) for p in files],
        "title": str(first.get("title") or info.get("title") or ""),
        "uploader": str(first.get("uploader") or first.get("channel")
                        or info.get("uploader") or ""),
        "quality": quality,
        "total_bytes": sum(p.stat().st_size for p in files),
        "capped": any(p.stat().st_size > MAX_SEND_BYTES * 0.92
                      for p in files),
    }


async def download_and_send(client, *, source: str, url: str) -> int:
    """Download at highest quality and send to Saved Messages only."""
    workdir = tempfile.mkdtemp(prefix="salf1-download-")
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(_download_sync, url, workdir),
            timeout=1800)
        files = result["files"]
        caption = build_caption(
            source=source, url=url, title=result["title"],
            uploader=result["uploader"], quality=result["quality"],
            total_bytes=result["total_bytes"], count=len(files),
            capped=result["capped"])
        sent = None
        try:
            sent = await client.send_file(
                "me", files if len(files) > 1 else files[0],
                caption=caption, parse_mode="html",
                supports_streaming=True)
        except Exception:
            # Album/streaming form rejected: send each file plainly so
            # the media itself is never lost.
            for index, path in enumerate(files):
                sent = await client.send_file(
                    "me", path,
                    caption=caption if index == 0 else None,
                    parse_mode="html", force_document=False)
        if isinstance(sent, (list, tuple)):
            sent = sent[0] if sent else None
        return int(getattr(sent, "id", 0) or 0)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
